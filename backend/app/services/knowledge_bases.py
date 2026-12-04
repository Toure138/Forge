"""Knowledge bases (spec 004, plan « Bases et membres »).

T022: create a base (its creator becomes its sole base Owner), list mine, read one, rename it;
every change is audited in the request's transaction (FR-66).

T024: change the level of a base; delete a base really (FR-3, FR-35): its documents' ids read,
the base deleted (cascade: memberships, documents, passages, jobs), audited; the route commits,
THEN deletes the originals (`storage.delete_originals`).

T023: the members of a base. A person is eligible when they are a member of the active
organization whose role gives `knowledge_bases:use` (a permission, never a role name: FR-6);
anyone else, of another organization or unknown, gets the same refusal (AC-13). The only base role
named here is `KnowledgeBaseRole.OWNER`, for the business invariant « a base keeps at least one
base Owner » (FR-7), as `services/memberships.py` does for the organization: every operation that
could take one away locks the base, then its Owners (`FOR UPDATE`, by user id), then its target, in
that order.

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
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Select, and_, delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.auth.users import normalize_email
from app.core.authz import (
    KB_CREATOR_ROLE,
    KbContext,
    KnowledgeBasePermission,
    KnowledgeBaseRole,
    OrgContext,
    Role,
    kb_access,
    kb_permissions_for,
    knowledge_base_not_found,
    not_a_knowledge_base_member,
    permission_denied,
    permissions_for,
)
from app.core.errors import ApiError
from app.core.security_log import security_event
from app.db import tables
from app.db.context import RequestDb
from app.services import audit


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
    if decision == "not_a_member":
        await db.record_denial(
            not_a_knowledge_base_member(),
            action="knowledge_base.access_denied",
            now=now,
            target_type="knowledge_base",
            target_id=str(knowledge_base_id),
            details={"permission": permission},
        )
    if decision == "permission_denied":
        await db.record_denial(
            permission_denied(),
            action="permission.denied",
            now=now,
            target_type="knowledge_base",
            target_id=str(knowledge_base_id),
            details={"permission": permission, "knowledge_base_id": str(knowledge_base_id)},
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
    (AC-3): nothing is compared with the other bases."""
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
    """Same answer for a Guest, a person of another organization and an unknown address (FR-6,
    AC-13): nothing tells them apart."""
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


async def find_eligible(db: RequestDb, organization_id: UUID, email: str) -> UUID | None:
    """The user of `email` (normalized) who may be a member of a base of the organization: a
    member of it whose role gives `knowledge_bases:use` (FR-6). None for anyone else, whatever
    the reason (AC-13), and when the address names several eligible accounts (never guessed)."""
    m, u = tables.memberships, tables.users
    statement = (
        select(u.c.id, m.c.role)
        .join(m, m.c.user_id == u.c.id)
        .where(m.c.organization_id == organization_id)
        .where(u.c.email_normalized == normalize_email(email))
    )
    rows = (await db.connection.execute(statement)).all()
    eligible = [row.id for row in rows if "knowledge_bases:use" in permissions_for(Role(row.role))]
    return eligible[0] if len(eligible) == 1 else None


async def add_member(
    db: RequestDb, ctx: KbContext, *, email: str, role: KnowledgeBaseRole, now: datetime
) -> KbMemberInfo:
    """FR-6: add the eligible person of `email` with `role`; 422 `member_not_eligible` otherwise,
    409 `already_a_member` if they are one (their role is not changed); `kb_member.added`."""
    await _lock_base(db, ctx, share=True)
    user_id = await find_eligible(db, ctx.org.organization_id, email)
    if user_id is None:
        raise member_not_eligible()
    m = tables.knowledge_base_members
    statement = (
        pg_insert(m)
        .values(
            organization_id=ctx.org.organization_id,
            knowledge_base_id=ctx.knowledge_base_id,
            user_id=user_id,
            role=role.value,
            added_as_admin_at=None,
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
        action="kb_member.added",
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
    db: RequestDb, ctx: KbContext, *, user_id: UUID, role: KnowledgeBaseRole, now: datetime
) -> KbMemberInfo:
    """Give `role` to the member `user_id` (FR-8): 404 `member_not_found` if not a member; 409
    `last_knowledge_base_owner` if the last base Owner would lose the role (refusal audited);
    `kb_member.role_changed` (nothing when the role is unchanged)."""
    await _lock_base(db, ctx, share=True)
    owners = await _lock_owners(db, ctx)
    current = await _lock_member(db, ctx, user_id)
    if current is None:
        raise member_not_found()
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
        await db.connection.execute(
            update(m).where(_member_row(ctx, user_id)).values(role=role.value, updated_at=now)
        )
        await audit.record(
            db,
            action="kb_member.role_changed",
            outcome="success",
            now=now,
            target_type="knowledge_base",
            target_id=str(ctx.knowledge_base_id),
            details=roles,
        )
    return await _get_member(db, ctx, user_id)


async def remove_member(db: RequestDb, ctx: KbContext, *, user_id: UUID, now: datetime) -> None:
    """Remove the member `user_id` from the base (FR-8): 404 `member_not_found` if not a member;
    409 `last_knowledge_base_owner` for the last base Owner (refusal audited);
    `kb_member.removed`."""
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
