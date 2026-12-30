"""What an organization allows of the web (spec 037, FR-14, FR-15, FR-18), on its own row."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update

from app.core.authz import permissions_now
from app.db import tables
from app.db.context import RequestDb
from app.schemas.web import WebSetting
from app.services import audit
from app.web.session import WebRules


def _organization(db: RequestDb) -> UUID:
    if db.organization_id is None:
        raise RuntimeError("the web needs the active organization (set_organization)")
    return db.organization_id


async def read(db: RequestDb, *, lock: bool = False) -> WebSetting:
    o = tables.organizations
    statement = select(o.c.web_enabled, o.c.web_only_listed, o.c.web_sites).where(
        o.c.id == _organization(db)
    )
    row = (await db.connection.execute(statement.with_for_update() if lock else statement)).one()
    return WebSetting(
        enabled=row.web_enabled, only_listed=row.web_only_listed, sites=sorted(row.web_sites)
    )


async def rules_now(db: RequestDb, user_id: UUID) -> WebRules:
    """For one person, just before something leaves: their permission and the setting."""
    if "web:use" not in await permissions_now(db, _organization(db), user_id):
        return WebRules(False)
    setting = await read(db)
    return WebRules(setting.enabled, setting.only_listed, frozenset(setting.sites))


async def change(db: RequestDb, setting: WebSetting, *, now: datetime) -> WebSetting:
    """It holds for the next call of a Mission at work. The journal says how many sites were added
    and removed, never which ones; nothing changed, nothing written."""
    organization_id, o = _organization(db), tables.organizations
    before = await read(db, lock=True)
    sites: Sequence[str] = sorted(set(setting.sites))
    after = setting.model_copy(update={"sites": sites})
    if after == before:
        return after
    await db.connection.execute(
        update(o)
        .where(o.c.id == organization_id)
        .values(web_enabled=after.enabled, web_only_listed=after.only_listed, web_sites=sites)
    )
    await audit.record(
        db,
        action="organization.web_changed",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(organization_id),
        details={
            "enabled": after.enabled,
            "only_listed": after.only_listed,
            "added": len(set(sites) - set(before.sites)),
            "removed": len(set(before.sites) - set(sites)),
        },
    )
    return after
