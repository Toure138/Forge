"""What a person may do with a workflow of the active organization, read from the database (spec
020, plan « Droits », « Verrous et courses »).

`authz.workflow_actions` alone decides; this module gives it the facts. `services/workflows` and
`services/workflow_runs` both start here; it imports neither of them. Every query names the
organization explicitly, with RLS underneath (constitution X).
"""

from collections.abc import Set
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import ColumnElement, exists, select

from app.core.authz import Role, WorkflowAction, permissions_for, workflow_actions
from app.db import tables
from app.db.context import RequestDb

_memberships = tables.memberships
_workflows = tables.workflows
_shares = tables.workflow_shares


@dataclass(frozen=True)
class Access:
    is_owner: bool
    actions: frozenset[WorkflowAction]  # empty: the workflow must look missing


def has_shares(*who: ColumnElement[bool]) -> ColumnElement[bool]:
    """Whether the workflow (`workflows` row) is shared by name, with `who` if given."""
    return exists().where(
        _shares.c.organization_id == _workflows.c.organization_id,
        _shares.c.workflow_id == _workflows.c.id,
        *who,
    )


async def lock(
    db: RequestDb, organization_id: UUID, workflow_id: UUID, mode: Literal["use", "change"]
) -> None:
    """« use » (`FOR SHARE`): nobody changes, shares, takes back nor deletes the workflow until the
    transaction ends; other people may use it too. « change » (`FOR UPDATE`): this transaction does.
    Taken after the lock of a person, before the runs."""
    statement = (
        select(_workflows.c.id)
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.id == workflow_id)
        .with_for_update(read=mode == "use")
    )
    await db.connection.execute(statement)


async def read(
    db: RequestDb,
    organization_id: UUID,
    user_id: UUID,
    permissions: Set[str],
    workflow_id: UUID,
) -> Access | None:
    """None without such a workflow in the organization.

    To decide under a lock, `lock` comes first, as a statement of its own: a single statement that
    waited for the row would still see the shares as they were before it waited."""
    statement = (
        select(
            _workflows.c.owner_user_id,
            _workflows.c.shared_with_organization,
            has_shares(_shares.c.user_id == user_id).label("shared_by_name"),
        )
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.id == workflow_id)
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        return None
    is_owner = row.owner_user_id == user_id
    actions = workflow_actions(
        permissions,
        is_owner=is_owner,
        shared_by_name=row.shared_by_name,
        shared_with_organization=row.shared_with_organization,
    )
    return Access(is_owner, actions)


async def who_may_launch(
    db: RequestDb, organization_id: UUID, workflow_id: UUID
) -> list[UUID] | None:
    """The people who may launch the workflow now, its owner included; None while it is shared with
    the whole organization: nobody there loses it. The caller holds the lock « change » and has
    written the shares: this is what is left."""
    m = _memberships
    statement = (
        select(
            m.c.user_id,
            m.c.role,
            _workflows.c.owner_user_id,
            _workflows.c.shared_with_organization,
            has_shares(_shares.c.user_id == m.c.user_id).label("shared_by_name"),
        )
        .join(_workflows, _workflows.c.organization_id == m.c.organization_id)
        .where(m.c.organization_id == organization_id)
        .where(_workflows.c.id == workflow_id)
        .order_by(m.c.user_id)
    )
    rows = (await db.connection.execute(statement)).all()
    if any(row.shared_with_organization for row in rows):
        return None
    return [
        row.user_id
        for row in rows
        if "workflow:launch"
        in workflow_actions(
            permissions_for(Role(row.role)),
            is_owner=row.owner_user_id == row.user_id,
            shared_by_name=row.shared_by_name,
            shared_with_organization=False,
        )
    ]
