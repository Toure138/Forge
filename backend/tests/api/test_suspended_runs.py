"""Work that has begun stops when the deletion of its organization is asked (spec 030, FR-5; plan
P4; AC-4): nothing leaves any more for a model nor for Google, and what was spent stays counted.

An Owner asks for the deletion while the model answers: `Suspending` does it, from inside a call."""

import asyncio
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.blocks import limits
from app.auth.dependencies import Principal
from app.core.aio import selector_loop_factory
from app.core.authz import OrganizationSuspended
from app.db.context import request_transaction
from app.services import drive_access, result_exports, spending
from tests.api.analyst import GEMINI, Worker, allow, approve, ask, called, data_of, events_of
from tests.api.proposals import BAD, Counter
from tests.api.result_exports import (
    RUNS,
    authorize_export,
    code_of,
    creation_requests,
    final,
    finished_run,
    sending,
)
from tests.api.test_copilot_setting import SETTING as COPILOT_SETTING
from tests.api.test_suspended_routes import DELETION
from tests.api.workflow import Office
from tests.conftest import create_test_engine
from tests.copilot import ask as ask_copilot
from tests.copilot import linked_browser, page
from tests.factories import World
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import read, search, write

USAGE = (1_000, 100)


class Suspending:
    """The answers of a fake model, the `at`-th of which comes once an Owner asked for the
    deletion of Acme."""

    def __init__(self, world: World, reply: Callable[..., Any], at: int = 1) -> None:
        self.alice = world.client_as(world.alice, world.acme)
        self.reply, self.at, self.calls = reply, at, 0

    def suspend(self) -> None:
        assert self.alice.post(DELETION, json={"name": "Acme"}).status_code == 200

    def __call__(self, messages: list[BaseMessage]) -> AIMessage | str:
        self.calls += 1
        if self.calls == self.at:
            self.suspend()
        answer: AIMessage | str = self.reply(messages)
        return answer


@pytest.fixture
def office(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    allow(kb_world, GEMINI)
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    kb_world.indexed_document(kb_world.contrats, ["Le préavis de résiliation est de trois mois."])
    return kb_world


def last_run(world: World, action: str = "agent.run") -> dict[str, Any]:
    entry = [e for e in world.audit(world.acme) if e["action"] == action][-1]
    details: dict[str, Any] = entry["details"]
    return details


def stopped(world: World, suspending: Suspending, calls: int) -> None:
    """`calls` calls to the model and not one more; the run is logged with its reason, and what it
    spent is counted for its person."""
    assert suspending.calls == calls
    details = last_run(world)
    assert (details["result"], details["reason"]) == ("stopped", "organization_suspended")
    assert details["cost_micros"] > 0
    assert world.spending(world.acme)[world.carole.id] >= details["cost_micros"]


def tool_call(messages: list[BaseMessage]) -> AIMessage:
    return called("get_current_time")


def cites(messages: list[BaseMessage]) -> str:
    return "Trois mois [1]."


@pytest.mark.parametrize("mode", ["invoke", "stream"])
@pytest.mark.parametrize("agent", ["assistant", "rag"])
def test_an_answer_stops(office: World, agent: str, mode: str) -> None:
    world = office
    suspending = Suspending(world, tool_call if agent == "assistant" else cites)
    models = FakeModels(default=suspending, usage=USAGE)
    carole = world.client_as(world.carole, world.acme, models=models)
    body: dict[str, Any] = {"message": "Quel est le préavis ?"}
    if agent == "rag":
        body["knowledge_base_ids"] = [str(world.contrats.id)]
    answer = carole.post(f"/api/agents/{agent}/{mode}", json=body)
    if mode == "invoke":
        assert code_of(answer) == (409, "organization_suspended")
        assert answer.json()["deletion_due_at"] is not None
    else:
        assert data_of(events_of(answer), "error")["code"] == "organization_suspended"
        assert "event: final" not in answer.text
    stopped(world, suspending, 1)


def test_the_copilot_stops(office: World) -> None:
    world = office
    alice = world.client_as(world.alice, world.acme)
    assert alice.put(COPILOT_SETTING, json={"access": "standard"}).status_code == 200
    suspending = Suspending(world, cites)
    browser = linked_browser(
        world, world.carole, world.acme, models=FakeModels(default=suspending, usage=USAGE)
    )
    events = events_of(ask_copilot(browser, page()))
    assert data_of(events, "error")["code"] == "organization_suspended"
    stopped(world, suspending, 1)


@pytest.mark.parametrize("at", [1, 3], ids=["preparation", "analysis"])
def test_an_analysis_stops(office: World, at: int) -> None:
    world = office
    suspending = Suspending(world, Worker(), at)
    models = FakeModels(default=suspending, usage=USAGE)
    carole = world.client_as(world.carole, world.acme, models=models)
    events = events_of(ask(carole, world.contrats))
    if at == 3:
        events = events_of(approve(carole, data_of(events, "plan")))
    assert data_of(events, "error")["code"] == "organization_suspended"
    stopped(world, suspending, at)
    left = world.query(world.acme, "SELECT status FROM analyses")
    assert [row["status"] for row in left] in ([], ["interrupted"])


def test_a_workflow_stops(office: World) -> None:
    world, desk = office, Office(office)
    suspending = Suspending(world, Worker(), 1)
    workflow = desk.workflow([search(text="préavis"), read(), write()])
    carole = desk.client(FakeModels(default=suspending, usage=USAGE))
    events = events_of(desk.launch(carole, workflow))
    assert data_of(events, "error")["code"] == "organization_suspended"
    assert suspending.calls == 1
    assert desk.run()["status"] == "stopped"
    assert last_run(world, "workflow.run")["cost_micros"] == desk.used > 0


def test_a_proposal_stops(office: World) -> None:
    """The first answer cannot be used: the second try never leaves."""
    world, counter = office, Counter(office)
    suspending = Suspending(world, lambda messages: BAD)
    carole = counter.client(FakeModels(default=suspending, usage=USAGE))
    events = events_of(counter.ask(carole))
    assert data_of(events, "error")["code"] == "organization_suspended"
    assert suspending.calls == 1
    details = last_run(world, "workflow.proposed")
    assert (details["result"], details["reason"]) == ("stopped", "organization_suspended")
    assert details["cost_micros"] == counter.used > 0


def test_nothing_leaves_for_google(drive_world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """A sending that its person confirmed, and that has not gone yet (spec 022)."""
    world = drive_world
    authorize_export(world, world.carole)
    run = finished_run(world, world.carole, [world.contrats])
    carole = world.client_as(world.carole, world.acme)
    suspending, titles = Suspending(world, cites), result_exports._cited_titles

    async def then(*args: Any) -> Any:
        await asyncio.to_thread(suspending.suspend)
        return await titles(*args)

    monkeypatch.setattr(result_exports, "_cited_titles", then)
    answer = carole.post(f"{RUNS}/{run.id}/exports", json=sending(final(run)))
    assert code_of(answer) == (409, "organization_suspended")
    assert creation_requests(world) == []


def test_the_last_nets(drive_world: World) -> None:
    """Whatever forgot to ask: no paid call, no question to Google about a file."""
    world = drive_world
    world.connect_drive(world.carole)
    Suspending(world, cites).suspend()

    async def attempts() -> None:
        engine = create_test_engine()
        carole = world.carole
        principal = Principal(carole.id, carole.email, carole.email, "Carole", None)
        try:
            with pytest.raises(OrganizationSuspended):
                async with request_transaction(engine) as db:
                    await db.set_user(principal.user_id, principal.email_normalized)
                    await db.set_organization(world.acme)
                    await spending.reserve(
                        db,
                        world.acme,
                        1,
                        caps=spending.Caps(10**9, 10**9),
                        now=world.now,
                        lifetime=timedelta(hours=1),
                    )
            with pytest.raises(OrganizationSuspended):
                await drive_access.own_connection(engine, principal, world.acme)
        finally:
            await engine.dispose()

    asyncio.run(attempts(), loop_factory=selector_loop_factory)
