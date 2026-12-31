"""Each person at a tool server with their own account (spec 056, AC-1 to AC-10)."""

import asyncio
import logging
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from app.applications.catalog import SIGN_INS, SignIn
from app.tool_servers.oauth import LoginClient
from tests.agents.test_external_calls import CREATE, call, response
from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_tool_server_admin import ADMIN, SERVERS, browser
from tests.api.test_tool_server_conversations import STREAM, events, metadata
from tests.conftest import TEST_BASE_URL
from tests.db.conftest import set_context
from tests.factories import Person, World
from tests.fakes.mcp_server import HOST, SEARCH, URL
from tests.fakes.models import FakeModels, fake_models
from tests.fakes.oauth_provider import ISSUER, LOGIN_HOST, FakePublisher
from tests.fakes.resolver import FakeResolver

INPUT = {"name": "Tickets", "url": URL, "level": "standard", "sign_in": "person"}
CALLBACK = f"{SERVERS}/callback"
APPLICATIONS = "/api/applications"


@pytest.fixture(autouse=True)
def known_publisher(monkeypatch: pytest.MonkeyPatch) -> None:
    """The host of the publisher comes with that of the server, as for a reviewed one."""
    monkeypatch.setitem(SIGN_INS, HOST, SignIn((LOGIN_HOST,)))


def person(
    world: World,
    who: Person,
    publisher: FakePublisher,
    *,
    org: Any = None,
    models: FakeModels | None = None,
) -> TestClient:
    client = browser(world, who, publisher.mcp, org=org, models=models)
    service = client.app.state.tool_servers  # type: ignore[attr-defined]
    service.transport_factory = publisher.transport
    service.resolver = FakeResolver({HOST: ["8.8.8.8"], LOGIN_HOST: ["8.8.4.4"]})
    service.connections.client = LoginClient(service.resolver, publisher.transport)
    return client


def location(answer: httpx.Response) -> str:
    assert answer.status_code == 302, answer.text
    return answer.headers["Location"]


def ask(client: TestClient, server_id: str) -> str:
    """The page of the publisher, as the browser reaches it."""
    started = client.post(f"{SERVERS}/{server_id}/authorizations")
    assert started.status_code == 204, started.text
    return location(client.get(f"{SERVERS}/authorize", follow_redirects=False))


def answer(client: TestClient, params: dict[str, str]) -> str:
    """The result that the interface is given."""
    back = location(client.get(CALLBACK, params=params, follow_redirects=False))
    assert back.startswith(f"{TEST_BASE_URL}/?tool_server=")
    return back.partition("tool_server=")[2]


def lend(giver: TestClient, taker: TestClient) -> None:
    """The cookie of a request in progress, stolen."""
    [cookie] = [one for one in giver.cookies.jar if one.name == "forge_tool_auth"]
    taker.cookies.jar.set_cookie(cookie)


def connect(client: TestClient, publisher: FakePublisher, server_id: str) -> None:
    assert answer(client, publisher.agree(ask(client, server_id))) == "connected"


def opened(owner: TestClient, publisher: FakePublisher, kind: str = "read") -> dict[str, Any]:
    """A server whose tools an administrator read with their account, then opened."""
    created = owner.post(SERVERS, json=INPUT)
    assert created.status_code == 201, created.text
    path = f"{SERVERS}/{created.json()['id']}"
    connect(owner, publisher, created.json()["id"])
    read = owner.post(f"{path}/refresh")
    assert read.status_code == 200, read.text
    server: dict[str, Any] = read.json()
    for tool in server["tools"]:
        body = {"open": True, "kind": kind, "fingerprint": tool["fingerprint"]}
        assert owner.put(f"{path}/tools/{tool['name']}", json=body).status_code == 200
    return server


def state_of(client: TestClient) -> str:
    [found] = client.get(SERVERS).json()["servers"]
    return str(found["connection"])


def sent_with(publisher: FakePublisher) -> list[str]:
    """The tokens that reached the server with a call of a tool."""
    return [
        headers["Authorization"].removeprefix("Bearer ")
        for headers, payload in publisher.mcp.requests
        if payload.get("method") == "tools/call"
    ]


def test_a_server_where_each_one_connects(world: World) -> None:
    """AC-1, AC-2: nothing to declare, then the agreement of each person, and their own token."""
    publisher = FakePublisher()
    owner = person(world, world.alice, publisher)
    created = owner.post(SERVERS, json=INPUT).json()
    assert (created["sign_in"], created["connection"], created["secret_set"]) == (
        "person",
        "none",
        False,
    )
    assert (created["scopes"], created["tools"], created["state"]) == (
        ["read", "write"],
        [],
        "configured",
    )
    assert publisher.registered[0]["redirect_uris"] == [f"{TEST_BASE_URL}{CALLBACK}"]
    path = f"{SERVERS}/{created['id']}"
    refused = owner.post(f"{path}/refresh")
    assert (refused.status_code, refused.json()["code"]) == (409, "tool_server_not_connected")
    assert owner.delete(path).status_code == 204

    server = opened(owner, publisher)
    assert (server["connection"], server["state"]) == ("connected", "connected")
    models = fake_models(response(call("search", "a", {"q": "x"})), "Done")
    member = person(world, world.carole, publisher, models=models)
    assert state_of(member) == "none"
    [card] = [one for one in member.get(APPLICATIONS).json()["applications"] if one["server_id"]]
    assert card["state"] == "to_connect"
    before = publisher.issued
    connect(member, publisher, server["id"])
    assert state_of(member) == "connected"
    items = events(member.post(STREAM, json={"message": "Find", "tool_server_id": server["id"]}))
    calls = [data for event, data in items if event == "external_call"]
    assert calls[-1]["outcome"] == "succeeded"
    assert sent_with(publisher) == [f"access-{before + 1}"]  # hers, not that of Alice


def test_an_application_is_asked_for_when_it_is_needed(world: World) -> None:
    publisher = FakePublisher(registers=False)
    owner = person(world, world.alice, publisher)
    refused = owner.post(SERVERS, json=INPUT)
    assert (refused.status_code, refused.json()["code"]) == (409, "tool_server_app_needed")
    shown = owner.get(ADMIN).json()
    assert shown["servers"] == [] and shown["redirect_uri"] == f"{TEST_BASE_URL}{CALLBACK}"
    mine = {**INPUT, "client_id": "forge-client", "client_secret": "APP_SECRET_MARKER"}
    created = owner.post(SERVERS, json=mine)
    assert created.status_code == 201
    for said in (created.text, owner.get(ADMIN).text):
        assert "APP_SECRET_MARKER" not in said and "forge-client" not in said
    connect(owner, publisher, created.json()["id"])
    _, form, _ = publisher.forms[-1]
    assert (form["client_id"], form["client_secret"]) == ("forge-client", "APP_SECRET_MARKER")


@pytest.mark.parametrize(
    "wrong",
    [
        {"secret": "k"},
        {"sign_in": "shared", "client_id": "c"},
        {"client_secret": "s"},
        {"sign_in": "other"},
    ],
)
def test_one_way_or_the_other(world: World, wrong: dict[str, str]) -> None:
    publisher = FakePublisher()
    owner = person(world, world.alice, publisher)
    assert owner.post(SERVERS, json={**INPUT, **wrong}).status_code == 422
    assert not publisher.seen


def test_what_a_publisher_cannot_do_is_said(world: World) -> None:
    """AC-9, by the route: neither a server nor a login is kept."""
    for publisher, status, code in (
        (FakePublisher(code_challenges=[]), 409, "tool_server_login_unsupported"),
        (
            FakePublisher(metadata={"token_endpoint": "https://evil.example.com/token"}),
            422,
            "tool_server_login_host_not_allowed",
        ),
        (FakePublisher(answers={"/mcp": httpx.Response(503)}), 502, "tool_server_unreachable"),
    ):
        owner = person(world, world.alice, publisher)
        refused = owner.post(SERVERS, json=INPUT)
        assert (refused.status_code, refused.json()["code"]) == (status, code)
        assert owner.get(ADMIN).json()["servers"] == []


def test_an_answer_serves_once_and_only_who_asked(world: World) -> None:
    """AC-3."""
    publisher = FakePublisher()
    owner = person(world, world.alice, publisher)
    server_id = owner.post(SERVERS, json=INPUT).json()["id"]
    member = person(world, world.carole, publisher)

    def refused(params: dict[str, str], result: str = "expired", *, by: TestClient = owner) -> None:
        exchanged = len(publisher.forms)
        assert answer(by, params) == result
        assert len(publisher.forms) == exchanged
        assert owner.get(ADMIN).json()["servers"][0]["connection"] == "none"

    refused({"code": "c", "state": "s"})  # nobody asked
    good = publisher.agree(ask(owner, server_id))
    refused({**good, "state": "forged"})
    refused(good)  # the request is gone with the first answer
    good = publisher.agree(ask(owner, server_id))
    refused({**good, "iss": "https://other.example.com"}, "error")
    without = publisher.agree(ask(owner, server_id))
    without.pop("iss")
    refused(without, "error")
    ask(owner, server_id)
    refused({"error": "access_denied", "state": "forged"})
    url = ask(owner, server_id)
    state = parse_qs(urlsplit(url).query)["state"][0]
    refused({"error": "access_denied", "state": state, "iss": ISSUER}, "denied")
    good = publisher.agree(ask(owner, server_id))
    world.clock.advance(minutes=10, seconds=1)
    refused(good)
    good = publisher.agree(ask(owner, server_id))
    lend(owner, member)
    refused(good, by=member)
    good = publisher.agree(ask(owner, server_id))
    world.renew_sessions()
    other = person(world, world.alice, publisher)  # another session of the same person
    lend(owner, other)
    refused(good, by=other)
    refused(good)  # and it is gone for everyone
    assert location(member.get(f"{SERVERS}/authorize", follow_redirects=False)).endswith("expired")


def test_a_connection_is_never_that_of_another(world: World) -> None:
    """AC-4, AC-7: an administrator does not see it, another organization neither."""
    publisher = FakePublisher()
    owner = person(world, world.alice, publisher)
    server = opened(owner, publisher)
    member = person(world, world.carole, publisher, models=fake_models("Done"))
    connect(member, publisher, server["id"])
    assert owner.delete(f"{SERVERS}/{server['id']}/connection").status_code == 204
    assert (state_of(owner), state_of(member)) == ("none", "connected")
    gina = person(world, world.gina, publisher, org=world.globex)
    for method, suffix in (("POST", "authorizations"), ("DELETE", "connection")):
        got = gina.request(method, f"{SERVERS}/{server['id']}/{suffix}")
        assert (got.status_code, got.json()["code"]) == (404, "tool_server_not_found")
    guest = person(world, world.dave, publisher)
    for method, suffix in (("POST", "authorizations"), ("DELETE", "connection")):
        assert guest.request(method, f"{SERVERS}/{server['id']}/{suffix}").status_code == 403


def test_without_a_connection_nothing_starts(world: World) -> None:
    """AC-7: a new discussion is refused; one that has begun says it."""
    publisher = FakePublisher()
    owner = person(world, world.alice, publisher)
    server = opened(owner, publisher)
    models = fake_models("One", "Two")
    member = person(world, world.carole, publisher, models=models)
    body = {"message": "Hello", "tool_server_id": server["id"]}
    refused = member.post(STREAM, json=body)
    assert (refused.status_code, refused.json()["code"]) == (409, "tool_server_not_connected")
    assert not models.calls
    connect(member, publisher, server["id"])
    thread_id = metadata(events(member.post(STREAM, json=body)))["thread_id"]
    assert member.delete(f"{SERVERS}/{server['id']}/connection").status_code == 204
    items = events(member.post(STREAM, json={"message": "Again", "thread_id": thread_id}))
    notices = [data for event, data in items if event == "notice"]
    assert {"code": "external_tools_unavailable", "reason": "not_connected"} in notices


def test_a_token_is_renewed_then_asked_again(world: World) -> None:
    """AC-6."""
    publisher = FakePublisher()
    owner = person(world, world.alice, publisher)
    server = opened(owner, publisher)
    path = f"{SERVERS}/{server['id']}/refresh"
    issued = publisher.issued
    world.clock.advance(minutes=59)
    assert owner.post(path).status_code == 200
    assert publisher.issued == issued + 1
    assert owner.post(path).status_code == 200
    assert publisher.issued == issued + 1  # the new one serves
    world.clock.advance(hours=1)
    publisher.answers["/token"] = httpx.Response(503)
    failed = owner.post(path)
    assert (failed.status_code, failed.json()["code"]) == (502, "tool_server_unreachable")
    assert state_of(owner) == "connected"  # the publisher is only out of reach
    del publisher.answers["/token"]
    assert owner.post(path).status_code == 200
    world.clock.advance(hours=1)
    publisher.refreshers.clear()
    refused = owner.post(path)
    assert (refused.status_code, refused.json()["code"]) == (409, "tool_server_not_connected")
    assert state_of(owner) == "reconnect"
    connect(owner, publisher, server["id"])
    assert state_of(owner) == "connected"


def test_a_token_that_the_server_refuses_is_asked_again(world: World) -> None:
    publisher = FakePublisher(gives_refresh=False, expires_in=None)
    owner = person(world, world.alice, publisher)
    server = opened(owner, publisher)
    publisher.valid.clear()
    refused = owner.post(f"{SERVERS}/{server['id']}/refresh")
    assert refused.json()["code"] == "tool_server_not_connected"
    [shown] = owner.get(ADMIN).json()["servers"]
    # The connection of one person says nothing of the server.
    assert (shown["connection"], shown["state"]) == ("reconnect", "connected")


async def test_two_at_the_same_time_renew_once(world: World) -> None:
    publisher = FakePublisher()
    owner = person(world, world.alice, publisher)
    server = opened(owner, publisher)
    world.clock.advance(hours=2)
    issued = publisher.issued
    path = f"{SERVERS}/{server['id']}/refresh"
    answers = await asyncio.gather(*(asyncio.to_thread(owner.post, path) for _ in range(3)))
    assert publisher.issued == issued + 1
    # A reading that came second may be told that the server has changed: never to connect again.
    assert {one.status_code for one in answers} <= {200, 409}
    assert "tool_server_not_connected" not in {one.json().get("code") for one in answers}
    assert state_of(owner) == "connected"


def test_disconnecting_erases_first(world: World) -> None:
    """AC-8."""
    publisher = FakePublisher()
    owner = person(world, world.alice, publisher)
    server = opened(owner, publisher)
    path = f"{SERVERS}/{server['id']}/connection"
    assert owner.delete(path).status_code == 204
    assert publisher.forms[-1][0] == "/revoke" and not publisher.refreshers
    assert owner.delete(path).status_code == 204  # nothing left to do
    connect(owner, publisher, server["id"])
    publisher.answers["/revoke"] = httpx.Response(500)
    assert owner.delete(path).status_code == 204
    set_context(world.conn, org=world.acme, user=world.alice.id)
    found = world.conn.execute("SELECT count(*) FROM tool_server_connections").fetchone()
    assert found == (0,)
    world.conn.commit()


def test_what_one_person_sees_closes_nothing_for_the_others(world: World) -> None:
    """AC-10: Carole's account has one tool less, and another one that has changed."""
    publisher = FakePublisher()
    publisher.mcp.pages = [[SEARCH, CREATE]]
    owner = person(world, world.alice, publisher)
    server = opened(owner, publisher)
    models = fake_models(response(call("create", "a", {"q": "x"})), "Done")
    member = person(world, world.carole, publisher, models=models)
    connect(member, publisher, server["id"])
    changed = {**CREATE, "description": "Something else"}
    publisher.pages_of[f"access-{publisher.issued}"] = [[changed]]
    items = events(member.post(STREAM, json={"message": "Hello", "tool_server_id": server["id"]}))
    assert metadata(items)["tool_server"]["id"] == server["id"]
    assert not sent_with(publisher)
    [after] = owner.get(ADMIN).json()["servers"]
    assert {(t["name"], t["open"], t["changed"]) for t in after["tools"]} == {
        ("search", True, False),
        ("create", True, False),
    }


def test_an_agreement_never_moves(world: World) -> None:
    publisher = FakePublisher()
    owner = person(world, world.alice, publisher)
    server = opened(owner, publisher)
    path = f"{SERVERS}/{server['id']}"
    for got in (
        owner.patch(path, json={"url": f"https://{HOST}/other"}),
        owner.put(f"{path}/secret", json={"secret": "k"}),
        owner.delete(f"{path}/secret"),
    ):
        assert (got.status_code, got.json()["code"]) == (409, "tool_server_signs_in")
    assert owner.patch(path, json={"name": "Other", "disabled": True}).status_code == 200
    refused = owner.post(f"{path}/authorizations")
    assert (refused.status_code, refused.json()["code"]) == (409, "tool_server_unavailable")
    shared = owner.post(SERVERS, json={"name": "K", "url": URL, "level": "standard", "secret": "k"})
    assert shared.status_code == 502  # this publisher takes no key


def test_sealed_and_never_told(world: World, caplog: pytest.LogCaptureFixture) -> None:
    """AC-5: neither in an answer, nor in a log, nor in the journal; bound to its row."""
    caplog.set_level(logging.DEBUG)
    publisher = FakePublisher()
    owner = person(world, world.alice, publisher)
    mine = {**INPUT, "client_id": "forge-client", "client_secret": "APP_SECRET_MARKER"}
    created = owner.post(SERVERS, json=mine)
    server_id = created.json()["id"]
    url = ask(owner, server_id)
    state = parse_qs(urlsplit(url).query)["state"][0]
    assert answer(owner, publisher.agree(url)) == "connected"
    member = person(world, world.carole, publisher)
    connect(member, publisher, server_id)
    secrets = ["APP_SECRET_MARKER", "access-1", "refresh-1", "code-1", state]
    shown = (
        " ".join(
            client.get(path).text for client in (owner, member) for path in (SERVERS, APPLICATIONS)
        )
        + owner.get(ADMIN).text
    )
    logged = logged_by_the_platform(caplog)
    journal = str(world.audit(world.acme))
    for secret in secrets:
        assert secret not in shown and secret not in logged and secret not in journal
    set_context(world.conn, org=world.acme, user=world.alice.id)
    row = world.conn.execute(
        "SELECT tokens_ciphertext, connection_id FROM tool_server_connections"
    ).fetchone()
    assert row is not None and b"access-1" not in bytes(row[0])
    world.conn.commit()
    # Copied onto the row of Carole, it opens nothing.
    set_context(world.conn, org=world.acme, user=world.carole.id)
    world.conn.execute("UPDATE tool_server_connections SET tokens_ciphertext = %s", (row[0],))
    world.conn.commit()
    service = member.app.state.tool_servers  # type: ignore[attr-defined]
    set_context(world.conn, org=world.acme, user=world.carole.id)
    copied = world.conn.execute("SELECT * FROM tool_server_connections").fetchone()
    assert copied is not None
    world.conn.commit()
    names = ("organization_id", "server_id", "user_id", "connection_id", "tokens_ciphertext")
    assert service.connections._opened(dict(zip(names, copied[:5], strict=True))) is None
