"""The draft, the publication, the versions and the copy of a configured agent (spec 015, ADR-0024).

The row of the agent and its bases ARE the published version: what everyone is served never reads
the tables of this module. All of it is for the agent's owner (`agent:manage`, checked by the
route, then again on the locked row). Locks as in `configured_agents`: the agent, then its draft,
then its trial. The trial is a conversation of the owner tied to the draft (`trial_agent_id`):
deleting the draft deletes it.

Nothing here is audited but a publication and a copy (FR-28), by identifiers, numbers and names of
fields.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Final
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.authz import AgentContext, OrgContext
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import Catalog
from app.db import tables
from app.db.context import RequestDb
from app.schemas.configured_agents import (
    MAX_NAME_LENGTH,
    ConfiguredAgentDetail,
    ConfiguredAgentDraftSave,
    ConfiguredAgentDuplicate,
    ConfiguredAgentRestored,
    ConfiguredAgentState,
    ConfiguredAgentVersion,
    ConfiguredAgentVersionBase,
    ConfiguredAgentVersionItem,
)
from app.services import configured_agents, knowledge_bases, model_gateway
from app.services.configured_agents import Content

VERSIONS_KEPT: Final = 20
COPY_SUFFIX: Final = " (copie)"


def draft_changed() -> ApiError:
    return ApiError(409, "draft_changed", "The draft was changed elsewhere.")


def nothing_to_publish() -> ApiError:
    return ApiError(409, "nothing_to_publish", "The draft is the published version.")


def no_knowledge_base_left() -> ApiError:
    return ApiError(409, "no_knowledge_base_left", "None of the knowledge bases can be taken.")


def version_not_found() -> ApiError:
    return ApiError(404, "version_not_found", "Version not found.")


def version_published() -> ApiError:
    return ApiError(409, "version_published", "The published version cannot be deleted.")


def _content(row: Any, knowledge_base_ids: Sequence[UUID]) -> Content:
    return Content(
        row.name,
        row.description,
        row.instructions,
        row.default_model_id,
        tuple(knowledge_base_ids),
        tuple(row.suggested_questions),
    )


async def _published(db: RequestDb, ctx: AgentContext) -> tuple[int, str, Content]:
    """(number, kind, content) of the published version, its row locked by the caller."""
    a, p = tables.configured_agents, tables.configured_agent_knowledge_bases
    organization_id = ctx.org.organization_id
    row = (
        await db.connection.execute(
            select(a).where(a.c.organization_id == organization_id).where(a.c.id == ctx.agent_id)
        )
    ).one()
    bases = (
        await db.connection.execute(
            select(p.c.knowledge_base_id)
            .where(p.c.organization_id == organization_id)
            .where(p.c.agent_id == ctx.agent_id)
            .order_by(p.c.knowledge_base_id)
        )
    ).scalars()
    return row.version, row.kind, _content(row, bases.all())


async def _draft_row(db: RequestDb, ctx: AgentContext) -> Any | None:
    d = tables.configured_agent_drafts
    statement = (
        select(d)
        .where(d.c.organization_id == ctx.org.organization_id)
        .where(d.c.agent_id == ctx.agent_id)
    )
    return (await db.connection.execute(statement)).one_or_none()


def _check_state(state: ConfiguredAgentState, version: int, draft: Any | None) -> None:
    """FR-6: what the person saw is still what is there."""
    if (state.version, state.revision) != (version, None if draft is None else draft.revision):
        raise draft_changed()


async def _write_draft(
    db: RequestDb, ctx: AgentContext, content: Content, *, now: datetime
) -> None:
    """The draft as given, with a new revision; its trial goes (FR-13)."""
    d = tables.configured_agent_drafts
    values = content.texts() | {
        "knowledge_base_ids": list(content.knowledge_base_ids),
        "revision": uuid4(),
        "updated_at": now,
    }
    await db.connection.execute(
        pg_insert(d)
        .values(organization_id=ctx.org.organization_id, agent_id=ctx.agent_id, **values)
        .on_conflict_do_update(index_elements=[d.c.agent_id], set_=values)
    )
    await delete_trial(db, ctx.org, ctx.agent_id)


async def delete_trial(db: RequestDb, ctx: OrgContext, agent_id: UUID) -> None:
    """The trial of the draft of `agent_id`, a conversation of the current user, for good."""
    c = tables.conversations
    await db.connection.execute(
        delete(c)
        .where(c.c.organization_id == ctx.organization_id)
        .where(c.c.user_id == ctx.principal.user_id)
        .where(c.c.trial_agent_id == agent_id)
    )


async def hold(db: RequestDb, ctx: OrgContext, agent_id: UUID, revision: UUID | None) -> None:
    """Before a trial starts: the draft is still the one that was read, and stays so until the
    transaction ends; otherwise 409 `draft_changed`."""
    d = tables.configured_agent_drafts
    statement = (
        select(d.c.revision)
        .where(d.c.organization_id == ctx.organization_id)
        .where(d.c.agent_id == agent_id)
        .with_for_update(read=True)
    )
    if (await db.connection.execute(statement)).scalar_one_or_none() != revision:
        raise draft_changed()


# --- the draft ---


async def save(
    db: RequestDb,
    ctx: AgentContext,
    body: ConfiguredAgentDraftSave,
    *,
    settings: Settings,
    now: datetime,
) -> ConfiguredAgentDetail:
    """FR-4 to FR-6: the whole draft. Only a base ADDED (neither published nor already in the draft)
    must be readable now. Without a draft nor a difference, nothing is written."""
    await configured_agents.authorize(db, ctx.org, ctx.agent_id, "agent:manage", now=now, lock=True)
    version, _, published = await _published(db, ctx)
    draft = await _draft_row(db, ctx)
    _check_state(body, version, draft)
    content = _content(body, body.knowledge_base_ids)
    known = {*published.knowledge_base_ids, *(() if draft is None else draft.knowledge_base_ids)}
    added = [base for base in content.knowledge_base_ids if base not in known]
    if added:
        configured_agents.check_base_count(content.knowledge_base_ids, settings)
        await knowledge_bases.require_readable(db, ctx.org, added, now=now)
    if draft is not None or content.changed_since(published):
        await _write_draft(db, ctx, content, now=now)
    return await configured_agents.get(db, ctx.org, ctx.agent_id)


async def discard(db: RequestDb, ctx: AgentContext, *, now: datetime) -> None:
    """FR-7: the draft and its trial (cascade), for good."""
    await configured_agents.authorize(db, ctx.org, ctx.agent_id, "agent:manage", now=now, lock=True)
    if not await _delete_draft(db, ctx):
        raise configured_agents.draft_not_found()


async def _delete_draft(db: RequestDb, ctx: AgentContext) -> bool:
    d = tables.configured_agent_drafts
    deleted = await db.connection.execute(
        delete(d)
        .where(d.c.organization_id == ctx.org.organization_id)
        .where(d.c.agent_id == ctx.agent_id)
        .returning(d.c.agent_id)
    )
    return deleted.one_or_none() is not None


async def publish(
    db: RequestDb,
    ctx: AgentContext,
    state: ConfiguredAgentState,
    *,
    catalog: Catalog,
    settings: Settings,
    now: datetime,
) -> ConfiguredAgentDetail:
    """FR-8, FR-9: the draft becomes the published version, in one transaction, after the checks of
    a creation made again with the rights of now: a base added since the published version must be
    readable, the default model allowed, even unchanged."""
    await configured_agents.authorize(db, ctx.org, ctx.agent_id, "agent:manage", now=now, lock=True)
    version, _, published = await _published(db, ctx)
    draft = await _draft_row(db, ctx)
    _check_state(state, version, draft)
    if draft is None:
        raise nothing_to_publish()
    existing = await configured_agents.bases_by_id(db, ctx.org, draft.knowledge_base_ids)
    content = _content(draft, sorted(existing))
    if draft.knowledge_base_ids and not content.knowledge_base_ids:  # all deleted meanwhile
        raise knowledge_bases.knowledge_bases_required(settings)
    changed = content.changed_since(published)
    if not changed:
        raise nothing_to_publish()
    before = set(published.knowledge_base_ids)
    added = [base for base in content.knowledge_base_ids if base not in before]
    removed = before.difference(content.knowledge_base_ids)
    if added:
        configured_agents.check_base_count(content.knowledge_base_ids, settings)
        await knowledge_bases.require_readable(db, ctx.org, added, now=now)
    if content.default_model_id is not None:
        await model_gateway.check_default_model(
            db,
            content.default_model_id,
            catalog=catalog,
            settings=settings,
            requires_known_price=False,
            action="agent.published",
            target_type="agent",
            target_id=ctx.agent_id,
            now=now,
        )

    organization_id, number = ctx.org.organization_id, version + 1
    a, p = tables.configured_agents, tables.configured_agent_knowledge_bases
    await db.connection.execute(
        update(a)
        .where(a.c.organization_id == organization_id)
        .where(a.c.id == ctx.agent_id)
        .values(**content.texts(), version=number, updated_at=now)
    )
    if removed:
        await db.connection.execute(
            delete(p)
            .where(p.c.organization_id == organization_id)
            .where(p.c.agent_id == ctx.agent_id)
            .where(p.c.knowledge_base_id.in_(removed))
        )
    if added:
        await configured_agents.plug(db, organization_id, ctx.agent_id, added, now)
    await configured_agents.keep_version(
        db, organization_id, ctx.agent_id, number, content, changed, now
    )
    await _forget_oldest(db, ctx)
    await _delete_draft(db, ctx)
    await configured_agents.record(
        db,
        "agent.published",
        ctx.agent_id,
        now,
        {"version": number, "fields": ",".join(changed)},
    )
    return await configured_agents.get(db, ctx.org, ctx.agent_id)


async def _forget_oldest(db: RequestDb, ctx: AgentContext) -> None:
    v = tables.configured_agent_versions
    mine = (v.c.organization_id == ctx.org.organization_id, v.c.agent_id == ctx.agent_id)
    kept = select(v.c.number).where(*mine).order_by(v.c.number.desc()).limit(VERSIONS_KEPT)
    await db.connection.execute(delete(v).where(*mine, v.c.number.not_in(kept)))


# --- the versions ---


async def versions(db: RequestDb, ctx: AgentContext) -> list[ConfiguredAgentVersionItem]:
    """The versions kept, the latest first (FR-15)."""
    a, v = tables.configured_agents, tables.configured_agent_versions
    statement = (
        select(v.c.number, v.c.published_at, v.c.changed_fields, a.c.version)
        .join(a, a.c.id == v.c.agent_id)
        .where(v.c.organization_id == ctx.org.organization_id)
        .where(v.c.agent_id == ctx.agent_id)
        .order_by(v.c.number.desc())
    )
    return [
        ConfiguredAgentVersionItem(
            number=row.number,
            published_at=row.published_at,
            changed_fields=row.changed_fields,
            is_published=row.number == row.version,
        )
        for row in (await db.connection.execute(statement)).all()
    ]


async def _version_row(db: RequestDb, ctx: AgentContext, number: int) -> Any:
    a, v = tables.configured_agents, tables.configured_agent_versions
    statement = (
        select(v, a.c.version)
        .join(a, a.c.id == v.c.agent_id)
        .where(v.c.organization_id == ctx.org.organization_id)
        .where(v.c.agent_id == ctx.agent_id)
        .where(v.c.number == number)
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise version_not_found()
    return row


async def version(db: RequestDb, ctx: AgentContext, number: int) -> ConfiguredAgentVersion:
    """One version, to read (FR-15): a base out of the owner's reach has no name, nor has one
    deleted since."""
    row = await _version_row(db, ctx, number)
    found = await configured_agents.bases_by_id(db, ctx.org, row.knowledge_base_ids)

    def base(knowledge_base_id: UUID) -> ConfiguredAgentVersionBase:
        known = found.get(knowledge_base_id)
        return ConfiguredAgentVersionBase(
            id=knowledge_base_id,
            name=None if known is None else known.name,
            deleted=known is None,
        )

    return ConfiguredAgentVersion(
        number=row.number,
        published_at=row.published_at,
        changed_fields=row.changed_fields,
        is_published=row.number == row.version,
        name=row.name,
        description=row.description,
        instructions=row.instructions,
        default_model_id=row.default_model_id,
        knowledge_bases=sorted(
            map(base, row.knowledge_base_ids),
            key=lambda b: (b.deleted, b.name is None, b.name or "", b.id),
        ),
        suggested_questions=row.suggested_questions,
    )


async def delete_version(db: RequestDb, ctx: AgentContext, number: int, *, now: datetime) -> None:
    """FR-15: an old version, for good; never the published one. Its number is never given again:
    the next one follows the number of the agent."""
    await configured_agents.authorize(db, ctx.org, ctx.agent_id, "agent:manage", now=now, lock=True)
    row = await _version_row(db, ctx, number)
    if row.number == row.version:
        raise version_published()
    v = tables.configured_agent_versions
    await db.connection.execute(
        delete(v)
        .where(v.c.organization_id == ctx.org.organization_id)
        .where(v.c.agent_id == ctx.agent_id)
        .where(v.c.number == number)
    )


async def restore(
    db: RequestDb,
    ctx: AgentContext,
    number: int,
    state: ConfiguredAgentState,
    *,
    now: datetime,
) -> ConfiguredAgentRestored:
    """FR-16: a version kept becomes the draft; nothing is published. A base deleted since is left
    out, and one that the published version does not have and that the owner cannot read now."""
    await configured_agents.authorize(db, ctx.org, ctx.agent_id, "agent:manage", now=now, lock=True)
    published_number, _, published = await _published(db, ctx)
    _check_state(state, published_number, await _draft_row(db, ctx))
    row = await _version_row(db, ctx, number)
    found = await configured_agents.bases_by_id(db, ctx.org, row.knowledge_base_ids)
    taken = [
        base.id
        for base in found.values()
        if base.name is not None or base.id in published.knowledge_base_ids
    ]
    if row.knowledge_base_ids and not taken:
        raise no_knowledge_base_left()
    await _write_draft(db, ctx, _content(row, sorted(taken)), now=now)
    return ConfiguredAgentRestored(
        agent=await configured_agents.get(db, ctx.org, ctx.agent_id),
        left_out=len(row.knowledge_base_ids) - len(taken),
    )


# --- the copy ---


async def duplicate(
    db: RequestDb,
    ctx: AgentContext,
    *,
    catalog: Catalog,
    settings: Settings,
    now: datetime,
) -> ConfiguredAgentDuplicate:
    """FR-21 to FR-23: a new private agent of the owner, made from the published version alone, with
    the bases they can read now and the default model if it is still allowed."""
    await configured_agents.lock_creator(db, ctx.org, now)
    await configured_agents.authorize(db, ctx.org, ctx.agent_id, "agent:manage", now=now, lock=True)
    _, kind, published = await _published(db, ctx)
    readable = await knowledge_bases.readable_now(db, ctx.org, published.knowledge_base_ids)
    if published.knowledge_base_ids and not readable:
        raise no_knowledge_base_left()
    model_id = published.default_model_id
    dropped = model_id is not None and not await model_gateway.default_model_usable(
        db, model_id, catalog=catalog, settings=settings, requires_known_price=False
    )
    content = Content(
        name=published.name[: MAX_NAME_LENGTH - len(COPY_SUFFIX)].rstrip() + COPY_SUFFIX,
        description=published.description,
        instructions=published.instructions,
        default_model_id=None if dropped else model_id,
        knowledge_base_ids=tuple(base.knowledge_base_id for base in readable),
        suggested_questions=published.suggested_questions,
    )
    copy_id = await configured_agents.insert_agent(db, ctx.org, kind, content, now)
    await configured_agents.record(
        db, "agent.duplicated", ctx.agent_id, now, {"copy_id": str(copy_id)}
    )
    return ConfiguredAgentDuplicate(
        agent=await configured_agents.get(db, ctx.org, copy_id),
        left_out=len(published.knowledge_base_ids) - len(readable),
        default_model_dropped=dropped,
    )
