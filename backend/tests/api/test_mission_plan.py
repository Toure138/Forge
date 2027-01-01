"""The preparation of a Mission and the answers to its plan, through the API (spec 033, T012 and
T013; plan P3 and P6; AC-3 to AC-5)."""

import dataclasses
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.blocks import limits
from app.core.llm import Catalog
from app.schemas.missions import MissionView
from tests.agents.bench import sent
from tests.agents.missions import answer, prepared, task
from tests.api.analyst import GEMINI, GEMINI_REF, allow, data_of, events_of, rows, runs
from tests.api.missions import (
    REQUEST,
    SETTINGS,
    approve,
    ask,
    code,
    desk_of,
    plan_of,
    working,
    zone,
)
from tests.factories import World
from tests.fakes.catalog import TEST_CATALOG


@pytest.fixture
def desk(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    allow(kb_world, GEMINI)
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    kb_world.indexed_document(kb_world.contrats, ["Préavis de trois mois"], name="Bail.pdf")
    return kb_world


def test_plan_shows_all_that_an_approval_agrees_to(desk: World) -> None:
    """AC-5, FR-6, FR-11: the understanding, each task, the bases, the model, the documents, the
    duration and the maximum cost; nothing is searched. The refusal calls nothing."""
    models = working()
    carole = desk_of(desk, models)
    events = events_of(ask(carole, desk.contrats))

    assert [name for name, _ in events] == ["metadata", "step", "mission", "done"]
    assert data_of(events, "step") == {"state": "running"}
    shown = data_of(events, "mission")
    MissionView.model_validate(shown)
    assert (shown["status"], shown["understanding"]["goal"]) == ("pending", "Trouver le risque")
    assert [(t["capability"], t["after"], t["state"]) for t in shown["tasks"]] == [
        ("search", [], "waiting"),
        ("read", [0], "waiting"),
        ("write", [1], "waiting"),
    ]
    assert shown["tasks"][0]["knowledge_bases"] == ["Contrats"]
    offer = shown["offer"]
    assert offer["knowledge_bases"] == [{"id": str(desk.contrats.id), "name": "Contrats"}]
    assert offer["model"] == GEMINI_REF
    assert offer["max_documents"] >= 1 and offer["max_minutes"] == 30
    assert 0 < offer["max_cost_usd"] <= 5
    # The name of a file the person can read (spec 058), and nothing of what it says.
    assert zone(models.received[0], "files") == '<file base="b1">Bail.pdf</file>'
    assert "Bail" not in str(events) and "Préavis" not in sent(models.received[0])

    path = f"/api/missions/{shown['mission_id']}"
    assert carole.get(path).json() == shown
    (row,) = rows(desk, "missions")
    assert (row["request"], row["full_request"], row["asked"]) == (REQUEST, REQUEST, False)
    assert carole.post(f"{path}/refuse").status_code == 204
    assert carole.get(path).json() | {"offer": offer} == shown | {"status": "refused"}
    assert code(carole.post(f"{path}/refuse")) == (409, "plan_not_pending")
    assert code(approve(carole, shown)) == (409, "plan_not_pending")
    assert len(models.received) == 1
    assert [e.get("result") or e["decision"] for e in runs(desk)] == ["completed", "refused"]


def test_questions_are_asked_once(desk: World) -> None:
    """AC-3, FR-6: the next message answers them, and what was asked first is not forgotten. A model
    that asks again is asked for a plan first; then its questions are shown (spec 058, FR-3)."""

    def asking(messages: list[BaseMessage]) -> AIMessage:
        return prepared(answer("questions", questions=["Quels contrats ?"]))

    models = working(prepare=asking)
    carole = desk_of(desk, models)
    events = events_of(ask(carole, desk.contrats))
    shown = data_of(events, "mission")
    assert (shown["status"], shown["questions"]) == ("asking", ["Quels contrats ?"])
    assert (shown["tasks"], shown["offer"]) == ([], None)
    assert code(approve(carole, shown, offer="x")) == (409, "plan_not_pending")
    thread = data_of(events, "metadata")["thread_id"]

    desk.clock.advance(seconds=1)
    again = data_of(events_of(ask(carole, message="Les baux", thread_id=thread)), "mission")
    assert (again["status"], again["questions"]) == ("asking", ["Quels contrats ?"])
    assert len(models.received) == 3
    assert REQUEST in sent(models.received[1]) and "Les baux" in sent(models.received[1])
    kept = sorted(rows(desk, "missions"), key=lambda row: row["created_at"])
    assert [row["status"] for row in kept] == ["abandoned", "asking"]

    models.default.steps["prepare"] = working().default.steps["prepare"]  # type: ignore[union-attr]
    desk.clock.advance(seconds=1)  # of two Missions of the same instant, none is the first
    plan = plan_of(carole, message="De 2026", thread_id=thread)
    assert plan["questions"] == []
    *_, before, last = sorted(rows(desk, "missions"), key=lambda row: row["created_at"])
    assert (before["status"], last["status"], last["asked"]) == ("abandoned", "pending", True)
    assert last["full_request"] == f"{REQUEST}\n\nLes baux\n\nDe 2026"
    assert "agent.plan_decided" not in [e["action"] for e in runs(desk)]  # questions are no plan


@pytest.mark.parametrize(
    ("outcome", "more"),
    [
        ("simple", {}),
        ("impossible", {"not_possible": ["Envoyer un message"]}),
        ("impossible", {"assistant": True}),
    ],
)
def test_nothing_to_approve(desk: World, outcome: str, more: dict[str, Any]) -> None:
    """FR-10: a simple request, or one that nothing here can do, says so, without any task."""
    models = working(prepare=lambda _: prepared(answer(outcome, **more)))
    shown = data_of(events_of(ask(desk_of(desk, models), desk.contrats)), "mission")
    assert (shown["status"], shown["tasks"], shown["offer"]) == (outcome, [], None)
    assert shown["not_possible"] == more.get("not_possible", [])
    assert shown["assistant"] is more.get("assistant", False)  # spec 060
    (row,) = rows(desk, "missions")
    assert row["finished_at"] is not None


def test_plan_that_breaks_a_rule_is_never_kept(desk: World) -> None:
    """AC-4: one second attempt, then an error that names the rules; nothing is recorded, and the
    usage log tells it."""
    alone = [task("t1", "search"), task("t2", "write", "t1", "t3"), task("t3", "read", "t2")]
    models = working(prepare=lambda _: prepared(answer(tasks=alone)))
    carole = desk_of(desk, models)
    error = data_of(events_of(ask(carole, desk.contrats)), "error")
    assert (error["code"], "cycle" in error["problems"]) == ("mission_not_planned", True)
    assert len(models.received) == 2
    assert rows(desk, "missions") == rows(desk, "conversation_messages") == []
    (entry,) = runs(desk)
    assert (entry["result"], entry["reason"], entry["stage"]) == (
        "agent_error",
        "mission_not_planned",
        "preparation",
    )
    assert entry["model_calls"] == 2


def test_message_corrects_the_plan_that_waits(desk: World) -> None:
    """FR-12: the model receives the plan and the correction; the first plan is replaced only once
    there is another one. A refused plan is not corrected: its request is an earlier one."""
    models = working()
    carole = desk_of(desk, models)
    events = events_of(ask(carole, desk.contrats))
    first, thread = data_of(events, "mission"), data_of(events, "metadata")["thread_id"]
    desk.clock.advance(minutes=1)
    second = plan_of(carole, message="Seulement les baux", thread_id=thread)
    assert "consigne t2" in zone(models.received[1], "previous_plan")
    states = {str(row["id"]): row["status"] for row in rows(desk, "missions")}
    assert states == {first["mission_id"]: "abandoned", second["mission_id"]: "pending"}
    assert code(approve(carole, first)) == (409, "plan_not_pending")

    assert carole.post(f"/api/missions/{second['mission_id']}/refuse").status_code == 204
    plan_of(carole, message="Et les pénalités ?", thread_id=thread)
    prompt = models.received[2]
    assert "consigne t2" not in zone(prompt, "previous_plan")
    earlier = zone(prompt, "earlier_requests")
    assert earlier.index(REQUEST) < earlier.index("Seulement les baux")
    assert zone(prompt, "request") == "Et les pénalités ?"

    long = "x" * 2_000
    for _ in range(3):
        plan_of(carole, message=long, thread_id=thread)
    refused = ask(carole, message=long, thread_id=thread)
    assert code(refused) == (422, "mission_request_too_long")


def test_approval_is_given_once_for_what_was_shown(desk: World) -> None:
    """AC-5, FR-13: replayed, after 24 hours, or for something else than what was shown, an approval
    starts nothing. A base renamed or a price changed is something else."""
    models = working()
    carole = desk_of(desk, models)
    shown = plan_of(carole, desk.contrats)
    called = len(models.received)
    assert code(approve(carole, shown, offer="0" * 64)) == (409, "mission_changed")
    path = f"/api/missions/{shown['mission_id']}"
    assert carole.post(f"{path}/approve", json={}).status_code == 422
    more = {"offer": shown["offer"]["fingerprint"], "max_cost_usd": 100}
    assert carole.post(f"{path}/approve", json=more).status_code == 422

    dearer = tuple(
        dataclasses.replace(entry, cost=dataclasses.replace(entry.cost, output_usd_per_mtok=99.0))
        if entry.id == GEMINI and entry.cost is not None
        else entry
        for entry in TEST_CATALOG.entries
    )
    elsewhere = desk.client_as(
        desk.carole, desk.acme, models=models, catalog=Catalog(dearer), settings=SETTINGS
    )
    assert code(approve(elsewhere, shown)) == (409, "mission_changed")

    desk.execute(
        desk.acme,
        "UPDATE knowledge_bases SET name = 'Baux' WHERE organization_id = %s AND id = %s",
        desk.acme,
        desk.contrats.id,
    )
    assert code(approve(carole, shown)) == (409, "mission_changed")
    now = carole.get(path).json()
    assert now["offer"]["knowledge_bases"][0]["name"] == "Baux"
    assert len(models.received) == called  # still waiting, and nothing started

    assert "final" in dict(events_of(approve(carole, now)))
    assert code(approve(carole, now)) == (409, "plan_not_pending")

    late = plan_of(carole, desk.contrats)
    desk.clock.advance(hours=24)
    desk.renew_sessions()
    carole = desk_of(desk, models)
    path = f"/api/missions/{late['mission_id']}"
    assert (carole.get(path).json()["status"], carole.get(path).json()["offer"]) == (
        "abandoned",
        None,
    )
    assert code(approve(carole, late)) == (409, "plan_not_pending")
    assert [row["status"] for row in rows(desk, "missions")].count("abandoned") == 1
    assert runs(desk)[-1]["decision"] == "abandoned"


def test_only_a_stream_starts_a_mission(desk: World) -> None:
    """As for the Analyst: there is no full answer to give at once."""
    body = {"message": REQUEST, "knowledge_base_ids": [str(desk.contrats.id)]}
    carole = desk_of(desk, working())
    refused = carole.post("/api/agents/mission/invoke", json=body)
    assert code(refused) == (422, "agent_requires_approval")
    costs = carole.get("/api/missions/preparation-costs").json()
    assert [cost["model_id"] for cost in costs] == [GEMINI]
    assert 0 < costs[0]["max_cost_usd"] < 1
