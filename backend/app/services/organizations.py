"""Organizations: creation, the user's own list, rename (FR-13, FR-13 bis, FR-16)."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID, uuid4

from sqlalchemy import insert, select, text, update

from app.core.authz import CREATOR_ROLE, OrganizationSuspended, Role
from app.core.llm import ModelEntry
from app.db import tables
from app.db.context import RequestDb
from app.schemas.calendar import CalendarAccessMode
from app.schemas.copilot import CopilotAccess
from app.schemas.mail import MailAccessMode
from app.services import audit

# SECURITY DEFINER function (migration 0002): the current user's memberships, across
# organizations, and nothing else (R1). Already sorted by organization name.
_MY_MEMBERSHIPS = text(
    "SELECT organization_id, organization_name, role, deletion_due_at FROM app_my_memberships()"
)

# Monthly limits of a new organization, in millionths of a dollar (spec 013, FR-3, Q3): 50 $ in
# all, 10 $ per Member, 2 $ per Guest. Migration 0012 gives the same to the older ones.
INITIAL_SPENDING_LIMITS: Final[Mapping[str, int]] = {
    "organization_limit_micros": 50_000_000,
    "member_limit_micros": 10_000_000,
    "guest_limit_micros": 2_000_000,
}


@dataclass(frozen=True)
class Organization:
    """An organization as seen by one of its members."""

    id: UUID
    name: str
    role: Role
    deletion_due_at: datetime | None = None  # spec 030: suspended until then, erased after


def initial_confidential_model_ids(default_model: ModelEntry) -> list[str]:
    """Models permitted for confidential bases in a new organization (spec 004, FR-53, AC-63):
    the platform default if its data stay on the platform, otherwise none. Migration 0004 applies
    the same rule to the organizations that existed before it."""
    return [default_model.id] if default_model.data_destination == "platform" else []


async def create(
    db: RequestDb, *, name: str, default_model: ModelEntry, now: datetime
) -> Organization:
    """New organization whose sole Owner is the current user, and `organization.created` in its
    audit log, in the request's transaction.

    Its model rules start with `default_model`, the platform default at creation time
    (`LLM_MODEL`), as sole allowed model and default (spec 003, FR-9), permitted for confidential
    bases if its data stay on the platform (spec 004, FR-53). Its spending limits are
    `INITIAL_SPENDING_LIMITS` (spec 013, FR-3).

    The id is generated here and the context set on it BEFORE the INSERT: the RLS `WITH CHECK`
    only accepts rows of the active organization."""
    if db.user_id is None:
        raise RuntimeError("creating an organization needs the current user (set_user)")
    organization_id = uuid4()
    await db.set_organization(organization_id)
    await db.connection.execute(
        insert(tables.organizations).values(
            id=organization_id,
            name=name,
            created_at=now,
            allowed_model_ids=[default_model.id],
            default_model_id=default_model.id,
            confidential_model_ids=initial_confidential_model_ids(default_model),
            **INITIAL_SPENDING_LIMITS,
        )
    )
    await db.connection.execute(
        insert(tables.memberships).values(
            organization_id=organization_id,
            user_id=db.user_id,
            role=CREATOR_ROLE.value,
            created_at=now,
            updated_at=now,
        )
    )
    await audit.record(
        db,
        action="organization.created",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(organization_id),
        details={"name": name},
    )
    return Organization(organization_id, name, CREATOR_ROLE)


async def list_mine(db: RequestDb) -> list[Organization]:
    """The current user's organizations and role in each (FR-16): only their memberships, those
    whose deletion is asked included, with its date (spec 030): the caller decides."""
    if db.user_id is None:
        raise RuntimeError("listing one's organizations needs the current user (set_user)")
    rows = (await db.connection.execute(_MY_MEMBERSHIPS)).all()
    return [
        Organization(
            row.organization_id, row.organization_name, Role(row.role), row.deletion_due_at
        )
        for row in rows
    ]


async def require_open(db: RequestDb) -> None:
    """Raise `OrganizationSuspended` if the deletion of the active organization is asked, read now:
    work that has begun stops there (spec 030, FR-5)."""
    if db.organization_id is None:
        raise RuntimeError("an active organization is required")
    o = tables.organizations
    statement = select(o.c.deletion_due_at).where(o.c.id == db.organization_id)
    due_at = (await db.connection.execute(statement)).scalar_one_or_none()
    if due_at is not None:
        raise OrganizationSuspended(due_at)


async def rename(db: RequestDb, *, name: str, now: datetime) -> None:
    """Rename the active organization (FR-13 bis); `organization.renamed` with both names."""
    if db.organization_id is None:
        raise RuntimeError("renaming needs the active organization (set_organization)")
    o = tables.organizations
    current = select(o.c.name).where(o.c.id == db.organization_id).with_for_update()
    old_name: str = (await db.connection.execute(current)).scalar_one()
    await db.connection.execute(update(o).where(o.c.id == db.organization_id).values(name=name))
    await audit.record(
        db,
        action="organization.renamed",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(db.organization_id),
        details={"from_name": old_name, "to_name": name},
    )


async def set_result_export(db: RequestDb, *, enabled: bool, now: datetime) -> None:
    """Allow or stop the sending of results to Google for the active organization (spec 022,
    FR-14); `organization.result_export_changed` with the new value only. A sending already
    confirmed reads it again before it leaves (`services/result_exports.py`)."""
    if db.organization_id is None:
        raise RuntimeError("the setting needs the active organization (set_organization)")
    o = tables.organizations
    await db.connection.execute(
        update(o).where(o.c.id == db.organization_id).values(result_export_enabled=enabled)
    )
    await audit.record(
        db,
        action="organization.result_export_changed",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(db.organization_id),
        details={"enabled": enabled},
    )


async def set_result_files(db: RequestDb, *, enabled: bool, now: datetime) -> None:
    """Allow or stop the files made from a result in the active organization (spec 036, FR-15)."""
    if db.organization_id is None:
        raise RuntimeError("the setting needs the active organization (set_organization)")
    o = tables.organizations
    await db.connection.execute(
        update(o).where(o.c.id == db.organization_id).values(result_files_enabled=enabled)
    )
    await audit.record(
        db,
        action="organization.result_files_changed",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(db.organization_id),
        details={"enabled": enabled},
    )


async def mail_access_now(db: RequestDb, *, lock: bool = False) -> MailAccessMode:
    if db.organization_id is None:
        raise RuntimeError("an active organization is required")
    o = tables.organizations
    statement = select(o.c.mail_access).where(o.c.id == db.organization_id)
    if lock:
        statement = statement.with_for_update(read=True)
    mode: MailAccessMode = (await db.connection.execute(statement)).scalar_one()
    return mode


async def set_mail_access(db: RequestDb, *, mode: MailAccessMode, now: datetime) -> None:
    """Change the organization's mail reading setting and audit both values under the row lock."""
    if db.organization_id is None:
        raise RuntimeError("the setting needs the active organization (set_organization)")
    o = tables.organizations
    before = (
        await db.connection.execute(
            select(o.c.mail_access).where(o.c.id == db.organization_id).with_for_update()
        )
    ).scalar_one()
    await db.connection.execute(
        update(o).where(o.c.id == db.organization_id).values(mail_access=mode)
    )
    await audit.record(
        db,
        action="organization.mail_access_changed",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(db.organization_id),
        details={"before": before, "after": mode},
    )


async def calendar_access_now(db: RequestDb, *, lock: bool = False) -> CalendarAccessMode:
    """Spec 029 (FR-14): what the organization allows of the calendars of its people, read now."""
    if db.organization_id is None:
        raise RuntimeError("an active organization is required")
    o = tables.organizations
    statement = select(o.c.calendar_access).where(o.c.id == db.organization_id)
    if lock:
        statement = statement.with_for_update(read=True)
    mode: CalendarAccessMode = (await db.connection.execute(statement)).scalar_one()
    return mode


async def set_calendar_access(db: RequestDb, *, mode: CalendarAccessMode, now: datetime) -> None:
    """Change the setting and audit both values under the row lock."""
    if db.organization_id is None:
        raise RuntimeError("the setting needs the active organization (set_organization)")
    o = tables.organizations
    before = (
        await db.connection.execute(
            select(o.c.calendar_access).where(o.c.id == db.organization_id).with_for_update()
        )
    ).scalar_one()
    await db.connection.execute(
        update(o).where(o.c.id == db.organization_id).values(calendar_access=mode)
    )
    await audit.record(
        db,
        action="organization.calendar_access_changed",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(db.organization_id),
        details={"before": before, "after": mode},
    )


async def copilot_access_now(db: RequestDb) -> CopilotAccess:
    """Spec 042 (FR-20): what the organization allows of the browser copilot, read now."""
    if db.organization_id is None:
        raise RuntimeError("an active organization is required")
    o = tables.organizations
    access: CopilotAccess = (
        await db.connection.execute(select(o.c.copilot_access).where(o.c.id == db.organization_id))
    ).scalar_one()
    return access


async def set_copilot_access(db: RequestDb, *, access: CopilotAccess, now: datetime) -> None:
    """Change what the organization allows of the copilot; both values audited under the lock."""
    if db.organization_id is None:
        raise RuntimeError("the setting needs the active organization (set_organization)")
    o = tables.organizations
    before = (
        await db.connection.execute(
            select(o.c.copilot_access).where(o.c.id == db.organization_id).with_for_update()
        )
    ).scalar_one()
    await db.connection.execute(
        update(o).where(o.c.id == db.organization_id).values(copilot_access=access)
    )
    await audit.record(
        db,
        action="organization.copilot_access_changed",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(db.organization_id),
        details={"before": before, "after": access},
    )
