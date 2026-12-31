"""What a Guest of the organization reaches (spec 009, phase 4; FR-15, ADR-0012): the agents shared
with them by name, on the bases they are a Reader of, and the passages those cited. Nothing else of
a base, and nothing of Drive, whatever connection they have.

Dave is a Guest of Acme; « Contrats » is Carole's.
"""

import re
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.authz import PUBLIC_ROUTES, USER_PERMISSIONS, Role, permissions_for
from app.services import drive_connections, knowledge_bases
from tests.api.test_configured_agent_runs import ask, events_of
from tests.api.test_configured_agents import AGENTS, depart, race
from tests.api.test_conversations import sse_events
from tests.api.test_drive_intersection import QUESTION as DRIVE_QUESTION
from tests.api.test_drive_intersection import cite, received, spec_files
from tests.api.test_kb_members import NOT_ELIGIBLE, members_of
from tests.api.test_rag_agent import PASSAGE, QUESTION, cited, last_run_entry
from tests.api.test_require_kb import PERMISSION_DENIED, snapshot
from tests.api.test_route_protection import declared_permissions
from tests.factories import World
from tests.fakes.drive import FakeDrive
from tests.fakes.models import FakeModels
from tests.route_requests import api_routes, concrete_path, opened_by_a_link, sample_request


def open_first_citation(client: TestClient, events: dict[str, Any]) -> httpx.Response:
    """The first citation of an answer (`events_of`), opened."""
    thread_id, message_id = events["metadata"]["thread_id"], events["final"]["message_id"]
    return client.get(f"/api/conversations/{thread_id}/messages/{message_id}/citations/1")


# --- T016: nothing of Drive ---


@pytest.mark.parametrize("case", ["connected_elsewhere", "demoted"])
def test_guest_never_gets_drive_even_connected(
    drive_world: World, fake_drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """AC-16 (FR-15, P1): a folder is mounted on « Contrats », and Google would let this Guest open
    its files: Dave connected his Drive as the Owner of another organization, Eve hers before she
    became a Guest. Two questions, one of them about a Drive document: no Drive passage, the same
    notice, the connection not even read, Google not called. The citation Eve got from Drive as a
    Member no longer opens."""
    world, contract = drive_world, drive_world.drive.framework_contract
    person = world.dave if case == "connected_elsewhere" else world.eve
    fake_drive.share(contract.id, user=person.email)
    indexed = spec_files(world, amendment_first=False, others={PASSAGE: 50})
    world.indexed_document(world.contrats, [PASSAGE])
    agent = world.agent(world.carole, [world.contrats], shared_with=[person])
    world.connect_drive(person)
    models = FakeModels(default=[cite(indexed, contract), *["Sans source."] * 2])
    client = world.client_as(person, world.acme, models=models)
    cited_before: dict[str, Any] | None = None
    if case == "connected_elsewhere":
        assert client.post("/api/organizations", json={"name": "Dave SARL"}).status_code == 201
        world.add_kb_member(world.contrats, person, "reader")
    else:
        cited_before = events_of(ask(client, agent, DRIVE_QUESTION))
        opened = open_first_citation(client, cited_before).json()
        assert opened["citation"]["text"] == indexed.texts[contract.id]
        assert depart(world, "demote").status_code == 200
        world.add_kb_member(world.contrats, person, "reader")
        shares = f"{AGENTS}/{agent.id}/shares"
        carole = world.client_as(world.carole, world.acme)
        assert carole.post(shares, json={"email": person.email}).status_code == 201
    mine = client.get("/api/drive/connection").json()
    assert (mine["state"], mine["can_connect"]) == ("connected", case == "connected_elsewhere")

    async def not_read(*_: object) -> None:
        raise AssertionError("the connection of a Guest was read")

    monkeypatch.setattr(drive_connections, "read_mine", not_read)
    models.received.clear()
    fake_drive.clear_requests()
    world.fake_google.requests.clear()

    for question in (DRIVE_QUESTION, QUESTION):
        response = ask(client, agent, question)
        events_of(response)
        notices = [data for name, data in sse_events(response.text) if name == "notice"]
        assert notices == [{"code": "drive_excluded", "reason": "drive_not_permitted"}]
        assert not [t for t in indexed.texts.values() if t in response.text]
        details = last_run_entry(world)["details"]
        assert (details["drive_connection"], details["drive_passages"]) == ("not_permitted", 0)
    assert PASSAGE in received(models)
    assert not [t for t in indexed.texts.values() if t in received(models)]
    if cited_before is not None:
        gone = open_first_citation(client, cited_before)
        assert (gone.status_code, gone.json()) == (
            200,
            {"status": "access_removed", "citation": None, "preview": None},
        )
    assert fake_drive.requests == [] and world.fake_google.requests == []


# --- T017: nothing else of a base ---

# Every route a Guest gets through the door of, by name: nothing here lists, searches or downloads
# from a base. A route that joins them is a decision, written here.
OPEN_TO_GUESTS = {
    # about themselves, whatever the organization
    "auth_session",
    "auth_logout",
    "list_my_organizations",
    "create_organization",
    "list_my_invitations",
    "accept_invitation",
    "decline_invitation",
    "get_drive_connection",
    "disconnect_drive",
    "authorize_drive",  # both need a request that `start_drive_authorization` alone creates
    "drive_callback",
    "authorize_tool_server",  # spec 056: likewise, `start_tool_server_authorization`
    "tool_server_callback",
    # the active organization: its name, and their role in it
    "list_copilot_links",  # spec 042: the browsers linked to themselves
    "revoke_copilot_link",
    "get_active_organization",
    "leave_organization",
    "get_my_spending",  # spec 013, FR-17: their own account only
    # the agents shared with them by name, and the passages those cited
    "list_configured_agents",
    "list_configured_agent_models",
    "stream_configured_agent",
    "add_favorite_agent",  # spec 050: their own mark, on an agent they may use
    "remove_favorite_agent",
    "open_citation",
    # spec 048: the calculations of their own answers; the original is read again with their rights
    "get_answer_calculation",
    "get_answer_calculation_rows",
    "get_answer_calculation_left_out",
    # spec 028: the preview of a file that they attached as a Member; of a document of a base, the
    # route itself refuses them (`test_preview_rights.py`)
    "get_preview",
    # their own conversations and the files attached to them (specs 014 and 017), kept once a Guest
    "list_conversations",
    "read_conversation",
    "read_older_exchanges",
    "rename_conversation",
    "delete_conversation",
    "delete_conversations",
    "list_attachments",
    "download_attachment",
    "delete_attachment",
    # the authorizations of their own Google account (specs 022 and 023): seen and withdrawn. The
    # first can also be given, and serves nothing: a Guest is refused at each sending (022, FR-15)
    "get_drive_export_connection",
    "remove_drive_export_connection",
    "start_drive_export_authorization",
    "authorize_drive_export",
    "get_mail_connection",
    "remove_mail_connection",
    "authorize_mail",
    # the same for their calendar (spec 029) and for sending (spec 041)
    "get_calendar_connection",
    "remove_calendar_connection",
    "authorize_calendar",
    "get_mail_sending_connection",
    "remove_mail_sending_connection",
    "authorize_mail_sending",
}
# Refused to a Guest by `require_somewhere`.
ABOUT_THEMSELVES = {
    "start_drive_authorization",
    "list_drive_folders",
    "browse_drive_files",
    "start_mail_authorization",
    "start_calendar_authorization",
    "start_mail_sending_authorization",
    "create_copilot_link",
}
# The door of these is open, then `require_agent` refuses (`test_configured_agent_access.py`).
REFUSED_BY_THE_AGENT = {
    "get_configured_agent",
    "update_configured_agent",
    "delete_configured_agent",
    "assign_configured_agent_owner",
    "share_configured_agent",
    "unshare_configured_agent",
    # Spec 015: `agent:manage` too, whatever exists.
    "save_configured_agent_draft",
    "discard_configured_agent_draft",
    "delete_configured_agent_trial",
    "list_configured_agent_draft_models",
    "stream_configured_agent_trial",
    "publish_configured_agent",
    "duplicate_configured_agent",
    "list_configured_agent_versions",
    "get_configured_agent_version",
    "delete_configured_agent_version",
    "restore_configured_agent_version",
}


def test_guest_reader_is_refused_everywhere_else(drive_world: World) -> None:
    """AC-15 (FR-15): Dave, a Reader of « Contrats », tries every other route of the application,
    read from it, on that base, its document, its mounted folder and its members: 403, whatever
    exists. So a route added later is refused to him, or fails here."""
    world = drive_world
    world.add_kb_member(world.contrats, world.dave, "reader")
    document = world.indexed_document(world.contrats, [PASSAGE])
    world.original(document)
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    world.agent(world.carole, [world.contrats], shared_with=[world.dave])
    real = {
        "kb_id": world.contrats.id,
        "document_id": document.id,
        "mount_id": mount.id,
        "user_id": world.eve.id,
        "name": "rag",
    }
    dave = world.client_as(world.dave, world.acme)
    before = world.audit(world.acme)
    tables = ("knowledge_bases", "knowledge_base_members", "documents", "drive_mounts")

    def rows() -> list[list[str]]:
        """Sorted: without ORDER BY, the database promises no order between two reads."""
        return [sorted(map(repr, world.query(world.acme, f"SELECT * FROM {t}"))) for t in tables]

    state = rows()

    # Without those of the browser copilot, which never read the cookie (spec 042,
    # `test_copilot_rights.py`).
    routes = {r.name or "": r for r in api_routes() if not opened_by_a_link(r)}
    held = permissions_for(Role.GUEST) | USER_PERMISSIONS
    open_door = {
        name
        for name, route in routes.items()
        if declared_permissions(route.dependant) <= held | {"agent:run"}
    }
    assert open_door - PUBLIC_ROUTES == OPEN_TO_GUESTS
    swept = routes.keys() - PUBLIC_ROUTES - OPEN_TO_GUESTS - REFUSED_BY_THE_AGENT
    declared = {name: declared_permissions(routes[name].dependant) for name in swept}
    assert len([name for name in swept if "kb:read" in declared[name]]) >= 7

    let_in = {}
    for name in sorted(swept):
        route = routes[name]
        path = re.sub(r"{(\w+)}", lambda m: str(real.get(m[1], m[0])), route.path)
        (method,) = route.methods
        response = dave.request(method, concrete_path(path), **sample_request(route, {}))
        if "support:operate" in declared[name] and response.status_code == 404:
            continue  # spec 031: for anyone but its operators, the support does not exist
        if response.status_code != 403 or response.json() != PERMISSION_DENIED:
            let_in[name] = response.status_code

    assert let_in == {}
    # Audited, one by one, except what is about the person's own Google account or browser, which
    # belongs to no organization: a refusal goes to the security log of the platform.
    denials = [e for e in world.audit(world.acme)[len(before) :] if e["actor_user_id"]]
    assert {(e["action"], e["actor_user_id"]) for e in denials} == {
        ("permission.denied", world.dave.id)
    }
    # A refusal that says « it does not exist » journals nothing.
    hidden = [name for name in swept if "support:operate" in declared[name]]
    assert swept >= ABOUT_THEMSELVES
    assert len(denials) == len(swept) - len(ABOUT_THEMSELVES) - len(hidden)
    assert rows() == state


# --- T018: what is open to a Guest ---


def test_guest_reader_asks_and_opens_citation(kb_world: World) -> None:
    """AC-14 (US-4, FR-15): Carole makes Dave a Reader of « Contrats » and shares an agent with him:
    he finds it, with its models, gets an answer and opens the cited passage. An agent shared with
    the whole organization stays invisible to him. Out of the base, the citation says « access
    removed », without its text, and his next message is refused."""
    world = kb_world
    contrat = world.indexed_document(world.contrats, [PASSAGE])
    agent = world.agent(world.carole, [world.contrats])
    world.agent(world.carole, [world.contrats], name="Pour tous", shared_with_organization=True)
    carole = world.client_as(world.carole, world.acme)
    models = FakeModels(default=[cited(contrat.chunks[0])])
    dave = world.client_as(world.dave, world.acme, models=models)
    members = f"/api/knowledge-bases/{world.contrats.id}/members"

    added = carole.post(members, json={"email": world.dave.email, "role": "reader"})
    assert (added.status_code, added.json()["role"]) == (201, "reader")
    shared = carole.post(f"{AGENTS}/{agent.id}/shares", json={"email": world.dave.email})
    assert shared.status_code == 201

    (found,) = dave.get(AGENTS).json()
    assert (found["id"], found["readable_knowledge_bases"], found["is_owner"]) == (
        str(agent.id),
        1,
        False,
    )
    usable = dave.get(f"{AGENTS}/{agent.id}/models")
    assert (usable.status_code, len(usable.json()["models"])) == (200, 1)
    events = events_of(ask(dave, agent))
    assert "notice" not in events
    assert [c["n"] for c in events["final"]["citations"]] == [1]
    opened = open_first_citation(dave, events).json()
    assert (opened["status"], opened["citation"]["text"]) == ("available", PASSAGE)

    assert carole.delete(f"{members}/{world.dave.id}").status_code == 204
    gone = open_first_citation(dave, events)
    removed = {"status": "access_removed", "citation": None, "preview": None}
    assert (gone.status_code, gone.json()) == (200, removed)
    refused = ask(dave, agent, thread_id=events["metadata"]["thread_id"])
    assert (refused.status_code, refused.json()["code"]) == (
        409,
        "no_readable_agent_knowledge_base",
    )
    assert len(models.calls) == 1


def test_guest_can_only_be_reader(kb_world: World) -> None:
    """AC-15 (FR-15): neither Carole, base Owner, nor Alice, who administers the bases, can make
    Dave an Editor or an Owner of « Contrats », when adding him or once he is a Reader: the answer
    of an unknown person, and nothing changes."""
    world = kb_world
    carole, alice = (world.client_as(person, world.acme) for person in (world.carole, world.alice))
    members = f"/api/knowledge-bases/{world.contrats.id}/members"
    before = world.audit(world.acme)

    def add(client: TestClient, role: str, email: str = world.dave.email) -> httpx.Response:
        return client.post(members, json={"email": email, "role": role})

    unknown = add(carole, "editor", "personne@inconnu.example")
    refused = [add(carole, "editor"), add(carole, "owner"), add(alice, "owner")]
    assert world.dave.id not in members_of(world, world.acme, world.contrats.id)
    assert world.audit(world.acme) == before

    assert add(carole, "reader").status_code == 201
    before = world.audit(world.acme)
    path = f"{members}/{world.dave.id}"
    refused += [
        carole.put(path, json={"role": "editor"}),
        carole.put(path, json={"role": "owner"}),
        alice.put(path, json={"role": "owner"}),
    ]
    assert (unknown.status_code, unknown.json()) == (422, NOT_ELIGIBLE)
    assert all(snapshot(answer) == snapshot(unknown) for answer in refused)
    assert carole.put(path, json={"role": "reader"}).status_code == 200
    assert members_of(world, world.acme, world.contrats.id)[world.dave.id] == "reader"
    assert world.audit(world.acme) == before


@pytest.mark.parametrize("moment", ["before", "after"])
@pytest.mark.parametrize("operation", ["add", "change_role"])
def test_demotion_during_base_addition_leaves_no_guest_editor(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, operation: str, moment: str
) -> None:
    """Plan « Devenir Lecteur »: Alice makes someone a Guest while Carole makes them an Editor of
    « Contrats » (Bob, added; Eve, a Reader until then). Demoted first, they are refused; demoted
    afterwards, the demotion waits, then takes the membership away."""
    world = kb_world
    person = world.bob if operation == "add" else world.eve
    carole, alice = (world.client_as(who, world.acme) for who in (world.carole, world.alice))
    role = f"/api/organization/members/{person.id}"
    finish = race(
        monkeypatch,
        moment,
        lambda: alice.patch(role, json={"role": "guest"}),
        reads=(knowledge_bases, "_lock_assignable_roles"),
    )

    members = f"/api/knowledge-bases/{world.contrats.id}/members"
    if operation == "add":
        made = carole.post(members, json={"email": person.email, "role": "editor"})
    else:
        made = carole.put(f"{members}/{person.id}", json={"role": "editor"})

    assert finish().status_code == 200
    if moment == "after":
        assert made.is_success, made.text
    else:  # Eve, demoted, is not a member of the base any more
        assert (made.status_code, made.json()["code"]) == (
            (422, "member_not_eligible") if operation == "add" else (404, "member_not_found")
        )
    assert world.role_of(world.acme, person) == "guest"
    assert person.id not in members_of(world, world.acme, world.contrats.id)


@pytest.mark.parametrize("moment", ["before", "after"])
def test_demotion_during_base_creation_leaves_no_guest_owner(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    """FR-15: Alice makes Eve a Guest while Eve creates a base, which Eve could otherwise go on
    reading through an agent. Demoted first, she is refused; demoted afterwards, the demotion
    waits, then takes the base away from her."""
    world = kb_world
    eve, alice = (world.client_as(who, world.acme) for who in (world.eve, world.alice))
    finish = race(
        monkeypatch,
        moment,
        lambda: alice.patch(f"/api/organization/members/{world.eve.id}", json={"role": "guest"}),
        reads=(knowledge_bases, "_lock_assignable_roles"),
    )

    made = eve.post("/api/knowledge-bases", json={"name": "Notes", "level": "standard"})

    assert finish().status_code == 200
    assert world.role_of(world.acme, world.eve) == "guest"
    if moment == "before":
        assert (made.status_code, made.json()) == (403, PERMISSION_DENIED)
        assert "Notes" not in [
            row["name"] for row in world.query(world.acme, "SELECT name FROM knowledge_bases")
        ]
    else:
        assert made.status_code == 201, made.text
        assert members_of(world, world.acme, made.json()["id"]) == {}
