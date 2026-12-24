"""The spending limits and the Analyst (spec 013, T014 and T015; plan « Analyste »): its preparation
pays call by call; the approval of a plan sets its maximum aside in one go, which then pays for the
whole analysis, and the rest is given back whatever the end.

A model that declares no usage keeps its whole reservation: that is how a budget runs out here.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import Response
from fastapi.testclient import TestClient
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGenerationChunk

from app.api import analysis_runs
from app.services import spending
from tests.agents.bench import noted
from tests.api.analyst import (
    STAGES,
    Page,
    Worker,
    approve,
    data_of,
    events_of,
    names,
    rows,
    runs,
    write_all,
)
from tests.api.spending import (
    AGENT_ERROR,
    COST,
    GEMINI,
    OUTPUT,
    USAGE,
    Desk,
    unavailable_account,
)
from tests.api.test_analyst_runs import Blocked, approval_page
from tests.conftest import create_test_app
from tests.factories import World
from tests.fakes.models import FakeEntryModel, FakeModels

PREPARED = 2 * COST  # what a preparation costs: two calls
UNREACHED = 10**9
OTHER = str(uuid.uuid4())


@pytest.fixture
def desk(kb_world: World) -> Desk:
    for n in range(2):
        kb_world.indexed_document(kb_world.contrats, [f"Préavis {n}"], name=f"{n}.pdf")
    return Desk(kb_world)


def analyst(worker: Worker) -> FakeModels:
    return FakeModels(default=worker, usage=USAGE)


def prepared(desk: Desk, client: TestClient) -> tuple[dict[str, Any], int]:
    """A plan that waits for Eve, and what its analysis can still cost: the most announced, less
    what its preparation spent."""
    plan = data_of(events_of(desk.ask(client, "analyst")), "plan")
    (row,) = [r for r in analyses(desk) if str(r["id"]) == plan["analysis_id"]]
    assert row["spent_micros"] == PREPARED
    assert plan["max_cost_usd"] == row["max_cost_micros"] / spending.MICROS_PER_DOLLAR
    return plan, row["max_cost_micros"] - PREPARED


def analyses(desk: Desk) -> list[dict[str, Any]]:
    return rows(desk.world, "analyses", desk.person)


# --- the preparation ---


def test_preparation_stops_without_plan(desk: Desk) -> None:
    """FR-9, FR-11: enough for the first call, not for the choice of the documents: the preparation
    ends with the limit reached, without a plan and without another attempt. Once the limit is
    raised, the conversation goes on."""
    world, worker = desk.world, Worker()
    eve = world.client_as(desk.person, world.acme, models=FakeModels(default=worker))
    world.set_spending_limits(world.acme, member=2 * OUTPUT)

    events = events_of(desk.ask(eve, "analyst"))

    assert names(events) == ["metadata", "understand", "search", "select", "error", "done"]
    assert data_of(events, "error") == desk.refusal("person", free=False)
    assert worker.stages == ["understand"]
    assert rows(world, "analyses", desk.person) == []
    ((reserved, spent),) = desk.reservations()
    assert reserved == spent == desk.used[desk.person.id] <= 2 * OUTPUT
    entry = desk.last_run()
    assert (entry["outcome"], entry["details"]["result"]) == ("denied", "stopped")
    assert entry["details"]["reason"] == "spending_limit_reached"
    assert entry["details"]["model_calls"] == 1

    world.set_spending_limits(world.acme, member=10 * OUTPUT)
    thread_id = data_of(events, "metadata")["thread_id"]
    assert "plan" in names(events_of(desk.ask(eve, "analyst", thread_id=thread_id)))


# --- the approval, and what it sets aside ---


@pytest.mark.parametrize(
    ("limit", "stopped"), [("person", False), ("organization", True), ("platform", False)]
)
def test_approval_reserves_once_and_gives_back(desk: Desk, limit: str, stopped: bool) -> None:
    """AC-10 (FR-14, FR-17, FR-20): one millionth is missing for the maximum: the approval is
    refused with that amount, and with what is left only if the limit is the person's own; nothing
    is read, the plan still waits. Once the limit is raised, the maximum is set aside, no other
    message can use it, and the rest is given back when the analysis ends, or is stopped."""
    world = desk.world
    during: list[tuple[int, httpx.Response]] = []

    def reading(messages: list[BaseMessage]) -> str:
        during.append((desk.used[desk.person.id], desk.ask(eve, "rag")))
        if stopped:
            assert eve.post(f"/api/analyses/{plan['analysis_id']}/stop").status_code == 204
        return noted(messages)

    worker = Worker(read=reading)
    models = analyst(worker)
    plan, needed = prepared(desk, world.client_as(desk.person, world.acme, models=models))
    before = desk.reservations()

    def client(room: int) -> TestClient:
        """Eve, once `limit` leaves `room` for the analysis."""
        settings = {}
        if limit == "platform":
            settings["platform_monthly_cap_usd"] = (PREPARED + room) / spending.MICROS_PER_DOLLAR
        else:
            name = "member" if limit == "person" else limit
            world.set_spending_limits(world.acme, **{name: PREPARED + room})
        return world.client_as(desk.person, world.acme, models=models, settings=settings)

    refused = approve(client(UNREACHED), {**plan, "documents": [{"document_id": OTHER}]})
    assert refused.json()["code"] == "documents_not_in_plan"
    assert desk.used == {desk.person.id: PREPARED}  # what is not approved sets nothing aside

    refused = approve(client(needed - 1), plan)
    expected = desk.refusal(limit, free=False)
    expected["spending"]["needed_usd"] = needed / spending.MICROS_PER_DOLLAR
    if limit == "person":
        expected["spending"]["available_usd"] = (needed - 1) / spending.MICROS_PER_DOLLAR
    assert (refused.status_code, refused.json()) == (409, expected)
    assert worker.stages == ["understand", "select"]
    assert [row["status"] for row in analyses(desk)] == ["pending"]
    readings = rows(world, "analysis_documents", desk.person)
    assert {row["reading"] for row in readings} == {"planned"}
    assert (desk.used, desk.reservations()) == ({desk.person.id: PREPARED}, before)
    entry = desk.last_run()
    assert (entry["outcome"], entry["details"]["result"]) == ("denied", "refused")
    assert entry["details"]["reason"] == "spending_limit_reached"
    assert entry["details"]["spending_limit"] == limit
    assert "cost_micros" not in entry["details"]

    eve = client(needed)
    events = events_of(approve(eve, plan))

    assert names(events)[-2] == ("error" if stopped else "final")
    calls = worker.stages[2:]
    assert calls == (["read"] if stopped else ["read", "read", "write"])
    for used, other in during:
        assert used == PREPARED + needed
        assert (other.status_code, other.json()) == (409, desk.refusal(limit))
    assert desk.used == {desk.person.id: PREPARED + len(calls) * COST}
    assert desk.reservations() == [*before, (needed, len(calls) * COST)]


@pytest.mark.parametrize("end", ["failed", "closed", "never started"])
async def test_rest_is_given_back_whatever_the_end(desk: Desk, end: str) -> None:
    """FR-14, FR-15: also when the model fails, when the page is closed during a call, whose cost
    is then unknown, and when the person was gone before the first event."""
    world, worker = desk.world, Worker(write=lambda messages: "")
    blocked = Blocked(noted)
    if end == "closed":
        worker.steps["read"] = blocked
    app = create_test_app(
        world.clock, world.fake_google, models=analyst(worker), embedder=world.embedder
    )

    def gone(message: dict[str, Any]) -> None:
        raise OSError("the client went away")

    options: dict[str, Any] = {"on_message": gone} if end == "never started" else {}
    async with app.router.lifespan_context(app):
        _, page = await approval_page(app, world, **options)
        if end == "closed":
            await close_during(page, blocked)
        elif end == "never started":
            with pytest.raises(BaseException):  # noqa: B017 - whatever the server makes of it
                await page.read()
        else:
            assert names((await page.read()).events)[-2] == "error"

    used = world.spending(world.acme)[world.carole.id] - PREPARED
    (_, _, (reserved, spent)) = desk.reservations(world.carole)
    assert spent == used < reserved
    assert desk.last_run()["details"]["cost_micros"] == used
    if end == "closed":
        assert used > OUTPUT
    else:
        assert used == (4 * COST if end == "failed" else 0)  # two readings, two attempts to write


async def close_during(page: Page, blocked: Blocked) -> None:
    reading = asyncio.create_task(page.read())
    try:
        await blocked.reached()
        page.closed.set()
        await page.over.wait()
    finally:
        blocked.release.set()
    await reading


def test_lowered_limit_does_not_stop_a_running_analysis(desk: Desk) -> None:
    """AC-11 (FR-2, FR-14): Bob lowers the limit of Eve under what is spent while the analysis
    reads: it ends as usual; the next message of Eve is refused."""
    world = desk.world

    def reading(messages: list[BaseMessage]) -> str:
        world.set_spending_limit(world.acme, desk.person, 0)
        return noted(messages)

    worker = Worker(read=reading)
    eve = world.client_as(desk.person, world.acme, models=analyst(worker))
    plan, _ = prepared(desk, eve)
    final = data_of(events_of(approve(eve, plan)), "final")

    assert (final["outcome"], final["limits"], final["incomplete"]) == ("answered", [], False)
    assert desk.used == {desk.person.id: PREPARED + 3 * COST}
    refused = desk.ask(eve, "analyst")
    assert (refused.status_code, refused.json()) == (409, desk.refusal("person", free=False))


class BreaksOff(FakeEntryModel):
    """Streams its answers, as the real clients do. A reading breaks off after a first usage,
    without saying why it ended: nobody knows what it cost, so the whole call stays counted."""

    streaming: bool = True

    async def _astream(
        self, messages: list[BaseMessage], *args: Any, **kwargs: Any
    ) -> AsyncIterator[ChatGenerationChunk]:
        async for chunk in super()._astream(messages, *args, **kwargs):
            if STAGES[str(messages[0].content)] == "read":
                chunk.message.response_metadata = {}
            yield chunk


def test_analysis_whose_calls_break_off_ends_as_a_limit_reached(desk: Desk) -> None:
    """FR-7, FR-14: calls that break off use up what the approval set aside. The analysis stops
    reading while there is still enough to write, gives a result that says « cost » and
    « incomplete », and never fails for want of money. Its log and its account agree."""
    world, worker = desk.world, Worker()
    for n in range(2, 10):
        world.indexed_document(world.contrats, [f"Préavis {n}"], name=f"{n}.pdf")
    model = BreaksOff(model_id=GEMINI, messages=iter(()))
    model._compute, model._usage = worker, USAGE
    eve = world.client_as(desk.person, world.acme, models=lambda _entry: model)  # type: ignore[arg-type]
    plan, needed = prepared(desk, eve)
    assert len(plan["documents"]) * OUTPUT > needed  # not enough to have them all break off

    events = events_of(approve(eve, plan))

    assert [data for name, data in events if name == "error"] == []
    final = data_of(events, "final")
    assert (final["outcome"], final["limits"], final["incomplete"]) == ("answered", ["cost"], True)
    readings = [reading["reading"] for reading in final["readings"]]
    assert readings.count("unread") > 0 and "full" in readings
    assert worker.stages[-1] == "write"
    details = desk.last_run()["details"]
    assert (details["result"], details["limits"]) == ("completed", "cost")
    assert details["cost_micros"] == desk.used[desk.person.id] - PREPARED <= needed
    assert details["cost_micros"] > readings.count("full") * OUTPUT


def test_crashed_analysis_stays_counted(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-15: the server stops once the approval is committed: the whole maximum stays counted, also
    once the lease is over and another analysis starts, which pays for itself."""
    world, worker = desk.world, Worker()
    eve = world.client_as(desk.person, world.acme, models=analyst(worker))
    lost, needed = prepared(desk, eve)
    with monkeypatch.context() as server:
        server.setattr(analysis_runs, "analysis", lambda *args, **kwargs: Response())
        assert approve(eve, lost).status_code == 200
    assert desk.used == {desk.person.id: PREPARED + needed}

    plan, _ = prepared(desk, eve)
    world.clock.advance(minutes=6)
    assert names(events_of(approve(eve, plan)))[-2] == "final"

    assert desk.used == {desk.person.id: 2 * PREPARED + needed + 3 * COST}
    assert (needed, None) in desk.reservations()
    logged = [run["cost_micros"] for run in runs(world) if run["action"] == "agent.run"]
    assert logged == [PREPARED, PREPARED, needed, 3 * COST]
    statuses = {str(row["id"]): row["status"] for row in analyses(desk)}
    assert statuses == {lost["analysis_id"]: "interrupted", plan["analysis_id"]: "completed"}


def test_account_lost_at_the_approval_starts_nothing(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-10: the account cannot be used: a generic error, and the plan still waits."""
    world, worker = desk.world, Worker()
    eve = world.client_as(desk.person, world.acme, models=analyst(worker))
    plan, _ = prepared(desk, eve)
    with unavailable_account(world, monkeypatch):
        failed = approve(eve, plan)
    assert (failed.status_code, failed.json()) == (500, AGENT_ERROR)
    assert worker.stages == ["understand", "select"]
    assert [row["status"] for row in analyses(desk)] == ["pending"]
    assert desk.used == {desk.person.id: PREPARED}


def test_result_is_kept_when_the_rest_cannot_be_given_back(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Plan « Rendre »: the account cannot be used at the end: the person paid for the result and
    receives it; everything set aside stays counted."""
    world = desk.world
    lost = unavailable_account(world, monkeypatch)

    def writing(messages: list[BaseMessage]) -> str:
        lost.__enter__()
        return write_all(messages)

    eve = world.client_as(desk.person, world.acme, models=analyst(Worker(write=writing)))
    plan, needed = prepared(desk, eve)
    events = events_of(approve(eve, plan))
    lost.__exit__(None, None, None)

    assert data_of(events, "final")["outcome"] == "answered"
    assert [row["status"] for row in analyses(desk)] == ["completed"]
    assert desk.used == {desk.person.id: PREPARED + needed}
    assert (needed, None) in desk.reservations()
    assert desk.last_run()["details"]["cost_micros"] == needed
    assert "spending_not_settled" in caplog.text
