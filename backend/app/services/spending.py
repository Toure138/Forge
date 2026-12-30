"""Monthly spending limits: what applies to whom, amounts set aside before a paid call, then settled
at its real cost (spec 013; plan « Compter et réserver »; ADR-0015).

Amounts are whole millionths of a dollar. A month is its first day, in Paris time.

**One order.** The total of the platform comes first: the row of its month is the only lock, taken
by `reserve`, `settle` and `split` before they read anything that decides. The reservations of the
whole platform pass one by one, so two people of an organization never read the same sum. `reserve`
is the LAST step of its transaction: the ones that hold other locks (an analysis, a conversation)
take this one after them, and none does the reverse. No connection is held during the call itself.

**When in doubt, count.** What is never settled (the server stopped, the refund failed) stays
counted, and an account that cannot be read allows nothing: `SpendingUnavailable`, which is not a
limit reached (`SpendingRefused`).
"""

import asyncio
import logging
from collections.abc import Iterator
from contextlib import AbstractAsyncContextManager, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final, Self
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import Column, Row, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.dependencies import Principal
from app.core.aio import whatever_happens
from app.core.authz import Role, spending_limit_for
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm.errors import SpendingError
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.schemas.spending import SpendingLimit
from app.services import audit, organizations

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


def to_micros(dollars: float) -> int:
    """Exact: the decimal digits of the amount, not its binary value."""
    return int(Decimal(str(dollars)) * MICROS_PER_DOLLAR)


def to_dollars(micros: int) -> float:
    return micros / MICROS_PER_DOLLAR


class SpendingRefused(SpendingError):
    """A limit does not leave enough for the call: which one, and when it renews (FR-11).
    `available_micros`: what is left to the person, for their own limit only (FR-17, FR-20)."""

    def __init__(
        self, limit: SpendingLimit, renews_on: date, available_micros: int | None = None
    ) -> None:
        super().__init__(f"spending limit reached: {limit}")
        self.limit = limit
        self.renews_on = renews_on
        self.available_micros = available_micros


class SpendingUnavailable(SpendingError):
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
        return cls(
            organization_micros=to_micros(settings.organization_monthly_cap_usd),
            platform_micros=to_micros(settings.platform_monthly_cap_usd),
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
    """The person: their particular limit (FR-4; 0 is one: free models only), otherwise the one
    of their role. The organization: its own limit or the operator's cap, whichever is lower
    (FR-5)."""
    of_role = {"member": limits.member_micros, "guest": limits.guest_micros}
    return AppliedLimits(
        person_micros=(
            of_role[spending_limit_for(role)] if particular_micros is None else particular_micros
        ),
        organization_micros=min(limits.organization_micros, organization_cap_micros),
    )


def shown_limit(
    role: Role,
    limits: OrganizationLimits,
    *,
    particular_micros: int | None,
    organization_cap_micros: int,
) -> int:
    """The limit told to a person, or about them: theirs, or the operator's cap of an organization
    once it was lowered under it (FR-5), since nobody can go beyond. Neither the limit of the
    organization nor the cap of the platform is told by it (FR-17, FR-20)."""
    applied = applied_limits(
        role,
        limits,
        particular_micros=particular_micros,
        organization_cap_micros=organization_cap_micros,
    )
    return min(applied.person_micros, organization_cap_micros)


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
        await organizations.require_open(db)  # the last net under a paid call (spec 030, FR-5)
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

        await _set_aside(
            db, reservation_id, amount_micros, month=month, expires_at=now + lifetime, now=now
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
class Rest:
    """What a paused run keeps aside: a reservation of its own."""

    reservation_id: UUID
    amount_micros: int


async def split(
    db: RequestDb,
    reservation_id: UUID,
    spent_micros: int,
    *,
    now: datetime,
    lifetime: timedelta,
) -> Rest:
    """Settle a reservation of the current person at its real cost and set its rest aside under a
    new one, for `lifetime`, in the month of the first (spec 018, FR-19). The last step of its
    transaction too.

    No limit is checked: the total does not change, and the lock of the platform is held until the
    end, so nobody can take the rest in between. A reservation unknown or already settled:
    `SpendingUnavailable`, and nothing is written."""
    with _unavailable_on_error():
        known = await _reservation(db, reservation_id)
        if known is None or not await settle(db, reservation_id, spent_micros, now=now):
            raise SpendingUnavailable("this reservation cannot be split")
        rest = Rest(uuid4(), max(0, known.amount_micros - spent_micros))
        await _count_platform(db, known.month, rest.amount_micros, None)
        await _set_aside(
            db,
            rest.reservation_id,
            rest.amount_micros,
            month=known.month,
            expires_at=now + lifetime,
            now=now,
        )
    return rest


# --- the accounts of a run: what a `MeteredModel` asks (`app.core.llm.Account`) ---


@dataclass(frozen=True)
class Opening:
    """The reservation of one call, made in the transaction that opens the run, so that a refusal
    leaves nothing behind. `answer`: kept for the call marked as the answer; otherwise the first
    call takes it."""

    reservation_id: UUID
    amount_micros: int
    answer: bool


async def open_run(
    db: RequestDb, amount_micros: int, *, caps: Caps, now: datetime, answer: bool
) -> Opening:
    """Set the first necessary call of a run aside, as the last step of the transaction that opens
    the run (its new conversation, if any): a refusal undoes both."""
    opening = Opening(uuid4(), amount_micros, answer)
    await reserve(
        db, opening.reservation_id, amount_micros, caps=caps, now=now, lifetime=CALL_LIFETIME
    )
    return opening


class _RunCosts:
    """What the calls of a run count for: their real cost once settled, their whole reservation
    until then."""

    def __init__(self) -> None:
        self._counted: dict[UUID, int] = {}

    @property
    def spent_micros(self) -> int:
        """The total of the run, for the usage log: what its account went up by."""
        return sum(self._counted.values())


class RunAccount(_RunCosts):
    """The ordinary account: each call sets its own cost aside, for `principal` in the
    organization, in a short transaction of its own. No connection is held in between.

    `parallel`: several calls may be under way at once, and a limit reached ends the run (the
    sub-agents of `assistant`). After the first refusal no call is accepted any more, and each one
    is told so only when none is under way: raised at once, it would cut the others, paid in full
    for nothing (FR-12). A refused call is not under way, so two of them never wait for each other,
    and a cancellation ends the wait."""

    def __init__(
        self,
        engine: AsyncEngine,
        principal: Principal,
        organization_id: UUID,
        *,
        caps: Caps,
        clock: Clock,
        opening: Opening | None = None,
        parallel: bool = False,
    ) -> None:
        super().__init__()
        self._engine, self._principal, self._organization_id = engine, principal, organization_id
        self._caps, self._clock = caps, clock
        self._opening = opening  # None as soon as it is used or given back
        if opening is not None:
            self._counted[opening.reservation_id] = opening.amount_micros
        self._parallel = parallel
        self._refused: SpendingRefused | None = None  # with `parallel`: the end of the run
        # The calls that ask for their reservation (an id of their own), then have it (its id).
        self._under_way: set[UUID] = set()
        self._none_under_way = asyncio.Event()

    async def reserve(self, amount_micros: int, *, answer: bool) -> UUID:
        if self._refused is None:
            asking = uuid4()
            self._under_way.add(asking)
            self._none_under_way.clear()
            try:
                reservation_id = await self._set_aside(amount_micros, answer=answer)
                self._under_way.add(reservation_id)
                return reservation_id
            except SpendingRefused as refused:
                if not self._parallel:
                    raise
                self._refused = refused
            finally:
                self._over(asking)
        await self._none_under_way.wait()
        raise self._refused

    def _over(self, call: UUID) -> None:
        self._under_way.discard(call)
        if not self._under_way:
            self._none_under_way.set()

    async def _set_aside(self, amount_micros: int, *, answer: bool) -> UUID:
        """The reservation of one call. A run cancelled meanwhile leaves none behind: what is
        written is written to its end, then given back, since the call does not leave."""
        opening = self._opening
        if opening is not None and (answer or not opening.answer):
            self._opening = None  # before any wait: two calls at the same time never share it
            if amount_micros <= opening.amount_micros:
                return opening.reservation_id
            await whatever_happens(self.settle(opening.reservation_id, 0))
        reservation_id = uuid4()
        failure: SpendingError | None = None

        async def write() -> None:
            nonlocal failure
            try:
                with _unavailable_on_error():
                    async with self._transaction() as db:
                        await reserve(
                            db,
                            reservation_id,
                            amount_micros,
                            caps=self._caps,
                            now=self._clock.now(),
                            lifetime=CALL_LIFETIME,
                        )
            except SpendingError as error:
                failure = error  # raised below, if the run is still there to read it
            else:
                self._counted[reservation_id] = amount_micros

        try:
            await whatever_happens(write())
        except asyncio.CancelledError:
            if reservation_id in self._counted:
                await whatever_happens(self.settle(reservation_id, 0))
            raise
        if failure is not None:
            raise failure
        return reservation_id

    async def settle(self, reservation_id: UUID, spent_micros: int | None) -> None:
        """Never raises: the answer is there. What cannot be written stays counted in full."""
        spent = self._counted[reservation_id] if spent_micros is None else spent_micros
        try:
            with _unavailable_on_error():
                async with self._transaction() as db:
                    await settle(db, reservation_id, spent, now=self._clock.now())
        except Exception:
            _not_settled(self._organization_id, self._principal.user_id, reservation_id)
        else:
            self._counted[reservation_id] = spent
        finally:
            self._over(reservation_id)

    async def close(self) -> None:
        """The end of the run, whatever it was: an opening that paid for nothing is given back."""
        opening, self._opening = self._opening, None
        if opening is not None:
            await self.settle(opening.reservation_id, 0)

    def _transaction(self) -> AbstractAsyncContextManager[RequestDb]:
        return organization_transaction(self._engine, self._principal, self._organization_id)


class PrepaidAccount(_RunCosts):
    """The account of an analysis (FR-14): one reservation, made when it was approved, pays for all
    its calls. The database is written once, by `close`."""

    def __init__(self, reservation_id: UUID, amount_micros: int) -> None:
        super().__init__()
        self._reservation_id, self._amount_micros = reservation_id, amount_micros
        self._closed = False

    async def reserve(self, amount_micros: int, *, answer: bool) -> UUID:
        if self._closed or self.spent_micros + amount_micros > self._amount_micros:
            raise SpendingUnavailable("the reservation of the run cannot cover the call")
        call_id = uuid4()
        self._counted[call_id] = amount_micros
        return call_id

    async def settle(self, reservation_id: UUID, spent_micros: int | None) -> None:
        if spent_micros is not None:
            self._counted[reservation_id] = spent_micros

    async def close(self, db: RequestDb, *, now: datetime) -> None:
        """Give the rest back, as the last step of the transaction that ends the run. No call
        passes after it; a second `close` changes nothing. `SpendingUnavailable`: nothing is given
        back, so all of it counts, here too; what `db` did since its last savepoint is to be
        undone."""
        self._closed = True
        try:
            await settle(db, self._reservation_id, self.spent_micros, now=now)
        except SpendingUnavailable:
            self._counted = {self._reservation_id: self._amount_micros}
            _not_settled(db.organization_id, db.user_id, self._reservation_id)
            raise


# --- changing a limit (FR-2, FR-5): it applies to the next paid call ---


def require_under_cap(caps: Caps, *limits_micros: int) -> None:
    """FR-5: no limit goes beyond the operator's cap of an organization."""
    if any(micros > caps.organization_micros for micros in limits_micros):
        raise ApiError(
            422,
            "limit_above_platform_cap",
            "This limit is above the maximum set by the platform.",
        )


async def set_limits(
    db: RequestDb, limits: OrganizationLimits, *, caps: Caps, now: datetime
) -> None:
    """Replace the three limits of the active organization; `spending.limits_updated` names the
    ones that changed, before and after. Nothing changed: nothing written."""
    organization_id, _ = _owner(db)
    require_under_cap(caps, limits.organization_micros, limits.member_micros, limits.guest_micros)
    o = tables.organizations
    # The row is held until the entry is written: two changes at the same time are logged in the
    # order in which they apply. Without its key: nobody's reservation waits for it.
    current = _organization_limits(
        (
            await db.connection.execute(
                select(*_limit_columns())
                .where(o.c.id == organization_id)
                .with_for_update(key_share=True)
            )
        ).one()
    )
    details: dict[str, int] = {}
    for name in ("organization", "member", "guest"):
        before, after = getattr(current, f"{name}_micros"), getattr(limits, f"{name}_micros")
        if before != after:
            details[f"from_{name}_limit_micros"] = before
            details[f"to_{name}_limit_micros"] = after
    if not details:
        return
    await db.connection.execute(
        update(o)
        .where(o.c.id == organization_id)
        .values(
            organization_limit_micros=limits.organization_micros,
            member_limit_micros=limits.member_micros,
            guest_limit_micros=limits.guest_micros,
        )
    )
    await audit.record(
        db,
        action="spending.limits_updated",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(organization_id),
        details=details,
    )


# --- what is shown (FR-17, FR-18): the database lets the whole organization be read, for its sum;
# who sees what is decided here and by the permissions of the routes ---


@dataclass(frozen=True)
class MyAccount:
    """The account of one person in the organization, this month."""

    used_micros: int  # what is set aside included
    reserved_micros: int
    limit_micros: int
    renews_on: date

    @property
    def spent_micros(self) -> int:
        return self.used_micros - self.reserved_micros

    @property
    def remaining_micros(self) -> int:
        """Never negative: a limit may be lowered under what is spent."""
        return max(0, self.limit_micros - self.used_micros)


async def my_account(db: RequestDb, *, caps: Caps, now: datetime) -> MyAccount:
    """The account of the current person, and nothing of anyone else. A reservation past its time
    is money spent: the call it paid for never told its cost (FR-15)."""
    organization_id, user_id = _owner(db)
    month = spending_month(now)
    role, limits, particular = await _settings_of(db)
    a, r = _accounts, _reservations
    # One statement: a call that ends between two of them would be counted twice, or not at all.
    row = (
        await db.connection.execute(
            select(
                select(func.coalesce(func.sum(a.c.used_micros), 0))
                .where(a.c.organization_id == organization_id)
                .where(a.c.user_id == user_id)
                .where(a.c.month == month)
                .scalar_subquery()
                .label("used"),
                select(func.coalesce(func.sum(r.c.amount_micros), 0))
                .where(r.c.organization_id == organization_id)
                .where(r.c.user_id == user_id)
                .where(r.c.month == month)
                .where(r.c.settled_at.is_(None))
                .where(r.c.expires_at > now)
                .scalar_subquery()
                .label("reserved"),
            )
        )
    ).one()
    return MyAccount(
        used_micros=int(row.used),
        reserved_micros=int(row.reserved),
        limit_micros=shown_limit(
            role,
            limits,
            particular_micros=particular,
            organization_cap_micros=caps.organization_micros,
        ),
        renews_on=renewal_date(month),
    )


@dataclass(frozen=True)
class PersonUse:
    """What a member used in a month, what is set aside included."""

    user_id: UUID
    name: str
    role: Role
    used_micros: int
    limit_micros: int
    particular: bool


@dataclass(frozen=True)
class MonthUse:
    month: date
    people: list[PersonUse]  # by name, those who spent nothing included
    departed_micros: int  # the people who left, together

    @property
    def total_micros(self) -> int:
        return sum(person.used_micros for person in self.people) + self.departed_micros


@dataclass(frozen=True)
class Overview:
    limits: OrganizationLimits
    current: MonthUse
    previous: MonthUse


async def overview(db: RequestDb, *, caps: Caps, now: datetime) -> Overview:
    """The active organization, this month and the one before: its members, then the others on one
    line. Amounts only: no conversation, agent, base nor document (FR-18)."""
    organization_id, _ = _owner(db)
    current = spending_month(now)
    previous = (current - timedelta(days=1)).replace(day=1)
    o, m, u = tables.organizations, tables.memberships, tables.users
    limits = _organization_limits(
        (
            await db.connection.execute(select(*_limit_columns()).where(o.c.id == organization_id))
        ).one()
    )
    members = (
        await db.connection.execute(
            select(m.c.user_id, u.c.name, m.c.role, m.c.spending_limit_micros)
            .join(u, u.c.id == m.c.user_id)
            .where(m.c.organization_id == organization_id)
            .order_by(u.c.name, m.c.user_id)
        )
    ).all()
    used: dict[date, dict[UUID, int]] = {current: {}, previous: {}}
    for row in await db.connection.execute(
        select(_accounts.c.month, _accounts.c.user_id, _accounts.c.used_micros)
        .where(_accounts.c.organization_id == organization_id)
        .where(_accounts.c.month.in_(list(used)))
    ):
        used[row.month][row.user_id] = row.used_micros

    def of(month: date) -> MonthUse:
        others = dict(used[month])
        people = [
            PersonUse(
                user_id=row.user_id,
                name=row.name,
                role=Role(row.role),
                used_micros=others.pop(row.user_id, 0),
                limit_micros=shown_limit(
                    Role(row.role),
                    limits,
                    particular_micros=row.spending_limit_micros,
                    organization_cap_micros=caps.organization_micros,
                ),
                particular=row.spending_limit_micros is not None,
            )
            for row in members
        ]
        return MonthUse(month, people, departed_micros=sum(others.values()))

    return Overview(limits, of(current), of(previous))


def _not_settled(organization_id: UUID | None, user_id: UUID | None, reservation_id: UUID) -> None:
    logger.error(
        "spending_not_settled organization_id=%s user_id=%s reservation_id=%s",
        organization_id,
        user_id,
        reservation_id,
    )


async def counted_micros(db: RequestDb, reservation_id: UUID) -> int | None:
    """What a reservation of the current person counts for: its real cost once settled, the whole
    of it until then. None: there is none."""
    with _unavailable_on_error():
        known = await _reservation(db, reservation_id)
    if known is None:
        return None
    return known.amount_micros if known.spent_micros is None else known.spent_micros


@dataclass(frozen=True)
class _Reservation:
    month: date
    amount_micros: int
    spent_micros: int | None  # None: not settled

    @property
    def settled(self) -> bool:
        return self.spent_micros is not None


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


async def _set_aside(
    db: RequestDb,
    reservation_id: UUID,
    amount_micros: int,
    *,
    month: date,
    expires_at: datetime,
    now: datetime,
) -> None:
    """Write a reservation of the current person and count it in their account. The total of the
    platform already counts it, in the same transaction."""
    organization_id, user_id = _owner(db)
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
            expires_at=expires_at,
        )
    )


async def _count_platform(
    db: RequestDb, month: date, delta_micros: int, cap_micros: int | None
) -> bool:
    counted = await db.connection.execute(
        _COUNT_PLATFORM, {"month": month, "delta": delta_micros, "cap": cap_micros}
    )
    return bool(counted.scalar_one())


async def limit_waits(db: RequestDb) -> None:
    """From here to the end of the transaction, a lock is waited for a few seconds at most: before
    a function of the database that takes the turn of the platform by itself."""
    await db.connection.execute(
        text("SELECT set_config('lock_timeout', :timeout, true)"),
        {"timeout": f"{LOCK_TIMEOUT_MS}ms"},
    )


async def _lock_platform(db: RequestDb, month: date) -> None:
    """Take the turn of this transaction for `month`; what is read next is up to date."""
    await limit_waits(db)
    await _count_platform(db, month, 0, None)


async def _settings_of(db: RequestDb) -> tuple[Role, OrganizationLimits, int | None]:
    """The role of the current person, the limits of the organization and their particular limit,
    as they are now (FR-2). They may have left since the last call: no account then."""
    organization_id, user_id = _owner(db)
    m, o = tables.memberships, tables.organizations
    row = (
        await db.connection.execute(
            select(
                m.c.role,
                m.c.spending_limit_micros,
                *_limit_columns(),
            )
            .join(o, o.c.id == m.c.organization_id)
            .where(m.c.organization_id == organization_id)
            .where(m.c.user_id == user_id)
        )
    ).one_or_none()
    if row is None:
        raise SpendingUnavailable("no membership in the organization")
    return Role(row.role), _organization_limits(row), row.spending_limit_micros


def _limit_columns() -> tuple[Column[Any], ...]:
    o = tables.organizations
    return o.c.organization_limit_micros, o.c.member_limit_micros, o.c.guest_limit_micros


def _organization_limits(row: Row[Any]) -> OrganizationLimits:
    return OrganizationLimits(
        organization_micros=row.organization_limit_micros,
        member_micros=row.member_limit_micros,
        guest_micros=row.guest_limit_micros,
    )


async def _reservation(db: RequestDb, reservation_id: UUID) -> _Reservation | None:
    organization_id, user_id = _owner(db)
    r = _reservations
    row = (
        await db.connection.execute(
            select(r.c.month, r.c.amount_micros, r.c.spent_micros)
            .where(r.c.organization_id == organization_id)
            .where(r.c.user_id == user_id)
            .where(r.c.id == reservation_id)
        )
    ).one_or_none()
    return None if row is None else _Reservation(row[0], row[1], row[2])
