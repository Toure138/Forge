"""Who may attach a file, where, and who sees it (spec 017, T014; FR-1, FR-2, FR-24 to FR-26; AC-1,
AC-15, AC-16)."""

from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from app.core import authz
from tests.api.test_attachment_checks import headers
from tests.api.test_configured_agent_runs import ask as ask_agent
from tests.api.test_conversations import add_conversation, sse_events
from tests.api.test_documents_upload import stored_files
from tests.api.test_members import set_role
from tests.api.test_rag_agent import CLAUDE
from tests.api.test_rag_attachments import ABOUT, OFFER, events, short
from tests.api.test_tool_server_admin import INPUT, browser
from tests.api.test_tool_server_choices import opened
from tests.api.test_tool_server_conversations import STREAM, metadata
from tests.attachment_helpers import RAG, add, attached
from tests.conftest import read_every_context
from tests.factories import Agent, Person, World
from tests.fakes.mcp_server import FakeMcpServer
from tests.fakes.models import FakeModels, fake_models

NAME = "Zorglub-secret.txt"
BODY = b"A private file."


def post(client: TestClient, path: str, name: str = NAME) -> httpx.Response:
    return client.post(path, content=BODY, headers=headers(name, len(BODY)))


def juridique(world: World) -> Agent:
    """Alice's agent, shared with Carole and Dave (who may read its base)."""
    base = world.kb(
        "Accords",
        world.acme,
        members={world.alice: "owner", world.carole: "reader", world.dave: "reader"},
    )
    world.indexed_document(base, ["Remise habituelle : cinq."])
    return world.agent(world.alice, [base], shared_with=[world.carole, world.dave])


def everything(world: World) -> Any:
    """All that the four people's contexts, and the worker, can read; and the files."""
    contexts = [
        (person.id, person.email, organization)
        for person, organization in (
            (world.alice, world.acme),
            (world.carole, world.acme),
            (world.dave, world.acme),
            (world.gina, world.globex),
        )
    ]
    found = read_every_context(contexts)
    for moving in ("audit_events", "sessions"):  # the refusals, and the last use of a session
        found.pop(moving, None)
    return found, stored_files(world)


@pytest.mark.parametrize("who", ["alice", "bob", "carole", "dave"])
def test_who_and_where(kb_world: World, who: str) -> None:
    """AC-1: only `rag` and « Juridique » take a file, from whoever holds the permission and may use
    the agent; nothing is kept of the other requests."""
    world = kb_world
    agent, person = juridique(world), world.people[who]
    client = world.client_as(person, world.acme)
    kinds = {
        name: add_conversation(world, world.acme, person, name) for name in ("assistant", "analyst")
    }
    before = everything(world)
    refused = [
        f"/api/conversations/{kinds['assistant']}/attachments",
        f"/api/conversations/{kinds['analyst']}/attachments",
        "/api/agents/assistant/attachments",
        "/api/agents/analyst/attachments",
        f"/api/workflows/{uuid4()}/attachments",
        "/api/knowledge-bases/search/attachments",
    ]
    for path in refused:
        assert post(client, path).status_code in (403, 404, 405), path
    assert everything(world) == before

    accepted = {
        path: post(client, path).status_code
        for path in (RAG, f"/api/configured-agents/{agent.id}/attachments")
    }
    rag, configured = accepted.values()
    expected = {"alice": (201, 201), "carole": (201, 201), "bob": (201, 404), "dave": (403, 403)}
    assert (rag, configured) == expected[who]
    if who == "dave":
        assert everything(world) == before
        denied = [e for e in world.audit(world.acme) if e["actor_user_id"] == person.id]
        assert {(e["action"], e["outcome"]) for e in denied} == {("permission.denied", "denied")}
        assert "Zorglub" not in str(denied)


def test_assistant_with_a_server_takes_no_file(world: World) -> None:
    """AC-1, FR-1: a conversation with an external server never holds a file: the server gets
    nothing."""
    fake = FakeMcpServer()
    server = opened(browser(world, world.alice, fake), INPUT)
    carole = browser(world, world.carole, fake, models=fake_models("Bonjour."))
    asked = carole.post(STREAM, json={"message": "Bonjour", "tool_server_id": server["id"]})
    thread = metadata(sse_events(asked.text))["thread_id"]
    requests = len(fake.requests)
    refused = post(carole, f"/api/conversations/{thread}/attachments")
    assert (refused.status_code, refused.json()["code"]) == (404, "conversation_not_found")
    assert len(fake.requests) == requests
    assert stored_files(world) == []


def test_a_permission_not_a_role(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-2: the permission alone decides: taken from Members, it refuses Carole."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    assert post(carole, RAG).status_code == 201
    granted = authz.permissions_for

    def without(role: Any) -> frozenset[Any]:
        return granted(role) - {"attachments:add"}

    monkeypatch.setattr(authz, "permissions_for", without)
    refused = post(carole, RAG)
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")


def _actions(
    client: TestClient, thread: str, file: str, message: str
) -> dict[str, tuple[int, Any]]:
    base = f"/api/conversations/{thread}"
    responses = {
        "attach": post(client, f"{base}/attachments"),
        "list": client.get(f"{base}/attachments"),
        "open": client.get(f"{base}/messages/{message}/citations/1"),
        "download": client.get(f"{base}/attachments/{file}/original"),
        "delete": client.delete(f"{base}/attachments/{file}"),
    }
    return {action: (r.status_code, r.json()) for action, r in responses.items()}


def test_others_get_not_found(kb_world: World) -> None:
    """AC-15: for every action, a file of Carole's answers to anyone else as one that does not
    exist, and nothing changes; so does it from another conversation of hers."""
    world = kb_world
    client = world.client_as(world.carole, world.acme)
    thread, file = attached(world, client, OFFER, NAME)
    models = FakeModels(by_model={CLAUDE: [f"Remise {short(world, file)}."]})
    asking = world.client_as(world.carole, world.acme, models=models)
    message = dict(events(asking, thread, ABOUT))["final"]["message_id"]
    other = add(client, b"Elsewhere.")["conversation"]["id"]
    before = everything(world)

    for person, organization in (
        (world.alice, world.acme),
        (world.dave, world.acme),
        (world.gina, world.globex),
        (world.carole, world.globex),
    ):
        if organization == world.globex and person is world.carole:
            world.add_member(world.globex, world.carole, "member")
            before = everything(world)
        intruder = world.client_as(person, organization)
        real = _actions(intruder, thread, str(file), message)
        invented = _actions(intruder, str(uuid4()), str(uuid4()), str(uuid4()))
        assert real == invented
        assert {status for status, _ in real.values()} <= {403, 404}
        assert "Zorglub" not in str(real)

    base = f"/api/conversations/{other}/attachments/{file}"
    for response in (client.get(f"{base}/original"), client.delete(base)):
        assert (response.status_code, response.json()["code"]) == (404, "attachment_not_found")
    assert everything(world) == before
    assert client.get(f"/api/conversations/{thread}/attachments/{file}/original").status_code == 200


def _views(world: World, client: TestClient) -> dict[str, Any]:
    """Every view of the API without a path parameter, and those of the bases the person sees."""
    app: Any = client.app
    paths = sorted(
        {
            str(route.path)
            for route in iter_route_contexts(app.routes)
            if "GET" in (route.methods or set()) and "{" not in str(route.path)
        }
    )
    paths += [
        path.replace("{kb_id}", str(base["id"]))
        for base in client.get("/api/knowledge-bases").json()
        for path in ("/api/knowledge-bases/{kb_id}", "/api/knowledge-bases/{kb_id}/documents")
    ]
    seen: dict[str, Any] = {}
    for path in paths:
        response = client.get(path, follow_redirects=False)
        if response.status_code == 200 and "json" in response.headers["content-type"]:
            seen[path] = response.json()
    # What this very visit adds: the views that an admin may not see (specs 030 and 031).
    audited = seen.get("/api/organization/audit", {"items": []})
    audited["items"] = [i for i in audited["items"] if i["action"] != "permission.denied"]
    return seen


def test_admin_views_show_nothing(kb_world: World) -> None:
    """AC-15: a file attached, read, asked about and deleted changes none of the views of the
    owner and of the admin: neither a name, nor a number, a size or a date."""
    world = kb_world
    juridique(world)
    admins = [world.client_as(person, world.acme) for person in (world.alice, world.bob)]
    before = [_views(world, client) for client in admins]
    assert len(before[0]) > 10 and "/api/organization/audit" in str(sorted(before[0]))
    carole = world.client_as(world.carole, world.acme)
    thread, file = attached(world, carole, OFFER, NAME)
    for client, views in zip(admins, before, strict=True):
        for path, view in _views(world, client).items():
            assert view == views[path], path
    second = post(carole, f"/api/conversations/{thread}/attachments", "Second.txt")
    assert second.status_code == 201
    assert carole.delete(f"/api/conversations/{thread}/attachments/{file}").status_code == 204
    assert [_views(world, client) for client in admins] == before


def test_guest_keeps_reading(kb_world: World) -> None:
    """AC-16: Carole, now a Guest, still reads the conversation with « Juridique », opens the source
    and downloads the file, but attaches nothing more; a Member again, she does."""
    world = kb_world
    agent, carole = juridique(world), world.carole
    path = f"/api/configured-agents/{agent.id}/attachments"
    client = world.client_as(carole, world.acme)
    thread, file = attached(world, client, OFFER, NAME, path=path)
    models = FakeModels(by_model={CLAUDE: [f"Remise {short(world, file)}."]})
    client = world.client_as(carole, world.acme, models=models)
    answered = ask_agent(client, agent, ABOUT, thread_id=thread)
    message = dict(sse_events(answered.text))["final"]["message_id"]
    base = f"/api/conversations/{thread}"

    set_role(world, carole, "guest")
    view = client.get(base)
    assert view.status_code == 200 and view.json()["exchanges"][0]["answer"]["citations"]
    opened_source = client.get(f"{base}/messages/{message}/citations/1").json()
    assert (opened_source["status"], opened_source["citation"]["text"]) == ("available", OFFER)
    [listed] = client.get(f"{base}/attachments").json()["attachments"]
    assert UUID(listed["id"]) == file
    assert client.get(f"{base}/attachments/{file}/original").status_code == 200
    for refused in (post(client, f"{base}/attachments"), post(client, path)):
        assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")

    set_role(world, carole, "member")
    assert post(client, f"{base}/attachments", "Second.txt").status_code == 201


def test_unused_person(world: World) -> None:
    """A signed-out browser is refused before anything is read."""
    person: Person = world.carole
    client = world.client_as(person, world.acme)
    client.cookies.clear()
    assert post(client, RAG).status_code == 401
    assert stored_files(world) == []
