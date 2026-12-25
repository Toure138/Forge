"""Runs of a workflow that several transactions want at the same time, on real connections (spec
018, T026; FR-14, FR-19; plan « Verrous », « Qui termine quoi »; spec 020, T013; FR-12, AC-12; plan
« Verrous et courses »).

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
from app.core.authz import OrgContext, Role, WorkflowAction, WorkflowContext, permissions_for
from app.core.errors import ApiError
from app.db.context import RequestDb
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
from tests.db.conftest import set_context
from tests.db.test_db_roles import used_on_platform
from tests.factories import Person, Workflow, World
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
NO_SHARE = (404, "share_not_found")
NOT_ELIGIBLE = (422, "person_not_eligible")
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
        self.at_work: workflow_runs.Run | None = None  # that of `_wake` and `_wait`
        self.received: dict[uuid.UUID, Person] = {}  # person -> whose workflow they launch

    def give(self, owner: Person, *people: Person) -> Workflow:
        """`people` now launch a workflow of `owner`, shared with each of them by name."""
        workflow = self.world.workflow(owner, [self.world.contrats], shared_with=list(people))
        for person in people:
            self.workflows[person.id, self.world.acme] = workflow
            self.received[person.id] = owner
        return workflow

    def managed(self, person: Person) -> WorkflowContext:
        """The workflow that the person launches, as the route gives it to its owner."""
        workflow, role = self.workflow(person, self.world.contrats), Role.MEMBER
        owner = principal_of(self.received.get(person.id, person))
        org = OrgContext(owner, self.world.acme, "Acme", role, permissions_for(role))
        actions: frozenset[WorkflowAction] = frozenset({"workflow:manage", "workflow:delete"})
        return WorkflowContext(org, workflow.id, True, actions)

    async def waiting(self, person: Person) -> uuid.UUID:
        """A run of `person` that spent 1 $, and waits for the approval of its list."""
        run = await self.launch(person, reserve=MAXIMUM)
        async with self.as_person(person) as db:
            assert await self.hold_for_approval(db, run)
        self.waits[person.id] = run.id
        return run.id

    async def hold_for_approval(self, db: RequestDb, run: workflow_runs.Run) -> bool:
        found = Found((FoundDocument(self.document, self.world.contrats.id, 900, ()),))
        return await workflow_runs.wait(
            db,
            run,
            Held(found),
            Usage(APPROVAL_STEP, SPENT, 1, 1_000, 50, ()),
            spent_micros=SPENT,
            worked=timedelta(minutes=1),
            now=self.world.now,
        )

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
        """Its owner deletes the workflow that the person launches."""
        ctx = self.managed(person)
        async with self.as_person(self.received.get(person.id, person)) as db:
            await workflows.delete_workflow(db, ctx, catalog=TEST_CATALOG, now=self.world.now)
            await then()

    async def _withdraw(self, person: Person, then: Then) -> None:
        """The owner takes back the share of the person."""
        ctx = self.managed(person)
        async with self.as_person(self.received[person.id]) as db:
            await workflows.unshare(
                db, ctx, user_id=person.id, catalog=TEST_CATALOG, now=self.world.now
            )
            await then()

    async def _designate(self, person: Person, then: Then) -> None:
        """Bob, an Admin, gives the person the workflow that they launch."""
        workflow, role = self.workflow(person, self.world.contrats), Role.ADMIN
        bob = principal_of(self.world.bob)
        org = OrgContext(bob, self.world.acme, "Acme", role, permissions_for(role))
        actions: frozenset[WorkflowAction] = frozenset({"workflow:assign_owner"})
        ctx = WorkflowContext(org, workflow.id, False, actions)
        async with self.as_person(self.world.bob) as db:
            await workflows.assign_owner(
                db, ctx, user_id=person.id, catalog=TEST_CATALOG, now=self.world.now
            )
            await then()

    async def _wait(self, person: Person, then: Then) -> str | None:
        """The stream of `at_work` reaches « Faire valider »."""
        assert self.at_work is not None
        async with self.as_person(person) as db:
            waits = await self.hold_for_approval(db, self.at_work)
            await then()
        return None if waits else NOTHING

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

    async def _launch(self, person: Person, then: Then) -> None:
        await self.launch(person, reserve=MAXIMUM, then=then)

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
        for person in (world.eve, world.carole, world.bob):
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


async def test_a_run_ended_by_the_worker_is_not_stopped_again(race: Race) -> None:
    """Review of the spec 020 (plan « Qui termine quoi », never two ends): the stream of the run is
    dead, and its person stops it while the worker ends it. The run keeps the end that the journal
    tells, and the person is told that it is over."""
    eve = race.world.eve
    async with asyncio.timeout(15):
        run = await race.launch(eve, reserve=MAXIMUM)
        race.waits[eve.id] = run.id
        race.world.clock.advance(minutes=16)
        assert await in_order(race, "expire", "stop") == (DONE, CLOSED)
    (row,) = race.rows("workflow_runs", eve)
    assert race.ends() == [(str(run.id), row["status"])] == [(str(run.id), "interrupted")]
    assert race.counted() == MAXIMUM


async def in_order(
    race: Race, first: str, second: str, *, waits: bool = True
) -> tuple[Answer, Answer]:
    """What both answer: `first` has done everything but its commit, and `second` is seen waiting
    for it, or, without `waits`, goes on without it."""
    eve, hold = race.world.eve, Hold()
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
    return winner.result(), late.result()


@pytest.mark.parametrize(
    ("first", "second", "answer", "left", "aside"),
    [
        ("withdraw", "launch", NOT_FOUND, 0, 0),
        ("launch", "withdraw", DONE, 1, MAXIMUM),
        ("withdraw", "approve", NOT_FOUND, 0, 0),
        ("approve", "withdraw", DONE, 1, REST),
        ("withdraw", "refuse", NOT_FOUND, 0, 0),
        ("withdraw", "stop", NOT_FOUND, 0, 0),
        ("withdraw", "wait", NOTHING, 1, MAXIMUM),
        ("wait", "withdraw", DONE, 0, SPENT),
    ],
)
async def test_withdrawal_against_launch_and_approval(
    race: Race, first: str, second: str, answer: Answer, left: int, aside: int
) -> None:
    """AC-12 (FR-12): Carole takes her workflow back from Eve, one run of whom waits, while Eve
    launches it, approves, refuses, stops, or while another run of hers is about to wait. Either her
    action finds no access, or her run is stopped: none goes on. One at work is `left` to its
    stream, with what is set aside for it; the run of Bob, who still has the workflow, waits as
    before."""
    world, eve = race.world, race.world.eve
    race.give(world.carole, eve, world.bob)
    async with asyncio.timeout(15):
        kept = await race.waiting(world.bob)
        waited = str(await race.waiting(eve))
        if "wait" in (first, second):
            race.at_work = await race.launch(eve, reserve=MAXIMUM)
        assert await in_order(race, first, second) == (DONE, answer)
        runs = race.rows("workflow_runs", eve)
        assert {(run["status"], run["ended_reason"]) for run in runs} == {
            ("stopped", "access_lost")
        }
        assert [run["pending"] for run in runs] == [None] * len(runs)
        unfinished = [run for run in runs if run["finished_at"] is None]
        assert len(unfinished) == left
        done = {str(run["id"]) for run in runs if run["finished_at"] is not None}
        assert (waited in done) is (first != "approve")
        assert sorted(race.ends()) == sorted((run, "stopped") for run in done)
        assert race.counted() == SPENT + aside + MAXIMUM
        await race.end_streams(eve)
        assert race.counted() == SPENT + (SPENT if first == "wait" else 0) + MAXIMUM
        assert await race.do("launch", eve) == NOT_FOUND
    (untouched,) = race.rows("workflow_runs", world.bob)
    assert (untouched["id"], untouched["status"]) == (kept, "waiting")


@pytest.mark.parametrize(
    ("first", "second", "answer", "at_work"),
    [("delete", "launch", NOT_FOUND, 0), ("launch", "delete", DONE, 1)],
)
async def test_deletion_against_launch(
    race: Race, first: str, second: str, answer: Answer, at_work: int
) -> None:
    """AC-12 (FR-12): Carole deletes her workflow, a run of which waits for Eve, while Eve launches
    it. Either there is nothing to launch any more, or the new run is stopped, and left to its
    stream with what is set aside for it. The one that waited is over, and erased."""
    eve = race.world.eve
    race.give(race.world.carole, eve)
    async with asyncio.timeout(15):
        waited = str(await race.waiting(eve))
        assert await in_order(race, first, second) == (DONE, answer)
        runs = race.rows("workflow_runs", eve)
        assert [(r["status"], r["finished_at"]) for r in runs] == [("stopped", None)] * at_work
        assert race.ends() == [(waited, "stopped")]
        assert race.counted() == SPENT + at_work * MAXIMUM
        await race.end_streams(eve)
        assert race.counted() == SPENT
        assert await race.do("launch", eve) == NOT_FOUND


@pytest.mark.parametrize(
    ("first", "second", "waits", "answer", "end", "reason"),
    [
        # The worker leaves the run to whoever holds it (SKIP LOCKED).
        ("withdraw", "expire", False, NOTHING, "stopped", "access_lost"),
        ("expire", "withdraw", True, DONE, "expired", None),
        ("withdraw", "come_back", True, DONE, "stopped", "access_lost"),
        ("come_back", "withdraw", True, DONE, "expired", None),
        ("withdraw", "depart", True, DONE, "stopped", "access_lost"),
        ("depart", "withdraw", True, NO_SHARE, "stopped", "member_left"),
    ],
)
async def test_withdrawal_against_expiry_and_departure(
    race: Race,
    first: str,
    second: str,
    waits: bool,
    answer: Answer,
    end: str,
    reason: str | None,
) -> None:
    """AC-12 (FR-12): the 24 hours of the run are over, or its person leaves the organization, while
    Carole takes the workflow back: the first one ends the run, alone, in one entry; its budget is
    given back once."""
    eve = race.world.eve
    race.give(race.world.carole, eve)
    async with asyncio.timeout(15):
        run_id = await race.waiting(eve)
        race.world.clock.advance(hours=24)
        assert await in_order(race, first, second, waits=waits) == (DONE, answer)
        assert await race.do("expire", eve) == NOTHING
    (run,) = race.rows("workflow_runs", eve)
    assert (run["status"], run["ended_reason"], run["pending"]) == (end, reason, None)
    assert race.ends() == [(str(run_id), end)]
    assert race.counted() == SPENT


@pytest.mark.parametrize(
    ("first", "second", "answer", "owner"),
    [
        ("depart", "designate", NOT_ELIGIBLE, "carole"),
        ("designate", "depart", DONE, "eve"),
        ("designate", "withdraw", NOT_FOUND, "eve"),
        ("withdraw", "designate", DONE, "eve"),
    ],
)
async def test_designation_against_departure_and_withdrawal(
    race: Race, first: str, second: str, answer: Answer, owner: str
) -> None:
    """FR-12, FR-15 (plan « Verrous et courses »): Bob gives to Eve the workflow of Carole, a run of
    whom waits, while Eve leaves or while Carole takes the workflow back from Eve. Gone, Eve is not
    eligible; given the workflow first, she leaves it without an owner. Not the owner any more,
    Carole has nothing to take back. The runs of whoever has no access left end, once."""
    world, eve = race.world, race.world.eve
    workflow = race.give(world.carole, eve)
    race.workflows[world.carole.id, world.acme] = workflow
    async with asyncio.timeout(15):
        runs = {p.key: await race.waiting(p) for p in (eve, world.carole)}
        assert await in_order(race, first, second) == (DONE, answer)
    row = world.workflow_row(workflow)
    assert row is not None and row["owner_user_id"] == world.people[owner].id
    assert row["shares"] == set()
    ended = {"eve": first == "withdraw" or "depart" in (first, second), "carole": owner == "eve"}
    assert sorted(race.ends()) == sorted((str(runs[k]), "stopped") for k in runs if ended[k])
    assert race.counted() == sum(SPENT if ended[key] else MAXIMUM for key in runs)


async def test_list_opened_while_a_run_is_taken_back(
    race: Race, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-12: Eve opens her list; her run, whose time is over, is taken back between the moment it
    is found and the moment it is read. The list is not refused for that."""
    eve, look = race.world.eve, workflow_runs.look
    race.give(race.world.carole, eve)

    async def taken_back(db: RequestDb, run_id: uuid.UUID) -> workflow_runs.Run | None:
        assert await race.do("withdraw", eve) == DONE
        return await look(db, run_id)

    async with asyncio.timeout(15):
        run_id = await race.waiting(eve)
        race.world.clock.advance(hours=24)
        monkeypatch.setattr(workflow_runs, "look", taken_back)
        assert await race.do("come_back", eve) == DONE
    assert race.ends() == [(str(run_id), "stopped")]
    assert race.counted() == SPENT


@pytest.mark.parametrize("ending", ["withdraw", "delete"])
async def test_shares_are_written_before_the_runs(race: Race, ending: str) -> None:
    """Plan « Verrous et courses »: one order for everyone, the workflow, its shares, then its runs.
    While the run of Eve is held by another transaction, her share is already taken."""
    world, eve = race.world, race.world.eve
    race.give(world.carole, eve)
    async with asyncio.timeout(15):
        run_id = await race.waiting(eve)
        async with asyncio.TaskGroup() as tasks:
            with (
                connect_test_database("TEST_DATABASE_URL") as holder,
                connect_test_database("TEST_DATABASE_URL") as other,
            ):
                set_context(holder, org=world.acme, user=eve.id)
                holder.execute("SELECT 1 FROM workflow_runs WHERE id = %s FOR UPDATE", (run_id,))
                task = tasks.create_task(race.do(ending, eve))
                await until_it_waits(task)
                set_context(other, org=world.acme, user=eve.id)
                other.execute("SET LOCAL lock_timeout = '100ms'")
                with pytest.raises(psycopg.errors.LockNotAvailable):
                    other.execute("DELETE FROM workflow_shares WHERE user_id = %s", (eve.id,))
                other.rollback()
                holder.rollback()
    assert task.result() == DONE
    assert race.ends() == [(str(run_id), "stopped")]


async def test_everything_at_once_ends_each_run_once(race: Race) -> None:
    """FR-14, FR-19, plan « Verrous » (spec 020, AC-12): for three people at a time, two approvals,
    the worker and a launch; Carole deletes her own workflow, takes back from Eve and from Bob the
    one she gave them, then deletes it, or loses it to Bob, one time out of two; Eve leaves. All
    sent together, several times. No deadlock nor any other error; each run is approved, or ended
    and logged, once; the accounts of the people, of the organization and of the platform agree at
    each moment."""
    world = race.world
    people, rounds = (world.eve, world.carole, world.bob), 6
    async with asyncio.timeout(90):
        for n in range(1, rounds + 1):
            race.workflows[world.carole.id, world.acme] = world.workflow(
                world.carole, [world.contrats]
            )
            race.give(world.carole, world.eve, world.bob)
            for person in people:
                await race.waiting(person)
            race.almost_over()
            sent = [(a, p) for a in ("approve", "expire", "approve", "launch") for p in people]
            sent[4:4] = [("delete", world.carole)]
            sent[n:n] = [("withdraw", world.eve)]  # not always at the same place
            sent[2 * n : 2 * n] = [("withdraw", world.bob)]
            sent[7 - n : 7 - n] = [("depart", world.eve)]
            sent[n + 3 : n + 3] = [("designate", world.bob) if n % 2 else ("delete", world.eve)]
            async with asyncio.TaskGroup() as tasks:
                running = [(a, p, tasks.create_task(race.do(a, p))) for a, p in sent]
            race.counted()

            told = [(action, person.key, task.result()) for action, person, task in running]
            refusals = {answer for *_, answer in told if isinstance(answer, tuple)}
            assert refusals <= {CLOSED, EXPIRED, NOT_FOUND, AT_WORK, DENIED, NO_SHARE}, told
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
