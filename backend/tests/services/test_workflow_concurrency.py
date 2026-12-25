"""Runs of a workflow that several transactions want at the same time, on real connections (spec
018, T026; FR-14, FR-19; plan « Verrous », « Qui termine quoi »).

Where the order matters, the first transaction does everything but its commit (`Hold`), and the
second one is SEEN waiting for it (`until_it_waits`): nothing depends on their speed. Every test has
a time limit: a deadlock, or a wait that never ends, is a failure.

Proved elsewhere: two launches at once (`test_person_runs.py`), a departure that waits for a launch
(`api/test_workflow_departures.py`), what the functions of the database do by themselves
(`db/test_db_roles.py`).
"""

import asyncio
import itertools
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import NullPool

from app.agents.workflow.context import Found, FoundDocument, Held
from app.api.workflow_streams import Segment, _Stream
from app.core.authz import OrgContext, Role, permissions_for
from app.core.errors import ApiError
from app.ingestion.workflow_expiry import expire_one
from app.schemas.workflows import ApprovalRequest
from app.services import audit, memberships, spending, workflow_runs, workflows
from app.services.spending import PrepaidAccount
from app.services.workflow_runs import Usage
from tests.conftest import (
    connect_test_database,
    create_test_engine,
    create_test_worker_engine,
    settings_for_tests,
)
from tests.db.test_db_roles import used_on_platform
from tests.factories import Person, World
from tests.fakes.catalog import TEST_CATALOG
from tests.services.test_analyses import code_of, principal_of
from tests.services.test_person_runs import AT_WORK, NOT_FOUND, Runs

MAXIMUM, SPENT = 4_000_000, 1_000_000  # AC-12: 4 $ set aside, 1 $ spent before the approval
REST = MAXIMUM - SPENT
NOVEMBER, DECEMBER = date(2026, 11, 1), date(2026, 12, 1)
APPROVAL_STEP = 2  # of `WORKFLOW_STEPS`

CLOSED = (409, "approval_closed")
EXPIRED = (409, "approval_expired")
DENIED = (403, "permission_denied")
DONE, NOTHING = "done", "nothing"
Answer = str | tuple[int, str]
Then = Callable[[], Awaitable[None]]


async def _commit() -> None: ...


class Hold:
    """The end of a transaction that has done everything, and does not commit until told to."""

    def __init__(self) -> None:
        self.reached, self.release = asyncio.Event(), asyncio.Event()

    async def __call__(self) -> None:
        self.reached.set()
        await self.release.wait()


class Race(Runs):
    """The runs that wait, one for each person, and all that can happen to them."""

    def __init__(
        self, world: World, engine: AsyncEngine, worker: AsyncEngine, owner: psycopg.Connection
    ) -> None:
        super().__init__(world, engine)
        self.worker, self.owner = worker, owner
        self.document = uuid.uuid4()
        self.waits: dict[uuid.UUID, uuid.UUID] = {}  # person -> the run
        self.at_work: workflow_runs.Run | None = None  # that of `_wake`

    async def waiting(self, person: Person) -> uuid.UUID:
        """A run of `person` that spent 1 $, and waits for the approval of its list."""
        world = self.world
        run = await self.launch(person, reserve=MAXIMUM)
        found = Found((FoundDocument(self.document, world.contrats.id, 900, ()),))
        usage = Usage(APPROVAL_STEP, SPENT, 1, 1_000, 50, ())
        async with self.as_person(person) as db:
            assert await workflow_runs.wait(
                db,
                run,
                Held(found),
                usage,
                spent_micros=SPENT,
                worked=timedelta(minutes=1),
                now=world.now,
            )
        self.waits[person.id] = run.id
        return run.id

    async def do(self, action: str, person: Person, then: Then = _commit) -> Answer:
        """One transaction, as the route or the worker makes it; `then`, just before its commit.
        What it answers; an error that is not a refusal is raised."""
        try:
            return await getattr(self, f"_{action}")(person, then) or DONE
        except ApiError as refused:
            return code_of(refused)

    async def _approve(self, person: Person, then: Then) -> None:
        """It arrives one second before the time is over (the clock is read first)."""

        async def permitted(_: workflow_runs.Run) -> bool:
            return True

        body = ApprovalRequest(step_index=APPROVAL_STEP, document_ids=[self.document])
        async with self.as_person(person) as db:
            await workflow_runs.approve(
                db,
                self.waits[person.id],
                body,
                may_go_on=permitted,
                catalog=TEST_CATALOG,
                now=self.world.now,
            )
            await then()

    async def _refuse(self, person: Person, then: Then) -> None:
        run_id, now = self.waits[person.id], self.world.now
        async with self.as_person(person) as db:
            await workflow_runs.refuse(db, run_id, catalog=TEST_CATALOG, now=now)
            await then()

    async def _stop(self, person: Person, then: Then) -> None:
        run_id, now = self.waits[person.id], self.world.now
        async with self.as_person(person) as db:
            await workflow_runs.stop(db, run_id, catalog=TEST_CATALOG, now=now)
            await then()

    async def _expire(self, _: Person, then: Then) -> str | None:
        """The worker, one second later: the time is over for it."""
        record = audit.record_without_id

        async def recorded(*args: Any, **values: Any) -> None:
            await record(*args, **values)  # the last step of the transaction
            await then()

        now = self.world.now + timedelta(seconds=1)
        with pytest.MonkeyPatch.context() as patch:
            if then is not _commit:
                patch.setattr(audit, "record_without_id", recorded)
            ended = await expire_one(self.worker, catalog=TEST_CATALOG, now=now)
        return NOTHING if ended is None else None

    async def _delete(self, person: Person, then: Then) -> None:
        workflow = self.workflow(person, self.world.contrats)
        async with self.as_person(person) as db:
            await workflows.delete_workflow(
                db, workflow.id, catalog=TEST_CATALOG, now=self.world.now
            )
            await then()

    async def _depart(self, person: Person, then: Then) -> None:
        """Alice, the Owner, removes the person: another transaction than theirs, on their lock."""
        async with self.as_person(self.world.alice) as db:
            await memberships.remove(
                db,
                permissions=permissions_for(Role.OWNER),
                user_id=person.id,
                settings=settings_for_tests(),
                catalog=TEST_CATALOG,
                now=self.world.now,
            )
            await then()

    async def _come_back(self, person: Person, then: Then) -> None:
        """The person opens their list."""
        async with self.as_person(person) as db:
            await workflow_runs.expire(db, catalog=TEST_CATALOG, now=self.world.now)
            await then()

    async def _wake(self, person: Person, then: Then) -> None:
        """The stream of `at_work`, which spent `SPENT`, writes its end: its client went away."""

        class Account(PrepaidAccount):
            spent_micros = SPENT

            async def close(self, *args: Any, **values: Any) -> None:
                await super().close(*args, **values)  # the last step of the transaction
                await then()

        async def permitted() -> bool:
            return True

        run, world = self.at_work, self.world
        assert run is not None
        role = Role.MEMBER
        ctx = OrgContext(principal_of(person), world.acme, "Acme", role, permissions_for(role))
        state: Any = SimpleNamespace(
            engine=self.engine,
            settings=settings_for_tests(),
            clock=world.clock,
            catalog=TEST_CATALOG,
        )
        account = Account(run.reservation_id, MAXIMUM)
        entry = TEST_CATALOG.require(run.model_id)
        segment = Segment(state, ctx, entry, run, account, permitted, run.created_at)
        await _Stream(segment).interrupted()

    async def _launch(self, person: Person, _: Then) -> None:
        await self.launch(person, reserve=MAXIMUM)

    # --- what is written ---

    def almost_over(self) -> None:
        """One second before the end of the 24 hours of the runs that wait."""
        self.world.clock.advance(hours=23, minutes=59, seconds=59)

    def ends(self) -> list[tuple[str, str]]:
        """(run, how it ended), one for each entry of the journal."""
        entries = [entry for entry in self.journal() if entry["action"] == "workflow.run"]
        return [(entry["run_id"], entry["result"]) for entry in entries]

    def counted(self) -> int:
        """What everything says was used: the account of each person, which must be the sum of their
        reservations, then the organization, then the platform."""
        world = self.world
        used = world.spending(world.acme)
        for person in (world.eve, world.carole):
            rows = self.rows("spending_reservations", person)
            amounts = [
                r["amount_micros"] if r["spent_micros"] is None else r["spent_micros"] for r in rows
            ]
            assert used.get(person.id, 0) == sum(amounts), person.key
        total = sum(used.values())
        assert sum(used_on_platform(self.owner).values()) == total
        return total

    async def end_streams(self, person: Person) -> None:
        """What the streams of the runs at work do in the end: nothing more was used."""
        unpaid = [
            row["id"]
            for row in self.rows("spending_reservations", person)
            if row["settled_at"] is None
        ]
        at_work = [
            row["id"]
            for row in self.rows("workflow_runs", person)
            if row["status"] != "waiting" and row["finished_at"] is None
        ]
        for run_id in at_work:
            async with self.as_person(person) as db:
                assert await workflow_runs.end(db, run_id, "failed", now=self.world.now)
        for reservation_id in unpaid:
            async with self.as_person(person) as db:
                assert await spending.settle(db, reservation_id, 0, now=self.world.now)


@pytest.fixture
async def race(kb_world: World, pg_owner: psycopg.Connection) -> AsyncIterator[Race]:
    engine = create_test_engine(poolclass=NullPool)
    worker = create_test_worker_engine(poolclass=NullPool)
    try:
        yield Race(kb_world, engine, worker, pg_owner)
    finally:
        await engine.dispose()
        await worker.dispose()


async def until_it_waits(task: asyncio.Task[Any]) -> None:
    """`task` waits for a lock that another transaction of this database holds. Whatever the kind
    of the lock and the role of the session, unlike what `pg_stat_activity` shows of others."""
    query = (
        "SELECT count(*) FROM pg_stat_activity"
        " WHERE datname = current_database() AND cardinality(pg_blocking_pids(pid)) > 0"
    )
    with connect_test_database("TEST_DATABASE_URL") as conn:
        while True:
            row = conn.execute(query).fetchone()
            conn.rollback()
            if row and row[0]:
                return
            assert not task.done(), f"it did not wait: {task}"
            await asyncio.sleep(0.01)  # between two looks: proves nothing by itself


@pytest.mark.parametrize(
    ("first", "second", "waits", "answers", "statuses", "aside", "ends"),
    [
        # The worker leaves a run that is being approved, without waiting (SKIP LOCKED).
        pytest.param("approve", "expire", False, {NOTHING}, ["running"], REST, [], id="approved"),
        pytest.param(
            "expire", "approve", True, {EXPIRED}, ["expired"], 0, ["expired"], id="expired"
        ),
        pytest.param(
            "expire", "refuse", True, {CLOSED}, ["expired"], 0, ["expired"], id="expired, refused"
        ),
        pytest.param(
            "expire", "stop", True, {CLOSED}, ["expired"], 0, ["expired"], id="expired, stopped"
        ),
        pytest.param("approve", "approve", True, {CLOSED}, ["running"], REST, [], id="twice"),
        pytest.param("delete", "approve", True, {NOT_FOUND}, [], 0, ["stopped"], id="deleted"),
        # Deleted while at work: detached, until its stream gives the rest back and logs its end.
        pytest.param(
            "approve", "delete", True, {DONE}, ["stopped"], REST, [], id="approved, then deleted"
        ),
        pytest.param(
            "depart", "launch", True, {DENIED}, ["stopped"], 0, ["stopped"], id="departed"
        ),
    ],
)
async def test_only_one_wins(
    race: Race,
    first: str,
    second: str,
    waits: bool,
    answers: set[Answer],
    statuses: list[str],
    aside: int,
    ends: list[str],
) -> None:
    """FR-14, FR-16, FR-17, FR-19 (AC-4, AC-11, AC-12): the first transaction to come is the only
    one that decides. The second one waits for it, then is refused for what it finds, like any
    answer that comes too late, and never by an error. The run is over at most once, what was set
    aside is kept or given back once, and every account tells the same total."""
    eve = race.world.eve
    async with asyncio.timeout(15):
        run_id = await race.waiting(eve)
        race.almost_over()
        assert race.counted() == MAXIMUM
        hold = Hold()
        async with asyncio.TaskGroup() as tasks:
            winner = tasks.create_task(race.do(first, eve, hold))
            await hold.reached.wait()
            late = tasks.create_task(race.do(second, eve))
            if waits:
                await until_it_waits(late)
            else:
                await late
            assert not winner.done()
            hold.release.set()
        assert winner.result() == DONE
        assert late.result() in answers
        assert await race.do("expire", eve) == NOTHING  # nothing is left behind
    assert [row["status"] for row in race.rows("workflow_runs", eve)] == statuses
    assert race.ends() == [(str(run_id), end) for end in ends]
    assert race.counted() == SPENT + aside


@pytest.mark.parametrize("state", ["at work", "stopped"])
@pytest.mark.parametrize(
    ("first", "second", "waits"),
    [
        ("expire", "come_back", True),
        ("come_back", "expire", False),  # SKIP LOCKED: the worker leaves it to the person
        ("expire", "wake", True),
        ("wake", "expire", False),
        ("come_back", "wake", True),
        ("wake", "come_back", True),
    ],
)
async def test_worker_and_return_end_a_cut_run_once(
    race: Race, first: str, second: str, waits: bool, state: str
) -> None:
    """AC-20 (FR-21): the lease of a run and the margin are over. The worker, its person who comes
    back, and its stream if it wakes up after all, write its end at the same time: the first one
    does, alone, in one entry. Without a stream, all that was set aside stays counted; the stream
    gives the rest back, even when it comes last."""
    eve = race.world.eve
    async with asyncio.timeout(15):
        race.at_work = run = await race.launch(eve, reserve=MAXIMUM)
        if state == "stopped":
            race.waits[eve.id] = run.id
            assert await race.do("stop", eve) == DONE
        race.world.clock.advance(minutes=16)
        hold = Hold()
        async with asyncio.TaskGroup() as tasks:
            winner = tasks.create_task(race.do(first, eve, hold))
            await hold.reached.wait()
            late = tasks.create_task(race.do(second, eve))
            if waits:
                await until_it_waits(late)
            else:
                assert await late == NOTHING
            assert not winner.done()
            hold.release.set()
        assert (winner.result(), late.result()) == (DONE, DONE if waits else NOTHING)
        assert await race.do("expire", eve) == NOTHING
    cut = "interrupted" if state == "at work" else "stopped"
    ended = "stopped" if first == "wake" else cut
    (row,) = race.rows("workflow_runs", eve)
    assert (row["status"], row["finished_at"] is None) == (ended, False)
    assert race.ends() == [(str(run.id), ended)]
    (logged,) = [entry for entry in race.journal() if entry["action"] == "workflow.run"]
    assert logged["cost_micros"] == (SPENT if first == "wake" else MAXIMUM)
    assert race.counted() == (SPENT if "wake" in (first, second) else MAXIMUM)


async def test_everything_at_once_ends_each_run_once(race: Race) -> None:
    """FR-14, FR-19, plan « Verrous »: for two people at a time, two approvals, the worker, a
    deletion, a launch, and the departure of one of them, all sent together, several times. No
    deadlock nor any other error; each run is approved, or ended and logged, once; the accounts of
    the people, of the organization and of the platform agree at each moment."""
    world = race.world
    people, rounds = (world.eve, world.carole), 5
    actions = ["approve", "expire", "delete", "approve", "launch"]
    async with asyncio.timeout(60):
        for n in range(1, rounds + 1):
            for person in people:
                workflow = world.workflow(person, [world.contrats])
                race.workflows[person.id, world.acme] = workflow
                await race.waiting(person)
            race.almost_over()
            sent = [(action, person) for action in actions for person in people]
            sent.insert(n, ("depart", world.eve))  # not always at the same place
            async with asyncio.TaskGroup() as tasks:
                running = [(a, p, tasks.create_task(race.do(a, p))) for a, p in sent]
            race.counted()

            told = [(action, person.key, task.result()) for action, person, task in running]
            refusals = {answer for *_, answer in told if isinstance(answer, tuple)}
            assert refusals <= {CLOSED, EXPIRED, NOT_FOUND, AT_WORK, DENIED}, told
            for person in people:
                approved = told.count(("approve", person.key, DONE))
                logged = [run for run, _ in race.ends()].count(str(race.waits[person.id]))
                assert approved + logged == 1, told
            for person in people:
                await race.end_streams(person)
            assert race.counted() == n * len(people) * SPENT
            assert world.role_of(world.acme, world.eve) is None
            world.add_member(world.acme, world.eve, "member")


@pytest.mark.parametrize("ending", ["depart", "delete"])
async def test_months_are_taken_from_the_oldest(
    race: Race, monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    """Plan « Verrous »: a departure and a deletion end runs of two months: they take the turn of
    November before that of December, whatever the identifiers of the runs. In another order, two of
    them would each wait for the other. While November is held, December is free."""
    world, owner = race.world, race.owner
    ids = itertools.count(10**9, -1)  # the last run has the first identifier
    monkeypatch.setattr(workflow_runs, "uuid4", lambda: uuid.UUID(int=next(ids)))
    async with asyncio.timeout(15):
        world.clock.advance(days=6)
        assert world.now == datetime(2026, 11, 30, 12, tzinfo=UTC)
        november = await race.waiting(world.eve)
        world.clock.advance(hours=12)
        december = await race.waiting(world.eve)
        assert december < november
        before = {NOVEMBER: MAXIMUM, DECEMBER: MAXIMUM}
        assert used_on_platform(owner) == before

        async with asyncio.TaskGroup() as tasks:
            with connect_test_database("TEST_DATABASE_URL") as other:
                other.execute("SELECT app_count_platform_spending(%s, 0, NULL)", (NOVEMBER,))
                task = tasks.create_task(race.do(ending, world.eve))
                await until_it_waits(task)
                turn = "SELECT 1 FROM platform_spending WHERE month = %s FOR UPDATE NOWAIT"
                assert owner.execute(turn, (DECEMBER,)).fetchone() == (1,)
                owner.rollback()
                other.rollback()
    assert task.result() == DONE
    assert sorted(race.ends()) == sorted((str(run), "stopped") for run in (november, december))
    assert used_on_platform(owner) == {NOVEMBER: SPENT, DECEMBER: SPENT}
    assert race.counted() == 2 * SPENT
