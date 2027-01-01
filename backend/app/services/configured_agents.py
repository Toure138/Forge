"""Configured agents (spec 009, ADR-0012; plan « Contrat API », « Permissions », « Verrous »).

A configured agent is a row, run by the built-in graph of its kind. It never gives a right on a
base: what a person may do with it comes from `authz.agent_actions` alone, and what they read
through it from their own base memberships.

Every query filters explicitly on the organization, with RLS underneath (constitution X). No name,
description, instruction nor address goes to a log: the audit entries hold identifiers, names of
fields and closed values.

Locks, always in this order: the membership of the person concerned (`FOR SHARE`), then the row
of the agent (`FOR UPDATE`), which also stands for its bases and its shares. `services/memberships`
takes the membership `FOR UPDATE` before it touches the agents (`release_person`).
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, and_, delete, exists, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from app.auth.users import normalize_email
from app.core.authz import (
    AgentAction,
    AgentContext,
    KnowledgeBaseRole,
    OrgContext,
    agent_actions,
    agent_not_found,
    kb_access,
    knowledge_base_not_found,
    permission_denied,
)
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import Catalog
from app.core.security_log import security_event
from app.db import tables
from app.db.context import RequestDb
from app.schemas.audit import AuditAction, AuditDetailValue
from app.schemas.configured_agents import (
    AgentField,
    ConfiguredAgentAdminItem,
    ConfiguredAgentCreate,
    ConfiguredAgentDetail,
    ConfiguredAgentDraft,
    ConfiguredAgentKnowledgeBase,
    ConfiguredAgentShare,
    ConfiguredAgentSummary,
    ConfiguredAgentUpdate,
)
from app.schemas.invitations import UserRef
from app.services import audit, knowledge_bases, model_gateway, people

# Why a share by name ended without being taken back by the owner (`agent.unshared`).
BECAME_OWNER: Final = "became_owner"


async def record(
    db: RequestDb,
    action: AuditAction,
    agent_id: UUID,
    now: datetime,
    details: Mapping[str, AuditDetailValue],
) -> None:
    """An entry about an agent that succeeded: identifiers, names of fields, closed values."""
    await audit.record(
        db,
        action=action,
        outcome="success",
        now=now,
        target_type="agent",
        target_id=str(agent_id),
        details=details,
    )


def _has_draft() -> ColumnElement[bool]:
    a, d = tables.configured_agents, tables.configured_agent_drafts
    return exists().where(d.c.organization_id == a.c.organization_id, d.c.agent_id == a.c.id)


def _shared_by_name(user_id: UUID) -> ColumnElement[bool]:
    """Whether the agent (`configured_agents` row) is shared by name with `user_id`."""
    a, s = tables.configured_agents, tables.configured_agent_shares
    return exists().where(
        s.c.organization_id == a.c.organization_id,
        s.c.agent_id == a.c.id,
        s.c.user_id == user_id,
    )


# --- the gate of the routes of an agent (T005) ---


async def authorize(
    db: RequestDb,
    ctx: OrgContext,
    agent_id: UUID,
    action: AgentAction,
    *,
    now: datetime,
    lock: bool = False,
) -> AgentContext:
    """Steps 2 to 5 of `authz.require_agent` (step 1, `configured_agents:use`, is the route's).

    `lock`: the same decision on the row locked `FOR UPDATE`, for a service about to write: an
    owner replaced or released since the gate read the agent is refused as the gate would."""
    a = tables.configured_agents
    user_id = ctx.principal.user_id
    statement = (
        select(
            a.c.owner_user_id,
            a.c.shared_with_organization,
            _shared_by_name(user_id).label("shared_by_name"),
        )
        .where(a.c.organization_id == ctx.organization_id)
        .where(a.c.id == agent_id)
    )
    if lock:
        statement = statement.with_for_update(of=a)
    row = (await db.connection.execute(statement)).one_or_none()
    is_owner = row is not None and row.owner_user_id == user_id
    actions: frozenset[AgentAction] = (
        frozenset()
        if row is None
        else agent_actions(
            ctx.permissions,
            is_owner=is_owner,
            shared_by_name=row.shared_by_name,
            shared_with_organization=row.shared_with_organization,
        )
    )
    if action not in actions:
        if "agent:run" in actions:
            await db.record_denial(
                permission_denied(),
                action="permission.denied",
                now=now,
                target_type="agent",
                target_id=str(agent_id),
                details={"permission": action},
            )
        # Same answer, same log, whether the agent is missing, of another organization (invisible
        # under RLS) or not shared with this person (FR-9).
        security_event(
            "configured_agent_access_denied",
            user_id=user_id,
            organization_id=ctx.organization_id,
        )
        raise agent_not_found()
    return AgentContext(ctx, agent_id, is_owner, actions)


# --- reading (T005) ---


async def _knowledge_bases(
    db: RequestDb, ctx: OrgContext, agent_ids: Sequence[UUID]
) -> dict[UUID, list[ConfiguredAgentKnowledgeBase]]:
    """The bases plugged into each agent, as the current user sees them: `name` is None for a base
    they cannot read now (FR-19), whatever the reason. The readable ones first, by name."""
    p, kb, m = (
        tables.configured_agent_knowledge_bases,
        tables.knowledge_bases,
        tables.knowledge_base_members,
    )
    mine = and_(
        m.c.organization_id == kb.c.organization_id,
        m.c.knowledge_base_id == kb.c.id,
        m.c.user_id == ctx.principal.user_id,
    )
    of_the_agent = and_(
        kb.c.organization_id == p.c.organization_id, kb.c.id == p.c.knowledge_base_id
    )
    statement = (
        select(p.c.agent_id, kb.c.id, kb.c.name, m.c.role)
        .select_from(p.join(kb, of_the_agent).outerjoin(m, mine))
        .where(p.c.organization_id == ctx.organization_id)
        .where(p.c.agent_id.in_(agent_ids))
    )
    found: dict[UUID, list[ConfiguredAgentKnowledgeBase]] = {agent_id: [] for agent_id in agent_ids}
    for row in (await db.connection.execute(statement)).all():
        role = None if row.role is None else KnowledgeBaseRole(row.role)
        readable = kb_access(ctx.permissions, role, "kb:read", administer=False) == "member"
        found[row.agent_id].append(
            ConfiguredAgentKnowledgeBase(id=row.id, name=row.name if readable else None)
        )
    return {agent_id: _readable_first(bases) for agent_id, bases in found.items()}


async def bases_by_id(
    db: RequestDb, ctx: OrgContext, knowledge_base_ids: Sequence[UUID]
) -> dict[UUID, ConfiguredAgentKnowledgeBase]:
    """Of these ids, the bases that still exist, named if the current user can read them now."""
    kb, m = tables.knowledge_bases, tables.knowledge_base_members
    mine = and_(
        m.c.organization_id == kb.c.organization_id,
        m.c.knowledge_base_id == kb.c.id,
        m.c.user_id == ctx.principal.user_id,
    )
    statement = (
        select(kb.c.id, kb.c.name, m.c.role)
        .select_from(kb.outerjoin(m, mine))
        .where(kb.c.organization_id == ctx.organization_id)
        .where(kb.c.id.in_(knowledge_base_ids))
    )
    found = {}
    for row in (await db.connection.execute(statement)).all():
        role = None if row.role is None else KnowledgeBaseRole(row.role)
        readable = kb_access(ctx.permissions, role, "kb:read", administer=False) == "member"
        found[row.id] = ConfiguredAgentKnowledgeBase(id=row.id, name=row.name if readable else None)
    return found


def _readable_first(
    bases: Iterable[ConfiguredAgentKnowledgeBase],
) -> list[ConfiguredAgentKnowledgeBase]:
    return sorted(bases, key=lambda base: (base.name is None, base.name or "", base.id))


async def list_mine(db: RequestDb, ctx: OrgContext) -> list[ConfiguredAgentSummary]:
    """The agents the current user may run, by name: theirs, those shared with them by name, and
    those shared with the organization if their role allows it. `agent_actions` decides, not the
    query, which only narrows the candidates. The partial access is two numbers (FR-11)."""
    a, u = tables.configured_agents, tables.users
    me = ctx.principal.user_id
    shared_by_name = _shared_by_name(me)
    statement = (
        select(
            a.c.id,
            a.c.name,
            a.c.description,
            a.c.kind,
            a.c.owner_user_id,
            a.c.shared_with_organization,
            a.c.suggested_questions,
            shared_by_name.label("shared_by_name"),
            and_(a.c.owner_user_id == me, _has_draft()).label("has_draft"),
            _is_favorite(me).label("is_favorite"),
            u.c.name.label("owner_name"),
        )
        .select_from(a.outerjoin(u, u.c.id == a.c.owner_user_id))
        .where(a.c.organization_id == ctx.organization_id)
        .where(or_(a.c.owner_user_id == me, a.c.shared_with_organization, shared_by_name))
        .order_by(a.c.name, a.c.id)
    )
    agents = [
        row
        for row in (await db.connection.execute(statement)).all()
        if "agent:run"
        in agent_actions(
            ctx.permissions,
            is_owner=row.owner_user_id == me,
            shared_by_name=row.shared_by_name,
            shared_with_organization=row.shared_with_organization,
        )
    ]
    bases = await _knowledge_bases(db, ctx, [row.id for row in agents])
    return [
        ConfiguredAgentSummary(
            id=row.id,
            name=row.name,
            description=row.description,
            kind=row.kind,
            owner_name=row.owner_name,
            is_owner=row.owner_user_id == me,
            readable_knowledge_bases=sum(base.name is not None for base in bases[row.id]),
            total_knowledge_bases=len(bases[row.id]),
            suggested_questions=row.suggested_questions,
            has_draft=bool(row.has_draft),  # null: no owner
            is_favorite=row.is_favorite,
        )
        for row in agents
    ]


def _is_favorite(user_id: UUID) -> ColumnElement[bool]:
    a, f = tables.configured_agents, tables.agent_favorites
    return exists().where(
        f.c.organization_id == a.c.organization_id, f.c.agent_id == a.c.id, f.c.user_id == user_id
    )


async def set_favorite(db: RequestDb, ctx: AgentContext, *, wanted: bool, now: datetime) -> None:
    """Keeps an agent at hand, or not any more (spec 050, FR-2): twice is once."""
    f = tables.agent_favorites
    row = {
        "organization_id": ctx.org.organization_id,
        "user_id": ctx.org.principal.user_id,
        "agent_id": ctx.agent_id,
    }
    if wanted:
        statement = pg_insert(f).values(**row, created_at=now).on_conflict_do_nothing()
        await db.connection.execute(statement)
        return
    await db.connection.execute(
        delete(f).where(*(f.c[name] == value for name, value in row.items()))
    )


async def _shares(
    db: RequestDb, organization_id: UUID, agent_id: UUID
) -> list[ConfiguredAgentShare]:
    s, u = tables.configured_agent_shares, tables.users
    statement = (
        select(s.c.user_id, u.c.name, u.c.email)
        .join(u, u.c.id == s.c.user_id)
        .where(s.c.organization_id == organization_id)
        .where(s.c.agent_id == agent_id)
        .order_by(u.c.name, s.c.user_id)
    )
    return [
        ConfiguredAgentShare(user_id=row.user_id, name=row.name, email=row.email)
        for row in (await db.connection.execute(statement)).all()
    ]


async def _draft(db: RequestDb, ctx: OrgContext, agent_id: UUID) -> ConfiguredAgentDraft | None:
    d = tables.configured_agent_drafts
    statement = (
        select(d).where(d.c.organization_id == ctx.organization_id).where(d.c.agent_id == agent_id)
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        return None
    return ConfiguredAgentDraft(
        revision=row.revision,
        updated_at=row.updated_at,
        name=row.name,
        description=row.description,
        instructions=row.instructions,
        default_model_id=row.default_model_id,
        # A base deleted since is no longer there, as for the published version.
        knowledge_bases=_readable_first(
            (await bases_by_id(db, ctx, row.knowledge_base_ids)).values()
        ),
        suggested_questions=row.suggested_questions,
    )


async def get(db: RequestDb, ctx: OrgContext, agent_id: UUID) -> ConfiguredAgentDetail:
    """The published version, instructions included, and the draft (spec 015): for the agent's
    owner only, which the caller has checked (`agent:manage`)."""
    a = tables.configured_agents
    statement = (
        select(
            a.c.kind,
            a.c.name,
            a.c.description,
            a.c.instructions,
            a.c.default_model_id,
            a.c.shared_with_organization,
            a.c.version,
            a.c.suggested_questions,
        )
        .where(a.c.organization_id == ctx.organization_id)
        .where(a.c.id == agent_id)
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:  # deleted since the gate read it: as the gate would answer
        raise agent_not_found()
    return ConfiguredAgentDetail(
        id=agent_id,
        kind=row.kind,
        name=row.name,
        description=row.description,
        instructions=row.instructions,
        default_model_id=row.default_model_id,
        knowledge_bases=(await _knowledge_bases(db, ctx, [agent_id]))[agent_id],
        suggested_questions=row.suggested_questions,
        version=row.version,
        draft=await _draft(db, ctx, agent_id),
        shared_with_organization=row.shared_with_organization,
        shares=await _shares(db, ctx.organization_id, agent_id),
    )


# --- running (T012 to T014) ---


@dataclass(frozen=True)
class RunConfiguration:
    """What a run needs of an agent, read at each message (FR-17): the graph of its `kind`, its
    untrusted instructions, its default model, and the bases plugged into it now, readable or not:
    the caller keeps those the person who asks can read (`knowledge_bases.readable_now`)."""

    agent_id: UUID
    kind: str
    instructions: str
    default_model_id: str | None
    knowledge_base_ids: list[UUID]
    # Spec 015: the number of the published version; None for a trial, which has the `revision` of
    # the draft instead. The suggested questions are not here: no model is ever given one (FR-20).
    version: int | None
    revision: UUID | None = None


async def run_configuration(db: RequestDb, ctx: OrgContext, agent_id: UUID) -> RunConfiguration:
    """The configuration of an agent the caller may run (`agent:run`, checked). ONE statement: a
    change made meanwhile is seen whole or not at all."""
    a, p = tables.configured_agents, tables.configured_agent_knowledge_bases
    plugged = and_(p.c.organization_id == a.c.organization_id, p.c.agent_id == a.c.id)
    statement = (
        select(
            a.c.kind,
            a.c.instructions,
            a.c.default_model_id,
            a.c.version,
            p.c.knowledge_base_id,
        )
        .select_from(a.outerjoin(p, plugged))
        .where(a.c.organization_id == ctx.organization_id)
        .where(a.c.id == agent_id)
        .order_by(p.c.knowledge_base_id)
    )
    rows = (await db.connection.execute(statement)).all()
    if not rows:  # deleted since the gate read it: as the gate would answer
        raise agent_not_found()
    return RunConfiguration(
        agent_id,
        rows[0].kind,
        rows[0].instructions,
        rows[0].default_model_id,
        [row.knowledge_base_id for row in rows if row.knowledge_base_id is not None],
        rows[0].version,
    )


async def trial_configuration(db: RequestDb, ctx: OrgContext, agent_id: UUID) -> RunConfiguration:
    """The draft as it is saved, for a trial by its owner (`agent:manage`, checked; spec 015,
    FR-11), in one statement too: 404 `draft_not_found` without one."""
    a, d = tables.configured_agents, tables.configured_agent_drafts
    of_the_agent = and_(d.c.organization_id == a.c.organization_id, d.c.agent_id == a.c.id)
    statement = (
        select(
            a.c.kind,
            d.c.instructions,
            d.c.default_model_id,
            d.c.knowledge_base_ids,
            d.c.revision,
        )
        .select_from(a.join(d, of_the_agent))
        .where(a.c.organization_id == ctx.organization_id)
        .where(a.c.id == agent_id)
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise draft_not_found()
    return RunConfiguration(
        agent_id,
        row.kind,
        row.instructions,
        row.default_model_id,
        sorted(row.knowledge_base_ids),
        version=None,
        revision=row.revision,
    )


_MARKUP: Final = re.compile(r"([\\`*_\[\]<>#|$~!&])")


def _plain(text: str) -> str:
    """A text that people wrote, as one line of Markdown that shows it as it is."""
    return _MARKUP.sub(r"\\\1", " ".join(text.split()))


async def introduction(
    db: RequestDb, ctx: OrgContext, agent: RunConfiguration, searched: Sequence[UUID]
) -> str:
    """What Forge answers to a question about the agent itself (spec 061, FR-6): its name, its
    description and, of the bases `searched`, those this person can read now. Never its
    instructions."""
    a, d = tables.configured_agents, tables.configured_agent_drafts
    of = a if agent.version is not None else d
    key = a.c.id if agent.version is not None else d.c.agent_id
    row = (
        await db.connection.execute(
            select(of.c.name, of.c.description)
            .where(of.c.organization_id == ctx.organization_id)
            .where(key == agent.agent_id)
        )
    ).one_or_none()
    if row is None:
        raise agent_not_found()
    said = f"Je suis **{_plain(row.name)}**."
    if described := _plain(row.description or ""):
        said += f"\n\n{described}"
    bases = await knowledge_bases.readable_now(db, ctx, searched)
    if bases:
        named = "\n".join(f"- {_plain(base.name)}" for base in bases)
        said += f"\n\nJe réponds à partir de :\n\n{named}"
    return said


# --- creation (T005) ---


def draft_not_found() -> ApiError:
    return ApiError(404, "draft_not_found", "This agent has no draft.")


def check_base_count(knowledge_base_ids: Sequence[UUID], settings: Settings) -> None:
    """The operator's limit, when lower than the bound of the contract: 422
    `knowledge_bases_required`, as for a request to `rag`, before any base is read."""
    if len(knowledge_base_ids) > knowledge_bases.max_per_request(settings):
        raise knowledge_bases.knowledge_bases_required(settings)


async def plug(
    db: RequestDb, organization_id: UUID, agent_id: UUID, bases: Sequence[UUID], now: datetime
) -> None:
    """Plug `bases`, just checked as readable, into the agent. A base deleted meanwhile (foreign
    key) answers as a base that does not exist: the agent was just inserted or is locked, so the
    base is the only one of the two that can be missing."""
    rows = [
        {
            "organization_id": organization_id,
            "agent_id": agent_id,
            "knowledge_base_id": knowledge_base_id,
            "created_at": now,
        }
        for knowledge_base_id in bases
    ]
    if not rows:
        return
    try:
        await db.connection.execute(insert(tables.configured_agent_knowledge_bases), rows)
    except IntegrityError:
        raise knowledge_base_not_found() from None


@dataclass(frozen=True)
class Content:
    """What a version of an agent holds (spec 015, Q1), whoever reads it."""

    name: str
    description: str
    instructions: str
    default_model_id: str | None
    knowledge_base_ids: tuple[UUID, ...]
    suggested_questions: tuple[str, ...]

    def texts(self) -> dict[str, object]:
        """The columns that the agent, a version and a draft have in common."""
        return {
            "name": self.name,
            "description": self.description,
            "instructions": self.instructions,
            "default_model_id": self.default_model_id,
            "suggested_questions": list(self.suggested_questions),
        }

    def changed_since(self, before: "Content") -> list[AgentField]:
        """The names of the fields that differ; the order of the bases says nothing."""
        fields: list[AgentField] = [
            field for field in _COMPARED if getattr(self, field) != getattr(before, field)
        ]
        if set(self.knowledge_base_ids) != set(before.knowledge_base_ids):
            fields.append("knowledge_base_ids")
        return sorted(fields)


_COMPARED: Final[tuple[AgentField, ...]] = (
    "name",
    "description",
    "instructions",
    "default_model_id",
    "suggested_questions",
)


async def lock_creator(db: RequestDb, ctx: OrgContext, now: datetime) -> None:
    """The membership of the current user read again, locked: a creator demoted since the gate is
    refused, and a demotion that comes later releases the new agent."""
    creator = await people.lock_eligible(
        db,
        ctx.organization_id,
        tables.users.c.id == ctx.principal.user_id,
        "configured_agents:create",
    )
    if creator is None:
        await db.record_denial(
            permission_denied(),
            action="permission.denied",
            now=now,
            target_type="organization",
            target_id=str(ctx.organization_id),
            details={"permission": "configured_agents:create"},
        )


async def insert_agent(
    db: RequestDb, ctx: OrgContext, kind: str, content: Content, now: datetime
) -> UUID:
    """A private agent of the current user, its version 1 published (spec 015, FR-1): everything
    was checked by the caller."""
    agent_id = uuid4()
    await db.connection.execute(
        insert(tables.configured_agents).values(
            id=agent_id,
            organization_id=ctx.organization_id,
            owner_user_id=ctx.principal.user_id,
            kind=kind,
            **content.texts(),
            version=1,
            shared_with_organization=False,
            created_at=now,
            updated_at=now,
        )
    )
    await plug(db, ctx.organization_id, agent_id, content.knowledge_base_ids, now)
    await keep_version(db, ctx.organization_id, agent_id, 1, content, [], now)
    return agent_id


async def keep_version(
    db: RequestDb,
    organization_id: UUID,
    agent_id: UUID,
    number: int,
    content: Content,
    changed_fields: Sequence[AgentField],
    now: datetime,
) -> None:
    await db.connection.execute(
        insert(tables.configured_agent_versions).values(
            organization_id=organization_id,
            agent_id=agent_id,
            number=number,
            **content.texts(),
            knowledge_base_ids=list(content.knowledge_base_ids),
            changed_fields=list(changed_fields),
            published_at=now,
        )
    )


async def create(
    db: RequestDb,
    ctx: OrgContext,
    body: ConfiguredAgentCreate,
    *,
    catalog: Catalog,
    settings: Settings,
    now: datetime,
) -> ConfiguredAgentDetail:
    """FR-1 to FR-4: a private agent of the current user, plugged into bases they can read now
    (otherwise the answer of the first one that is not, `knowledge_bases.require_readable`)."""
    await lock_creator(db, ctx, now)
    check_base_count(body.knowledge_base_ids, settings)
    await knowledge_bases.require_readable(db, ctx, body.knowledge_base_ids, now=now)
    if body.default_model_id is not None:
        await model_gateway.check_default_model(
            db,
            body.default_model_id,
            catalog=catalog,
            settings=settings,
            requires_known_price=False,
            action="agent.created",
            target_type="agent",
            target_id=None,
            now=now,
        )
    content = Content(
        body.name,
        body.description,
        body.instructions,
        body.default_model_id,
        tuple(body.knowledge_base_ids),
        tuple(body.suggested_questions),
    )
    agent_id = await insert_agent(db, ctx, body.kind, content, now)
    bases = model_gateway.AUDIT_ID_SEPARATOR.join(str(base) for base in body.knowledge_base_ids)
    await record(
        db,
        "agent.created",
        agent_id,
        now,
        {"agent_kind": body.kind, "knowledge_base_ids": bases},
    )
    return await get(db, ctx, agent_id)


# --- the share with the organization (T006) ---


async def share_with_organization(
    db: RequestDb, ctx: AgentContext, body: ConfiguredAgentUpdate, *, now: datetime
) -> ConfiguredAgentDetail:
    """FR-6: acts at once, outside the draft and the versions (spec 015, Q1). Without a difference,
    nothing is written."""
    await authorize(db, ctx.org, ctx.agent_id, "agent:manage", now=now, lock=True)
    current = await get(db, ctx.org, ctx.agent_id)
    shared = body.shared_with_organization
    if shared == current.shared_with_organization:
        return current
    a = tables.configured_agents
    await db.connection.execute(
        update(a)
        .where(a.c.organization_id == ctx.org.organization_id)
        .where(a.c.id == ctx.agent_id)
        .values(shared_with_organization=shared, updated_at=now)
    )
    action: AuditAction = "agent.shared" if shared else "agent.unshared"
    await record(db, action, ctx.agent_id, now, {"scope": "organization"})
    return current.model_copy(update={"shared_with_organization": shared})


# --- shares by name (T007) ---


def agent_already_shared() -> ApiError:
    return ApiError(409, "agent_already_shared", "This agent is already shared with this person.")


def share_not_found() -> ApiError:
    """Same answer for anyone the agent is not shared with by name, known or not."""
    return ApiError(404, "share_not_found", "Share not found.")


async def share(
    db: RequestDb, ctx: AgentContext, *, email: str, now: datetime
) -> ConfiguredAgentShare:
    """FR-6, FR-7: share the agent by name with the member of the organization who has this address:
    422 `person_not_eligible` for anyone else, 409 `agent_already_shared` for its owner and for a
    person who already has it. Writes nothing about its bases (FR-8). The person is locked before
    the agent: their departure waits, then takes the share away."""
    organization_id = ctx.org.organization_id
    person = await people.lock_eligible(
        db,
        organization_id,
        tables.users.c.email_normalized == normalize_email(email),
        "configured_agents:use",
    )
    if person is None:
        raise people.person_not_eligible("agent")
    await authorize(db, ctx.org, ctx.agent_id, "agent:manage", now=now, lock=True)
    if person.user_id == ctx.org.principal.user_id:  # the owner: only they manage it
        raise agent_already_shared()
    s = tables.configured_agent_shares
    statement = (
        pg_insert(s)
        .values(
            organization_id=organization_id,
            agent_id=ctx.agent_id,
            user_id=person.user_id,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=[s.c.agent_id, s.c.user_id])
        .returning(s.c.user_id)
    )
    if (await db.connection.execute(statement)).one_or_none() is None:
        raise agent_already_shared()
    details = {"scope": "person", "user_id": str(person.user_id)}
    await record(db, "agent.shared", ctx.agent_id, now, details)
    return ConfiguredAgentShare(user_id=person.user_id, name=person.name, email=person.email)


async def unshare(db: RequestDb, ctx: AgentContext, *, user_id: UUID, now: datetime) -> None:
    """Take the share by name back: 404 `share_not_found` if there is none."""
    await authorize(db, ctx.org, ctx.agent_id, "agent:manage", now=now, lock=True)
    s = tables.configured_agent_shares
    statement = (
        delete(s)
        .where(s.c.organization_id == ctx.org.organization_id)
        .where(s.c.agent_id == ctx.agent_id)
        .where(s.c.user_id == user_id)
        .returning(s.c.user_id)
    )
    if (await db.connection.execute(statement)).one_or_none() is None:
        raise share_not_found()
    details = {"scope": "person", "user_id": str(user_id)}
    await record(db, "agent.unshared", ctx.agent_id, now, details)


# --- administration (T008) ---


async def admin_list(
    db: RequestDb, organization_id: UUID, *, agent_id: UUID | None = None
) -> list[ConfiguredAgentAdminItem]:
    """FR-16: every agent of the organization (or `agent_id` alone), by name, with metadata only.
    Neither the description, the instructions nor a base is even selected."""
    a, s, u = tables.configured_agents, tables.configured_agent_shares, tables.users
    shared = exists().where(s.c.organization_id == a.c.organization_id, s.c.agent_id == a.c.id)
    statement = (
        select(
            a.c.id,
            a.c.name,
            a.c.kind,
            a.c.owner_user_id,
            u.c.name.label("owner_name"),
            a.c.shared_with_organization,
            shared.label("shared_by_name"),
            a.c.created_at,
        )
        .select_from(a.outerjoin(u, u.c.id == a.c.owner_user_id))
        .where(a.c.organization_id == organization_id)
        .order_by(a.c.name, a.c.id)
    )
    if agent_id is not None:
        statement = statement.where(a.c.id == agent_id)
    return [
        ConfiguredAgentAdminItem(
            id=row.id,
            name=row.name,
            kind=row.kind,
            owner=(
                None
                if row.owner_user_id is None
                else UserRef(user_id=row.owner_user_id, name=row.owner_name)
            ),
            scope=(
                "organization"
                if row.shared_with_organization
                else "people"
                if row.shared_by_name
                else "private"
            ),
            created_at=row.created_at,
        )
        for row in (await db.connection.execute(statement)).all()
    ]


async def _drop_drafts(db: RequestDb, organization_id: UUID, agent_ids: Sequence[UUID]) -> None:
    """Spec 015, FR-24: a draft leaves with its owner, and its trial with it (cascade); the versions
    stay for the next one."""
    d = tables.configured_agent_drafts
    await db.connection.execute(
        delete(d).where(d.c.organization_id == organization_id).where(d.c.agent_id.in_(agent_ids))
    )


async def assign_owner(
    db: RequestDb, ctx: AgentContext, *, user_id: UUID, now: datetime
) -> ConfiguredAgentAdminItem:
    """FR-16, P4: give the agent to a member who may own one (422 `person_not_eligible` for a
    Guest and for anyone else). The former owner keeps it only if it is shared with them. A share by
    name of the new owner ends: they would keep it unseen once the agent changes hands again.
    `agent.owner_changed`, and `agent.admin_access` too when administrators designate themselves,
    which opens the instructions to them. Nothing is written if they already own it."""
    person = await people.lock_eligible(
        db, ctx.org.organization_id, tables.users.c.id == user_id, "configured_agents:create"
    )
    if person is None:
        raise people.person_not_eligible("agent")
    await authorize(db, ctx.org, ctx.agent_id, "agent:assign_owner", now=now, lock=True)
    (current,) = await admin_list(db, ctx.org.organization_id, agent_id=ctx.agent_id)
    former = None if current.owner is None else current.owner.user_id
    if former == user_id:
        return current
    a = tables.configured_agents
    await db.connection.execute(
        update(a)
        .where(a.c.organization_id == ctx.org.organization_id)
        .where(a.c.id == ctx.agent_id)
        .values(owner_user_id=user_id, updated_at=now)
    )
    await _drop_drafts(db, ctx.org.organization_id, [ctx.agent_id])
    details = {
        "from_user_id": None if former is None else str(former),
        "user_id": str(user_id),
    }
    await record(db, "agent.owner_changed", ctx.agent_id, now, details)
    if user_id == ctx.org.principal.user_id:
        await record(db, "agent.admin_access", ctx.agent_id, now, {"user_id": str(user_id)})
    s = tables.configured_agent_shares
    ended = await db.connection.execute(
        delete(s)
        .where(s.c.organization_id == ctx.org.organization_id)
        .where(s.c.agent_id == ctx.agent_id)
        .where(s.c.user_id == user_id)
        .returning(s.c.user_id)
    )
    if ended.one_or_none() is not None:
        details = {"scope": "person", "user_id": str(user_id), "reason": BECAME_OWNER}
        await record(db, "agent.unshared", ctx.agent_id, now, details)
    (assigned,) = await admin_list(db, ctx.org.organization_id, agent_id=ctx.agent_id)
    return assigned


async def delete_agent(db: RequestDb, ctx: AgentContext, *, now: datetime) -> None:
    """FR-5, FR-16: delete the agent, its bases, its shares, its versions, its draft and the trial
    of it (cascade). Its conversations stay,
    without any possible next message; their citations open as the person's rights allow."""
    agent = await authorize(db, ctx.org, ctx.agent_id, "agent:delete", now=now, lock=True)
    a = tables.configured_agents
    await db.connection.execute(
        delete(a)
        .where(a.c.organization_id == ctx.org.organization_id)
        .where(a.c.id == ctx.agent_id)
    )
    details = {"by_administrator": not agent.is_owner}
    await record(db, "agent.deleted", ctx.agent_id, now, details)


# --- leaving the organization (T004) ---


async def release_person(
    db: RequestDb, user_id: UUID, *, reason: people.ReleaseReason, now: datetime
) -> None:
    """FR-19: take away the shares `user_id` received in the active organization and leave the
    agents they own « ownerless », in the caller's transaction, BEFORE their organization
    membership is deleted (the foreign keys to it have no cascade). The agents keep running for
    the others. `agent.unshared` per share, then `agent.ownerless` per agent. The agents are
    locked by id: two departures never wait for each other in a circle."""
    organization_id = db.organization_id
    if organization_id is None:
        raise RuntimeError("releasing a person needs the active organization (set_organization)")
    a, s = tables.configured_agents, tables.configured_agent_shares
    received = (
        select(s.c.agent_id)
        .where(s.c.organization_id == organization_id)
        .where(s.c.user_id == user_id)
    )
    await db.connection.execute(
        select(a.c.id)
        .where(a.c.organization_id == organization_id)
        .where(or_(a.c.owner_user_id == user_id, a.c.id.in_(received)))
        .order_by(a.c.id)
        .with_for_update()
    )
    lost = (
        await db.connection.execute(
            delete(s)
            .where(s.c.organization_id == organization_id)
            .where(s.c.user_id == user_id)
            .returning(s.c.agent_id)
        )
    ).scalars()
    for agent_id in sorted(lost):
        await record(
            db,
            "agent.unshared",
            agent_id,
            now,
            {"scope": "person", "user_id": str(user_id), "reason": reason},
        )
    owned = sorted(
        (
            await db.connection.execute(
                update(a)
                .where(a.c.organization_id == organization_id)
                .where(a.c.owner_user_id == user_id)
                .values(owner_user_id=None, updated_at=now)
                .returning(a.c.id)
            )
        ).scalars()
    )
    await _drop_drafts(db, organization_id, owned)
    for agent_id in owned:
        await record(db, "agent.ownerless", agent_id, now, {"user_id": str(user_id)})
