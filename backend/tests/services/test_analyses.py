"""The plan of an analysis, its approval and its end (spec 012, T007 to T009; plan « Flux d'une
analyse », « Statuts », « Verrous »; ADR-0014).

The service is called as the routes will call it: each step in a transaction of its own, under the
person's context. The conversations are Carole's in Acme unless told otherwise.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import timedelta
from typing import Any

import pytest
from psycopg.rows import dict_row
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.errors import ApiError
from app.db.context import RequestDb, organization_transaction
from app.services import analyses, conversations
from tests.conftest import create_test_engine
from tests.db.conftest import set_context
from tests.factories import Person, World
from tests.fakes.catalog import TEST_CATALOG
from tests.services.test_drive_access import principal_of

GEMINI = "google_genai:gemini-test"


class Desk:
    """The analyses of the world, each step in its own transaction."""

    def __init__(self, world: World, engine: AsyncEngine) -> None:
        self.world, self.engine = world, engine

    def as_person(
        self, person: Person, org: uuid.UUID | None = None
    ) -> AbstractAsyncContextManager[RequestDb]:
        return organization_transaction(self.engine, principal_of(person), org or self.world.acme)

    async def conversation(self, person: Person | None = None) -> uuid.UUID:
        async with self.as_person(person or self.world.carole) as db:
            return await conversations.create(
                db,
                analyses.AGENT_NAME,
                GEMINI,
                self.world.now,
                knowledge_base_ids=[self.world.contrats.id],
            )

    async def plan(
        self,
        conversation_id: uuid.UUID,
        *,
        request: str = "Compare les préavis",
        documents: Sequence[uuid.UUID] | None = None,
        person: Person | None = None,
    ) -> analyses.Analysis:
        documents = [uuid.uuid4() for _ in range(3)] if documents is None else documents
        async with self.as_person(person or self.world.carole) as db:
            return await analyses.record_plan(
                db,
                conversation_id,
                analyses.NewPlan(
                    request=request,
                    understanding="Comparer les préavis des contrats",
                    documents=[
                        analyses.PlannedReading(d, self.world.contrats.id, 900, 1_200)
                        for d in documents
                    ],
                    searches_used=2,
                    spent_micros=1_500,
                    max_cost_micros=50_000,
                    limits=["volume"],
                ),
                catalog=TEST_CATALOG,
                now=self.world.now,
            )

    def rows(self, table: str, person: Person | None = None) -> list[dict[str, Any]]:
        """The rows of `table` that `person` sees, as `forge_app`."""
        conn = self.world.conn
        set_context(conn, org=self.world.acme, user=(person or self.world.carole).id)
        with conn.cursor(row_factory=dict_row) as cursor:
            found = cursor.execute(f"SELECT * FROM {table}").fetchall()  # type: ignore[arg-type]
        conn.commit()
        return found

    def statuses(self) -> dict[uuid.UUID, str]:
        return {row["id"]: row["status"] for row in self.rows("analyses")}

    def readings(self, analysis_id: uuid.UUID) -> dict[uuid.UUID, str]:
        rows = self.rows("analysis_documents")
        return {r["document_id"]: r["reading"] for r in rows if r["analysis_id"] == analysis_id}

    def journal(self) -> list[dict[str, Any]]:
        return [
            {"action": entry["action"], "outcome": entry["outcome"], **entry["details"]}
            for entry in self.world.audit(self.world.acme)
        ]


@pytest.fixture
async def desk(kb_world: World) -> AsyncIterator[Desk]:
    engine = create_test_engine()
    try:
        yield Desk(kb_world, engine)
    finally:
        await engine.dispose()


def decided(decision: str, *, kept: int, removed: int) -> dict[str, Any]:
    """The entry of a decision: closed values and numbers, never the request nor a document."""
    return {
        "action": "agent.plan_decided",
        "outcome": "success",
        "decision": decision,
        "model_id": GEMINI,
        "provider": "google_genai",
        "documents_kept": kept,
        "documents_removed": removed,
    }


# --- T007 ---


async def test_new_plan_abandons_the_previous_one(desk: Desk) -> None:
    """FR-5, FR-23, AC-3 (service side): one plan waits per conversation, the last one shown. A
    new message abandons it at once, even when no plan follows; another conversation keeps its
    own. Each abandonment is logged once."""
    world = desk.world
    conversation, other = await desk.conversation(), await desk.conversation()
    documents = [uuid.uuid4() for _ in range(3)]
    first = await desk.plan(conversation, documents=documents)
    elsewhere = await desk.plan(other)

    assert (first.expires_at, first.max_cost_micros) == (
        world.now + timedelta(hours=1),
        50_000,
    )
    (row,) = [r for r in desk.rows("analyses") if r["id"] == first.id]
    assert (row["request"], row["limits"], row["searches_used"], row["spent_micros"]) == (
        "Compare les préavis",
        ["volume"],
        2,
        1_500,
    )
    stored = [r for r in desk.rows("analysis_documents") if r["analysis_id"] == first.id]
    assert {
        r["position"]: (
            r["document_id"],
            r["planned_characters"],
            r["total_characters"],
            r["reading"],
        )
        for r in stored
    } == {n: (d, 900, 1_200, "planned") for n, d in enumerate(documents)}

    second = await desk.plan(conversation)
    assert desk.statuses() == {
        first.id: "abandoned",
        second.id: "pending",
        elsewhere.id: "pending",
    }

    async with desk.as_person(world.carole) as db:  # a message is sent: nothing proposed yet
        await analyses.abandon_pending(db, conversation, catalog=TEST_CATALOG, now=world.now)
        await analyses.abandon_pending(db, conversation, catalog=TEST_CATALOG, now=world.now)
    assert desk.statuses()[second.id] == "abandoned"
    assert desk.journal() == [decided("abandoned", kept=0, removed=3)] * 2


async def test_two_plans_at_once_leave_one_waiting(desk: Desk) -> None:
    """Plan « Verrous »: two messages prepared at the same time in one conversation; both plans
    are recorded, and only the last one waits."""
    conversation = await desk.conversation()
    plans = await asyncio.gather(*(desk.plan(conversation) for _ in range(4)))
    statuses = desk.statuses()
    assert sorted(statuses[plan.id] for plan in plans) == ["abandoned"] * 3 + ["pending"]


async def test_history_keeps_requests_without_result(desk: Desk) -> None:
    """FR-23, AC-19: the next request is understood from the previous ones, oldest first, the last
    ones only; those without a result are there with none, the answers without their markers."""
    world = desk.world
    conversation, other = await desk.conversation(), await desk.conversation()
    for request in ("Première", "Refusée", "Terminée"):
        plan = await desk.plan(conversation, request=request)
        world.clock.advance(minutes=1)
    await desk.plan(other, request="Ailleurs")
    async with desk.as_person(world.carole) as db:
        message = await conversations.append_exchange(
            db,
            conversation,
            question="Terminée",
            answer="Trois mois [1].",
            outcome="answered",
            citations=[],
            partial_access=None,
            now=world.now,
        )
    set_context(world.conn, org=world.acme, user=world.carole.id)
    world.conn.execute(
        "UPDATE analyses SET status = 'completed', message_id = %s WHERE id = %s",
        (message, plan.id),
    )
    world.conn.commit()

    async with desk.as_person(world.carole) as db:
        assert await analyses.history(db, conversation, 10) == [
            ("Première", None),
            ("Refusée", None),
            ("Terminée", "Trois mois."),
        ]
        assert await analyses.history(db, conversation, 1) == [("Terminée", "Trois mois.")]


async def test_plan_of_another_person_is_not_found(desk: Desk) -> None:
    """FR-21, AC-17 (service side): Alice (Owner), Bob (Admin), Eve (reader of the same base) and
    Gina (Globex) get the answer of an analysis that does not exist, and change nothing. Each query
    names the person and the organization itself, in addition to RLS."""
    world = desk.world
    conversation = await desk.conversation()
    plan = await desk.plan(conversation)

    async def answers(db: RequestDb) -> None:
        for analysis_id in (plan.id, uuid.uuid4()):
            with pytest.raises(ApiError) as refused:
                await analyses.find(db, analysis_id)
            assert (refused.value.status_code, refused.value.code) == (
                404,
                "conversation_not_found",
            )
        assert await analyses.history(db, conversation, 10) == []
        await analyses.abandon_pending(db, conversation, catalog=TEST_CATALOG, now=world.now)

    for person, org in (
        (world.alice, world.acme),
        (world.bob, world.acme),
        (world.eve, world.acme),
        (world.gina, world.globex),
    ):
        async with desk.as_person(person, org) as db:
            await answers(db)

    # The rows are visible to Carole's RLS context; the queries ask for someone else.
    for attribute, value in (("user_id", world.eve.id), ("organization_id", world.globex)):
        async with desk.as_person(world.carole) as db:
            setattr(db, attribute, value)
            await answers(db)

    async with desk.as_person(world.carole) as db:
        found = await analyses.find(db, plan.id)
    assert (found.id, found.status, found.request) == (plan.id, "pending", "Compare les préavis")
    assert found.model_id == GEMINI
    assert [d.document_id for d in found.documents] == [d.document_id for d in plan.documents]
    assert desk.journal() == []


# --- T008 ---


async def permitted(plan: analyses.Analysis) -> None:
    """The bases and the model of the plan are still permitted (checked by the route)."""


async def approve(
    desk: Desk,
    plan: analyses.Analysis,
    documents: Sequence[uuid.UUID] | None = None,
    *,
    person: Person | None = None,
    still_permitted: analyses.StillPermitted = permitted,
) -> analyses.Analysis:
    kept = [d.document_id for d in plan.documents] if documents is None else documents
    async with desk.as_person(person or desk.world.carole) as db:
        return await analyses.approve(
            db,
            plan.id,
            kept,
            still_permitted=still_permitted,
            catalog=TEST_CATALOG,
            now=desk.world.now,
        )


async def refuse(desk: Desk, plan: analyses.Analysis, person: Person | None = None) -> None:
    async with desk.as_person(person or desk.world.carole) as db:
        await analyses.refuse(db, plan.id, catalog=TEST_CATALOG, now=desk.world.now)


def code_of(error: Any) -> tuple[int, str]:
    assert isinstance(error, ApiError), repr(error)
    return error.status_code, error.code


async def refusal(attempt: Any) -> tuple[int, str]:
    with pytest.raises(ApiError) as refused:
        await attempt
    return code_of(refused.value)


NOT_FOUND = (404, "conversation_not_found")
NOT_PENDING = (409, "plan_not_pending")
RUNNING = (409, "analysis_already_running")
NOT_IN_PLAN = (422, "documents_not_in_plan")


@pytest.mark.parametrize("case", ["same_plan", "two_conversations"])
async def test_concurrent_approvals_start_one_analysis(desk: Desk, case: str) -> None:
    """FR-5, FR-13, AC-3, AC-10 (service side): a double click, or two conversations approved at
    once: one analysis starts, the others are refused with an explanation, never an error."""
    first = await desk.plan(await desk.conversation())
    plans = [first] * 3
    if case == "two_conversations":
        plans = [first, *[await desk.plan(await desk.conversation()) for _ in range(2)]]

    async def slowly(plan: analyses.Analysis) -> None:
        await asyncio.sleep(0.3)  # every approval is there before the first one ends

    results = await asyncio.gather(
        *(approve(desk, plan, still_permitted=slowly) for plan in plans), return_exceptions=True
    )

    started = [r for r in results if isinstance(r, analyses.Analysis)]
    refused = [code_of(r) for r in results if not isinstance(r, analyses.Analysis)]
    assert len(started) == 1
    assert refused == [NOT_PENDING if case == "same_plan" else RUNNING] * 2
    assert sorted(desk.statuses().values()) == (
        ["running"] if case == "same_plan" else ["pending", "pending", "running"]
    )
    assert desk.journal() == [decided("approved", kept=3, removed=0)]


async def test_approval_refusals_leave_the_plan_pending(desk: Desk) -> None:
    """FR-4, FR-5, AC-2, AC-3 (service side): the checks in the order of the plan; a refusal
    starts nothing, and the plan can still be approved: once, without the documents removed."""
    world = desk.world
    running = await desk.plan(await desk.conversation())
    await approve(desk, running)
    plan = await desk.plan(await desk.conversation())
    ids = [document.document_id for document in plan.documents]
    before = desk.journal()
    seen: list[uuid.UUID] = []

    async def forbidden(asked: analyses.Analysis) -> None:
        seen.append(asked.id)
        raise ApiError(409, "conversation_model_not_confidential", "No.")

    for person in (world.alice, world.bob, world.eve):
        assert await refusal(approve(desk, plan, person=person)) == NOT_FOUND
        assert await refusal(refuse(desk, plan, person)) == NOT_FOUND
    for wrong in ([], [*ids, uuid.uuid4()], [running.documents[0].document_id]):
        attempt = approve(desk, plan, wrong, still_permitted=forbidden)
        assert await refusal(attempt) == NOT_IN_PLAN
    assert seen == []
    attempt = approve(desk, plan, still_permitted=forbidden)
    assert await refusal(attempt) == (409, "conversation_model_not_confidential")
    assert seen == [plan.id]
    assert await refusal(approve(desk, plan)) == RUNNING
    assert desk.statuses()[plan.id] == "pending"
    assert set(desk.readings(plan.id).values()) == {"planned"}
    assert desk.journal() == before

    set_context(world.conn, org=world.acme, user=world.carole.id)
    world.conn.execute(
        "UPDATE analyses SET status = 'completed', lease_expires_at = NULL WHERE id = %s",
        (running.id,),
    )
    world.conn.commit()
    started = await approve(desk, plan, [ids[2], ids[0]])
    assert (started.status, started.lease_expires_at) == (
        "running",
        world.now + timedelta(minutes=6),
    )
    assert [d.document_id for d in started.documents] == [ids[0], ids[2]]  # in the plan's order
    assert desk.readings(plan.id) == {ids[0]: "planned", ids[1]: "removed", ids[2]: "planned"}
    assert desk.journal() == [*before, decided("approved", kept=2, removed=1)]
    assert await refusal(approve(desk, plan)) == NOT_PENDING
    assert await refusal(refuse(desk, plan)) == NOT_PENDING


async def test_refused_plan_cannot_be_approved(desk: Desk) -> None:
    """FR-4, AC-1 (service side)."""
    plan = await desk.plan(await desk.conversation())
    await refuse(desk, plan)
    assert desk.statuses() == {plan.id: "refused"}
    assert await refusal(approve(desk, plan)) == NOT_PENDING
    assert await refusal(refuse(desk, plan)) == NOT_PENDING
    assert desk.journal() == [decided("refused", kept=0, removed=3)]


@pytest.mark.parametrize("answer", [approve, refuse])
async def test_expired_plan_is_abandoned_and_logged(desk: Desk, answer: Any) -> None:
    """FR-5, plan « Statuts »: one hour after it was shown, the plan can be answered no more. It
    becomes « abandoned », logged once, although the request is refused."""
    world = desk.world
    plan = await desk.plan(await desk.conversation())
    world.clock.advance(hours=1)
    for _ in range(2):
        assert await refusal(answer(desk, plan)) == NOT_PENDING
        assert desk.statuses() == {plan.id: "abandoned"}
        assert desk.journal() == [decided("abandoned", kept=0, removed=3)]


async def test_expired_lease_lets_another_analysis_start(desk: Desk) -> None:
    """Plan « Bail », C3: the server died during an analysis. Up to the end of its lease it still
    counts as running; then the next approval ends it as interrupted and logs its end, which
    nobody else will, without any token count."""
    world = desk.world
    lost = await desk.plan(await desk.conversation())
    await approve(desk, lost)
    plan = await desk.plan(await desk.conversation())
    world.clock.advance(minutes=5, seconds=59)
    assert await refusal(approve(desk, plan)) == RUNNING

    world.clock.advance(seconds=1)
    await approve(desk, plan)

    assert desk.statuses() == {lost.id: "interrupted", plan.id: "running"}
    assert desk.journal() == [
        decided("approved", kept=3, removed=0),
        {
            "action": "agent.run",
            "outcome": "error",
            "stage": "analysis",
            "result": "interrupted",
            "mode": "stream",
            "model_id": GEMINI,
            "provider": "google_genai",
        },
        decided("approved", kept=3, removed=0),
    ]


# --- T009 ---


async def running_analysis(desk: Desk) -> analyses.Analysis:
    return await approve(desk, await desk.plan(await desk.conversation()))


async def finish(desk: Desk, analysis: analyses.Analysis) -> uuid.UUID | None:
    """The end of a complete analysis: the first document read whole, the second in part, nothing
    said of the third."""
    full, partial, _ = (d.document_id for d in analysis.documents)
    async with desk.as_person(desk.world.carole) as db:
        return await analyses.finish(
            db,
            analysis,
            answer="Trois mois [1].",
            outcome="answered",
            citations=[],
            readings={full: "full", partial: "partial", uuid.uuid4(): "full"},
            limits=["volume", "cost"],
            truncated=True,
            now=desk.world.now,
        )


async def test_finished_analysis_writes_everything_or_nothing(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-9, FR-22, plan « Lecture et rédaction », step 5: the status, the exchange and how each
    document was read are written together; a failure leaves nothing. A document without a
    reading is « unread »."""
    world = desk.world
    analysis = await running_analysis(desk)
    full, partial, unread = (d.document_id for d in analysis.documents)

    async def fails(*args: Any) -> None:
        raise RuntimeError("the database went away")

    with monkeypatch.context() as patch:
        patch.setattr(analyses, "_set_reading", fails)
        with pytest.raises(RuntimeError):
            await finish(desk, analysis)
    assert desk.statuses() == {analysis.id: "running"}
    assert desk.rows("conversation_messages") == []
    assert set(desk.readings(analysis.id).values()) == {"planned"}

    world.clock.advance(minutes=3)
    message_id = await finish(desk, analysis)

    (row,) = desk.rows("analyses")
    assert (row["status"], row["message_id"], row["finished_at"], row["lease_expires_at"]) == (
        "completed",
        message_id,
        world.now,
        None,
    )
    assert row["limits"] == ["volume", "cost"]
    assert desk.readings(analysis.id) == {full: "full", partial: "partial", unread: "unread"}
    messages = {m["role"]: m for m in desk.rows("conversation_messages")}
    assert messages["user"]["content"] == "Compare les préavis"
    assert (messages["assistant"]["id"], messages["assistant"]["content"]) == (
        message_id,
        "Trois mois [1].",
    )

    assert await finish(desk, analysis) is None  # once
    assert len(desk.rows("conversation_messages")) == 2


@pytest.mark.parametrize("case", ["stopped", "failed", "superseded"])
async def test_stopped_or_superseded_analysis_cannot_write(desk: Desk, case: str) -> None:
    """FR-14, AC-9 (service side), C3: once stopped, failed, or replaced after its lease, an
    analysis is told so before its next call to the model, and its result is never recorded."""
    world = desk.world
    analysis = await running_analysis(desk)
    async with desk.as_person(world.carole) as db:
        assert await analyses.keep_running(db, analysis.id, now=world.now)
        if case == "stopped":
            await analyses.stop(db, analysis.id)
        if case == "failed":
            assert await analyses.end(db, analysis.id, "failed", now=world.now)
    if case == "superseded":
        world.clock.advance(minutes=6)
        await running_analysis(desk)
    journal = desk.journal()

    async with desk.as_person(world.carole) as db:
        assert not await analyses.keep_running(db, analysis.id, now=world.now)
        assert not await analyses.end(db, analysis.id, "failed", now=world.now)
    assert await finish(desk, analysis) is None

    assert desk.statuses()[analysis.id] == ("failed" if case == "failed" else "interrupted")
    assert desk.rows("conversation_messages") == []
    assert set(desk.readings(analysis.id).values()) == {"planned"}
    assert desk.journal() == journal


@pytest.mark.parametrize("case", ["alone", "stopped", "stopped late", "stream dead", "superseded"])
async def test_each_end_is_logged_once(desk: Desk, case: str) -> None:
    """FR-24, AC-9, C3: the end of an analysis is logged by its stream, which `close` tells how it
    ended; « interrupted » once its person stopped it, whatever the stream was about to say, even
    after another analysis was approved: it alone knows what was used. When the stream is dead, an
    approval logs it, once no stream can be open any more. Never both."""
    world = desk.world
    analysis = await running_analysis(desk)
    plan = await desk.plan(await desk.conversation())
    before = len(desk.journal())

    async def close() -> Any:
        async with desk.as_person(world.carole) as db:
            return await analyses.close(db, analysis.id, "failed", now=world.now)

    if case in ("stopped", "stopped late", "stream dead"):
        async with desk.as_person(world.carole) as db:
            await analyses.stop(db, analysis.id)
        assert desk.statuses()[analysis.id] == "interrupted"
    if case in ("superseded", "stream dead"):
        world.clock.advance(minutes=6 if case == "superseded" else 96)
        plan = await desk.plan(plan.conversation_id)
        before += 1  # the plan abandoned

    if case in ("alone", "stopped"):
        assert await close() == ("failed" if case == "alone" else "interrupted")
    await approve(desk, plan)
    assert await close() == ("interrupted" if case == "stopped late" else None)

    logged = [e["action"] for e in desk.journal()[before:]]
    by_the_approval = ["agent.run"] if case in ("stream dead", "superseded") else []
    assert logged == [*by_the_approval, "agent.plan_decided"]
    assert desk.statuses()[analysis.id] == ("failed" if case == "alone" else "interrupted")


async def test_running_analysis_keeps_its_lease(desk: Desk) -> None:
    """Plan « Bail »: extended before each call, a long analysis is never replaced."""
    world = desk.world
    analysis = await running_analysis(desk)
    plan = await desk.plan(await desk.conversation())
    for _ in range(4):
        world.clock.advance(minutes=5)
        async with desk.as_person(world.carole) as db:
            assert await analyses.keep_running(db, analysis.id, now=world.now)
    world.clock.advance(minutes=5)
    assert await refusal(approve(desk, plan)) == RUNNING


async def test_only_its_person_can_stop_it(desk: Desk) -> None:
    """FR-21, AC-17 (service side): for anyone else the analysis does not exist, and it goes on.
    Its person can stop it twice, or too late, without an error nor an effect."""
    world = desk.world
    analysis = await running_analysis(desk)

    async def others_cannot(db: RequestDb) -> None:
        for analysis_id in (analysis.id, uuid.uuid4()):
            assert await refusal(analyses.stop(db, analysis_id)) == NOT_FOUND
        assert not await analyses.keep_running(db, analysis.id, now=world.now)
        assert not await analyses.end(db, analysis.id, "interrupted", now=world.now)

    for person, org in (
        (world.alice, world.acme),
        (world.bob, world.acme),
        (world.eve, world.acme),
        (world.gina, world.globex),
    ):
        async with desk.as_person(person, org) as db:
            await others_cannot(db)
    for attribute, value in (("user_id", world.eve.id), ("organization_id", world.globex)):
        async with desk.as_person(world.carole) as db:
            setattr(db, attribute, value)
            await others_cannot(db)
    assert desk.statuses() == {analysis.id: "running"}

    for _ in range(2):
        async with desk.as_person(world.carole) as db:
            await analyses.stop(db, analysis.id)
        assert desk.statuses() == {analysis.id: "interrupted"}
    done = await running_analysis(desk)
    await finish(desk, done)
    waiting = await desk.plan(await desk.conversation())
    for finished in (done, waiting):
        async with desk.as_person(world.carole) as db:
            await analyses.stop(db, finished.id)
    assert desk.statuses() == {
        analysis.id: "interrupted",
        done.id: "completed",
        waiting.id: "pending",
    }


async def test_nothing_to_read_is_recorded_without_a_plan(desk: Desk) -> None:
    """FR-6, AC-4 (service side): the exchange is kept, there is nothing to approve, and the plan
    that waited before is abandoned."""
    world = desk.world
    conversation = await desk.conversation()
    previous = await desk.plan(conversation)
    async with desk.as_person(world.carole) as db:
        message_id = await analyses.record_empty(
            db,
            conversation,
            analyses.NewPlan("Et le loyer ?", "Trouver le loyer", [], 1, 300, 300, []),
            answer="",
            outcome="no_documents",
            catalog=TEST_CATALOG,
            now=world.now,
        )
    (row,) = [r for r in desk.rows("analyses") if r["id"] != previous.id]
    assert (row["status"], row["message_id"], row["finished_at"]) == (
        "empty",
        message_id,
        world.now,
    )
    assert desk.statuses()[previous.id] == "abandoned"
    kept = sorted(desk.rows("conversation_messages"), key=lambda message: message["seq"])
    assert [m["content"] for m in kept] == ["Et le loyer ?", ""]
