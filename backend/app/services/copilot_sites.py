"""The sites whose pages the copilot refuses (spec 042, FR-8, FR-21): the list of Forge and that of
the organization. The extension gets both and refuses before it reads anything; Forge refuses again.

The list of Forge is a start, never complete: the gesture of the person and what they see before it
leaves are the real protection.
"""

from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Final

from sqlalchemy import delete, insert, select

from app.db import tables
from app.db.context import RequestDb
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


async def replace(db: RequestDb, sites: Sequence[str], *, now: datetime) -> list[str]:
    """The whole list of the organization. The audit says how many were added and removed, never
    which ones."""
    organization_id = _organization(db)
    o, s = tables.organizations, tables.copilot_forbidden_sites
    # Two changes at once: one after the other.
    await db.connection.execute(select(o.c.id).where(o.c.id == organization_id).with_for_update())
    before, after = set(await of_organization(db)), set(sites)
    if before == after:
        return sorted(after)
    if before - after:
        await db.connection.execute(
            delete(s).where(s.c.organization_id == organization_id, s.c.site.in_(before - after))
        )
    if after - before:
        await db.connection.execute(
            insert(s),
            [{"organization_id": organization_id, "site": site} for site in sorted(after - before)],
        )
    await audit.record(
        db,
        action="organization.copilot_sites_changed",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(organization_id),
        details={"added": len(after - before), "removed": len(before - after)},
    )
    return sorted(after)
