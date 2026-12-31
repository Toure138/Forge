"""Where an attachment goes (spec 017, plan P4, step 3): the conversation, existing or new, with its
agent, its bases and its model.

Each function checks everything again from the database, so that the route calls it twice: before
the body is received, then in the transaction that adds the file (`attachments.add`). A refusal
keeps nothing. The model is decided by `routes/agents.py`, like that of a message (FR-3, FR-5,
FR-19).
"""

from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

from fastapi import Request
from sqlalchemy import or_, select

from app.api.routes.agents import (
    RunAgent,
    agent_scope_refusal,
    attachment_model,
    check_knowledge_base_ids,
    conversation_closed,
    forge_scope,
)
from app.core.authz import OrganizationPermission, OrgContext, permissions_now
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb
from app.schemas.attachments import AttachmentLevel
from app.services import configured_agents, conversations, knowledge_bases
from app.services.attachments import Target


async def _permitted(db: RequestDb, ctx: OrgContext, *needed: OrganizationPermission) -> OrgContext:
    """`ctx` with the permissions held now: the role may have changed since the route's gate."""
    held = await permissions_now(db, ctx.organization_id, ctx.principal.user_id)
    if not held.issuperset(needed):
        raise ApiError(403, "permission_denied", "Permission denied.")
    return replace(ctx, permissions=held)


async def existing(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    conversation_id: UUID,
    model_id: str | None,
    level: AttachmentLevel,
) -> Target:
    """A conversation of this person with `rag`, a configured agent or « Forge » (404 otherwise)
    that can still go on (409 `conversation_closed`, FR-5). Its row stays locked until the end of
    the transaction: it is not deleted while the file is added. `model_id`: for « Forge » only,
    whose messages each have their own (spec 040); the file is refused if it could not read it."""
    settings: Settings = request.app.state.settings
    now = clock.now()
    ctx = await _permitted(db, ctx, "attachments:add")
    c = tables.conversations
    row = (
        await db.connection.execute(
            select(c)
            .where(
                c.c.id == conversation_id,
                conversations.visible(ctx, now, settings.conversation_retention_days),
                c.c.agent_name.in_(("rag", tables.CONFIGURED_AGENT_NAME, conversations.FORGE)),
                or_(c.c.unasked_until.is_(None), c.c.unasked_until > now),
            )
            .with_for_update(key_share=True)
        )
    ).one_or_none()
    if row is None:
        raise conversations.conversation_not_found()
    if row.agent_name == conversations.FORGE:
        scope = await forge_scope(db, ctx, clock, request, conversation_id, None)
        model = await attachment_model(
            db,
            clock,
            request,
            RunAgent("rag", forge=True),
            requested_model_id=model_id,
            conversation_model_id=None,
            confidential=scope.confidential,
            confidential_file=level == "confidential",
        )
        return Target(model, conversation_id, forge=True)
    recorded = await conversations.knowledge_bases_of(db, conversation_id)
    readable = await knowledge_bases.readable_now(db, ctx, recorded)
    agent = RunAgent(row.agent_name)
    if row.agent_name == tables.CONFIGURED_AGENT_NAME:
        try:
            if row.configured_agent_id is None:
                raise conversation_closed()
            await configured_agents.authorize(
                db, ctx, row.configured_agent_id, "agent:run", now=now
            )
            config = await configured_agents.run_configuration(db, ctx, row.configured_agent_id)
        except ApiError as error:
            if error.status_code not in (403, 404):
                raise
            raise conversation_closed() from None
        agent = RunAgent(config.kind, config)
        readable = [
            base for base in readable if base.knowledge_base_id in config.knowledge_base_ids
        ]
    files = await conversations.files_of(db, conversation_id)
    confidential = knowledge_bases.confidential_scope(readable) or files.confidential
    model = await attachment_model(
        db,
        clock,
        request,
        agent,
        requested_model_id=None,
        conversation_model_id=row.model_id,
        confidential=confidential,
        confidential_file=level == "confidential",
    )
    return Target(model, conversation_id)


async def new_rag(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    knowledge_base_ids: Sequence[UUID],
    model_id: str | None,
    level: AttachmentLevel,
    *,
    forge: bool = False,
) -> Target:
    """A new conversation with `rag`, or with « Forge » (spec 040): 0 to 10 distinct bases, each
    readable, as for a first message (FR-3)."""
    ctx = await _permitted(db, ctx, "attachments:add", "agents:use")
    check_knowledge_base_ids(list(knowledge_base_ids), request.app.state.settings, with_file=True)
    bases = await knowledge_bases.require_readable(db, ctx, knowledge_base_ids, now=clock.now())
    model = await attachment_model(
        db,
        clock,
        request,
        RunAgent("rag", forge=forge),
        requested_model_id=model_id,
        conversation_model_id=None,
        confidential=knowledge_bases.confidential_scope(bases),
        confidential_file=level == "confidential",
    )
    return Target(
        model,
        agent_name=conversations.FORGE if forge else "rag",
        knowledge_base_ids=tuple(knowledge_base_ids),
        forge=forge,
    )


async def new_configured(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    agent_id: UUID,
    model_id: str | None,
    level: AttachmentLevel,
) -> Target:
    """A new conversation with a configured agent, on ALL its bases as for a first message; none
    readable is no refusal, since there is a file (FR-3)."""
    ctx = await _permitted(db, ctx, "attachments:add", "configured_agents:use")
    await configured_agents.authorize(db, ctx, agent_id, "agent:run", now=clock.now())
    config = await configured_agents.run_configuration(db, ctx, agent_id)
    readable = await knowledge_bases.readable_now(db, ctx, config.knowledge_base_ids)
    refusal = agent_scope_refusal(
        readable,
        request.app.state.settings,
        new_conversation=True,
        has_bases=bool(config.knowledge_base_ids),
        with_file=True,
    )
    if refusal is not None:
        raise refusal
    model = await attachment_model(
        db,
        clock,
        request,
        RunAgent(config.kind, config),
        requested_model_id=model_id,
        conversation_model_id=None,
        confidential=knowledge_bases.confidential_scope(readable),
        confidential_file=level == "confidential",
    )
    return Target(
        model,
        agent_name=tables.CONFIGURED_AGENT_NAME,
        configured_agent_id=agent_id,
        knowledge_base_ids=tuple(config.knowledge_base_ids),
    )
