"""The mail, the calendar and the external tools in a Mission, through the API (spec 044, T007 to
T012; plan P4 to P9; FR-1 to FR-7, FR-9, FR-10, FR-14; AC-1, AC-2, AC-4)."""

import json
from typing import Any

import pytest

from app.api import mission_runs
from tests.agents.bench import sent
from tests.agents.missions import task
from tests.api.analyst import data_of, rows
from tests.api.missions import approve, code
from tests.api.services import CALENDAR, CALL, MAIL, NO, TOOL, YES, ServiceDesk
from tests.api.test_calendar_connection import CONNECTION as CALENDAR_CONNECTION
from tests.api.test_mail_connection import CONNECTION as MAIL_CONNECTION
from tests.api.test_tool_server_admin import SERVERS
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes.google import FakeGoogle

SUBJECTS = ("Relance Durand", "Mon médecin")


@pytest.fixture
def desk(drive_world: World, fake_google: FakeGoogle, monkeypatch: Any) -> ServiceDesk:
    monkeypatch.setattr(mission_runs, "SENDING_POLL", 0.02)
    return ServiceDesk(drive_world, fake_google)


def everything_kept(world: World) -> str:
    """All that the database holds of this person's Missions and conversations."""
    tables = ("missions", "conversations", "conversation_messages", "audit_events")
    found: list[Any] = []
    for table in tables:
        if table == "audit_events":
            found += world.audit(world.acme)
        else:
            found += rows(world, table)
    return json.dumps(found, default=str, ensure_ascii=False)


def test_a_mission_on_the_mail(desk: ServiceDesk) -> None:
    """AC-2, FR-14: the list is shown before anything is read; what is left out is never read; the
    subjects are in the result and nowhere else."""
    world = desk.world
    desk.open_mail(*SUBJECTS)
    desk.open_mail("Boîte d'Eve", person=world.eve)
    shown = desk.plan()
    first = shown["tasks"][0]
    assert (first["capability"], first["words"], first["recent_days"], first["max_documents"]) == (
        "mail",
        "facture",
        30,
        5,
    )
    before = len(desk.models.received)

    def keep() -> dict[str, Any]:
        assert desk.emails_read == [] and len(desk.models.received) == before
        return YES | {"kept": [0]}

    events = desk.play(keep, mission=shown)
    asked = data_of(events, "sending")
    assert (asked["kind"], asked["texts"], asked["tool"]) == ("mail", [], None)
    subjects = [one["subject"] for one in asked["emails"]]
    assert sorted(subjects) == sorted(SUBJECTS)
    assert "à trente jours" not in json.dumps(asked, ensure_ascii=False)
    kept, left = subjects

    final = data_of(events, "final")
    assert (final["outcome"], final["ending"]) == ("answered", "complete")
    assert final["citations"] == [] and final["readings"] == []  # of documents only
    assert {one["email"]["subject"] for one in final["outside"]["items"]} == {kept}
    assert set(desk.emails_read) == {asked_id(desk, kept)}
    assert not any(left in sent(messages) for messages in desk.models.received)

    (row,) = rows(world, "missions")
    assert (row["status"], row["label"], row["sending"]) == ("completed", "private_standard", None)
    assert row["outside"]["services"] == ["mail"] and row["outside"]["items"]
    stored = everything_kept(world)
    for witness in (*SUBJECTS, "sender-", "private-id-", "Boîte d'Eve"):
        assert witness not in stored


def asked_id(desk: ServiceDesk, subject: str) -> str:
    return f"private-id-{desk.world.carole.email[:3]}-{SUBJECTS.index(subject)}"


def test_a_mission_on_the_calendar(desk: ServiceDesk) -> None:
    desk.open_calendar("Point Acme", "Dentiste")
    desk.tasks = CALENDAR
    shown = desk.plan()
    assert (shown["tasks"][0]["period"], shown["tasks"][0]["words"]) == ("next_7", "point")
    events = desk.play(YES | {"kept": [0]}, mission=shown)
    asked, final = data_of(events, "sending"), data_of(events, "final")
    assert asked["kind"] == "calendar" and len(asked["events"]) == 2
    title = asked["events"][0]["title"]
    assert {one["event"]["title"] for one in final["outside"]["items"]} == {title}
    stored = everything_kept(desk.world)
    assert "Dentiste" not in stored and "Point Acme" not in stored


def test_a_mission_with_an_external_tool(desk: ServiceDesk) -> None:
    """FR-5, FR-7: the server, its host and every argument are in the plan; the call that it holds
    leaves once, with nothing to ask; the extract cited is kept."""
    server = desk.open_server()
    desk.tasks = TOOL
    shown = desk.plan()
    assert shown["tasks"][0]["tool"] == {
        "server": "Gestion",
        "host": "tools.example.com",
        "name": "read_orders",
        "kind": "read",
        "calls": [[{"name": "client", "value": "Durand"}]],
    }
    events = desk.play(mission=shown)
    final = data_of(events, "final")
    assert desk.calls == [{"client": "Durand"}]
    assert not [data for name, data in events if name == "sending"]
    (source,) = final["outside"]["tools"]
    assert (source["server"], source["tool"], source["extract"], source["cut"]) == (
        "Gestion",
        "read_orders",
        "Found",
        False,
    )
    (row,) = rows(desk.world, "missions")
    assert row["outside"]["tools"][0]["extract"] == "Found"
    assert server in json.dumps(row["plan"])


def test_twenty_actions_are_agreed_to_at_once(desk: ServiceDesk) -> None:
    """AC-4."""
    desk.open_server()
    calls = [f'{{"client":"C{n}"}}' for n in range(20)]
    desk.tasks = [task("t1", "tool", tool="create_order", calls=calls), *TOOL[1:]]
    events = desk.play(YES)
    asked = [data for name, data in events if name == "sending"]
    assert len(asked) == 1 and asked[0]["kind"] == "calls"
    assert [one[0]["value"] for one in asked[0]["tool"]["calls"]] == [f"C{n}" for n in range(20)]
    assert [one["client"] for one in desk.calls] == [f"C{n}" for n in range(20)]


@pytest.mark.parametrize("answer", [NO, "silence"])
def test_without_the_agreement_the_rest_is_done(desk: ServiceDesk, answer: Any) -> None:
    """AC-4, FR-10: nothing leaves, the result says what is missing."""
    world = desk.world
    world.indexed_document(world.contrats, ["préavis de trois mois"], name="Bail.pdf")
    desk.open_server()
    desk.tasks = [
        task("t1", "tool", tool="create_order", calls=[CALL]),
        task("t2", "search", instructions="préavis", max_documents=2),
        task("t3", "write", "t1", "t2"),
    ]
    events = desk.play(answer)
    final = data_of(events, "final")
    assert desk.calls == [] and final["states"] == ["failed", "done", "done"]
    assert final["outside"]["not_sent"] == 1
    assert [one["document_name"] for one in final["citations"]] == ["Bail.pdf"]

    desk.tasks = [task("t1", "tool", tool="create_order", calls=[CALL]), *TOOL[1:]]
    ended = data_of(desk.play(answer), "error")
    assert ended["code"] == "mission_no_service" and desk.calls == []


def lose(desk: ServiceDesk, what: str) -> None:
    """One condition of today goes."""
    world = desk.world
    if what == "mail authorization":
        assert desk.carole.delete(MAIL_CONNECTION).status_code == 204
    elif what == "mail setting":
        desk.set_mail("off")
    elif what == "calendar authorization":
        assert desk.carole.delete(CALENDAR_CONNECTION).status_code == 204
    elif what == "calendar setting":
        desk.set_calendar("off")
    else:
        (server,) = desk.alice.get("/api/tool-servers/manage").json()["servers"]
        path = f"{SERVERS}/{server['id']}"
        tool = next(one for one in server["tools"] if one["name"] == "read_orders")
        if what == "server":
            assert desk.alice.delete(path).status_code == 204
        elif what == "server switched off":  # spec 054 (AC-8)
            assert desk.alice.patch(path, json={"disabled": True}).status_code == 200
        elif what == "tool closed":
            body = {"open": False, "kind": "read", "fingerprint": tool["fingerprint"]}
            assert desk.alice.put(f"{path}/tools/read_orders", json=body).status_code == 200
        elif what == "tool changed":
            desk.server.pages[0][0] = desk.server.pages[0][0] | {"description": "Autre chose"}
            assert desk.alice.post(f"{path}/refresh").status_code == 200
        else:
            assert what == "host"
            for client in (desk.alice, desk.carole):
                client.app.state.settings.mcp_allowed_hosts.clear()  # type: ignore[attr-defined]
    set_context(world.conn, org=world.acme, user=world.carole.id)


LOSSES = {
    "mail authorization": "mail_not_authorized",
    "mail setting": "mail_disabled",
    "calendar authorization": "calendar_not_authorized",
    "calendar setting": "calendar_disabled",
    "server": "tools_unavailable",
    "server switched off": "tools_unavailable",
    "tool closed": "tools_unavailable",
    "tool changed": "tools_unavailable",
    "host": "tools_unavailable",
}


def opened_for(desk: ServiceDesk, what: str) -> str:
    """The service that `what` belongs to is open, and the plan uses it. Its capability."""
    if what.startswith("mail"):
        desk.open_mail(*SUBJECTS)
        desk.tasks = MAIL
        return "mail"
    if what.startswith("calendar"):
        desk.open_calendar("Point Acme")
        desk.tasks = CALENDAR
        return "calendar"
    desk.open_server()
    desk.tasks = TOOL
    return "tool"


@pytest.mark.parametrize("what", list(LOSSES))
def test_each_condition_of_today_still_holds(desk: ServiceDesk, what: str) -> None:
    """AC-1: lost, the service cannot be planned; the plan that waits says why, and cannot be
    approved; and it is not used by a Mission that runs."""
    world, reason = desk.world, LOSSES[what]
    world.indexed_document(world.contrats, ["préavis de trois mois"], name="Bail.pdf")
    capability = opened_for(desk, what)
    pending = desk.plan()
    assert pending["closed"] == [] and pending["offer"] is not None
    desk.models.received.clear()

    lose(desk, what)
    before = (len(desk.google.gmail.requests), len(desk.google.calendar.requests), desk.calls)
    now = desk.carole.get(f"/api/missions/{pending['mission_id']}").json()
    assert (now["closed"], now["offer"]) == ([reason], None)
    refused = approve(desk.carole, pending)
    assert code(refused) == (409, "mission_changed")

    # Not offered any more: the plan that names it is refused, and the person is told why.
    desk.tasks = [
        task("t1", "search", instructions="préavis", max_documents=2),
        task("t2", "write", "t1"),
    ]
    desk.more = {"closed_services": [capability]}
    other = desk.plan()
    # Where nothing else is open, the plan only says what it cannot do.
    waits = reason.endswith("not_authorized")
    assert other["closed"] == ([reason] if waits else [])
    told = sent(desk.models.received[0])
    gone = 'name="read_orders"' if capability == "tool" else f'<service name="{capability}">open'
    assert gone not in told
    assert (len(desk.google.gmail.requests), len(desk.google.calendar.requests), desk.calls) == (
        before
    )


@pytest.mark.parametrize(
    "what",
    ["mail setting", "calendar authorization", "server", "server switched off", "tool closed"],
)
def test_a_condition_lost_while_it_waits_stops_the_use(desk: ServiceDesk, what: str) -> None:
    """AC-1: the person had the list on their screen, and agreed."""
    world = desk.world
    world.indexed_document(world.contrats, ["préavis de trois mois"], name="Bail.pdf")
    opened_for(desk, what)
    if desk.tasks is TOOL:
        desk.tasks = [task("t1", "tool", tool="create_order", calls=[CALL]), *TOOL[1:]]
    desk.tasks = [
        *desk.tasks[:2],
        task("t4", "search", instructions="préavis", max_documents=2),
        task("t5", "write", "t2", "t4"),
    ]

    def lost_then_yes() -> dict[str, Any]:
        if what == "tool closed":
            (server,) = desk.alice.get("/api/tool-servers/manage").json()["servers"]
            tool = next(one for one in server["tools"] if one["name"] == "create_order")
            body = {"open": False, "kind": "action", "fingerprint": tool["fingerprint"]}
            path = f"{SERVERS}/{server['id']}/tools/create_order"
            assert desk.alice.put(path, json=body).status_code == 200
        else:
            lose(desk, what)
        return YES

    final = data_of(desk.play(lost_then_yes), "final")
    assert final["states"][0] == "failed" and final["outside"]["items"] == []
    assert desk.calls == [] and desk.emails_read == []


def test_nothing_is_offered_beside_confidential_things(
    drive_world: World, fake_google: Any
) -> None:
    """Q8: the words of a request may tell of a confidential base."""
    desk = ServiceDesk(drive_world, fake_google, confidential_model=True)
    desk.open_mail(*SUBJECTS)
    desk.tasks = [
        task("t1", "search", instructions="préavis", max_documents=2),
        task("t2", "write", "t1"),
    ]
    desk.more = {"closed_services": ["mail"]}
    world = drive_world
    world.execute(
        world.acme,
        "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s",
        world.contrats.id,
    )
    assert desk.plan(forge=True)["closed"] == ["services_confidential"]


def test_a_confidential_mail_needs_its_model(drive_world: World, fake_google: Any) -> None:
    """As in the workflows of the specs 023 and 029."""
    desk = ServiceDesk(drive_world, fake_google)
    desk.open_mail(*SUBJECTS, mode="confidential")
    shown = desk.plan()
    assert shown["offer"] is None or code(approve(desk.carole, shown))[0] == 409
    assert desk.emails_read == []
