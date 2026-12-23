"""Monthly spending limits: what applies to whom, amounts set aside before a paid call, then settled
at its real cost (spec 013; plan « Compter et réserver »; ADR-0015).

Amounts are whole millionths of a dollar. A month is its first day, in Paris time.

**One order.** The total of the platform comes first: the row of its month is the only lock, taken
by `reserve` and `settle` before they read anything that decides. The reservations of the whole
platform pass one by one, so two people of an organization never read the same sum. `reserve` is
the LAST step of its transaction: the ones that hold other locks (an analysis, a conversation) take
this one after them, and none does the reverse. No connection is held during the call itself.

**When in doubt, count.** What is never settled (the server stopped, the refund failed) stays
counted, and an account that cannot be read allows nothing: `SpendingUnavailable`, which is not a
limit reached (`SpendingRefused`).
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Final, Self
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.exc import SQLAlchemyError

from app.core.authz import Role, spending_limit_for
from app.core.config import Settings
from app.db import tables
from app.db.context import RequestDb
from app.schemas.spending import SpendingLimit

logger = logging.getLogger("forge.agents")

SPENDING_ZONE: Final = ZoneInfo("Europe/Paris")
LOCK_TIMEOUT_MS: int = 5_000
# Past it, a reservation that was not settled is shown as spent. It never stops counting.
CALL_LIFETIME: Final = timedelta(minutes=10)
LAUNCH_LIFETIME: Final = timedelta(minutes=36)
MICROS_PER_DOLLAR: Final = 1_000_000

_accounts = tables.person_spending
_reservations = tables.spending_reservations
# SECURITY DEFINER (migration 0012): true or false, never an amount. A null cap: no limit, to take
# the lock or to correct a total.
_COUNT_PLATFORM = text("SELECT app_count_platform_spending(:month, :delta, :cap)")


class SpendingRefused(Exception):
    """A limit does not leave enough for the call: which one, and when it renews (FR-11).
    `available_micros`: what is left to the person, for her own limit only (FR-17, FR-20)."""

    def __init__(
        self, limit: SpendingLimit, renews_on: date, available_micros: int | None = None
    ) -> None:
        super().__init__(f"spending limit reached: {limit}")
        self.limit = limit
        self.renews_on = renews_on
        self.available_micros = available_micros


class SpendingUnavailable(Exception):
    """The account cannot be read or cannot cover the call: the call must not take place."""


@dataclass(frozen=True)
class OrganizationLimits:
    """The three limits that its Owners and Admins set (FR-1): in all, each Member, each Guest."""

    organization_micros: int
    member_micros: int
    guest_micros: int


@dataclass(frozen=True)
class Caps:
    """What the operator allows (FR-5): each organization, then the whole platform."""

    organization_micros: int
    platform_micros: int

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        def micros(dollars: float) -> int:
            return int(Decimal(str(dollars)) * MICROS_PER_DOLLAR)

        return cls(
            organization_micros=micros(settings.organization_monthly_cap_usd),
            platform_micros=micros(settings.platform_monthly_cap_usd),
        )


@dataclass(frozen=True)
class AppliedLimits:
    """The limits of one person in one organization, all settings considered."""

    person_micros: int
    organization_micros: int


def applied_limits(
    role: Role,
    limits: OrganizationLimits,
    *,
    particular_micros: int | None,
    organization_cap_micros: int,
) -> AppliedLimits:
    """The person: her particular limit (FR-4; 0 is one: free models only), otherwise the one of
    her role. The organization: its own limit or the operator's cap, whichever is lower (FR-5)."""
    of_role = {"member": limits.member_micros, "guest": limits.guest_micros}
    return AppliedLimits(
        person_micros=(
            of_role[spending_limit_for(role)] if particular_micros is None else particular_micros
        ),
        organization_micros=min(limits.organization_micros, organization_cap_micros),
    )


def spending_month(now: datetime) -> date:
    """The month in which a call reserved at `now` counts (FR-16)."""
    return now.astimezone(SPENDING_ZONE).date().replace(day=1)


def renewal_date(month: date) -> date:
    """The first day of the month after `month`."""
    return (month + timedelta(days=31)).replace(day=1)


async def reserve(
    db: RequestDb,
    reservation_id: UUID,
    amount_micros: int,
    *,
    caps: Caps,
    now: datetime,
    lifetime: timedelta,
) -> None:
    """Set `amount_micros` aside for the current person in the active organization, or raise. The
    last step of the caller's transaction, which must end right after it.

    Every limit is checked; the first one reached is named, in the order person, organization,
    platform. The same `reservation_id` counts once; it covers nothing more than its amount, and
    nothing at all once settled."""
    organization_id, user_id = _owner(db)
    if amount_micros < 0:
        raise ValueError("a reservation cannot be negative")
    month = spending_month(now)
    with _unavailable_on_error():
        await _lock_platform(db, month)
        role, limits, particular = await _settings_of(db)
        known = await _reservation(db, reservation_id)
        if known is not None:
            if known.settled or known.amount_micros < amount_micros:
                raise SpendingUnavailable("this reservation cannot cover the call")
            return

        used = (
            await db.connection.execute(
                select(
                    func.sum(_accounts.c.used_micros)
                    .filter(_accounts.c.user_id == user_id)
                    .label("person"),
                    func.sum(_accounts.c.used_micros).label("organization"),
                )
                .where(_accounts.c.organization_id == organization_id)
                .where(_accounts.c.month == month)
            )
        ).one()
        used_by_person = int(used.person or 0)
        applied = applied_limits(
            role,
            limits,
            particular_micros=particular,
            organization_cap_micros=caps.organization_micros,
        )
        renews_on = renewal_date(month)
        if used_by_person + amount_micros > applied.person_micros:
            available = max(0, applied.person_micros - used_by_person)
            raise SpendingRefused("person", renews_on, available)
        if int(used.organization or 0) + amount_micros > applied.organization_micros:
            raise SpendingRefused("organization", renews_on)
        if not await _count_platform(db, month, amount_micros, caps.platform_micros):
            raise SpendingRefused("platform", renews_on)

        await db.connection.execute(
            upsert(_accounts)
            .values(
                organization_id=organization_id,
                user_id=user_id,
                month=month,
                used_micros=amount_micros,
            )
            .on_conflict_do_update(
                index_elements=[
                    _accounts.c.organization_id,
                    _accounts.c.user_id,
                    _accounts.c.month,
                ],
                set_={"used_micros": _accounts.c.used_micros + amount_micros},
            )
        )
        await db.connection.execute(
            insert(_reservations).values(
                id=reservation_id,
                organization_id=organization_id,
                user_id=user_id,
                month=month,
                amount_micros=amount_micros,
                created_at=now,
                expires_at=now + lifetime,
            )
        )


async def settle(db: RequestDb, reservation_id: UUID, spent_micros: int, *, now: datetime) -> bool:
    """Replace a reservation of the current person by its real cost, in the month it was reserved
    in (FR-16). Once: False if it was settled already, and nothing changes. The last step of its
    transaction too. A cost above the reservation is counted in full, and logged."""
    organization_id, user_id = _owner(db)
    with _unavailable_on_error():
        known = await _reservation(db, reservation_id)
        if known is None:
            raise SpendingUnavailable("unknown reservation")
        await _lock_platform(db, known.month)
        settled = await db.connection.execute(
            update(_reservations)
            .where(_reservations.c.organization_id == organization_id)
            .where(_reservations.c.user_id == user_id)
            .where(_reservations.c.id == reservation_id)
            .where(_reservations.c.settled_at.is_(None))
            .values(spent_micros=spent_micros, settled_at=now)
        )
        if settled.rowcount == 0:
            return False
        difference = spent_micros - known.amount_micros
        await _count_platform(db, known.month, difference, None)
        await db.connection.execute(
            update(_accounts)
            .where(_accounts.c.organization_id == organization_id)
            .where(_accounts.c.user_id == user_id)
            .where(_accounts.c.month == known.month)
            .values(used_micros=_accounts.c.used_micros + difference)
        )
    if difference > 0:
        logger.error(
            "spending_above_reservation organization_id=%s user_id=%s reservation_id=%s"
            " reserved_micros=%s spent_micros=%s",
            organization_id,
            user_id,
            reservation_id,
            known.amount_micros,
            spent_micros,
        )
    return True


@dataclass(frozen=True)
class _Reservation:
    month: date
    amount_micros: int
    settled: bool


def _owner(db: RequestDb) -> tuple[UUID, UUID]:
    if db.organization_id is None or db.user_id is None:
        raise RuntimeError("spending needs the current user and organization")
    return db.organization_id, db.user_id


@contextmanager
def _unavailable_on_error() -> Iterator[None]:
    """A database that fails, that no longer answers or whose lock takes too long: no account."""
    try:
        yield
    except (SQLAlchemyError, OSError) as exc:
        raise SpendingUnavailable("the spending account is unavailable") from exc


async def _count_platform(
    db: RequestDb, month: date, delta_micros: int, cap_micros: int | None
) -> bool:
    counted = await db.connection.execute(
        _COUNT_PLATFORM, {"month": month, "delta": delta_micros, "cap": cap_micros}
    )
    return bool(counted.scalar_one())


async def _lock_platform(db: RequestDb, month: date) -> None:
    """Take the turn of this transaction for `month`; what is read next is up to date."""
    await db.connection.execute(
        text("SELECT set_config('lock_timeout', :timeout, true)"),
        {"timeout": f"{LOCK_TIMEOUT_MS}ms"},
    )
    await _count_platform(db, month, 0, None)


async def _settings_of(db: RequestDb) -> tuple[Role, OrganizationLimits, int | None]:
    """The role of the current person, the limits of the organization and her particular limit, as
    they are now (FR-2). She may have left since the last call: no account then."""
    organization_id, user_id = _owner(db)
    m, o = tables.memberships, tables.organizations
    row = (
        await db.connection.execute(
            select(
                m.c.role,
                m.c.spending_limit_micros,
                o.c.organization_limit_micros,
                o.c.member_limit_micros,
                o.c.guest_limit_micros,
            )
            .join(o, o.c.id == m.c.organization_id)
            .where(m.c.organization_id == organization_id)
            .where(m.c.user_id == user_id)
        )
    ).one_or_none()
    if row is None:
        raise SpendingUnavailable("no membership in the organization")
    limits = OrganizationLimits(
        organization_micros=row.organization_limit_micros,
        member_micros=row.member_limit_micros,
        guest_micros=row.guest_limit_micros,
    )
    return Role(row.role), limits, row.spending_limit_micros


async def _reservation(db: RequestDb, reservation_id: UUID) -> _Reservation | None:
    organization_id, user_id = _owner(db)
    r = _reservations
    row = (
        await db.connection.execute(
            select(r.c.month, r.c.amount_micros, r.c.settled_at)
            .where(r.c.organization_id == organization_id)
            .where(r.c.user_id == user_id)
            .where(r.c.id == reservation_id)
        )
    ).one_or_none()
    return None if row is None else _Reservation(row[0], row[1], row[2] is not None)
