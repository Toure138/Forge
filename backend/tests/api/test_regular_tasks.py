"""The regular tasks through the API (spec 063, T004; AC-2, AC-7, AC-8): who makes one, on what
agreement, and that nobody else ever sees it."""

import uuid
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, BaseMessage

from tests.agents.missions import THREE, answer, prepared
from tests.api.analyst import GEMINI, allow, data_of, events_of, leave, rows
from tests.api.missions import approve, code, desk_of, open_the_web, plan_of, working
from tests.api.test_mission_web import ADDRESS, ONLY_WEB, WORDS, plan
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes.models import FakeModels
from tests.web.sites import FakeEngine, Sites, html

PATH = "/api/regular-tasks"
MONDAY: dict[str, Any] = {
    "cadence": "weekly",
    "weekday": 0,
    "at_minute": 480,
    "timezone": "Europe/Paris",
}
ASKED = "Chaque lundi à 9 h, compare les préavis de nos contrats"
NOT_FOUND = (404, "regular_task_not_found")
NOT_REGULAR = (409, "mission_not_regular")


def each_monday(_: list[BaseMessage]) -> AIMessage:
    tasks = [THREE[0] | {"instructions": "préavis"}, *THREE[1:]]
    return prepared(answer(tasks=tasks, regular=True))


@pytest.fixture
def desk(kb_world: World) -> World:
    allow(kb_world, GEMINI)
    kb_world.indexed_document(kb_world.contrats, ["Préavis de trois mois"], name="Bail.pdf")
    return kb_world


def approve_regular(client: TestClient, mission: dict[str, Any], **schedule: Any) -> Any:
    return client.post(
        f"/api/missions/{mission['mission_id']}/approve",
        json={"offer": mission["offer"]["fingerprint"], "regular": MONDAY | schedule},
    )


def made(client: TestClient, world: World) -> dict[str, Any]:
    """A regular task of Carole's, and the Mission that it comes from, over."""
    mission = plan_of(client, world.contrats, message=ASKED)
    data_of(events_of(approve_regular(client, mission)), "final")
    (task,) = client.get(PATH).json()
    return task | {"mission_id": mission["mission_id"]}


def regular_entries(world: World) -> list[tuple[str, dict[str, Any]]]:
    entries = rows(world, "audit_events", world.alice)
    return [(e["action"], e["details"]) for e in entries if "regular" in e["action"]]


def test_one_agreement_starts_it_and_repeats_it(desk: World) -> None:
    """AC-2, FR-3, FR-13: the plan shows the rhythm that the request says; the same approval runs it
    now and sets its next date, in the time zone of the person."""
    carole = desk_of(desk, working(prepare=each_monday))
    mission = plan_of(carole, desk.contrats, message=ASKED)
    assert mission["regular"] == {
        "cadence": "weekly",
        "weekday": 0,
        "month_day": None,
        "at_minute": 540,
    }
    assert mission["can_be_regular"] and not mission["is_regular"]
    assert carole.get(PATH).json() == []

    data_of(events_of(approve_regular(carole, mission)), "final")
    (task,) = carole.get(PATH).json()
    assert (task["request"], task["status"], task["reason"]) == (ASKED, "active", None)
    assert task["schedule"] == MONDAY | {"month_day": None}
    assert task["max_cost_usd"] == mission["offer"]["max_cost_usd"]
    (row,) = rows(desk, "regular_tasks")
    local = row["next_at"].astimezone(ZoneInfo("Europe/Paris"))
    assert (local.weekday(), local.hour, local.minute) == (0, 8, 0)
    assert 0 < (row["next_at"] - desk.now).total_seconds() <= 7 * 86_400
    assert carole.get(f"/api/missions/{mission['mission_id']}").json()["is_regular"]

    details = {"regular_task_id": task["id"], "cadence": "weekly"}
    assert regular_entries(desk) == [("agent.regular_created", details)]


def test_an_ordinary_approval_repeats_nothing(desk: World) -> None:
    carole = desk_of(desk, working(prepare=each_monday))
    mission = plan_of(carole, desk.contrats, message=ASKED)
    data_of(events_of(approve(carole, mission)), "final")
    assert carole.get(PATH).json() == []


def test_a_mission_that_is_over_is_done_again(desk: World) -> None:
    """AC-9 (FR-3): what it would cost each time is shown first; only what was shown is agreed to,
    and only once."""
    carole = desk_of(desk, working())
    mission = plan_of(carole, desk.contrats)
    assert mission["regular"] is None and mission["can_be_regular"]
    body = {"mission_id": mission["mission_id"], "terms": "0" * 64, "schedule": MONDAY}
    offer_path = f"{PATH}/offer?mission_id={mission['mission_id']}"
    for refused in (carole.get(offer_path), carole.post(PATH, json=body)):  # not approved yet
        assert code(refused) == NOT_REGULAR
    data_of(events_of(approve(carole, mission)), "final")

    offer = carole.get(offer_path).json()
    assert offer["max_cost_usd"] == mission["offer"]["max_cost_usd"]
    assert offer["knowledge_bases"] == [desk.contrats.name]
    assert code(carole.post(PATH, json=body)) == (409, "mission_changed")
    body["terms"] = offer["terms"]
    created = carole.post(PATH, json=body)
    assert created.status_code == 201 and len(created.json()) == 1
    assert code(carole.post(PATH, json=body)) == (409, "already_regular")
    (talk,) = rows(desk, "conversations")
    (past,) = carole.get(f"/api/conversations/{talk['id']}").json()["exchanges"]
    assert past["mission"]["is_regular"]  # opened again, it says so
    assert code(carole.get(offer_path)) == (409, "already_regular")


def test_what_leaves_forge_is_never_repeated(desk: World) -> None:
    """AC-7, FR-5: a plan that uses the web, before its approval as after it."""
    carole = desk_of(desk, working(prepare=plan(ONLY_WEB)))
    sites = Sites({"regles.example.com/delais": html("<p>Trente jours</p>", title="Délais")})
    open_the_web(desk, carole.app, FakeEngine({WORDS: [ADDRESS]}), sites)
    mission = plan_of(carole, desk.contrats, message=ASKED)
    assert not mission["can_be_regular"]
    assert code(approve_regular(carole, mission)) == NOT_REGULAR
    assert rows(desk, "missions")[0]["status"] == "pending"  # nothing started
    data_of(events_of(approve(carole, mission)), "final")
    assert code(carole.get(f"{PATH}/offer?mission_id={mission['mission_id']}")) == NOT_REGULAR
    assert rows(desk, "regular_tasks") == []


def test_it_changes_pauses_and_ends(desk: World) -> None:
    """FR-2, FR-11, FR-13."""
    carole = desk_of(desk, working(prepare=each_monday))
    task = made(carole, desk)
    path = f"{PATH}/{task['id']}"

    daily = {"cadence": "daily", "at_minute": 1_080, "timezone": "America/Montreal"}
    assert carole.patch(path, json={"schedule": daily}).status_code == 204
    assert carole.patch(path, json={"status": "paused"}).status_code == 204
    (shown,) = carole.get(PATH).json()
    assert (shown["status"], shown["reason"], shown["next_at"]) == ("paused", "person", None)
    assert shown["schedule"] == daily | {"weekday": None, "month_day": None}
    assert carole.patch(path, json={"status": "active"}).status_code == 204
    (shown,) = carole.get(PATH).json()
    assert shown["reason"] is None and shown["next_at"] is not None
    for wrong in ({}, {"plan": {}}, {"schedule": daily | {"timezone": "Mars"}}, {"status": "x"}):
        assert carole.patch(path, json=wrong).status_code == 422

    assert carole.delete(path).status_code == 204
    assert code(carole.delete(path)) == NOT_FOUND
    assert carole.get(PATH).json() == []
    assert len(rows(desk, "missions")) == 1  # its results stay
    assert [action for action, _ in regular_entries(desk)] == [
        "agent.regular_created",
        "agent.regular_paused",
        "agent.regular_ended",
    ]


def test_ten_at_most(desk: World) -> None:
    """FR-14; the Mission that was about to start waits, and nothing is paid."""
    carole = desk_of(desk, working(prepare=each_monday))
    task = made(carole, desk)
    set_context(desk.conn, org=desk.acme, user=desk.carole.id)
    desk.conn.execute(
        "INSERT INTO regular_tasks SELECT (jsonb_populate_record(t, jsonb_build_object("
        "'id', gen_random_uuid(), 'first_mission_id', gen_random_uuid()))).* "
        "FROM regular_tasks t, generate_series(1, 9) WHERE t.id = %s",
        (uuid.UUID(task["id"]),),
    )
    desk.conn.commit()
    assert len(carole.get(PATH).json()) == 10
    mission = plan_of(carole, desk.contrats, message=ASKED)
    assert code(approve_regular(carole, mission)) == (409, "too_many_regular_tasks")
    assert sorted(row["status"] for row in rows(desk, "missions")) == ["completed", "pending"]


def test_nobody_else_sees_it_nor_touches_it(desk: World) -> None:
    """AC-8, FR-12: neither an Owner, nor a colleague, nor the same person elsewhere; a Guest has
    none."""
    carole = desk_of(desk, working(prepare=each_monday))
    task = made(carole, desk)
    path, mission = f"{PATH}/{task['id']}", task["mission_id"]
    body = {"mission_id": mission, "terms": "0" * 64, "schedule": MONDAY}
    for person in (desk.alice, desk.bob):
        other = desk_of(desk, working(), person)
        assert other.get(PATH).json() == []
        assert code(other.patch(path, json={"status": "paused"})) == NOT_FOUND
        assert code(other.delete(path)) == NOT_FOUND
        for refused in (
            other.get(f"{PATH}/offer?mission_id={mission}"),
            other.post(PATH, json=body),
        ):
            assert code(refused) == (404, "conversation_not_found")
    guest = desk_of(desk, FakeModels(), desk.dave)
    assert [r.status_code for r in every_route(guest, task["id"], body)] == [403] * 5
    off = desk.client_as(desk.carole, desk.acme, models=working())
    assert {code(r) for r in every_route(off, task["id"], body)} == {(404, "agent_not_found")}
    (kept,) = carole.get(PATH).json()
    assert kept["status"] == "active"


def every_route(client: TestClient, task_id: str, body: dict[str, Any]) -> list[Any]:
    path = f"{PATH}/{task_id}"
    return [
        client.get(PATH),
        client.get(f"{PATH}/offer?mission_id={body['mission_id']}"),
        client.post(PATH, json=body),
        client.patch(path, json={"status": "paused"}),
        client.delete(path),
    ]


def test_a_base_that_was_lost_since(desk: World) -> None:
    """FR-6: a Mission whose base is out of reach is not done again, and nothing says which."""
    carole = desk_of(desk, working())
    mission = plan_of(carole, desk.contrats)
    data_of(events_of(approve(carole, mission)), "final")
    leave(desk, desk.contrats, desk.carole)
    refused = carole.get(f"{PATH}/offer?mission_id={mission['mission_id']}")
    assert refused.status_code == 409 and desk.contrats.name not in refused.text
