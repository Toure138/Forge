"""Attachments of a conversation (spec 017): the checks of an upload, the private storage limits
and the transaction that adds a file. The rights and the model come from
`app/api/attachment_targets.py`."""

import logging
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Final, Literal
from uuid import UUID, uuid4

import anyio
from fastapi.responses import FileResponse
from sqlalchemy import ColumnElement, and_, delete, exists, func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect

from app.core.authz import KbContext, OrgContext
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm.catalog import ModelEntry
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.ingestion.drive_fetch import package_fingerprint
from app.ingestion.jobs import insert_passages
from app.ingestion.reader import ReadError
from app.schemas.attachments import (
    Attachment,
    AttachmentAdded,
    AttachmentConversation,
    AttachmentLevel,
    AttachmentList,
    AttachmentReading,
    AttachmentVolume,
)
from app.schemas.documents import DocumentStatus, MediaType
from app.schemas.errors import ExistingDocument
from app.schemas.models import ModelRef
from app.schemas.origins import ORIGIN, Origin
from app.schemas.previews import IMAGES, AttachmentPreview
from app.services import conversations, documents, previews, storage
from app.services.file_checks import FileCheckError, check_content, name_key
from app.services.immediate_reading import ReadNow
from app.services.search import not_from_drive
from app.services.storage import OriginalStore

logger = logging.getLogger("forge.attachments")
OFFICE: Final[frozenset[MediaType]] = frozenset({"docx", "pptx", "xlsx"})

AttachmentEvent = Literal[
    "attachment_added", "attachment_refused", "attachment_deleted", "attachment_kept"
]

# A conversation that no question reached is deleted this long after its last file (FR-4).
UNASKED_TTL = timedelta(hours=24)
# Files past their end, deleted before one is added; the worker takes the others.
EXPIRED_AT_ONCE = 50
_EXPIRE = text("SELECT app_expire_attachments(:limit)")


def log_event(
    event: AttachmentEvent,
    ctx: OrgContext,
    *,
    document_id: UUID | None = None,
    media_type: MediaType | None = None,
    size_bytes: int | None = None,
    duration_ms: int | None = None,
    code: str | None = None,
) -> None:
    """One `forge.attachments` record of the technical log (plan P10): identifiers, closed
    codes, sizes and durations. The fields are closed by this signature: never a file name nor any
    text. Nothing of an attached file goes to the organization's audit log (FR-27)."""
    fields = (
        ("organization_id", ctx.organization_id),
        ("user_id", ctx.principal.user_id),
        ("document_id", document_id),
        ("media_type", media_type),
        ("size_bytes", size_bytes),
        ("duration_ms", duration_ms),
        ("code", code),
    )
    given = [(name, value) for name, value in fields if value is not None]
    message = " ".join([event, *(f"{name}=%s" for name, _ in given)])
    logger.info(message, *(value for _, value in given))


@dataclass(frozen=True)
class AttachmentUpload:
    file: documents.Upload
    level: AttachmentLevel
    reading: AttachmentReading = "immediate"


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
    # Nothing is ever indexed unless it is asked (spec 047, FR-1).
    asked = headers.get("x-attachment-reading", "immediate")
    if asked not in ("immediate", "indexed"):
        raise ApiError(422, "attachment_reading_unknown", "Unknown attachment reading.")
    return AttachmentUpload(
        upload,
        "standard" if level == "standard" else "confidential",
        "immediate" if asked == "immediate" else "indexed",
    )


def not_read(error: ReadError) -> ApiError:
    """The file could not be read during its upload (spec 047, FR-3): its closed reason only."""
    return ApiError(422, "attachment_not_read", "The file could not be read.", reason=error.reason)


async def receive_checked(
    chunks: AsyncIterator[bytes],
    upload: AttachmentUpload,
    store: OriginalStore,
    settings: Settings,
    *,
    exact: bool = True,
) -> documents.Staged:
    """Keep a checked staging file for the caller; remove it on any failed check or cancellation."""
    try:
        staged = await documents.receive_body(chunks, store, upload.file.size, exact=exact)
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
        # With their previews (spec 028, FR-8).
        select(func.coalesce(func.sum(d.c.size_bytes + d.c.preview_bytes), 0)).where(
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


@dataclass(frozen=True)
class Target:
    """Where a file goes, every right checked: a conversation (`conversation_id`), or the new one
    to create with what is fixed for its whole life (FR-3)."""

    model: ModelEntry
    conversation_id: UUID | None = None
    agent_name: str = "rag"
    configured_agent_id: UUID | None = None
    knowledge_base_ids: Sequence[UUID] = ()
    forge: bool = False  # a discussion with « Forge », which a confidential file marks (spec 040)


# Checks the rights again and decides the model, given by the route: only the agent routes decide
# (`tests/test_single_model_path.py`).
Prepare = Callable[[RequestDb], Awaitable[Target]]


def _reference(entry: ModelEntry) -> ModelRef:
    return ModelRef(id=entry.id, display_name=entry.display_name, provider=entry.provider)


async def add(
    staged: documents.Staged,
    upload: AttachmentUpload,
    ctx: OrgContext,
    prepare: Prepare,
    *,
    engine: AsyncEngine,
    store: OriginalStore,
    settings: Settings,
    clock: Clock,
    read: ReadNow | None = None,
    origin: Origin | None = None,
) -> AttachmentAdded:
    """One transaction (plan P4, step 5): the rights again (`prepare`), the organization locked,
    the room, then the conversation when it is new, the document, and its job or, for a file already
    `read`, its passages (spec 047): never both. The staging file is
    consumed; the original is deleted again if the transaction does not commit."""
    document_id = uuid4()
    moved: Path | None = None
    org = ctx.organization_id
    user = ctx.principal.user_id
    if (upload.reading == "immediate") != (read is not None):
        raise RuntimeError("an immediate attachment is read before it is added, and only it")
    status: DocumentStatus = "pending" if read is None else "indexed"
    page_count = None if read is None else read.page_count
    expires_at = (
        None if read is None else clock.now() + timedelta(days=settings.attachment_kept_days)
    )
    try:
        async with organization_transaction(engine, ctx.principal, org) as db:
            now = clock.now()
            target = await prepare(db)
            o, d = tables.organizations, tables.documents
            await db.connection.execute(
                select(o.c.id).where(o.c.id == org).with_for_update(key_share=True)
            )
            # What is past its end leaves its place: the same file may come back (spec 047, FR-9).
            await db.connection.execute(_EXPIRE, {"limit": EXPIRED_AT_ONCE})
            await check_room(db, target.conversation_id, staged.size, settings)
            conversation_id = target.conversation_id
            if conversation_id is None:
                conversation_id = await conversations.create(
                    db,
                    target.agent_name,
                    target.model.id,
                    now,
                    knowledge_base_ids=target.knowledge_base_ids,
                    configured_agent_id=target.configured_agent_id,
                    unasked_until=now + UNASKED_TTL,
                )
            existing = select(d.c.id, d.c.name).where(
                d.c.organization_id == org,
                d.c.uploaded_by == user,
                d.c.conversation_id == conversation_id,
            )
            if target.forge:
                await conversations.keep_scope(
                    db, conversation_id, confidential=upload.level == "confidential"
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
                    status=status,
                    created_at=now,
                    updated_at=now,
                    reading=upload.reading,
                    expires_at=expires_at,
                    origin=None if origin is None else origin.model_dump(mode="json"),
                    page_count=page_count,
                    indexed_at=None if read is None else now,
                )
            )
            if read is None:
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
            else:
                await insert_passages(
                    db.connection,
                    read.passages,
                    document_name=upload.file.name,
                    organization_id=org,
                    conversation_id=conversation_id,
                    user_id=user,
                    document_id=document_id,
                    now=now,
                )
            c = tables.conversations
            await db.connection.execute(
                update(c)
                .where(
                    c.c.id == conversation_id,
                    c.c.unasked_until.is_not(None),
                )
                .values(unasked_until=now + UNASKED_TTL)
            )
            moved = await anyio.to_thread.run_sync(
                store.put_from_staging, staged.path, org, document_id
            )
        return AttachmentAdded(
            conversation=AttachmentConversation(id=conversation_id, model=_reference(target.model)),
            attachment=Attachment(
                id=document_id,
                name=upload.file.name,
                media_type=upload.file.media_type,
                size_bytes=staged.size,
                level=upload.level,
                status=status,
                error_reason=None,
                page_count=page_count,
                created_at=now,
                reading=upload.reading,
                expires_at=expires_at,
                origin=origin,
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


# --- list, download, delete (plan P5) ---


def attachment_not_found() -> ApiError:
    """Unknown, of another conversation, person or organization, or without its original: one
    answer (FR-24)."""
    return ApiError(404, "attachment_not_found", "Attachment not found.")


def _of_visible(
    ctx: OrgContext, conversation_id: UUID, now: datetime, retention_days: int
) -> ColumnElement[bool]:
    """The files of a conversation that its author still sees: their own (RLS says it again)."""
    c, d = tables.conversations, tables.documents
    return and_(
        d.c.organization_id == ctx.organization_id,
        d.c.uploaded_by == ctx.principal.user_id,
        d.c.conversation_id == conversation_id,
        exists(
            select(c.c.id).where(
                c.c.id == conversation_id, conversations.visible(ctx, now, retention_days)
            )
        ),
    )


async def list_attachments(
    db: RequestDb, ctx: OrgContext, conversation_id: UUID, settings: Settings, *, now: datetime
) -> AttachmentList:
    """The files, the oldest first, and the person's volume over all their conversations (FR-12)."""
    c, d = tables.conversations, tables.documents
    retention = settings.conversation_retention_days
    seen = select(c.c.id).where(
        c.c.id == conversation_id, conversations.visible(ctx, now, retention)
    )
    if (await db.connection.execute(seen)).one_or_none() is None:
        raise conversations.conversation_not_found()
    rows = (
        await db.connection.execute(
            select(d)
            .where(_of_visible(ctx, conversation_id, now, retention))
            .order_by(d.c.created_at, d.c.id)
        )
    ).all()
    images = await _image_previews(db, ctx, [row.id for row in rows if row.media_type in IMAGES])
    return AttachmentList(
        attachments=[
            Attachment(
                id=row.id,
                name=row.name,
                media_type=row.media_type,
                size_bytes=row.size_bytes,
                level=row.attachment_level,
                status=row.status,
                error_reason=row.error_reason,
                page_count=row.page_count,
                created_at=row.created_at,
                reading=row.reading,
                expires_at=row.expires_at,
                preview=images.get(row.id),
                origin=row.origin,
            )
            for row in rows
        ],
        volume=await personal_volume(db, settings),
    )


@dataclass(frozen=True)
class Taken:
    """A file of a conversation that Forge took itself, whose source may be read again (spec
    053)."""

    id: UUID
    conversation_id: UUID
    name: str
    media_type: MediaType
    level: AttachmentLevel
    sha256: str
    origin: Origin


async def taken(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    attachment_id: UUID,
    settings: Settings,
    *,
    now: datetime,
) -> Taken:
    d = tables.documents
    row = (
        await db.connection.execute(
            select(d).where(
                _of_visible(ctx, conversation_id, now, settings.conversation_retention_days),
                d.c.id == attachment_id,
            )
        )
    ).one_or_none()
    if row is None:
        raise attachment_not_found()
    if row.origin is None or row.reading != "immediate":
        raise not_refreshable()
    return Taken(
        row.id,
        conversation_id,
        row.name,
        row.media_type,
        row.attachment_level,
        row.sha256,
        ORIGIN.validate_python(row.origin),
    )


def not_refreshable() -> ApiError:
    return ApiError(409, "attachment_not_refreshable", "This file has no source to read again.")


async def same_content(
    old: Taken, ctx: OrgContext, staged: documents.Staged, store: OriginalStore, settings: Settings
) -> bool:
    """Whether the source still says what `old` holds. An Office package made again has other
    dates: what it contains is compared."""
    if staged.sha256 == old.sha256:
        return True
    if old.media_type not in OFFICE:
        return False
    limit = settings.read_max_archive_entries

    def compared() -> bool:
        kept = store.path_for(ctx.organization_id, old.id)
        try:
            return package_fingerprint(kept, max_entries=limit) == package_fingerprint(
                staged.path, max_entries=limit
            )
        except ReadError:
            return False

    return await anyio.to_thread.run_sync(compared)


async def consulted(
    db: RequestDb, ctx: OrgContext, old: Taken, origin: Origin, settings: Settings, *, now: datetime
) -> Attachment:
    """Nothing changed at the source: the file stays, with the time of this reading and its own
    end."""
    d = tables.documents
    changed = await db.connection.scalar(
        update(d)
        .where(
            _of_visible(ctx, old.conversation_id, now, settings.conversation_retention_days),
            d.c.id == old.id,
        )
        .values(origin=origin.model_dump(mode="json"), updated_at=now)
        .returning(d.c.id)
    )
    if changed is None:
        raise attachment_not_found()
    files = await list_attachments(db, ctx, old.conversation_id, settings, now=now)
    return next(one for one in files.attachments if one.id == old.id)


async def replacing(db: RequestDb, ctx: OrgContext, old: Taken) -> None:
    """In the transaction that adds its new version (`add`): two never stay side by side. Its
    original goes once that is done (`storage.delete_originals`)."""
    if not await _delete(db, ctx, old.conversation_id, [old.id]):
        raise attachment_not_found()


async def _delete(
    db: RequestDb, ctx: OrgContext, conversation_id: UUID, attachment_ids: Collection[UUID]
) -> list[UUID]:
    d = tables.documents
    rows = await db.connection.execute(
        delete(d)
        .where(
            d.c.organization_id == ctx.organization_id,
            d.c.uploaded_by == ctx.principal.user_id,
            d.c.conversation_id == conversation_id,
            d.c.id.in_(attachment_ids),
        )
        .returning(d.c.id)
    )
    return list(rows.scalars())


async def from_drive(
    db: RequestDb, ctx: OrgContext, conversation_id: UUID
) -> list[tuple[UUID, str]]:
    """The files of a conversation that its author took from their Drive, with those of Drive."""
    d = tables.documents
    rows = await db.connection.execute(
        select(d.c.id, d.c.origin["file_id"].astext).where(
            d.c.organization_id == ctx.organization_id,
            d.c.uploaded_by == ctx.principal.user_id,
            d.c.conversation_id == conversation_id,
            ~not_from_drive(),
        )
    )
    return [(row[0], row[1]) for row in rows]


async def forget(
    db: RequestDb, ctx: OrgContext, conversation_id: UUID, attachment_ids: Collection[UUID]
) -> list[UUID]:
    """Drive no longer lets the person open these (spec 053, FR-7): their rows and passages; the
    caller deletes the originals."""
    gone = await _delete(db, ctx, conversation_id, attachment_ids)
    for attachment_id in gone:
        log_event("attachment_deleted", ctx, document_id=attachment_id, code="drive_file_removed")
    return gone


async def _image_previews(
    db: RequestDb, ctx: OrgContext, attachment_ids: Sequence[UUID]
) -> dict[UUID, AttachmentPreview]:
    """The first image of each file, small and large (spec 028, FR-15)."""
    seen = await previews.viewable(db, ctx, attachment_ids)
    places = [(attachment_id, 1) for attachment_id in seen]
    small = await previews.references(db, ctx, "thumbnail", places)
    large = await previews.references(db, ctx, "page", places)
    return {
        place[0]: AttachmentPreview(thumbnail=small[place], page=large[place])
        for place in places
        if place in small and place in large
    }


async def download(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    attachment_id: UUID,
    store: OriginalStore,
    settings: Settings,
    *,
    now: datetime,
) -> FileResponse:
    """The original (FR-18), once the request's connection is released. A file rejected as
    dangerous is never given back, even when its destruction is late."""
    d = tables.documents
    name = await db.connection.scalar(
        select(d.c.name).where(
            _of_visible(ctx, conversation_id, now, settings.conversation_retention_days),
            d.c.id == attachment_id,
            d.c.error_reason.is_distinct_from("dangerous_content"),
        )
    )
    if name is None:
        raise attachment_not_found()
    await db.release()
    response = await documents.original_file(store, ctx.organization_id, attachment_id, name)
    if response is None:
        raise attachment_not_found()
    return response


def attachment_from_drive() -> ApiError:
    """A base would forget who may open it in Drive (spec 053, FR-8)."""
    return ApiError(
        409, "attachment_from_drive", "A file taken from Drive is not kept in a knowledge base."
    )


def confidential_attachment() -> ApiError:
    return ApiError(
        409, "attachment_confidential", "A confidential file goes to a confidential base only."
    )


async def copy_to_keep(
    db: RequestDb,
    ctx: KbContext,
    conversation_id: UUID,
    attachment_id: UUID,
    store: OriginalStore,
    settings: Settings,
    *,
    now: datetime,
) -> tuple[documents.Staged, documents.Upload]:
    """A copy, in the staging directory, of a file of one's own conversation, for the base of `ctx`
    (spec 047, FR-10, FR-11): it then follows the way of any upload. The request's connection is
    released. The file of the conversation is left as it is, and keeps its end."""
    d = tables.documents
    row = (
        await db.connection.execute(
            select(
                d.c.name,
                d.c.media_type,
                d.c.size_bytes,
                d.c.sha256,
                d.c.attachment_level,
                (~not_from_drive()).label("from_drive"),
            ).where(
                _of_visible(ctx.org, conversation_id, now, settings.conversation_retention_days),
                d.c.id == attachment_id,
                d.c.error_reason.is_distinct_from("dangerous_content"),
            )
        )
    ).one_or_none()
    if row is None:
        raise attachment_not_found()
    if row.from_drive:
        raise attachment_from_drive()
    if row.attachment_level == "confidential" and ctx.level != "confidential":
        raise confidential_attachment()
    await db.release()
    staging = await anyio.to_thread.run_sync(store.new_staging_path)
    original = store.path_for(ctx.org.organization_id, attachment_id)
    try:
        await anyio.to_thread.run_sync(shutil.copyfile, original, staging)
    except BaseException as error:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(partial(staging.unlink, missing_ok=True))
        if isinstance(error, FileNotFoundError):  # deleted meanwhile
            raise attachment_not_found() from None
        raise
    log_event("attachment_kept", ctx.org, document_id=attachment_id)
    upload = documents.Upload(name=row.name, media_type=row.media_type, size=row.size_bytes)
    return documents.Staged(path=staging, size=row.size_bytes, sha256=row.sha256), upload


async def remove(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    attachment_id: UUID,
    store: OriginalStore,
    settings: Settings,
    *,
    now: datetime,
) -> None:
    """The file, its passages and its job, at once and for good (FR-20); then its original, left
    to the sweep of orphans when it is in use (FR-22). Not audited (FR-27)."""
    d = tables.documents
    deleted = await db.connection.scalar(
        delete(d)
        .where(
            _of_visible(ctx, conversation_id, now, settings.conversation_retention_days),
            d.c.id == attachment_id,
        )
        .returning(d.c.id)
    )
    if deleted is None:
        raise attachment_not_found()
    await db.release()
    log_event("attachment_deleted", ctx, document_id=attachment_id)
    await storage.delete_originals(store, ctx.organization_id, [attachment_id])
