"""The person an owner or an administrator names, to share something with them or to give it to them
(specs 009 and 020): one way to find and lock them, one refusal.

Everything is filtered on the organization, with RLS underneath (constitution X). No name nor
address goes to a log.
"""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import ColumnElement, select

from app.core.authz import OrganizationPermission, Role, permissions_for
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb

# Why a person lost, by a departure, the shares they had received (audit log).
ReleaseReason = Literal["left_organization", "role_changed"]


def person_not_eligible(target: Literal["agent", "workflow"]) -> ApiError:
    """Same answer for an unknown person, one of another organization, and a member whose role does
    not allow it (spec 009, FR-7; spec 020, FR-2): nothing tells them apart."""
    return ApiError(422, "person_not_eligible", f"This person is not eligible for this {target}.")


@dataclass(frozen=True)
class Person:
    user_id: UUID
    name: str
    email: str


async def lock_eligible(
    db: RequestDb,
    organization_id: UUID,
    who: ColumnElement[bool],
    permission: OrganizationPermission,
) -> Person | None:
    """The member of the organization named by `who` (a condition on `users`) whose role gives
    `permission`, their membership locked `FOR SHARE`: until the transaction ends, they can
    neither leave nor change role. None for anyone else, whatever the reason, and when `who`
    names several of them (never guessed)."""
    m, u = tables.memberships, tables.users
    statement = (
        select(u.c.id, u.c.name, u.c.email, m.c.role)
        .join(m, m.c.user_id == u.c.id)
        .where(m.c.organization_id == organization_id)
        .where(who)
        .order_by(u.c.id)
        .with_for_update(read=True, of=m)
    )
    rows = (await db.connection.execute(statement)).all()
    eligible = [row for row in rows if permission in permissions_for(Role(row.role))]
    if len(eligible) != 1:
        return None
    return Person(eligible[0].id, eligible[0].name, eligible[0].email)
