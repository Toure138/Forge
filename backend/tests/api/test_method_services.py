"""Methods on the mail, the calendar and an external tool (spec 044, T017; plan P14; FR-15; AC-8):
the settings travel with the plan, the mailbox and the calendar never do."""

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api import mission_runs
from app.schemas.methods import MethodLaunch
from tests.agents.missions import called, task
from tests.api.analyst import CLAUDE, data_of, events_of, rows
from tests.api.emails import EmailDesk
from tests.api.methods import METHODS
from tests.api.missions import approve, code
from tests.api.services import CALENDAR, MAIL, TOOL, YES, ServiceDesk
from tests.api.test_mail_connection import CONNECTION as MAIL_CONNECTION
from tests.api.test_tool_server_admin import SERVERS
from tests.factories import World
from tests.fakes.google import FakeGoogle

MONTH = {"name": "client", "question": "Quel client ?"}


@pytest.fixture
def desk(drive_world: World, fake_google: FakeGoogle, monkeypatch: Any) -> ServiceDesk:
    monkeypatch.setattr(mission_runs, "SENDING_POLL", 0.02)
    return ServiceDesk(drive_world, fake_google, confidential_model=True)


def draft(desk: ServiceDesk) -> dict[str, Any]:
    params = {"mission_id": str(desk.row["id"])}
    response = desk.carole.get(f"{METHODS}/draft", params=params)
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()
    return found


def texts(shown: dict[str, Any], **first: Any) -> dict[str, Any]:
    """What the editor sends back; `first`: what it changed in the first task."""
    tasks = [
        {
            "name": one["name"],
            "instructions": one["instructions"],
            "expected": one["expected"],
            "knowledge_base_ids": [base["id"] for base in one["knowledge_bases"]],
            "words": one["words"],
            "calls": one["tool"]["calls"] if one["tool"] else [],
        }
        for one in shown["tasks"]
    ]
    tasks[0] |= first
    return {
        "name": "Relances",
        "goal": shown["goal"],
        "deliverable": shown["deliverable"],
        "constraints": shown["constraints"],
        "tasks": tasks,
        "expected_items": shown["expected_items"],
        "variables": [MONTH] if "{{client}}" in json.dumps(tasks) else [],
    }


def make(desk: ServiceDesk, *, share: bool = False, **first: Any) -> str:
    """The method of Carole's last Mission: its id."""
    body = texts(draft(desk), **first)
    mission = str(desk.row["id"])
    response = desk.carole.post(METHODS, json=body | {"mission_id": mission, "confirmed": True})
    assert response.status_code == 201, response.text
    method = str(response.json()["id"])
    if share:
        shared = desk.carole.put(
            f"/api/workflows/{method}/sharing",
            json={"shared_with_organization": True, "read_again": True},
        )
        assert shared.status_code == 204, shared.text
    return method


def launched(client: TestClient, method: str, *answers: str) -> dict[str, Any]:
    response = client.post(f"{METHODS}/{method}/launch", json={"answers": list(answers)})
    assert response.status_code == 201, response.text
    shown: dict[str, Any] = client.get(f"/api/missions/{response.json()['mission_id']}").json()
    return shown


def test_the_method_of_carole_reads_the_mail_of_eve(desk: ServiceDesk) -> None:
    """AC-8: Eve stops before anything is created as long as she authorized nothing; then it is her
    mailbox, and her answer in the words looked for."""
    world = desk.world
    desk.open_mail("Relance Durand", "Relance Martin")
    data_of(desk.play(YES), "final")
    method = make(desk, share=True, words="facture {{client}}")
    eve = desk.browser(world.eve)
    path = f"{METHODS}/{method}/launch"

    stands = eve.get(path).json()
    MethodLaunch.model_validate(stands)
    assert stands["missing_capabilities"] == ["mail"]
    refused = eve.post(path, json={"answers": ["Durand"]})
    assert code(refused) == (409, "method_capability_unavailable")
    assert rows(world, "missions", world.eve) == rows(world, "conversations", world.eve) == []

    desk.open_mail("Durand chez Eve", "Martin chez Eve", person=world.eve)
    assert eve.get(path).json()["missing_capabilities"] == []
    read = len(desk.emails_read)
    shown = launched(eve, method, "Durand")
    first = shown["tasks"][0]
    assert (first["words"], first["recent_days"], first["max_documents"]) == (
        "facture Durand",
        30,
        5,
    )
    events = desk.play(YES, mission=shown, person=world.eve)
    subjects = [one["subject"] for one in data_of(events, "sending")["emails"]]
    assert subjects == ["Durand chez Eve"]
    items = data_of(events, "final")["outside"]["items"]
    assert {one["email"]["subject"] for one in items} == {"Durand chez Eve"}
    assert desk.emails_read[read:] == [f"private-id-{world.eve.email[:3]}-0"]


def test_the_authorization_lost_before_the_approval(desk: ServiceDesk) -> None:
    desk.open_mail("Relance Durand")
    data_of(desk.play(YES), "final")
    method = make(desk)
    shown = launched(desk.carole, method)
    assert desk.carole.delete(MAIL_CONNECTION).status_code == 204
    again = desk.carole.get(f"/api/missions/{shown['mission_id']}").json()
    assert (again["offer"], again["closed"]) == (None, ["mail_not_authorized"])


def test_the_settings_of_the_calendar_are_kept(desk: ServiceDesk) -> None:
    desk.open_calendar("Point Acme")
    desk.tasks = CALENDAR
    data_of(desk.play(YES), "final")
    first = launched(desk.carole, make(desk))["tasks"][0]
    assert (first["capability"], first["period"], first["words"]) == ("calendar", "next_7", "point")


def test_the_calls_of_a_method(desk: ServiceDesk) -> None:
    """The person changes the texts of a call, never its arguments nor its tool; an answer stays in
    the text where it was put; whoever launches sees all that would leave."""
    server = desk.open_server()
    desk.tasks = TOOL
    data_of(desk.play(), "final")
    shown = draft(desk)["tasks"][0]["tool"]
    assert (shown["server"], shown["name"], shown["calls"]) == (
        "Gestion",
        "read_orders",
        ['{"client":"Durand"}'],
    )
    mission = str(desk.row["id"])
    for calls in (
        [],
        ['{"client":"a"}', '{"client":"b"}'],
        ['{"client":"a","all":true}'],
        ['{"client":["a"]}'],
        ["client"],
    ):
        body = texts(draft(desk), calls=calls) | {"mission_id": mission, "confirmed": True}
        refused = desk.carole.post(METHODS, json=body)
        assert code(refused) == (422, "invalid_method"), calls
        assert refused.json()["method"]["rule"] == "tasks_changed"

    method = make(desk, share=True, calls=['{"client":"{{client}}"}'])
    trap = 'Martin","all":"yes'
    plan = launched(desk.browser(desk.world.eve), method, trap)
    assert plan["tasks"][0]["tool"]["calls"] == [[{"name": "client", "value": trap}]]
    before = len(desk.calls)
    data_of(desk.play(mission=launched(desk.carole, method, "Martin")), "final")
    assert desk.calls[before:] == [{"client": "Martin"}]

    # A tool that changed, or whose server is withdrawn, is not called by a method of before.
    assert desk.alice.delete(f"{SERVERS}/{server}").status_code == 204
    stands = desk.carole.get(f"{METHODS}/{method}/launch").json()
    assert stands["missing_capabilities"] == ["tool"]


def test_a_draft_owes_nothing_to_what_was_read(desk: ServiceDesk) -> None:
    """A revision may have copied an email in the instructions of a task: the draft is the plan that
    the person approved. What the tool answered is recognized in its texts."""
    witness = "RELANCE-ZORGLUB"

    def revising(_: Any) -> Any:
        return called("RevisePlan", tasks=[task("n1", "write", "t2") | {"instructions": witness}])

    desk.worker.steps["revise"] = revising
    desk.open_mail("Relance Durand")
    desk.worker.steps["write"] = _silent_once(desk.worker.steps["write"], witness)
    final = data_of(desk.play(YES), "final")
    assert len(final["states"]) == 4  # the plan was changed
    shown = draft(desk)
    assert len(shown["tasks"]) == len(MAIL)
    assert witness not in json.dumps(shown)


def _silent_once(write: Any, witness: str) -> Any:
    from tests.agents.bench import sent
    from tests.api.test_mission_runs import draft as silent

    return lambda messages: write(messages) if witness in sent(messages) else silent(messages)


def test_the_method_of_a_confidential_mission(desk: ServiceDesk) -> None:
    """Its texts go to no model that may not read them: neither for the variables, nor at a
    launch."""
    desk.open_mail("Relance Durand", mode="confidential")
    data_of(desk.play(YES), "final")
    (row,) = rows(desk.world, "missions")
    assert row["label"] == "private_confidential"
    method = make(desk)
    assert desk.carole.get(f"{METHODS}/{method}").json()["confidential"] is True
    models = desk.carole.get(f"{METHODS}/{method}/launch").json()["models"]
    assert models["confidential_scope"] is True
    assert [one["id"] for one in models["models"]] == [CLAUDE]


def test_the_emails_of_a_method_are_those_of_who_launches_it(
    drive_world: World, fake_google: FakeGoogle
) -> None:
    """Spec 041, plan P14: the wish travels with the plan; neither the texts, the addresses nor the
    authorization do, and nothing is created where it is not allowed."""
    desk = EmailDesk(drive_world, fake_google)
    desk.prepared()
    shown = desk.carole.get(f"{METHODS}/draft", params={"mission_id": desk.mission}).json()
    body = texts(shown) | {"mission_id": desk.mission, "confirmed": True}
    made = desk.carole.post(METHODS, json=body)
    assert made.status_code == 201, made.text
    method = str(made.json()["id"])
    path, count = f"{METHODS}/{method}/launch", len(rows(drive_world, "missions"))

    desk.allow(mode="off")
    assert desk.carole.get(path).json()["missing_capabilities"] == ["emails"]
    refused = desk.carole.post(path, json={"answers": []})
    assert code(refused) == (409, "method_capability_unavailable")
    assert len(rows(drive_world, "missions")) == count

    desk.allow()
    again = launched(desk.carole, method)
    assert again["emails"] is True
    final = data_of(events_of(approve(desk.carole, again)), "final")
    desk.mission = str(again["mission_id"])
    assert final["no_emails"] is None and desk.batch()["status"] == "draft"
    assert desk.delivered == []
