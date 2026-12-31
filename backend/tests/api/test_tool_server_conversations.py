"""MCP selection, streaming and pauses in real assistant routes (spec 024 T015)."""

from uuid import uuid4

import pytest
from psycopg.rows import dict_row

from tests.agents.test_external_calls import CREATE, call, response, sent
from tests.api.test_conversations import sse_events
from tests.api.test_model_rules import CLAUDE, set_rules
from tests.api.test_tool_server_admin import INPUT, SERVERS, browser
from tests.api.test_tool_server_choices import opened
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes.mcp_server import FakeMcpServer
from tests.fakes.models import fake_models

STREAM = "/api/agents/assistant/stream"


def events(res):
    assert res.status_code == 200, res.text
    return sse_events(res.text)


def metadata(items):
    return next(data for event, data in items if event == "metadata")


def test_read_call_shown_and_delimited(world: World) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    server = opened(owner, INPUT)
    models = fake_models(response(call("search", "read", {"q": "whole value"})), "Done")
    member = browser(world, world.carole, fake, models=models)
    items = events(member.post(STREAM, json={"message": "Search", "tool_server_id": server["id"]}))
    assert metadata(items)["tool_server"] == {
        "id": server["id"],
        "name": server["name"],
        "host": server["host"],
    }
    calls = [data for event, data in items if event == "external_call"]
    assert [item["status"] for item in calls] == ["sent", "ended"]
    assert calls[0]["arguments"] == [{"name": "q", "value": "whole value"}]
    assert calls[-1]["outcome"] == "succeeded"
    assert len(sent(fake)) == 1
    assert any("<external_tool_result" in str(message.content) for message in models.received[-1])
    assert not any(
        event == "tool" and data.get("name", "").startswith("ext_") for event, data in items
    )


def test_server_fixed(world: World) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    first = opened(owner, INPUT)
    second = opened(owner, {**INPUT, "name": "Second"})
    member = browser(world, world.carole, fake, models=fake_models("One", "Two"))
    first_run = metadata(
        events(member.post(STREAM, json={"message": "Hello", "tool_server_id": first["id"]}))
    )
    thread_id = first_run["thread_id"]
    refused = member.post(
        STREAM, json={"message": "Change", "thread_id": thread_id, "tool_server_id": second["id"]}
    )
    assert refused.status_code == 409 and refused.json()["code"] == "conversation_tool_server_fixed"
    assert (
        member.post(
            STREAM, json={"message": "Remove", "thread_id": thread_id, "tool_server_id": None}
        ).status_code
        == 409
    )
    assert (
        metadata(events(member.post(STREAM, json={"message": "Continue", "thread_id": thread_id})))[
            "tool_server"
        ]["id"]
        == first["id"]
    )


def test_confidential_level(world: World) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    server = opened(owner, {**INPUT, "level": "confidential"})
    set_rules(world, world.acme, [CLAUDE], CLAUDE)
    models = fake_models("Done")
    member = browser(world, world.carole, fake, models=models)
    before = len(fake.requests)
    denied = member.post(STREAM, json={"message": "Hello", "tool_server_id": server["id"]})
    assert denied.status_code == 409 and denied.json()["code"] == "no_confidential_model"
    assert len(fake.requests) == before and not models.calls
    assert owner.patch(f"{SERVERS}/{server['id']}", json={"level": "standard"}).status_code == 200
    thread = metadata(
        events(member.post(STREAM, json={"message": "Hello", "tool_server_id": server["id"]}))
    )["thread_id"]
    assert (
        owner.patch(f"{SERVERS}/{server['id']}", json={"level": "confidential"}).status_code == 200
    )
    denied = member.post(STREAM, json={"message": "Again", "thread_id": thread})
    assert (
        denied.status_code == 409 and denied.json()["code"] == "conversation_model_not_confidential"
    )
    assert len(models.calls) == 1


def test_no_forge_document(world: World) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    server = opened(owner, INPUT)
    member = browser(world, world.carole, fake)
    payload = {"message": "Hello", "tool_server_id": server["id"]}
    assert (
        member.post(STREAM, json={**payload, "knowledge_base_ids": [str(uuid4())]}).status_code
        == 422
    )
    refused = member.post("/api/agents/rag/stream", json=payload)
    assert refused.status_code == 422 and refused.json()["code"] == "tool_servers_not_supported"
    refused = member.post("/api/agents/assistant/invoke", json=payload)
    assert refused.status_code == 422 and refused.json()["code"] == "tool_servers_need_stream"


@pytest.mark.parametrize("by", ["operator", "administrator"])
def test_a_server_taken_back(world: World, by: str) -> None:
    """Its host by the operator (spec 024), or the server by an administrator (spec 054, AC-8)."""
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    server = opened(owner, INPUT)
    member = browser(world, world.carole, fake, models=fake_models("First", "Second"))
    thread = metadata(
        events(member.post(STREAM, json={"message": "Hello", "tool_server_id": server["id"]}))
    )["thread_id"]
    if by == "operator":
        member.app.state.settings.mcp_allowed_hosts.clear()
    else:
        assert owner.patch(f"{SERVERS}/{server['id']}", json={"disabled": True}).status_code == 200
    before = len(fake.requests)
    items = events(member.post(STREAM, json={"message": "Again", "thread_id": thread}))
    assert ("notice", {"code": "external_tools_unavailable", "reason": "not_allowed"}) in items
    assert len(fake.requests) == before
    if by == "administrator":
        new = member.post(STREAM, json={"message": "Hello", "tool_server_id": server["id"]})
        assert (new.status_code, new.json()["code"]) == (409, "tool_server_unavailable")


def test_pause_becomes_confirmation(world: World) -> None:
    fake = FakeMcpServer(pages=[[CREATE]])
    owner = browser(world, world.alice, fake)
    server = owner.post(SERVERS, json=INPUT).json()
    tool = server["tools"][0]
    assert (
        owner.put(
            f"{SERVERS}/{server['id']}/tools/{tool['name']}",
            json={"open": True, "kind": "action", "fingerprint": tool["fingerprint"]},
        ).status_code
        == 200
    )
    models = fake_models(response(call("create", "action", {"text": "exact private text"})))
    member = browser(world, world.carole, fake, models=models)
    items = events(
        member.post(STREAM, json={"message": "Create a ticket", "tool_server_id": server["id"]})
    )
    confirmation = next(data for event, data in items if event == "confirmation")
    assert confirmation["arguments"] == [{"name": "text", "value": "exact private text"}]
    assert confirmation["tool"] == "create" and confirmation["server"]["host"] == server["host"]
    assert not sent(fake)
    set_context(world.conn, org=world.acme, user=world.carole.id)
    with world.conn.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute("SELECT * FROM tool_confirmations").fetchone()
    world.conn.commit()
    assert str(row["id"]) == confirmation["confirmation_id"] and row["status"] == "pending"
    assert "exact private text" not in str(row)
    assert world.audit(world.acme)[-1]["details"]["result"] == "awaiting_confirmation"


def test_changed_tool_marked_on_each_message(world: World) -> None:
    from tests.fakes.mcp_server import SEARCH

    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    server = opened(owner, INPUT)
    member = browser(
        world,
        world.carole,
        fake,
        models=fake_models(
            response(call("search", "old")), "Found", response(call("search", "changed")), "Done"
        ),
    )
    first = metadata(
        events(member.post(STREAM, json={"message": "Search", "tool_server_id": server["id"]}))
    )
    assert len(sent(fake)) == 1
    fake.pages = [[{**SEARCH, "description": "Changed externally"}]]
    events(member.post(STREAM, json={"message": "Again", "thread_id": first["thread_id"]}))
    assert len(sent(fake)) == 1
    tool = owner.get(f"{SERVERS}/manage").json()["servers"][0]["tools"][0]
    assert tool["changed"] and not tool["open"]
    assert tool["approved"]["description"] == SEARCH["description"]


async def test_stop_during_call(world: World) -> None:
    import asyncio
    import json

    import httpx

    from app.main import create_app
    from tests.api.analyst import Page
    from tests.api.test_tool_server_admin import KEY
    from tests.conftest import drive_test_settings
    from tests.fakes.catalog import TEST_CATALOG
    from tests.fakes.mcp_server import HOST
    from tests.fakes.resolver import FakeResolver

    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    server = opened(owner, INPUT)
    started, cancelled = asyncio.Event(), asyncio.Event()
    fake.failures["tools/call"] = "slow"
    fake.delay = 30

    async def handler(request: httpx.Request) -> httpx.Response:
        method = json.loads(request.content).get("method")
        if method != "tools/call":
            return await fake.handle(request)
        started.set()
        try:
            return await fake.handle(request)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    models = fake_models(
        response(call("search", "first")), response(call("search", "second")), "Done"
    )
    app = create_app(
        models,
        settings=drive_test_settings(mcp_allowed_hosts=[HOST], drive_token_encryption_key=KEY),
        catalog=TEST_CATALOG,
        http_transport=httpx.MockTransport(world.fake_google.handler),
        clock=world.clock,
        store=world.store,
        embedder=world.embedder,
        mcp_resolver=FakeResolver(),
        mcp_transport_factory=lambda: httpx.MockTransport(handler),
    )
    page = Page(
        app,
        world,
        STREAM,
        {"message": "Search", "tool_server_id": server["id"]},
        person=world.carole,
    )
    async with app.router.lifespan_context(app):
        reading = asyncio.create_task(page.read())
        try:
            await asyncio.wait_for(started.wait(), timeout=10)
        finally:
            page.closed.set()
            await asyncio.wait_for(reading, timeout=10)
    assert cancelled.is_set()
    assert len(sent(fake)) == 1
    assert len(models.calls) == 1


def test_configured_agent_cannot_receive_external_server(kb_world: World) -> None:
    world = kb_world
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    server = opened(owner, INPUT)
    configured = world.agent(world.alice, [world.contrats], shared_with=[world.carole])
    member = browser(world, world.carole, fake)
    before = len(fake.requests)
    response = member.post(
        f"/api/configured-agents/{configured.id}/stream",
        json={"message": "Hello", "tool_server_id": server["id"]},
    )
    assert response.status_code == 422
    assert len(fake.requests) == before
