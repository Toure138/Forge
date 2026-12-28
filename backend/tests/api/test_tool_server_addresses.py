"""MCP DNS restrictions on administration and on each real conversation route."""

from tests.agents.test_external_calls import call, response, sent
from tests.api.test_tool_server_admin import INPUT, SERVERS, browser
from tests.api.test_tool_server_choices import opened
from tests.api.test_tool_server_conversations import STREAM, events
from tests.factories import World
from tests.fakes.mcp_server import HOST, FakeMcpServer
from tests.fakes.models import fake_models
from tests.services.test_tool_server_network import PRIVATE


def test_every_nonpublic_address_refused_in_admin_and_chat(world: World) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    resolver = owner.app.state.tool_servers.resolver
    for address in PRIVATE:
        resolver.addresses[HOST] = [address]
        refused = owner.post(SERVERS, json=INPUT)
        assert refused.status_code == 502 and refused.json()["code"] == "tool_server_unreachable"
        assert address not in refused.text
    assert not fake.requests
    resolver.addresses[HOST] = ["8.8.8.8"]
    server = opened(owner, INPUT)
    member = browser(world, world.carole, fake, models=fake_models(*["Done"] * len(PRIVATE)))
    before = len(fake.requests)
    for address in PRIVATE:
        member.app.state.tool_servers.resolver.addresses[HOST] = [address]
        reply = member.post(STREAM, json={"message": "Hello", "tool_server_id": server["id"]})
        assert (
            "notice",
            {"code": "external_tools_unavailable", "reason": "unreachable"},
        ) in events(reply)
        assert address not in reply.text
    assert len(fake.requests) == before


def test_redirect_and_changed_public_dns(world: World) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    fake.failures["initialize"] = "redirect"
    denied = owner.post(SERVERS, json=INPUT)
    assert denied.status_code == 502 and len(fake.requests) == 1
    del fake.failures["initialize"]
    server = opened(owner, INPUT)
    member = browser(
        world,
        world.carole,
        fake,
        models=fake_models(response(call("search", "read")), "Done", "Again"),
    )
    member.app.state.tool_servers.resolver.addresses[HOST] = ["1.1.1.1"]
    before = len(fake.requests)
    events(member.post(STREAM, json={"message": "Read", "tool_server_id": server["id"]}))
    assert fake.requested_hosts[before:] == ["1.1.1.1"] * 4
    assert len(sent(fake)) == 1
    assert {payload["method"] for _, payload in fake.requests} <= {
        "initialize",
        "notifications/initialized",
        "tools/list",
        "tools/call",
    }
    fake.failures["tools/list"] = "redirect"
    before = len(fake.requests)
    reply = member.post(STREAM, json={"message": "Again", "tool_server_id": server["id"]})
    assert ("notice", {"code": "external_tools_unavailable", "reason": "unreachable"}) in events(
        reply
    )
    assert len(fake.requests) == before + 3
