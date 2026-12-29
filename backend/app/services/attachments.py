"""Upload checks and private storage limits of conversation attachments (spec 017)."""

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import anyio
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect

from app.agents.registry import AgentRegistry
from app.core.authz import OrgContext, permissions_now
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm.catalog import Catalog, ModelEntry
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.schemas.attachments import (
    Attachment,
    AttachmentAdded,
    AttachmentConversation,
    AttachmentLevel,
    AttachmentVolume,
)
from app.schemas.errors import ExistingDocument
from app.schemas.models import ModelRef
from app.services import configured_agents, conversations, documents, knowledge_bases, model_gateway
from app.services.file_checks import FileCheckError, check_content, name_key
from app.services.storage import OriginalStore


@dataclass(frozen=True)
class AttachmentUpload:
    file: documents.Upload
    level: AttachmentLevel


def duplicate(
    code: Literal["duplicate_name", "duplicate_content"], existing_id: UUID, existing_name: str
) -> ApiError:
    """The file is already attached to THIS conversation (FR-8): the refusal names it, and speaks
    of no base and of no other conversation."""
    same = "name" if code == "duplicate_name" else "content"
    return ApiError(
        409,
        code,
        f"A file with the same {same} is already attached to this conversation.",
        existing_document=ExistingDocument(id=existing_id, name=existing_name),
    )


def read_headers(headers: Mapping[str, str], settings: Settings) -> AttachmentUpload:
    headers = Headers(headers=headers)
    try:
        upload = documents.read_upload_headers(
            headers, settings, max_file_bytes=settings.attachment_max_file_bytes, check_batch=False
        )
    except documents.UnsafeFileName:
        raise documents.check_error(FileCheckError("invalid_file_name")) from None
    level = headers.get("x-attachment-level")
    if level not in ("standard", "confidential"):
        raise ApiError(422, "attachment_level_required", "Choose an attachment level.")
    return AttachmentUpload(upload, "standard" if level == "standard" else "confidential")


async def receive_checked(
    chunks: AsyncIterator[bytes],
    upload: AttachmentUpload,
    store: OriginalStore,
    settings: Settings,
) -> documents.Staged:
    """Keep a checked staging file for the caller; remove it on any failed check or cancellation."""
    try:
        staged = await documents.receive_body(chunks, store, upload.file.size)
    except ClientDisconnect:
        raise documents.length_required() from None
    try:
        await anyio.to_thread.run_sync(
            partial(
                check_content,
                staged.path,
                upload.file.media_type,
                max_archive_entries=settings.read_max_archive_entries,
            )
        )
    except BaseException as error:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(partial(staged.path.unlink, missing_ok=True))
        if isinstance(error, FileCheckError):
            raise documents.check_error(error) from None
        raise
    return staged


async def personal_volume(db: RequestDb, settings: Settings) -> AttachmentVolume:
    d = tables.documents
    used = await db.connection.scalar(
        select(func.coalesce(func.sum(d.c.size_bytes), 0)).where(
            d.c.organization_id == db.organization_id,
            d.c.uploaded_by == db.user_id,
            d.c.conversation_id.is_not(None),
        )
    )
    return AttachmentVolume(
        used_bytes=int(used or 0),
        limit_bytes=settings.attachment_personal_quota_bytes,
    )


async def check_room(
    db: RequestDb,
    conversation_id: UUID | None,
    size: int,
    settings: Settings,
) -> None:
    """The caller holds the organization's upload lock during this check and the insert."""
    if db.organization_id is None or db.user_id is None:
        raise RuntimeError("attachments require an organization and a user")
    d = tables.documents
    if conversation_id is not None:
        count = await db.connection.scalar(
            select(func.count())
            .select_from(d)
            .where(
                d.c.organization_id == db.organization_id,
                d.c.uploaded_by == db.user_id,
                d.c.conversation_id == conversation_id,
            )
        )
        if int(count or 0) >= settings.attachment_max_per_conversation:
            raise ApiError(409, "too_many_attachments", "Too many attachments.")
    volume = await personal_volume(db, settings)
    if volume.used_bytes + size > volume.limit_bytes:
        raise ApiError(
            409,
            "attachment_quota_full",
            "Attachment quota is full.",
            used_bytes=volume.used_bytes,
            limit_bytes=volume.limit_bytes,
        )
    used = await documents.used_storage(db, db.organization_id)
    if used + size > settings.organization_storage_quota_bytes:
        raise documents.storage_full()


async def existing_model(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    level: AttachmentLevel,
    settings: Settings,
    catalog: Catalog,
    registry: AgentRegistry,
    now: datetime,
) -> ModelRef:
    c, d = tables.conversations, tables.documents
    ctx = replace(
        ctx,
        permissions=await permissions_now(
            db,
            ctx.organization_id,
            ctx.principal.user_id,
        ),
    )
    if "attachments:add" not in ctx.permissions:
        raise ApiError(403, "permission_denied", "Permission denied.")
    row = (
        await db.connection.execute(
            select(c)
            .where(
                c.c.id == conversation_id,
                conversations.visible(ctx, now, settings.conversation_retention_days),
                c.c.agent_name.in_(("rag", "configured")),
                (c.c.unasked_until.is_(None) | (c.c.unasked_until > now)),
            )
            .with_for_update(key_share=True)
        )
    ).one_or_none()
    if row is None:
        raise conversations.conversation_not_found()
    name = row.agent_name
    recorded = await conversations.knowledge_bases_of(db, conversation_id)
    readable = await knowledge_bases.readable_now(db, ctx, recorded)
    if name == "configured":
        try:
            if row.configured_agent_id is None:
                raise ApiError(404, "agent_not_found", "Agent not found.")
            await configured_agents.authorize(
                db, ctx, row.configured_agent_id, "agent:run", now=now
            )
            config = await configured_agents.run_configuration(db, ctx, row.configured_agent_id)
        except ApiError as error:
            if error.status_code not in (403, 404):
                raise
            raise ApiError(409, "conversation_closed", "Conversation is closed.") from None
        name = config.kind
        readable = [
            base for base in readable if base.knowledge_base_id in config.knowledge_base_ids
        ]
    spec = registry.spec(name)
    if spec is None:
        raise ApiError(409, "conversation_closed", "Conversation is closed.")
    existing_confidential = await db.connection.scalar(
        select(func.count())
        .select_from(d)
        .where(
            d.c.organization_id == ctx.organization_id,
            d.c.uploaded_by == ctx.principal.user_id,
            d.c.conversation_id == conversation_id,
            d.c.attachment_level == "confidential",
        )
    )
    confidential = bool(existing_confidential) or any(
        base.level == "confidential" for base in readable
    )
    rules = await model_gateway.read_rules(db)

    def decide(protected: bool) -> ModelEntry | model_gateway.ModelRefusal:
        return model_gateway.decide(
            rules=rules,
            catalog=catalog,
            settings=settings,
            required=spec.required_capabilities,
            requested_model_id=None,
            conversation_model_id=row.model_id,
            agent_default_model_id=None,
            confidential=protected,
            requires_known_price=spec.requires_known_price,
        )

    decision = decide(confidential)
    if not isinstance(decision, ModelEntry):
        entry = catalog.get(row.model_id)
        await db.record_denial(
            ApiError(409, "conversation_closed", "Conversation is closed."),
            action="agent.run",
            now=now,
            target_type="agent",
            target_id=str(row.configured_agent_id) if row.configured_agent_id else row.agent_name,
            details={
                "model_id": row.model_id,
                "provider": entry.provider if entry else None,
                "mode": "stream",
                "result": "refused",
                "reason": decision.code,
            },
        )
    if level == "confidential" and not confidential and not isinstance(decide(True), ModelEntry):
        await db.record_denial(
            ApiError(
                409,
                "conversation_model_not_confidential",
                "Model is not allowed for confidential documents.",
            ),
            action="agent.run",
            now=now,
            target_type="agent",
            target_id=str(row.configured_agent_id) if row.configured_agent_id else row.agent_name,
            details={
                "model_id": row.model_id,
                "provider": decision.provider,
                "mode": "stream",
                "result": "refused",
                "reason": "conversation_model_not_confidential",
            },
        )
    return ModelRef(id=decision.id, display_name=decision.display_name, provider=decision.provider)


async def add_existing(
    staged: documents.Staged,
    upload: AttachmentUpload,
    ctx: OrgContext,
    conversation_id: UUID,
    *,
    engine: AsyncEngine,
    store: OriginalStore,
    settings: Settings,
    catalog: Catalog,
    registry: AgentRegistry,
    clock: Clock,
) -> AttachmentAdded:
    document_id = uuid4()
    moved: Path | None = None
    org = ctx.organization_id
    user = ctx.principal.user_id
    try:
        async with organization_transaction(engine, ctx.principal, org) as db:
            now = clock.now()
            model = await existing_model(
                db, ctx, conversation_id, upload.level, settings, catalog, registry, now
            )
            o, d = tables.organizations, tables.documents
            await db.connection.execute(
                select(o.c.id).where(o.c.id == org).with_for_update(key_share=True)
            )
            await check_room(db, conversation_id, staged.size, settings)
            existing = select(d.c.id, d.c.name).where(
                d.c.organization_id == org,
                d.c.uploaded_by == user,
                d.c.conversation_id == conversation_id,
            )
            same_name = (
                await db.connection.execute(
                    existing.where(d.c.name_key == name_key(upload.file.name))
                )
            ).first()
            if same_name is not None:
                raise duplicate("duplicate_name", same_name.id, same_name.name)
            same_content = (
                await db.connection.execute(existing.where(d.c.sha256 == staged.sha256))
            ).first()
            if same_content is not None:
                raise duplicate("duplicate_content", same_content.id, same_content.name)
            await db.connection.execute(
                insert(d).values(
                    id=document_id,
                    organization_id=org,
                    conversation_id=conversation_id,
                    attachment_level=upload.level,
                    uploaded_by=user,
                    name=upload.file.name,
                    name_key=name_key(upload.file.name),
                    media_type=upload.file.media_type,
                    size_bytes=staged.size,
                    sha256=staged.sha256,
                    status="pending",
                    created_at=now,
                    updated_at=now,
                )
            )
            await db.connection.execute(
                insert(tables.ingestion_jobs).values(
                    id=uuid4(),
                    organization_id=org,
                    document_id=document_id,
                    attempts=0,
                    created_at=now,
                    for_attachment=True,
                )
            )
            c = tables.conversations
            await db.connection.execute(
                update(c)
                .where(
                    c.c.id == conversation_id,
                    c.c.unasked_until.is_not(None),
                )
                .values(unasked_until=now + timedelta(hours=24))
            )
            moved = await anyio.to_thread.run_sync(
                store.put_from_staging, staged.path, org, document_id
            )
        return AttachmentAdded(
            conversation=AttachmentConversation(id=conversation_id, model=model),
            attachment=Attachment(
                id=document_id,
                name=upload.file.name,
                media_type=upload.file.media_type,
                size_bytes=staged.size,
                level=upload.level,
                status="pending",
                error_reason=None,
                page_count=None,
                created_at=now,
            ),
        )
    except BaseException:
        if moved is not None:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(partial(moved.unlink, missing_ok=True))
        raise
    finally:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(partial(staged.path.unlink, missing_ok=True))
