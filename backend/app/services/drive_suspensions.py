"""Suspending the Drive mounts of a holder who can no longer synchronize them (spec 006, FR-17),
and asking for a synchronization once their connection is renewed.

What the API does to a holder takes effect at once, where it happens: `knowledge_bases` (role
of the base, removal, departure from the organization) and `drive_connections` (disconnection).
This module depends on neither, nor on `drive_mounts`: each of them can call it. The causes that
only Google knows are found by the worker, before it uses the connection.

`suspend` works in the caller's transaction, on the active organization. The mounts are locked by
id, after the base (see `drive_mounts` for the order). A lease is taken back: the synchronization
under way no longer holds the mount. What members are told is a closed reason, never the address
nor the state of the connection of the holder (FR-54).
"""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update

from app.core.config import Settings
from app.db import tables
from app.db.context import RequestDb
from app.schemas.drive import DriveSuspensionReason
from app.services import audit


def _organization(db: RequestDb) -> UUID:
    if db.organization_id is None:
        raise RuntimeError("suspending mounts needs the active organization (set_organization)")
    return db.organization_id


async def suspend(
    db: RequestDb,
    *,
    holder_id: UUID,
    reason: DriveSuspensionReason,
    settings: Settings,
    now: datetime,
    knowledge_base_id: UUID | None = None,
) -> None:
    """Suspend the active mounts held by `holder_id` in the organization (on one base only, when
    given), to be deleted in `DRIVE_SUSPENDED_RETENTION_DAYS` unless someone takes them over;
    `drive_mount.suspended` for each. One already suspended keeps its reason and its date."""
    organization_id = _organization(db)
    m = tables.drive_mounts
    held = (
        select(m.c.id, m.c.knowledge_base_id)
        .where(m.c.organization_id == organization_id)
        .where(m.c.holder_user_id == holder_id)
        .where(m.c.state == "active")
        .order_by(m.c.id)
        .with_for_update()
    )
    if knowledge_base_id is not None:
        held = held.where(m.c.knowledge_base_id == knowledge_base_id)
    mounts = (await db.connection.execute(held)).all()
    if not mounts:
        return
    await db.connection.execute(
        update(m)
        .where(m.c.organization_id == organization_id)
        .where(m.c.id.in_([row.id for row in mounts]))
        .values(
            state="suspended",
            suspension_reason=reason,
            suspended_at=now,
            purge_at=now + timedelta(days=settings.drive_suspended_retention_days),
            sync_lease_token=None,
            sync_lease_expires_at=None,
        )
    )
    for row in mounts:
        await audit.record(
            db,
            action="drive_mount.suspended",
            outcome="success",
            now=now,
            target_type="drive_mount",
            target_id=str(row.id),
            details={
                "knowledge_base_id": str(row.knowledge_base_id),
                "holder_id": str(holder_id),
                "reason": reason,
            },
        )


async def request_sync_of_suspended(db: RequestDb, *, holder_id: UUID, now: datetime) -> None:
    """The holder's connection works again: the mounts suspended because of it are due now. The
    worker resumes them, once it has checked every other condition itself."""
    m = tables.drive_mounts
    await db.connection.execute(
        update(m)
        .where(m.c.organization_id == _organization(db))
        .where(m.c.holder_user_id == holder_id)
        .where(m.c.state == "suspended")
        .where(m.c.suspension_reason == "holder_connection_unusable")
        .values(sync_requested_at=now)
    )
