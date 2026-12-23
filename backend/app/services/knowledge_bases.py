"""Knowledge bases (spec 004, plan « Bases et membres »).

T022: create a base (its creator becomes its sole base Owner), list mine, read one, rename it;
every change is audited in the request's transaction (FR-66).

T024: change the level of a base; delete a base really (FR-3, FR-35): its documents' ids read,
the base deleted (cascade: memberships, documents, passages, jobs), audited; the route commits,
THEN deletes the originals (`storage.delete_originals`).

T023: the members of a base. A person is eligible for a base role when they are a member of the
active organization whose permissions allow it (`authz.assignable_kb_roles`: FR-6; spec 009: a
Guest may only be a Reader); anyone else, of another organization or unknown, gets the same refusal
(AC-13). Their organization membership is locked `FOR SHARE` before the base: a demotion or a
departure waits, then takes the base membership away. The only base role
named here is `KnowledgeBaseRole.OWNER`, for the business invariant « a base keeps at least one
base Owner » (FR-7), as `services/memberships.py` does for the organization: every operation that
could take one away locks the base, then its Owners (`FOR UPDATE`, by user id), then its target, in
that order.

T025: the administrators manage without reading (FR-10 to FR-13). `admin_list` gives every base
of the organization with metadata only: it reads no column of `documents` other than through
aggregates (number, volume). Through `knowledge_bases:administer` (`KbContext.access ==
"administer"`), an Owner or Admin of the organization may designate a base Owner
(`knowledge_base.owner_designated`) or add themselves, or make themselves base Owner: that is
« admin access » (`knowledge_base.admin_access`), and the membership keeps `added_as_admin_at`
while it lasts (R12). Managing the other members stays the base Owners' (`can_manage_kb_member`).

T026: leaving the organization (FR-9). `revoke_all_memberships` is called by
`services/memberships.py` in the transaction that removes a person, lets them leave, or gives them
a role without `knowledge_bases:use`, BEFORE their organization membership is deleted (the
foreign key from the base memberships to it has no cascade: a forgotten revocation fails instead
of leaving an orphan). Each loss is audited (`kb_member.lost`), then each base left without a base
Owner (`knowledge_base.ownerless`); its other members keep their rights.

T021: the reading behind the gate of the routes of a base (`authz.require_kb`): the base of the
active organization and the user's base role, read at each request (FR-8), filtered explicitly on
the organization in addition to RLS (constitution X); `authorize` applies steps 2 to 5 of the
gate, `require_readable` steps 2 to 4 to each base of a request on several bases (FR-40, FR-46,
AC-47). The meaning of the base roles stays in `app/core/authz.py`: this module only tests
permissions.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, NoReturn
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, Select, and_, delete, exists, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.auth.users import normalize_email
from app.core.authz import (
    KB_CREATOR_ROLE,
    KbContext,
    KbMemberAction,
    KnowledgeBasePermission,
    KnowledgeBaseRole,
    OrgContext,
    Role,
    assignable_kb_roles,
    can_manage_kb_member,
    kb_access,
    kb_permissions_for,
    knowledge_base_not_found,
    not_a_knowledge_base_member,
    permission_denied,
    permissions_for,
)
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.security_log import security_event
from app.db import tables
from app.db.context import RequestDb
from app.schemas.search import MAX_SEARCH_KNOWLEDGE_BASES
from app.services import audit, drive_suspensions


async def find_with_role(
    db: RequestDb, organization_id: UUID, knowledge_base_id: UUID, user_id: UUID
) -> Any:
    """(id, name, level, role) of a base of the organization, `role` being the user's base role
    (None if not a member); None if there is no such base in the organization."""
    kb, m = tables.knowledge_bases, tables.knowledge_base_members
    membership = and_(
        m.c.organization_id == kb.c.organization_id,
        m.c.knowledge_base_id == kb.c.id,
        m.c.user_id == user_id,
    )
    statement = (
        select(kb.c.id, kb.c.name, kb.c.level, m.c.role)
        .select_from(kb.outerjoin(m, membership))
        .where(kb.c.organization_id == organization_id)
        .where(kb.c.id == knowledge_base_id)
    )
    return (await db.connection.execute(statement)).one_or_none()


async def authorize(
    db: RequestDb,
    ctx: OrgContext,
    knowledge_base_id: UUID,
    permission: KnowledgeBasePermission,
    *,
    administer: bool,
    now: datetime,
) -> KbContext:
    """Steps 2 to 5 of `authz.require_kb`, for one base (step 1, `knowledge_bases:use`, is the
    route's). Raises the refusal of the plan's table « Réponses de refus », logged where it
    belongs: platform log for a 404, organization audit log for a 403."""
    row = await find_with_role(db, ctx.organization_id, knowledge_base_id, ctx.principal.user_id)
    role = None if row is None or row.role is None else KnowledgeBaseRole(row.role)
    decision = (
        "not_found"
        if row is None
        else kb_access(ctx.permissions, role, permission, administer=administer)
    )
    if decision == "not_found":
        # Same answer, same log, whether the base is missing, of another organization (invisible
        # under RLS) or not shared with this Member of the organization (R19).
        security_event(
            "knowledge_base_access_denied",
            user_id=ctx.principal.user_id,
            organization_id=ctx.organization_id,
        )
        raise knowledge_base_not_found()
    if decision in ("not_a_member", "permission_denied"):
        await _deny(
            db, knowledge_base_id, permission, member=decision == "permission_denied", now=now
        )
    assert decision in ("member", "administer")
    return KbContext(
        org=ctx,
        knowledge_base_id=row.id,
        name=row.name,
        level=row.level,
        role=role,
        permissions=kb_permissions_for(role) if role is not None else frozenset(),
        access=decision,
    )


async def _deny(
    db: RequestDb,
    knowledge_base_id: UUID,
    permission: KnowledgeBasePermission,
    *,
    member: bool,
    now: datetime,
) -> NoReturn:
    """The refusal of the plan's table « Réponses de refus », audited with the base: a member
    without `permission` -> 403 `permission_denied`; an Owner or Admin of the organization who is
    not a member -> 403 `not_a_knowledge_base_member` (FR-13)."""
    if not member:
        await db.record_denial(
            not_a_knowledge_base_member(),
            action="knowledge_base.access_denied",
            now=now,
            target_type="knowledge_base",
            target_id=str(knowledge_base_id),
            details={"permission": permission},
        )
    await db.record_denial(
        permission_denied(),
        action="permission.denied",
        now=now,
        target_type="knowledge_base",
        target_id=str(knowledge_base_id),
        details={"permission": permission, "knowledge_base_id": str(knowledge_base_id)},
    )


async def require_readable(
    db: RequestDb, ctx: OrgContext, knowledge_base_ids: Sequence[UUID], *, now: datetime
) -> list[KbContext]:
    """Each base readable by the user (`kb:read`), in the order given; the first one that is not
    refuses the whole request with its own answer (FR-40, FR-46, AC-47), before any search or
    model. The route declares `knowledge_bases:use` or `agents:use` (step 1)."""
    return [
        await authorize(db, ctx, knowledge_base_id, "kb:read", administer=False, now=now)
        for knowledge_base_id in knowledge_base_ids
    ]


async def readable_now(
    db: RequestDb, ctx: OrgContext, knowledge_base_ids: Sequence[UUID]
) -> list[KbContext]:
    """Of `knowledge_base_ids`, the bases the user can read NOW (`kb:read` through a base
    membership, read at this request: FR-8, FR-47), in the order given. A base deleted, of
    another organization, no longer shared, or that an Owner or Admin of the organization only
    administers, is left out without any refusal: the scope of a RAG conversation's next message
    is recomputed, not requested (the route refuses when none is left)."""
    readable: list[KbContext] = []
    for knowledge_base_id in knowledge_base_ids:
        row = await find_with_role(
            db, ctx.organization_id, knowledge_base_id, ctx.principal.user_id
        )
        if row is None or row.role is None:
            continue
        role = KnowledgeBaseRole(row.role)
        if kb_access(ctx.permissions, role, "kb:read", administer=False) != "member":
            continue
        readable.append(
            KbContext(
                org=ctx,
                knowledge_base_id=row.id,
                name=row.name,
                level=row.level,
                role=role,
                permissions=kb_permissions_for(role),
                access="member",
            )
        )
    return readable


async def refuse_known_non_member(
    db: RequestDb, ctx: OrgContext, knowledge_base_id: UUID, *, now: datetime
) -> None:
    """For a base that `readable_now` left out: an Owner or Admin of the organization who is not a
    member of it (he knows the base, FR-10) gets the explicit refusal of FR-13, audited like at the
    gate (`kb_access` « not_a_member », `_deny`: 403 `not_a_knowledge_base_member`,
    `knowledge_base.access_denied` with `kb:read`); decision (a) of 2026-12-09, for the opening of
    a citation. Anyone else, or a base that no longer exists, returns: the caller answers as it
    would (`access_removed`)."""
    row = await find_with_role(db, ctx.organization_id, knowledge_base_id, ctx.principal.user_id)
    if row is None:
        return
    role = None if row.role is None else KnowledgeBaseRole(row.role)
    if kb_access(ctx.permissions, role, "kb:read", administer=False) == "not_a_member":
        await _deny(db, knowledge_base_id, "kb:read", member=False, now=now)


CONFIDENTIAL_LEVEL: Final = "confidential"


def max_per_request(settings: Settings) -> int:
    """The most bases of one request (FR-46, R9), a configured agent's included:
    `RAG_MAX_KNOWLEDGE_BASES`, never above the bound of the contract
    (`MAX_SEARCH_KNOWLEDGE_BASES`, the platform default)."""
    return min(settings.rag_max_knowledge_bases, MAX_SEARCH_KNOWLEDGE_BASES)


def knowledge_bases_required(settings: Settings) -> ApiError:
    return ApiError(
        422,
        "knowledge_bases_required",
        f"This agent needs 1 to {max_per_request(settings)} distinct knowledge bases.",
    )


def readable_levels(bases: Sequence[KbContext]) -> frozenset[str]:
    """The levels of the readable bases of a scope (T046, FR-54), as read with the bases
    themselves (`require_readable`): from their metadata, never from any content."""
    return frozenset(base.level for base in bases)


def confidential_scope(bases: Sequence[KbContext]) -> bool:
    """Whether the scope holds a confidential base: the strictest level decides (AC-65)."""
    return CONFIDENTIAL_LEVEL in readable_levels(bases)


# --- bases (T022) ---


@dataclass(frozen=True)
class KnowledgeBaseInfo:
    """A base as one of its members sees it: their role in it and its number of documents."""

    id: UUID
    name: str
    level: str
    role: KnowledgeBaseRole
    document_count: int
    created_at: datetime


def _document_count() -> Any:
    """Correlated subquery: the number of documents of the base (`knowledge_bases` row)."""
    kb, d = tables.knowledge_bases, tables.documents
    return (
        select(func.count())
        .select_from(d)
        .where(d.c.organization_id == kb.c.organization_id)
        .where(d.c.knowledge_base_id == kb.c.id)
        .scalar_subquery()
    )


def _my_bases(organization_id: UUID, user_id: UUID) -> Select[Any]:
    """The bases of the organization the user is a member of, with their role (filtered
    explicitly on the organization and the user, RLS underneath)."""
    kb, m = tables.knowledge_bases, tables.knowledge_base_members
    return (
        select(
            kb.c.id,
            kb.c.name,
            kb.c.level,
            m.c.role,
            _document_count().label("document_count"),
            kb.c.created_at,
        )
        .join(
            m,
            and_(m.c.organization_id == kb.c.organization_id, m.c.knowledge_base_id == kb.c.id),
        )
        .where(kb.c.organization_id == organization_id)
        .where(m.c.organization_id == organization_id)
        .where(m.c.user_id == user_id)
    )


def _info(row: Any) -> KnowledgeBaseInfo:
    return KnowledgeBaseInfo(
        id=row.id,
        name=row.name,
        level=row.level,
        role=KnowledgeBaseRole(row.role),
        document_count=row.document_count,
        created_at=row.created_at,
    )


async def list_mine(db: RequestDb, ctx: OrgContext) -> list[KnowledgeBaseInfo]:
    """FR-4: the bases the current user is a member of, by name; never another one."""
    kb = tables.knowledge_bases
    statement = _my_bases(ctx.organization_id, ctx.principal.user_id).order_by(kb.c.name, kb.c.id)
    return [_info(row) for row in (await db.connection.execute(statement)).all()]


async def get(db: RequestDb, ctx: KbContext) -> KnowledgeBaseInfo:
    """The base of `ctx`, as its member (the caller) sees it."""
    org = ctx.org
    statement = _my_bases(org.organization_id, org.principal.user_id).where(
        tables.knowledge_bases.c.id == ctx.knowledge_base_id
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:  # membership removed since the gate read it: as the gate would answer
        raise knowledge_base_not_found()
    return _info(row)


async def create(
    db: RequestDb, ctx: OrgContext, *, name: str, level: str, now: datetime
) -> KnowledgeBaseInfo:
    """FR-1, FR-2, FR-55: a base of the active organization at the `level` chosen, whose creator
    becomes the sole base Owner; `knowledge_base.created` (name and level). Names are not unique
    (AC-3): nothing is compared with the other bases. The creator's organization membership is
    read again, locked (spec 009, FR-15): someone made a Guest since the gate is refused, and a
    demotion that comes later takes the new base away from them."""
    me = ctx.principal.user_id
    people = await _lock_assignable_roles(db, ctx.organization_id, tables.users.c.id == me)
    if KB_CREATOR_ROLE not in people.get(me, frozenset()):
        await db.record_denial(
            permission_denied(),
            action="permission.denied",
            now=now,
            target_type="organization",
            target_id=str(ctx.organization_id),
            details={"permission": "knowledge_bases:use"},
        )
    knowledge_base_id = uuid4()
    await db.connection.execute(
        insert(tables.knowledge_bases).values(
            id=knowledge_base_id,
            organization_id=ctx.organization_id,
            name=name,
            level=level,
            created_by=ctx.principal.user_id,
            created_at=now,
            updated_at=now,
        )
    )
    await db.connection.execute(
        insert(tables.knowledge_base_members).values(
            organization_id=ctx.organization_id,
            knowledge_base_id=knowledge_base_id,
            user_id=ctx.principal.user_id,
            role=KB_CREATOR_ROLE.value,
            added_as_admin_at=None,
            created_at=now,
            updated_at=now,
        )
    )
    await audit.record(
        db,
        action="knowledge_base.created",
        outcome="success",
        now=now,
        target_type="knowledge_base",
        target_id=str(knowledge_base_id),
        details={"name": name, "level": level},
    )
    return KnowledgeBaseInfo(knowledge_base_id, name, level, KB_CREATOR_ROLE, 0, now)


async def _lock_base(db: RequestDb, ctx: KbContext, *, share: bool = False) -> Any:
    """The base row of `ctx`, locked (`FOR UPDATE`, or `FOR SHARE`): a concurrent deletion waits,
    or has happened (404, as the gate would answer)."""
    kb = tables.knowledge_bases
    statement = (
        select(kb.c.id, kb.c.name, kb.c.level)
        .where(kb.c.organization_id == ctx.org.organization_id)
        .where(kb.c.id == ctx.knowledge_base_id)
        .with_for_update(read=share)
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise knowledge_base_not_found()
    return row


async def rename(db: RequestDb, ctx: KbContext, *, name: str, now: datetime) -> None:
    """FR-3: rename the base; `knowledge_base.renamed` with both names."""
    current = await _lock_base(db, ctx)
    kb = tables.knowledge_bases
    await db.connection.execute(
        update(kb)
        .where(kb.c.organization_id == ctx.org.organization_id)
        .where(kb.c.id == ctx.knowledge_base_id)
        .values(name=name, updated_at=now)
    )
    await audit.record(
        db,
        action="knowledge_base.renamed",
        outcome="success",
        now=now,
        target_type="knowledge_base",
        target_id=str(ctx.knowledge_base_id),
        details={"from_name": current.name, "to_name": name},
    )


# --- members (T023) ---


def member_not_eligible() -> ApiError:
    """Same answer for a role that a Guest may not have, a person of another organization and an
    unknown address (FR-6, AC-13): nothing tells them apart."""
    return ApiError(
        422, "member_not_eligible", "This person cannot be a member of this knowledge base."
    )


def already_a_member() -> ApiError:
    return ApiError(
        409, "already_a_member", "This person is already a member of this knowledge base."
    )


def last_knowledge_base_owner() -> ApiError:
    return ApiError(
        409, "last_knowledge_base_owner", "A knowledge base must keep at least one owner."
    )


def member_not_found() -> ApiError:
    """Same answer for a person who is not a member of the base, of another organization, or
    unknown."""
    return ApiError(404, "member_not_found", "Member not found.")


@dataclass(frozen=True)
class KbMemberInfo:
    user_id: UUID
    name: str
    email: str
    role: KnowledgeBaseRole
    added_as_admin_at: datetime | None


def _members_query(ctx: KbContext) -> Select[Any]:
    """Members of the base of `ctx` with their profile (`users` is global: read through the
    base's memberships only)."""
    m, u = tables.knowledge_base_members, tables.users
    return (
        select(m.c.user_id, u.c.name, u.c.email, m.c.role, m.c.added_as_admin_at)
        .join(u, u.c.id == m.c.user_id)
        .where(m.c.organization_id == ctx.org.organization_id)
        .where(m.c.knowledge_base_id == ctx.knowledge_base_id)
    )


def _member_info(row: Any) -> KbMemberInfo:
    return KbMemberInfo(
        user_id=row.user_id,
        name=row.name,
        email=row.email,
        role=KnowledgeBaseRole(row.role),
        added_as_admin_at=row.added_as_admin_at,
    )


async def list_members(db: RequestDb, ctx: KbContext) -> list[KbMemberInfo]:
    """The members of the base, by name (FR-12: with the admin mention)."""
    m, u = tables.knowledge_base_members, tables.users
    statement = _members_query(ctx).order_by(u.c.name, m.c.user_id)
    return [_member_info(row) for row in (await db.connection.execute(statement)).all()]


async def _get_member(db: RequestDb, ctx: KbContext, user_id: UUID) -> KbMemberInfo:
    statement = _members_query(ctx).where(tables.knowledge_base_members.c.user_id == user_id)
    return _member_info((await db.connection.execute(statement)).one())


async def _lock_assignable_roles(
    db: RequestDb, organization_id: UUID, who: ColumnElement[bool]
) -> dict[UUID, frozenset[KnowledgeBaseRole]]:
    """The members of the organization named by `who` (a condition on `users`), with the base roles
    each may be given (`assignable_kb_roles`); their memberships are locked `FOR SHARE`: until the
    transaction ends, they can neither leave nor change role."""
    m, u = tables.memberships, tables.users
    statement = (
        select(u.c.id, m.c.role)
        .join(m, m.c.user_id == u.c.id)
        .where(m.c.organization_id == organization_id)
        .where(who)
        .order_by(u.c.id)
        .with_for_update(read=True, of=m)
    )
    rows = (await db.connection.execute(statement)).all()
    return {row.id: assignable_kb_roles(permissions_for(Role(row.role))) for row in rows}


async def find_eligible(
    db: RequestDb, organization_id: UUID, email: str, role: KnowledgeBaseRole
) -> UUID | None:
    """The user of `email` (normalized) who may be a member of a base of the organization with
    `role` (FR-6), their organization membership locked. None for anyone else, whatever the reason
    (AC-13), and when the address names several eligible accounts (never guessed)."""
    who = tables.users.c.email_normalized == normalize_email(email)
    people = await _lock_assignable_roles(db, organization_id, who)
    eligible = [user_id for user_id, roles in people.items() if role in roles]
    return eligible[0] if len(eligible) == 1 else None


async def _require_member_management(
    db: RequestDb,
    ctx: KbContext,
    action: KbMemberAction,
    *,
    now: datetime,
    role: KnowledgeBaseRole | None = None,
    is_self: bool = False,
) -> None:
    """FR-11, AC-18: the actor may `action` a member of the base (`can_manage_kb_member`:
    `kb:manage`, or `knowledge_bases:administer` to designate a base Owner or add oneself);
    otherwise the refusal the gate would give for `kb:manage`, audited."""
    if can_manage_kb_member(
        ctx.org.permissions, ctx.permissions, action, role=role, is_self=is_self
    ):
        return
    await _deny(db, ctx.knowledge_base_id, "kb:manage", member=ctx.role is not None, now=now)


async def add_member(
    db: RequestDb, ctx: KbContext, *, email: str, role: KnowledgeBaseRole, now: datetime
) -> KbMemberInfo:
    """FR-6: add the eligible person of `email` with `role`; 422 `member_not_eligible` otherwise,
    409 `already_a_member` if they are one (their role is not changed); `kb_member.added`. The
    person is locked before the base (`find_eligible`): their departure or their demotion waits for
    the addition, then takes it away.

    Through `knowledge_bases:administer` (FR-11, FR-12): adding oneself is admin access
    (`added_as_admin_at`, `knowledge_base.admin_access`), adding someone else as base Owner a
    designation (`knowledge_base.owner_designated`); anything else is refused (403) BEFORE the
    eligibility answer, so that nothing is looked up for the actor."""
    user_id = await find_eligible(db, ctx.org.organization_id, email, role)
    await _lock_base(db, ctx, share=True)
    is_self = user_id is not None and user_id == ctx.org.principal.user_id
    await _require_member_management(db, ctx, "add", role=role, is_self=is_self, now=now)
    if user_id is None:
        raise member_not_eligible()
    administers = ctx.access == "administer"
    admin_access = administers and is_self
    m = tables.knowledge_base_members
    statement = (
        pg_insert(m)
        .values(
            organization_id=ctx.org.organization_id,
            knowledge_base_id=ctx.knowledge_base_id,
            user_id=user_id,
            role=role.value,
            added_as_admin_at=now if admin_access else None,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=[m.c.knowledge_base_id, m.c.user_id])
        .returning(m.c.user_id)
    )
    if (await db.connection.execute(statement)).one_or_none() is None:
        raise already_a_member()
    await audit.record(
        db,
        action=(
            "knowledge_base.admin_access"
            if admin_access
            else "knowledge_base.owner_designated"
            if administers
            else "kb_member.added"
        ),
        outcome="success",
        now=now,
        target_type="knowledge_base",
        target_id=str(ctx.knowledge_base_id),
        details={"user_id": str(user_id), "role": role.value},
    )
    return await _get_member(db, ctx, user_id)


async def _lock_owners(db: RequestDb, ctx: KbContext) -> set[UUID]:
    """Lock the base Owners' membership rows (FR-7 invariant); returns their user ids."""
    m = tables.knowledge_base_members
    statement = (
        select(m.c.user_id)
        .where(m.c.organization_id == ctx.org.organization_id)
        .where(m.c.knowledge_base_id == ctx.knowledge_base_id)
        .where(m.c.role == KnowledgeBaseRole.OWNER.value)
        .order_by(m.c.user_id)
        .with_for_update()
    )
    return set((await db.connection.execute(statement)).scalars())


async def _lock_member(db: RequestDb, ctx: KbContext, user_id: UUID) -> KnowledgeBaseRole | None:
    m = tables.knowledge_base_members
    statement = (
        select(m.c.role)
        .where(m.c.organization_id == ctx.org.organization_id)
        .where(m.c.knowledge_base_id == ctx.knowledge_base_id)
        .where(m.c.user_id == user_id)
        .with_for_update()
    )
    role = (await db.connection.execute(statement)).scalar_one_or_none()
    return None if role is None else KnowledgeBaseRole(role)


def _takes_last_owner(user_id: UUID, role: KnowledgeBaseRole, owners: set[UUID]) -> bool:
    return role is KnowledgeBaseRole.OWNER and owners <= {user_id}


def _member_row(ctx: KbContext, user_id: UUID) -> Any:
    m = tables.knowledge_base_members
    return and_(
        m.c.organization_id == ctx.org.organization_id,
        m.c.knowledge_base_id == ctx.knowledge_base_id,
        m.c.user_id == user_id,
    )


async def change_member_role(
    db: RequestDb,
    ctx: KbContext,
    *,
    user_id: UUID,
    role: KnowledgeBaseRole,
    settings: Settings,
    now: datetime,
) -> KbMemberInfo:
    """Give `role` to the member `user_id` (FR-8): 404 `member_not_found` if not a member; 422
    `member_not_eligible` for a role their permissions in the organization do not allow (spec 009:
    a Guest stays a Reader; the person is locked before the base, as in `add_member`); 409
    `last_knowledge_base_owner` if the last base Owner would lose the role (refusal audited);
    `kb_member.role_changed` (nothing when the role is unchanged).

    Through `knowledge_bases:administer`, only `owner` may be given (FR-11, 403 otherwise, before
    anything is read): to another member, a designation (`knowledge_base.owner_designated`); to
    oneself, admin access (FR-12: `knowledge_base.admin_access`, and the mention is set unless
    the membership already has one).

    A role that no longer writes suspends at once the Drive mounts the member holds on the base
    (spec 006, FR-17)."""
    await _require_member_management(db, ctx, "change_role", role=role, now=now)
    who = tables.users.c.id == user_id
    people = await _lock_assignable_roles(db, ctx.org.organization_id, who)
    await _lock_base(db, ctx, share=True)
    owners = await _lock_owners(db, ctx)
    current = await _lock_member(db, ctx, user_id)
    if current is None:
        raise member_not_found()
    if role not in people.get(user_id, frozenset()):
        raise member_not_eligible()
    administers = ctx.access == "administer"
    admin_access = administers and user_id == ctx.org.principal.user_id
    if role is not current:
        roles = {"user_id": str(user_id), "from_role": current.value, "to_role": role.value}
        if _takes_last_owner(user_id, current, owners):
            await db.record_denial(
                last_knowledge_base_owner(),
                action="kb_member.role_changed",
                now=now,
                target_type="knowledge_base",
                target_id=str(ctx.knowledge_base_id),
                details={**roles, "reason": "last_knowledge_base_owner"},
            )
        m = tables.knowledge_base_members
        values: dict[str, Any] = {"role": role.value, "updated_at": now}
        if admin_access:  # R12: the first mention stays
            values["added_as_admin_at"] = func.coalesce(m.c.added_as_admin_at, now)
        await db.connection.execute(update(m).where(_member_row(ctx, user_id)).values(**values))
        await audit.record(
            db,
            action=(
                "knowledge_base.admin_access"
                if admin_access
                else "knowledge_base.owner_designated"
                if administers
                else "kb_member.role_changed"
            ),
            outcome="success",
            now=now,
            target_type="knowledge_base",
            target_id=str(ctx.knowledge_base_id),
            details=roles,
        )
        if "kb:write" not in kb_permissions_for(role):
            await _suspend_mounts_held(db, ctx, user_id, settings, now=now)
    return await _get_member(db, ctx, user_id)


async def _suspend_mounts_held(
    db: RequestDb, ctx: KbContext, user_id: UUID, settings: Settings, *, now: datetime
) -> None:
    await drive_suspensions.suspend(
        db,
        holder_id=user_id,
        reason="holder_not_editor",
        knowledge_base_id=ctx.knowledge_base_id,
        settings=settings,
        now=now,
    )


async def remove_member(
    db: RequestDb, ctx: KbContext, *, user_id: UUID, settings: Settings, now: datetime
) -> None:
    """Remove the member `user_id` from the base (FR-8): 404 `member_not_found` if not a member;
    409 `last_knowledge_base_owner` for the last base Owner (refusal audited);
    `kb_member.removed`. The Drive mounts they hold on the base are suspended (spec 006)."""
    await _lock_base(db, ctx, share=True)
    owners = await _lock_owners(db, ctx)
    current = await _lock_member(db, ctx, user_id)
    if current is None:
        raise member_not_found()
    details = {"user_id": str(user_id), "role": current.value}
    if _takes_last_owner(user_id, current, owners):
        await db.record_denial(
            last_knowledge_base_owner(),
            action="kb_member.removed",
            now=now,
            target_type="knowledge_base",
            target_id=str(ctx.knowledge_base_id),
            details={**details, "reason": "last_knowledge_base_owner"},
        )
    await db.connection.execute(
        delete(tables.knowledge_base_members).where(_member_row(ctx, user_id))
    )
    await audit.record(
        db,
        action="kb_member.removed",
        outcome="success",
        now=now,
        target_type="knowledge_base",
        target_id=str(ctx.knowledge_base_id),
        details=details,
    )
    await _suspend_mounts_held(db, ctx, user_id, settings, now=now)


# --- leaving the organization (T026) ---


async def revoke_all_memberships(
    db: RequestDb, user_id: UUID, now: datetime, *, settings: Settings
) -> None:
    """FR-9: remove every base membership of `user_id` in the active organization, in the
    caller's transaction; `kb_member.lost` per base (`user_id`, `role`), then
    `knowledge_base.ownerless` for each base they were the last base Owner of. The bases are
    locked `FOR SHARE` then their Owners `FOR UPDATE`, by id, as the member operations do: a
    concurrent change of base Owner is serialized with this one. Then every Drive mount they hold
    in the organization is suspended (spec 006, FR-17), whatever bases they were a member of."""
    await _revoke_base_memberships(db, user_id, now)
    await drive_suspensions.suspend(
        db, holder_id=user_id, reason="holder_left_organization", settings=settings, now=now
    )


async def _revoke_base_memberships(db: RequestDb, user_id: UUID, now: datetime) -> None:
    organization_id = db.organization_id
    if organization_id is None:
        raise RuntimeError("revoking base memberships needs the active organization")
    kb, m = tables.knowledge_bases, tables.knowledge_base_members
    mine = (
        select(m.c.knowledge_base_id)
        .where(m.c.organization_id == organization_id)
        .where(m.c.user_id == user_id)
    )
    bases = list(
        (
            await db.connection.execute(
                select(kb.c.id)
                .where(kb.c.organization_id == organization_id)
                .where(kb.c.id.in_(mine))
                .order_by(kb.c.id)
                .with_for_update(read=True)
            )
        ).scalars()
    )
    if not bases:
        return
    await db.connection.execute(
        select(m.c.user_id)
        .where(m.c.organization_id == organization_id)
        .where(m.c.knowledge_base_id.in_(bases))
        .where(m.c.role == KnowledgeBaseRole.OWNER.value)
        .order_by(m.c.knowledge_base_id, m.c.user_id)
        .with_for_update()
    )
    lost = (
        await db.connection.execute(
            delete(m)
            .where(m.c.organization_id == organization_id)
            .where(m.c.user_id == user_id)
            .where(m.c.knowledge_base_id.in_(bases))
            .returning(m.c.knowledge_base_id, m.c.role)
        )
    ).all()
    for knowledge_base_id, role in sorted(lost):
        await audit.record(
            db,
            action="kb_member.lost",
            outcome="success",
            now=now,
            target_type="knowledge_base",
            target_id=str(knowledge_base_id),
            details={"user_id": str(user_id), "role": role},
        )
    owned = [kb_id for kb_id, role in lost if role == KnowledgeBaseRole.OWNER.value]
    still_owned = set(
        (
            await db.connection.execute(
                select(m.c.knowledge_base_id)
                .where(m.c.organization_id == organization_id)
                .where(m.c.knowledge_base_id.in_(owned))
                .where(m.c.role == KnowledgeBaseRole.OWNER.value)
            )
        ).scalars()
    )
    for knowledge_base_id in sorted(set(owned) - still_owned):
        await audit.record(
            db,
            action="knowledge_base.ownerless",
            outcome="success",
            now=now,
            target_type="knowledge_base",
            target_id=str(knowledge_base_id),
            details={"user_id": str(user_id)},
        )


# --- administration view (T025) ---


@dataclass(frozen=True)
class KnowledgeBaseAdminInfo:
    """A base as the administrators see it (FR-10): metadata only."""

    id: UUID
    name: str
    level: str
    members: list[KbMemberInfo]
    document_count: int
    size_bytes: int
    created_at: datetime
    ownerless: bool


def _admin_bases(organization_id: UUID) -> Select[Any]:
    """The bases of the organization with their number of documents, their volume and whether
    they have a base Owner. NO column of `documents` is selected, only two aggregates: never a
    name, a text or a passage (FR-10, AC-14)."""
    kb, d, m = tables.knowledge_bases, tables.documents, tables.knowledge_base_members
    of_the_base = and_(
        d.c.organization_id == kb.c.organization_id, d.c.knowledge_base_id == kb.c.id
    )
    # The volume is that of the stored originals: no copy of a Drive file is kept (spec 006, FR-30).
    size = func.coalesce(func.sum(d.c.size_bytes).filter(d.c.drive_item_id.is_(None)), 0)
    has_owner = exists().where(
        m.c.organization_id == kb.c.organization_id,
        m.c.knowledge_base_id == kb.c.id,
        m.c.role == KnowledgeBaseRole.OWNER.value,
    )
    return select(
        kb.c.id,
        kb.c.name,
        kb.c.level,
        kb.c.created_at,
        select(func.count()).select_from(d).where(of_the_base).scalar_subquery().label("count"),
        select(size).select_from(d).where(of_the_base).scalar_subquery().label("size"),
        (~has_owner).label("ownerless"),
    ).where(kb.c.organization_id == organization_id)


async def _admin_infos(
    db: RequestDb, statement: Select[Any], organization_id: UUID
) -> list[KnowledgeBaseAdminInfo]:
    """The bases of `statement` (`_admin_bases`), by name, each with its members by name."""
    kb, m, u = tables.knowledge_bases, tables.knowledge_base_members, tables.users
    bases = (await db.connection.execute(statement.order_by(kb.c.name, kb.c.id))).all()
    members: dict[UUID, list[KbMemberInfo]] = {base.id: [] for base in bases}
    if bases:
        rows = (
            await db.connection.execute(
                select(
                    m.c.knowledge_base_id,
                    m.c.user_id,
                    u.c.name,
                    u.c.email,
                    m.c.role,
                    m.c.added_as_admin_at,
                )
                .join(u, u.c.id == m.c.user_id)
                .where(m.c.organization_id == organization_id)
                .where(m.c.knowledge_base_id.in_(list(members)))
                .order_by(u.c.name, m.c.user_id)
            )
        ).all()
        for row in rows:
            members[row.knowledge_base_id].append(_member_info(row))
    return [
        KnowledgeBaseAdminInfo(
            id=base.id,
            name=base.name,
            level=base.level,
            members=members[base.id],
            document_count=base.count,
            size_bytes=int(base.size),  # sum(bigint) is a numeric
            created_at=base.created_at,
            ownerless=base.ownerless,
        )
        for base in bases
    ]


async def admin_list(db: RequestDb, ctx: OrgContext) -> list[KnowledgeBaseAdminInfo]:
    """FR-10: every base of the active organization, by name, with its members (and the admin
    mention), its number of documents, its volume, its creation date and the « ownerless » flag
    (filtered explicitly on the organization, RLS underneath)."""
    return await _admin_infos(db, _admin_bases(ctx.organization_id), ctx.organization_id)


async def admin_item(db: RequestDb, ctx: KbContext) -> KnowledgeBaseAdminInfo:
    """The base of `ctx` in the administration view (for an administrator who is not a member)."""
    organization_id = ctx.org.organization_id
    statement = _admin_bases(organization_id).where(
        tables.knowledge_bases.c.id == ctx.knowledge_base_id
    )
    infos = await _admin_infos(db, statement, organization_id)
    if not infos:  # deleted since the gate read it: as the gate would answer
        raise knowledge_base_not_found()
    return infos[0]


# --- level and deletion (T024) ---


async def change_level(db: RequestDb, ctx: KbContext, *, level: str, now: datetime) -> None:
    """FR-55: set the level of the base; `knowledge_base.level_changed` with both levels
    (nothing when unchanged). Effective at the next request: `decide()` reads the levels at each
    message (FR-56)."""
    current = await _lock_base(db, ctx)
    if current.level == level:
        return
    kb = tables.knowledge_bases
    await db.connection.execute(
        update(kb)
        .where(kb.c.organization_id == ctx.org.organization_id)
        .where(kb.c.id == ctx.knowledge_base_id)
        .values(level=level, updated_at=now)
    )
    await audit.record(
        db,
        action="knowledge_base.level_changed",
        outcome="success",
        now=now,
        target_type="knowledge_base",
        target_id=str(ctx.knowledge_base_id),
        details={"from_level": current.level, "to_level": level},
    )


async def delete_base(db: RequestDb, ctx: KbContext, *, now: datetime) -> list[UUID]:
    """FR-3: delete the base and, by cascade, its memberships, documents, passages and jobs;
    `knowledge_base.deleted` (name, level, number of documents). Returns the ids of its documents,
    whose originals the caller deletes AFTER the commit. The base is locked first: an upload holds
    it `FOR SHARE` until it commits, so no document can be added between the read of the ids and
    the deletion. The rows of `conversation_knowledge_bases` stay (no foreign key: AC-43)."""
    current = await _lock_base(db, ctx)
    d, kb = tables.documents, tables.knowledge_bases
    document_ids = list(
        (
            await db.connection.execute(
                select(d.c.id)
                .where(d.c.organization_id == ctx.org.organization_id)
                .where(d.c.knowledge_base_id == ctx.knowledge_base_id)
                .order_by(d.c.id)
            )
        ).scalars()
    )
    await db.connection.execute(
        delete(kb)
        .where(kb.c.organization_id == ctx.org.organization_id)
        .where(kb.c.id == ctx.knowledge_base_id)
    )
    await audit.record(
        db,
        action="knowledge_base.deleted",
        outcome="success",
        now=now,
        target_type="knowledge_base",
        target_id=str(ctx.knowledge_base_id),
        details={
            "name": current.name,
            "level": current.level,
            "document_count": len(document_ids),
        },
    )
    return document_ids
