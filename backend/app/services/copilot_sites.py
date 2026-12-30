"""The sites whose pages the copilot refuses (spec 042, FR-8, FR-21): the list of Forge and that of
the organization. The extension gets both and refuses before it reads anything; Forge refuses again.
And the only ones where it may act (spec 043, FR-1), each for itself.

The list of Forge is a start, never complete: the gesture of the person and what they see before it
leaves are the real protection.
"""

from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Final

from sqlalchemy import Table, delete, insert, select, update

from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb
from app.schemas.copilot import CopilotActionsSetting
from app.services import audit

STARTING_SITES: Final[tuple[str, ...]] = (
    # Banks and payments.
    *("bankofamerica.com", "barclays.co.uk", "belfius.be", "bnpparibas", "bnpparibas.com"),
    *("boursobank.com", "banquepopulaire.fr", "bank-of-africa.net", "caisse-epargne.fr"),
    *("capitalone.com", "chase.com", "cic.fr", "citi.com", "credit-agricole.fr"),
    *("creditmutuel.fr", "desjardins.com", "ecobank.com", "fortuneo.fr", "hellobank.fr"),
    *("hsbc.co.uk", "hsbc.com", "ing.com", "kbc.be", "labanquepostale.fr", "lcl.fr"),
    *("lloydsbank.com", "monabanq.com", "n26.com", "natwest.com", "orabank.net", "paypal.com"),
    *("postfinance.ch", "qonto.com", "rbcroyalbank.com", "revolut.com", "santander.com"),
    *("societegenerale.fr", "dashboard.stripe.com", "ubs.com", "wellsfargo.com", "wise.com"),
    # Health.
    *("ameli.fr", "doctolib.com", "doctolib.de", "doctolib.fr", "monespacesante.fr"),
    *("mychart.com", "mychart.org", "nhs.uk"),
    # Vaults of passwords, sign-in pages, taxes.
    *("1password.com", "1password.eu", "bitwarden.com", "bitwarden.eu", "dashlane.com"),
    *("keepersecurity.com", "lastpass.com", "nordpass.com", "pass.proton.me"),
    *("passwords.google.com", "accounts.google.com", "myaccount.google.com"),
    *("account.microsoft.com", "login.microsoftonline.com", "impots.gouv.fr"),
)


def is_forbidden(site: str, sites: Collection[str]) -> bool:
    """Whether `site`, a host with or without its port, is one of `sites` or a sub-domain of one.
    Compared by whole labels: `mabanque.fr.example.com` is not in `mabanque.fr`."""
    host = site.lower().rpartition(":")[0] if ":" in site else site.lower()
    labels = host.rstrip(".").split(".")
    return any(".".join(labels[at:]) in sites for at in range(len(labels)))


def _organization(db: RequestDb) -> object:
    if db.organization_id is None:
        raise RuntimeError("the sites need the active organization (set_organization)")
    return db.organization_id


async def of_organization(db: RequestDb) -> list[str]:
    s = tables.copilot_forbidden_sites
    statement = select(s.c.site).where(s.c.organization_id == _organization(db)).order_by(s.c.site)
    return list((await db.connection.execute(statement)).scalars())


async def all_forbidden(db: RequestDb) -> list[str]:
    return sorted({*STARTING_SITES, *await of_organization(db)})


async def _replace(db: RequestDb, table: Table, sites: Collection[str]) -> tuple[int, int]:
    """The whole list, the organization locked by the caller; how many were added and removed."""
    organization_id = _organization(db)
    listed = select(table.c.site).where(table.c.organization_id == organization_id)
    before, after = set((await db.connection.execute(listed)).scalars()), set(sites)
    if before - after:
        await db.connection.execute(
            delete(table).where(
                table.c.organization_id == organization_id, table.c.site.in_(before - after)
            )
        )
    if after - before:
        await db.connection.execute(
            insert(table),
            [{"organization_id": organization_id, "site": site} for site in sorted(after - before)],
        )
    return len(after - before), len(before - after)


async def replace(db: RequestDb, sites: Sequence[str], *, now: datetime) -> list[str]:
    """The whole list of the organization. The audit says how many were added and removed, never
    which ones."""
    organization_id = _organization(db)
    o = tables.organizations
    # Two changes at once: one after the other.
    await db.connection.execute(select(o.c.id).where(o.c.id == organization_id).with_for_update())
    added, removed = await _replace(db, tables.copilot_forbidden_sites, sites)
    if added or removed:
        await audit.record(
            db,
            action="organization.copilot_sites_changed",
            outcome="success",
            now=now,
            target_type="organization",
            target_id=str(organization_id),
            details={"added": added, "removed": removed},
        )
    return sorted(set(sites))


# --- acting on a page (spec 043) ---


async def actions_setting(db: RequestDb) -> CopilotActionsSetting:
    organization_id = _organization(db)
    o, s = tables.organizations, tables.copilot_action_sites
    enabled = await db.connection.execute(select(o.c.copilot_acts).where(o.c.id == organization_id))
    sites = await db.connection.execute(
        select(s.c.site).where(s.c.organization_id == organization_id).order_by(s.c.site)
    )
    return CopilotActionsSetting(enabled=enabled.scalar_one(), sites=list(sites.scalars()))


def may_act_on(site: str, setting: CopilotActionsSetting) -> bool:
    """`site` as the browser says it, with its port: one of the list, exactly, but for `www.`."""
    return setting.enabled and site.lower().removeprefix("www.") in setting.sites


async def refusal_to_act(db: RequestDb, site: str) -> ApiError | None:
    """What the organization does not allow, now, on `site` (spec 043, FR-1, FR-2), the copilot
    itself being open."""
    setting = await actions_setting(db)
    if not setting.enabled:
        return ApiError(403, "copilot_actions_off", "Acting on a page is off here.")
    if is_forbidden(site, await all_forbidden(db)):
        return ApiError(403, "copilot_site_forbidden", "This site is forbidden to the copilot.")
    if not may_act_on(site, setting):
        return ApiError(403, "copilot_site_not_listed", "The copilot may not act on this site.")
    return None


async def change_actions(
    db: RequestDb, setting: CopilotActionsSetting, *, now: datetime
) -> CopilotActionsSetting:
    organization_id = _organization(db)
    o = tables.organizations
    before = (
        await db.connection.execute(
            select(o.c.copilot_acts).where(o.c.id == organization_id).with_for_update()
        )
    ).scalar_one()
    added, removed = await _replace(db, tables.copilot_action_sites, setting.sites)
    if before != setting.enabled:
        await db.connection.execute(
            update(o).where(o.c.id == organization_id).values(copilot_acts=setting.enabled)
        )
    if before != setting.enabled or added or removed:
        await audit.record(
            db,
            action="organization.copilot_actions_changed",
            outcome="success",
            now=now,
            target_type="organization",
            target_id=str(organization_id),
            details={
                "before": before,
                "after": setting.enabled,
                "added": added,
                "removed": removed,
            },
        )
    return await actions_setting(db)
