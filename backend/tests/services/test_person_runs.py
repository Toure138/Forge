"""One run at work at a time, an analysis of the Analyst included, and the first functions of the
runs of a workflow (spec 018, T004; FR-14, FR-33, AC-8; plan « Une exécution au travail »).

The services are called as the routes will call them: each step in a transaction of its own, under
the person's context. The runs are Carole's in Acme unless told otherwise.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.context import RequestDb
from app.schemas.workflows import WorkflowInput
from app.services import analyses, person_runs, spending, workflow_runs
from tests.conftest import connect_test_database, create_test_engine
from tests.db.conftest import set_context
from tests.factories import WORKFLOW_STEPS, KnowledgeBase, Person, Workflow, World
from tests.fakes.catalog import TEST_CATALOG
from tests.services.test_analyses import GEMINI, Desk, approve, code_of, refusal

NOT_FOUND = (404, "not_found")
AT_WORK = (409, "run_in_progress")
ANALYSIS_AT_WORK = (409, "analysis_already_running")
TOO_MANY = (409, "too_many_waiting_runs")
CAPS = spending.Caps(10**9, 10**9)


class Runs(Desk):
    """The runs of the world: its analyses, and the launches of a workflow."""

    def __init__(self, world: World, engine: AsyncEngine) -> None:
        super().__init__(world, engine)
        self.workflows: dict[tuple[uuid.UUID, uuid.UUID], Workflow] = {}

    def workflow(self, person: Person, kb: KnowledgeBase) -> Workflow:
        key = (person.id, kb.organization_id)
        if key not in self.workflows:
            self.workflows[key] = self.world.workflow(person, [kb])
        return self.workflows[key]

    async def launch(
        self,
        person: Person | None = None,
        kb: KnowledgeBase | None = None,
        *,
        reserve: int | None = None,
        then: Callable[[], Awaitable[None]] | None = None,
    ) -> workflow_runs.Run:
        """As the route does: the run, then its reservation, last; `then`, just before the
        commit."""
        person, kb = person or self.world.carole, kb or self.world.contrats
        workflow = self.workflow(person, kb)
        steps = WorkflowInput.model_validate(
            {"name": "x", "knowledge_base_ids": [kb.id], "steps": WORKFLOW_STEPS}
        ).steps
        async with self.as_person(person, kb.organization_id) as db:
            run = await workflow_runs.create(
                db,
                workflow_runs.NewRun(
                    workflow_id=workflow.id,
                    model_id=GEMINI,
                    steps=steps,
                    answers=["nettoyage"],
                    knowledge_base_ids=[kb.id],
                    max_cost_micros=4_000_000,
                ),
                catalog=TEST_CATALOG,
                now=self.world.now,
            )
            if reserve is not None:
                await spending.reserve(
                    db,
                    run.reservation_id,
                    reserve,
                    caps=CAPS,
                    now=self.world.now,
                    lifetime=spending.LAUNCH_LIFETIME,
                )
            if then is not None:
                await then()
        return run

    async def analysis(self) -> analyses.Analysis:
        return await approve(self, await self.plan(await self.conversation()))

    def write(self, run_id: uuid.UUID, assignments: str, *values: Any) -> None:
        """Change a run as `forge_app`, for its person."""
        set_context(self.world.conn, org=self.world.acme, user=self.world.carole.id)
        changed = self.world.conn.execute(
            f"UPDATE workflow_runs SET {assignments} WHERE id = %s",  # type: ignore[arg-type]
            (*values, run_id),
        )
        assert changed.rowcount == 1
        self.world.conn.commit()

    def wait(self, run_id: uuid.UUID, deadline: datetime | None = None) -> None:
        """The run now waits for its approval (T014 writes it)."""
        self.write(run_id, WAIT, deadline or self.world.now + timedelta(hours=24))

    def run_statuses(self) -> dict[uuid.UUID, str]:
        return {row["id"]: row["status"] for row in self.rows("workflow_runs")}


WAIT = "status = 'waiting', lease_expires_at = NULL, pending = '{}', deadline = %s"


@pytest.fixture
async def runs(kb_world: World) -> AsyncIterator[Runs]:
    engine = create_test_engine()
    try:
        yield Runs(kb_world, engine)
    finally:
        await engine.dispose()


def lost(run: workflow_runs.Run, **more: Any) -> dict[str, Any]:
    """The entry of a run whose server died: identifiers, closed values and numbers."""
    return {
        "action": "workflow.run",
        "outcome": "error",
        "user_id": str(run.user_id),
        "run_id": str(run.id),
        "model_id": GEMINI,
        "provider": "google_genai",
        "blocks": "ask,search,approve,read,write",
        "result": "interrupted",
        "source": "bases",
        "limits": "",
        "approvals": 0,
        "model_calls": None,
        "input_tokens": None,
        "output_tokens": None,
        "cost_micros": 0,
        **more,
    }


async def test_one_run_at_work_analysis_included(runs: Runs) -> None:
    """FR-14, AC-8, R6: whichever came first, an analysis or a workflow, the second one is refused
    and writes nothing; a plan still waits. Another organization is not concerned."""
    world = runs.world
    world.add_member(world.globex, world.carole, "member")
    globex = world.kb("Achats", world.globex, members={world.carole: "owner"})

    analysis = await runs.analysis()
    assert await refusal(runs.launch()) == AT_WORK
    assert runs.rows("workflow_runs") == []
    await runs.launch(kb=globex)

    async with runs.as_person(world.carole) as db:
        assert await analyses.end(db, analysis.id, "failed", now=world.now)
    run = await runs.launch()
    assert (run.status, run.usage.step_index, run.usage.spent_micros) == ("running", 0, 0)
    assert run.lease_expires_at == world.now + timedelta(minutes=6)
    assert run.answers == ("nettoyage",)
    assert await refusal(runs.launch()) == AT_WORK
    plan = await runs.plan(await runs.conversation())
    before = runs.journal()
    assert await refusal(approve(runs, plan)) == AT_WORK
    assert runs.statuses()[plan.id] == "pending"
    assert runs.journal() == before

    # A run that waits is not at work.
    runs.wait(run.id)
    second = await approve(runs, plan)
    assert await refusal(approve(runs, await runs.plan(await runs.conversation()))) == (
        ANALYSIS_AT_WORK
    )
    assert second.status == "running"


@pytest.mark.parametrize("next_run", ["workflow", "analysis"])
async def test_run_whose_lease_is_over_is_closed_and_logged(runs: Runs, next_run: str) -> None:
    """Plan « Une exécution au travail à la fois »: the server died. Up to the end of its lease the
    run still counts; then the next start, of either kind, ends it and logs its end, which nobody
    else will. What it had set aside stays counted (013, FR-15); its answers are erased."""
    world = runs.world
    run = await runs.launch(reserve=3_000_000)
    runs.write(run.id, "spent_micros = 500000, approvals = 1, model_calls = 4, limits = '{cost}'")
    plan = await runs.plan(await runs.conversation())

    async def start() -> None:
        await (runs.launch() if next_run == "workflow" else approve(runs, plan))

    world.clock.advance(minutes=5, seconds=59)
    async with runs.as_person(world.carole) as db:
        assert await workflow_runs.keep_running(db, run.id, now=world.now)
    world.clock.advance(minutes=5, seconds=59)
    assert await refusal(start()) == AT_WORK

    world.clock.advance(seconds=1)
    before = len(runs.journal())
    await start()

    (closed,) = [row for row in runs.rows("workflow_runs") if row["id"] == run.id]
    assert (closed["status"], closed["finished_at"], closed["answers"]) == (
        "interrupted",
        world.now,
        None,
    )
    assert runs.journal()[before] == lost(
        run, approvals=1, model_calls=4, limits="cost", cost_micros=3_500_000
    )
    async with runs.as_person(world.carole) as db:
        assert not await workflow_runs.keep_running(db, run.id, now=world.now)
        assert await workflow_runs.end(db, run.id, "failed", now=world.now) is None


async def test_analysis_whose_lease_is_over_lets_a_workflow_start(runs: Runs) -> None:
    analysis = await runs.analysis()
    runs.world.clock.advance(minutes=6)
    before = len(runs.journal())
    await runs.launch()
    assert runs.statuses() == {analysis.id: "interrupted"}
    (entry,) = runs.journal()[before:]
    assert (entry["action"], entry["stage"], entry["result"]) == (
        "agent.run",
        "analysis",
        "interrupted",
    )


async def test_stopped_run_is_logged_once(runs: Runs) -> None:
    """A run stopped while at work keeps the lease of its last call (spec 020, FR-21). It is logged
    by its stream, which knows what it used (`end`), or by the next launch once that lease is over,
    whatever its approvals. It stays « stopped », and is never logged twice."""
    world = runs.world

    async def launched_then_stopped() -> workflow_runs.Run:
        run = await runs.launch()
        runs.write(run.id, "approvals = 1")
        async with runs.as_person(world.carole) as db:
            await workflow_runs.stop(db, run.id, catalog=TEST_CATALOG, now=world.now)
            stopped = await workflow_runs.find(db, run.id)
        assert (stopped.status, stopped.answers) == ("stopped", None)
        assert stopped.lease_expires_at == world.now + timedelta(minutes=6)
        return run

    by_its_stream = await launched_then_stopped()
    async with runs.as_person(world.carole) as db:
        assert await workflow_runs.end(db, by_its_stream.id, "failed", now=world.now) == "stopped"
        assert await workflow_runs.end(db, by_its_stream.id, "failed", now=world.now) is None
        assert (await workflow_runs.find(db, by_its_stream.id)).lease_expires_at is None

    dead = await launched_then_stopped()
    before = runs.journal()
    world.clock.advance(minutes=5, seconds=59)
    last = await runs.launch()
    assert runs.journal() == before  # its stream may still be open
    async with runs.as_person(world.carole) as db:
        assert await workflow_runs.end(db, last.id, "completed", now=world.now) == "completed"
    world.clock.advance(seconds=1)
    await runs.launch()
    assert runs.run_statuses()[dead.id] == "stopped"
    assert runs.journal() == [*before, lost(dead, result="stopped", approvals=1)]


async def test_fourth_waiting_run_is_refused(runs: Runs) -> None:
    """FR-14, AC-8: three runs wait, one more launch is refused, an analysis is not. An answer given
    or a deadline over makes room."""
    world = runs.world
    waiting = []
    for _ in range(3):
        run = await runs.launch()
        runs.wait(run.id)
        waiting.append(run.id)
    assert await refusal(runs.launch()) == TOO_MANY
    assert len(runs.rows("workflow_runs")) == 3
    assert (await runs.analysis()).status == "running"

    world.clock.advance(minutes=6)
    async with runs.as_person(world.carole) as db:
        assert await workflow_runs.end(db, waiting[0], "refused", now=world.now) == "refused"
    runs.wait((await runs.launch()).id)
    assert await refusal(runs.launch()) == TOO_MANY
    world.clock.advance(hours=24)
    await runs.launch()


async def test_waiting_runs_are_counted_under_the_lock(runs: Runs) -> None:
    """A launch that waits for the lock sees the approval that the run before it now waits for."""
    world = runs.world
    for _ in range(2):
        runs.wait((await runs.launch()).id)
    third = await runs.launch()
    async with runs.as_person(world.carole) as db:
        await person_runs.lock(db)
        attempt = asyncio.create_task(runs.launch())
        await wait_for_a_blocked_transaction()
        await db.connection.exec_driver_sql(
            f"UPDATE workflow_runs SET {WAIT} WHERE id = %s",
            (world.now + timedelta(hours=24), third.id),
        )
    assert await refusal(attempt) == TOO_MANY


async def wait_for_a_blocked_transaction() -> None:
    with connect_test_database("TEST_DATABASE_URL") as conn:
        for _ in range(200):
            query = "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
            row = conn.execute(query).fetchone()
            conn.rollback()
            if row and row[0]:
                return
            await asyncio.sleep(0.02)
    raise AssertionError("no transaction waits for the lock")


async def test_two_launches_at_once_give_one_run(runs: Runs) -> None:
    """FR-14, on real connections: launches and an approval sent together; one starts, the others
    are refused with an explanation, never an error."""
    runs.workflow(runs.world.carole, runs.world.contrats)
    plan = await runs.plan(await runs.conversation())
    starts: list[Callable[[], Awaitable[Any]]] = [runs.launch] * 3
    starts.append(lambda: approve(runs, plan))

    results = await asyncio.gather(*(start() for start in starts), return_exceptions=True)

    refused = [code_of(r) for r in results if isinstance(r, BaseException)]
    assert len(refused) == 3
    assert set(refused) <= {AT_WORK, ANALYSIS_AT_WORK}
    at_work = [*runs.statuses().values(), *runs.run_statuses().values()]
    assert at_work.count("running") == 1


async def test_launch_waits_for_an_approval_in_progress(runs: Runs) -> None:
    """The same lock for both: the launch of a workflow waits for the end of the transaction that
    approves an analysis, then sees that analysis at work."""

    async def nothing_to_refuse(_: analyses.Analysis) -> None: ...

    world = runs.world
    plan = await runs.plan(await runs.conversation())
    async with runs.as_person(world.carole) as db:
        await analyses.approve(
            db,
            plan.id,
            [document.document_id for document in plan.documents],
            still_permitted=nothing_to_refuse,
            catalog=TEST_CATALOG,
            now=world.now,
        )
        attempt = asyncio.create_task(runs.launch())
        await wait_for_a_blocked_transaction()
    assert await refusal(attempt) == AT_WORK
    assert runs.rows("workflow_runs") == []


async def test_lock_of_another_person(runs: Runs) -> None:
    """The departure of a person, by an administrator, waits for the launch of that person."""
    world = runs.world
    async with runs.as_person(world.carole) as carole:
        await person_runs.lock(carole)

        async def by_alice() -> None:
            async with runs.as_person(world.alice) as db:
                await person_runs.lock(db)  # her own: free
                await person_runs.lock(db, world.eve.id)
                await person_runs.lock(db, world.carole.id)

        departure = asyncio.create_task(by_alice())
        await wait_for_a_blocked_transaction()
        assert not departure.done()
    await departure


async def test_run_of_another_person_is_not_found(runs: Runs) -> None:
    """FR-33, AC-23 (service side): for anyone else, administrators included, the run does not
    exist: same answer, nothing changed. Each query names the person and the organization itself, in
    addition to RLS. So does a launch of someone else's workflow."""
    world = runs.world
    run = await runs.launch()

    async def answers(db: RequestDb) -> None:
        for run_id in (run.id, uuid.uuid4()):
            assert await refusal(workflow_runs.find(db, run_id)) == NOT_FOUND
            assert not await workflow_runs.keep_running(db, run_id, now=world.now)
            assert await workflow_runs.end(db, run_id, "failed", now=world.now) is None
        new = workflow_runs.NewRun(
            workflow_id=run.workflow_id,
            model_id=GEMINI,
            steps=run.steps,
            answers=[],
            knowledge_base_ids=run.knowledge_base_ids,
            max_cost_micros=0,
        )
        launch = workflow_runs.create(db, new, catalog=TEST_CATALOG, now=world.now)
        assert await refusal(launch) == NOT_FOUND

    for person, org in (
        (world.alice, world.acme),
        (world.bob, world.acme),
        (world.eve, world.acme),
        (world.gina, world.globex),
    ):
        async with runs.as_person(person, org) as db:
            await answers(db)
    # The rows are visible to Carole's RLS context; the queries ask for someone else.
    for attribute, value in (("user_id", world.eve.id), ("organization_id", world.globex)):
        async with runs.as_person(world.carole) as db:
            setattr(db, attribute, value)
            await answers(db)

    async with runs.as_person(world.carole) as db:
        assert await workflow_runs.find(db, run.id) == run
