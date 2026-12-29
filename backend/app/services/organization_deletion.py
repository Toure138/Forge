"""Deleting an organization (spec 030, plan P6): asked by one Owner, suspended at once, erased
fourteen days later by the worker (`app/ingestion/organization_erasure.py`), unless an Owner takes
it back before. The refusal of everything else in between is in `authz`, not here."""

from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select, update

from app.core.authz import OrganizationSuspended, organization_not_found
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb
from app.schemas.organizations import DeletionPreview
from app.services import audit, support

DELETION_DELAY: Final = timedelta(days=14)  # Q2: not a setting

_o = tables.organizations


def _organization(db: RequestDb) -> UUID:
    if db.organization_id is None:
        raise RuntimeError("the deletion needs the active organization (set_organization)")
    return db.organization_id


async def preview(db: RequestDb, *, now: datetime) -> DeletionPreview:
    """What would be erased, and when: three numbers."""
    organization_id = _organization(db)
    m, b, d = tables.memberships, tables.knowledge_bases, tables.documents

    async def count(statement: Any) -> int:
        number: int = (await db.connection.execute(statement)).scalar_one()
        return number

    return DeletionPreview(
        due_at=now + DELETION_DELAY,
        members=await count(
            select(func.count()).select_from(m).where(m.c.organization_id == organization_id)
        ),
        knowledge_bases=await count(
            select(func.count()).select_from(b).where(b.c.organization_id == organization_id)
        ),
        # The documents of the bases: nobody learns how many files a person attached (017).
        documents=await count(
            select(func.count())
            .select_from(d)
            .where(d.c.organization_id == organization_id, d.c.knowledge_base_id.is_not(None))
        ),
    )


async def _locked(db: RequestDb) -> Any:
    """The row of the organization, held against another decision and against the erasure. NO KEY:
    the inserts that refer to it do not wait."""
    statement = (
        select(_o.c.name, _o.c.deletion_due_at, _o.c.deletion_started_at)
        .where(_o.c.id == _organization(db))
        .with_for_update(key_share=True)
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise organization_not_found()
    return row


async def schedule(db: RequestDb, *, name: str, now: datetime) -> datetime:
    """Ask for the deletion: from the commit on, everything is refused. The pending invitations
    are revoked for good (FR-7), the support accesses ended (spec 031, FR-15)."""
    organization_id = _organization(db)
    row = await _locked(db)
    if row.deletion_due_at is not None:  # asked by another Owner in the meantime
        raise OrganizationSuspended(row.deletion_due_at)
    if row.name != name:
        raise ApiError(
            409, "organization_name_mismatch", "This is not the name of the organization."
        )
    due_at = now + DELETION_DELAY
    await db.connection.execute(
        update(_o)
        .where(_o.c.id == organization_id)
        .values(deletion_requested_by=db.user_id, deletion_requested_at=now, deletion_due_at=due_at)
    )
    i = tables.invitations
    revoked = await db.connection.execute(
        update(i)
        .where(i.c.organization_id == organization_id, i.c.status == "pending")
        .values(status="revoked", decided_at=now, decided_by=db.user_id)
    )
    await support.end_all(db, now=now)
    await audit.record(
        db,
        action="organization.deletion_scheduled",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(organization_id),
        details={"due_at": due_at.isoformat(), "invitations": revoked.rowcount},
    )
    return due_at


async def cancel(db: RequestDb, *, now: datetime) -> None:
    """Take it back: the organization is as before, its invitations excepted. Impossible from the
    due date on, and once the erasure has begun, whatever the clocks say (FR-10, AC-8)."""
    organization_id = _organization(db)
    row = await _locked(db)
    if row.deletion_due_at is None:
        raise ApiError(409, "deletion_not_scheduled", "No deletion is asked.")
    if row.deletion_due_at <= now or row.deletion_started_at is not None:
        raise organization_not_found()
    await db.connection.execute(
        update(_o)
        .where(_o.c.id == organization_id)
        .values(deletion_requested_by=None, deletion_requested_at=None, deletion_due_at=None)
    )
    await audit.record(
        db,
        action="organization.deletion_cancelled",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(organization_id),
    )
