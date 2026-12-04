"""Knowledge bases (spec 004, plan « Bases et membres »).

T021: the reading behind the gate of the routes of a base (`authz.require_kb`): the base of the
active organization and the user's base role, read at each request (FR-8), filtered explicitly on
the organization in addition to RLS (constitution X); `authorize` applies steps 2 to 5 of the
gate, `require_readable` steps 2 to 4 to each base of a request on several bases (FR-40, FR-46,
AC-47). The meaning of the base roles stays in `app/core/authz.py`: this module only tests
permissions.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, select

from app.core.authz import (
    KbContext,
    KnowledgeBasePermission,
    KnowledgeBaseRole,
    OrgContext,
    kb_access,
    kb_permissions_for,
    knowledge_base_not_found,
    not_a_knowledge_base_member,
    permission_denied,
)
from app.core.security_log import security_event
from app.db import tables
from app.db.context import RequestDb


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
