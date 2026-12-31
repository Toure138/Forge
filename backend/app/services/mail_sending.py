"""What an organization allows of the sending of emails (spec 041, FR-15, FR-18, FR-19), and whether
the rules of its people may send without a click (spec 045, FR-11), on its own row."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update

from app.db import tables
from app.db.context import RequestDb
from app.schemas.emails import MailSendingSetting
from app.services import audit


def _organization(db: RequestDb) -> UUID:
    if db.organization_id is None:
        raise RuntimeError("the sending needs the active organization (set_organization)")
    return db.organization_id


async def read(db: RequestDb, *, lock: bool = False) -> MailSendingSetting:
    o = tables.organizations
    statement = select(
        o.c.mail_sending,
        o.c.mail_sending_domain,
        o.c.mail_batch_limit,
        o.c.mail_person_limit,
        o.c.mail_organization_limit,
    ).where(o.c.id == _organization(db))
    row = (await db.connection.execute(statement.with_for_update() if lock else statement)).one()
    return MailSendingSetting(
        mode=row.mail_sending,
        domain=row.mail_sending_domain,
        batch_limit=row.mail_batch_limit,
        person_limit=row.mail_person_limit,
        organization_limit=row.mail_organization_limit,
    )


async def rules_allowed(db: RequestDb) -> bool:
    o = tables.organizations
    statement = select(o.c.mail_rules).where(o.c.id == _organization(db))
    return bool((await db.connection.execute(statement)).scalar_one())


async def allow_rules(db: RequestDb, allowed: bool, *, now: datetime) -> bool:
    """Whether it changed."""
    organization_id, o = _organization(db), tables.organizations
    statement = (
        update(o)
        .where(o.c.id == organization_id, o.c.mail_rules.is_distinct_from(allowed))
        .values(mail_rules=allowed)
        .returning(o.c.id)
    )
    if (await db.connection.execute(statement)).one_or_none() is None:
        return False
    await audit.record(
        db,
        action="organization.mail_rules_changed",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(organization_id),
        details={"allowed": allowed},
    )
    return True


async def change(
    db: RequestDb, setting: MailSendingSetting, *, now: datetime
) -> MailSendingSetting:
    """It holds for the next email of a batch that is leaving. The journal gives the mode and the
    limits, never the domain; nothing changed, nothing written."""
    organization_id, o = _organization(db), tables.organizations
    before = await read(db, lock=True)
    if setting == before:
        return setting
    await db.connection.execute(
        update(o)
        .where(o.c.id == organization_id)
        .values(
            mail_sending=setting.mode,
            mail_sending_domain=setting.domain,
            mail_batch_limit=setting.batch_limit,
            mail_person_limit=setting.person_limit,
            mail_organization_limit=setting.organization_limit,
        )
    )
    await audit.record(
        db,
        action="organization.mail_sending_changed",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(organization_id),
        details={
            "before": before.mode,
            "after": setting.mode,
            "batch_limit": setting.batch_limit,
            "person_limit": setting.person_limit,
            "organization_limit": setting.organization_limit,
        },
    )
    return setting
