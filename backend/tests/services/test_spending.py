"""Monthly spending limits (spec 013, T003 and T004; plan « Compter et réserver »; ADR-0015).

The service is called as an agent will call it: `reserve` last in a transaction, `settle` in
another one. Where the order of two transactions matters, a third one holds the lock of the
platform until all of them wait for it: nothing depends on their speed.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Coroutine, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psycopg
import pytest
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.authz import Role
from app.db import tables
from app.db.context import organization_transaction
from app.services import analyses, spending
from tests.conftest import connect_test_database, create_test_engine, settings_for_tests
from tests.db.conftest import set_context
from tests.factories import Person, World
from tests.fakes.catalog import TEST_CATALOG
from tests.services.test_analyses import Desk
from tests.services.test_drive_access import principal_of

DOLLAR = 1_000_000
LIMITS = spending.OrganizationLimits(
    organization_micros=50 * DOLLAR, member_micros=10 * DOLLAR, guest_micros=2 * DOLLAR
)
CAP = 100 * DOLLAR


@pytest.mark.parametrize(
    ("role", "particular", "person"),
    [
        (Role.MEMBER, None, 10 * DOLLAR),
        (Role.GUEST, None, 2 * DOLLAR),
        (Role.OWNER, None, 10 * DOLLAR),
        (Role.ADMIN, None, 10 * DOLLAR),
        (Role.MEMBER, 30 * DOLLAR, 30 * DOLLAR),
        (Role.GUEST, 1 * DOLLAR, 1 * DOLLAR),
        (Role.MEMBER, 0, 0),
    ],
)
def test_applied_limit(role: Role, particular: int | None, person: int) -> None:
    """AC-3, AC-14 (FR-1, FR-4, FR-5): the particular limit of a person, 0 included, before the one
    of her role; the lowest of the limit of the organization and of the operator's cap."""
    applied = spending.applied_limits(
        role, LIMITS, particular_micros=particular, organization_cap_micros=CAP
    )
    assert applied == spending.AppliedLimits(person_micros=person, organization_micros=50 * DOLLAR)

    lowered = spending.applied_limits(
        role, LIMITS, particular_micros=particular, organization_cap_micros=20 * DOLLAR
    )
    assert lowered.organization_micros == 20 * DOLLAR


def test_caps_come_from_the_settings() -> None:
    """FR-5: dollars of the operator, exact in millionths."""
    settings = settings_for_tests(organization_monthly_cap_usd=0.29, platform_monthly_cap_usd=200)
    assert spending.Caps.from_settings(settings) == spending.Caps(
        organization_micros=290_000, platform_micros=200 * DOLLAR
    )


# --- T004: reserve, then settle ---

CALL = 1_000  # the maximum cost of a call
ROOM = 1_500  # a budget for one call only
UNREACHED = spending.Caps(organization_micros=10**12, platform_micros=10**12)


class Accounts:
    """The accounts of the world, each step in its own transaction."""

    def __init__(self, world: World, engine: AsyncEngine, owner: psycopg.Connection) -> None:
        self.world, self.engine, self.owner = world, engine, owner
        self.caps = UNREACHED

    async def reserve(
        self,
        person: Person,
        amount: int = CALL,
        *,
        org: uuid.UUID | None = None,
        reservation: uuid.UUID | None = None,
        lifetime: timedelta = spending.CALL_LIFETIME,
    ) -> uuid.UUID:
        reservation = reservation or uuid.uuid4()
        async with organization_transaction(
            self.engine, principal_of(person), org or self.world.acme
        ) as db:
            await spending.reserve(
                db, reservation, amount, caps=self.caps, now=self.world.now, lifetime=lifetime
            )
        return reservation

    async def settle(
        self, person: Person, reservation: uuid.UUID, spent: int, *, org: uuid.UUID | None = None
    ) -> bool:
        async with organization_transaction(
            self.engine, principal_of(person), org or self.world.acme
        ) as db:
            return await spending.settle(db, reservation, spent, now=self.world.now)

    def used(self, person: Person, month: date | None = None) -> int:
        return self.world.spending(self.world.acme, month).get(person.id, 0)

    def reservations(self) -> list[tuple[uuid.UUID, date, int]]:
        """(person, month, what it counts: its cost, or its whole amount before it is settled)."""
        found = []
        for org in self.world.organizations.values():
            for person in self.world.people.values():
                set_context(self.world.conn, org=org, user=person.id)
                found += self.world.conn.execute(
                    "SELECT user_id, month, coalesce(spent_micros, amount_micros)"
                    " FROM spending_reservations"
                ).fetchall()
                self.world.conn.commit()
        return found

    def total(self) -> int:
        """The total of the platform, after checking that the three accounts tell the same."""
        rows = self.owner.execute("SELECT used_micros FROM platform_spending").fetchall()
        self.owner.rollback()
        total = sum(used for (used,) in rows)
        people = sum(
            sum(self.world.spending(o).values()) for o in self.world.organizations.values()
        )
        assert total == people == sum(counted for _, _, counted in self.reservations())
        return total

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Another transaction holds the lock of the platform, then ends without any change."""
        month = spending.spending_month(self.world.now)
        count = "SELECT app_count_platform_spending(%s, 0, NULL)"
        with connect_test_database("TEST_DATABASE_URL") as other:
            other.execute(count, (month,))
            other.commit()
            other.execute(count, (month,))
            yield
            other.rollback()

    async def waiting(self, sessions: int) -> None:
        """Until `sessions` transactions wait for a lock."""
        for _ in range(400):
            row = self.world.conn.execute(
                "SELECT count(*) FROM pg_stat_activity"
                " WHERE datname = current_database() AND wait_event_type = 'Lock'"
            ).fetchone()
            self.world.conn.commit()
            if row is not None and row[0] >= sessions:
                return
            await asyncio.sleep(0.01)
        pytest.fail(f"{sessions} transactions should be waiting for a lock")

    async def at_once(self, *steps: Coroutine[Any, Any, Any]) -> list[Any]:
        """The results, or the exceptions, of `steps`, all waiting before the first one passes."""
        with self.locked():
            tasks = []
            for number, step in enumerate(steps, start=1):
                tasks.append(asyncio.create_task(step))
                await self.waiting(number)
        return await asyncio.gather(*tasks, return_exceptions=True)


@pytest.fixture
async def accounts(kb_world: World, pg_owner: psycopg.Connection) -> AsyncIterator[Accounts]:
    engine = create_test_engine()
    try:
        yield Accounts(kb_world, engine, pg_owner)
    finally:
        await engine.dispose()


@pytest.mark.parametrize("limit", ["person", "organization", "platform"])
async def test_concurrent_reservations_never_exceed(accounts: Accounts, limit: str) -> None:
    """AC-8 (FR-9, FR-10): a budget for one call, two at the same time: two messages of Eve, two
    people of Acme, two organizations under the cap of the platform. One passes, the other is
    told which limit it reached, and leaves nothing."""
    world = accounts.world
    second, org = (world.eve, world.acme)
    if limit == "person":
        world.set_spending_limits(world.acme, member=ROOM)
    elif limit == "organization":
        world.set_spending_limits(world.acme, organization=ROOM)
        second = world.carole
    else:
        accounts.caps = spending.Caps(organization_micros=10**12, platform_micros=ROOM)
        second, org = world.gina, world.globex

    results = await accounts.at_once(accounts.reserve(world.eve), accounts.reserve(second, org=org))

    (refused,) = [r for r in results if isinstance(r, spending.SpendingRefused)]
    assert len([r for r in results if isinstance(r, uuid.UUID)]) == 1, results
    assert refused.limit == limit
    # FR-11, FR-20: what is left is told for her own limit only.
    assert refused.available_micros == (ROOM - CALL if limit == "person" else None)
    assert str(ROOM - CALL) not in str(refused)
    assert accounts.total() == CALL
    assert len(accounts.reservations()) == 1


async def test_first_limit_reached_is_named(accounts: Accounts) -> None:
    """Plan « Réserver »: every limit is checked; the person's is named first, then the
    organization's, then the platform's. The operator's cap counts as the organization's."""
    world = accounts.world
    world.set_spending_limits(world.acme, organization=0)
    world.set_spending_limit(world.acme, world.eve, 0)
    accounts.caps = spending.Caps(organization_micros=1, platform_micros=1)
    named = []
    for lift in (
        lambda: world.set_spending_limit(world.acme, world.eve, None),
        lambda: world.set_spending_limits(world.acme, organization=10**12),
        lambda: setattr(accounts, "caps", spending.Caps(10**12, 1)),
        lambda: None,
    ):
        with pytest.raises(spending.SpendingRefused) as refused:
            await accounts.reserve(world.eve)
        named.append(refused.value.limit)
        lift()
    assert named == ["person", "organization", "organization", "platform"]
    assert accounts.total() == 0


async def test_launch_reservation_alone_counts_once(accounts: Accounts) -> None:
    """AC-12 (FR-14): the maximum of a launch, without any agent: refused above a limit, counted
    once when reserved twice, given back once when settled twice, and of no use once settled."""
    world, launch = accounts.world, uuid.uuid4()
    world.set_spending_limits(world.acme, member=5_000)

    async def reserve(amount: int = 4_000) -> None:
        await accounts.reserve(
            world.carole, amount, reservation=launch, lifetime=spending.LAUNCH_LIFETIME
        )

    with pytest.raises(spending.SpendingRefused) as refused:
        await reserve(5_001)
    assert (refused.value.limit, refused.value.available_micros) == ("person", 5_000)
    assert accounts.total() == 0

    await reserve()
    await reserve()
    assert (accounts.used(world.carole), len(accounts.reservations())) == (4_000, 1)
    with pytest.raises(spending.SpendingUnavailable):  # it covers 4 000, not more
        await reserve(4_500)
    with pytest.raises(spending.SpendingRefused):  # another message cannot use it
        await accounts.reserve(world.carole, 1_001)

    assert await accounts.settle(world.carole, launch, 700) is True
    assert await accounts.settle(world.carole, launch, 0) is False
    assert accounts.used(world.carole) == accounts.total() == 700

    with pytest.raises(spending.SpendingUnavailable):
        await reserve()
    assert accounts.total() == 700


@pytest.mark.parametrize(
    ("last_minute", "month"),
    [
        (datetime(2026, 12, 31, 22, 59, tzinfo=UTC), date(2026, 12, 1)),  # winter: UTC+1
        (datetime(2027, 6, 30, 21, 59, tzinfo=UTC), date(2027, 6, 1)),  # summer: UTC+2
    ],
)
async def test_call_counts_in_its_paris_month(
    accounts: Accounts, last_minute: datetime, month: date
) -> None:
    """AC-13 (FR-1, FR-16): reserved at 23:59 in Paris on the last day of a month, settled the next
    day, a call counts in the old month; the new one starts with the whole limit."""
    world = accounts.world
    world.clock.advance(seconds=(last_minute - world.now).total_seconds())
    world.set_spending_limits(world.acme, member=ROOM)
    renewal = date(2027, 1, 1) if month.month == 12 else date(2027, 7, 1)

    call = await accounts.reserve(world.eve)
    with pytest.raises(spending.SpendingRefused) as refused:
        await accounts.reserve(world.eve)
    assert refused.value.renews_on == renewal

    world.clock.advance(minutes=1)
    await accounts.reserve(world.eve, ROOM)
    assert await accounts.settle(world.eve, call, 400) is True
    assert (accounts.used(world.eve, month), accounts.used(world.eve, renewal)) == (400, ROOM)
    assert accounts.total() == 400 + ROOM


async def test_crossed_transactions_do_not_deadlock(accounts: Accounts) -> None:
    """Plan « Interblocage »: a call that ends, an approval that holds the analyses of Carole, and
    another of her messages meet: each waits for its turn and all of them pass. New limits being
    written make nobody wait."""
    world, desk = accounts.world, Desk(accounts.world, accounts.engine)
    plan = await desk.plan(await desk.conversation())
    ended = await accounts.reserve(world.carole)

    async def permitted(_: analyses.Analysis) -> None:
        return None

    async def approve() -> None:
        async with desk.as_person(world.carole) as db:
            await analyses.approve(
                db,
                plan.id,
                [document.document_id for document in plan.documents],
                still_permitted=permitted,
                catalog=TEST_CATALOG,
                now=world.now,
            )
            await spending.reserve(
                db,
                plan.id,
                5_000,
                caps=accounts.caps,
                now=world.now,
                lifetime=spending.LAUNCH_LIFETIME,
            )

    async with desk.as_person(world.bob) as limits:
        await limits.connection.execute(update(tables.organizations).values(member_limit_micros=0))
        await limits.connection.execute(
            update(tables.memberships)
            .where(tables.memberships.c.user_id == world.carole.id)
            .values(spending_limit_micros=9_000)
        )
        results = await accounts.at_once(
            accounts.settle(world.carole, ended, 300), approve(), accounts.reserve(world.carole)
        )
    assert [r for r in results if isinstance(r, BaseException)] == []
    assert accounts.used(world.carole) == accounts.total() == 300 + 5_000 + CALL

    # The new limits apply to the next call (FR-2).
    with pytest.raises(spending.SpendingRefused):
        await accounts.reserve(world.carole, 9_000)


async def test_locked_account_is_unavailable(
    accounts: Accounts, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan « Contention », T004: a lock that takes too long, a database that no longer answers or
    a person who left the organization: no account, hence no call; never a limit reached. What
    could not be given back stays counted (FR-15)."""
    world = accounts.world
    assert spending.LOCK_TIMEOUT_MS == 5_000
    call = await accounts.reserve(world.eve)
    monkeypatch.setattr(spending, "LOCK_TIMEOUT_MS", 100)
    with accounts.locked():
        with pytest.raises(spending.SpendingUnavailable):
            await accounts.reserve(world.eve)
        with pytest.raises(spending.SpendingUnavailable):
            await accounts.settle(world.eve, call, 1)

    with pytest.raises(spending.SpendingUnavailable):
        await accounts.reserve(world.gina, org=world.acme)

    with pytest.raises(spending.SpendingUnavailable):
        async with organization_transaction(
            accounts.engine, principal_of(world.eve), world.acme
        ) as db:
            pid = (await db.connection.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            world.conn.execute("SELECT pg_terminate_backend(%s)", (pid,))
            world.conn.commit()
            await spending.reserve(
                db,
                uuid.uuid4(),
                CALL,
                caps=accounts.caps,
                now=world.now,
                lifetime=spending.CALL_LIFETIME,
            )

    assert not issubclass(spending.SpendingUnavailable, spending.SpendingRefused)
    assert accounts.total() == accounts.used(world.eve) == CALL


async def test_cost_above_the_reservation_is_counted_and_reported(
    accounts: Accounts, caplog: pytest.LogCaptureFixture
) -> None:
    """Plan « Rendre »: a provider that ignored the maximum: the cost is counted in full, even above
    the limit, and an error is logged, with identifiers and amounts only."""
    world = accounts.world
    world.set_spending_limits(world.acme, member=ROOM)
    call = await accounts.reserve(world.eve)
    with caplog.at_level(logging.INFO, logger="forge.agents"):
        assert await accounts.settle(world.eve, call, 1_800) is True
    assert accounts.used(world.eve) == accounts.total() == 1_800
    (record,) = [r for r in caplog.records if r.name == "forge.agents"]
    assert record.levelno == logging.ERROR
    assert record.getMessage() == (
        f"spending_above_reservation organization_id={world.acme} user_id={world.eve.id}"
        f" reservation_id={call} reserved_micros=1000 spent_micros=1800"
    )
