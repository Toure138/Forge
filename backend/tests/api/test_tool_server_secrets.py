"""No clear server credential outside its Authorization header (spec 024 T020)."""

import logging
from dataclasses import replace

import pytest

from tests.agents.test_external_calls import call, response, sent
from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_tool_server_admin import ADMIN, INPUT, SERVERS, browser
from tests.api.test_tool_server_choices import opened
from tests.api.test_tool_server_conversations import STREAM, events
from tests.factories import World
from tests.fakes.mcp_server import FakeMcpServer
from tests.fakes.models import fake_models

SECRET = "MCP_SECRET_MARKER_PRIVATE_2026"


def test_secret_only_sent_to_selected_server(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    caplog.set_level(logging.DEBUG)
    fake.failures["initialize"] = "network"
    refused = owner.post(SERVERS, json={**INPUT, "secret": SECRET})
    assert refused.status_code == 502 and SECRET not in refused.text
    del fake.failures["initialize"]
    a = opened(owner, {**INPUT, "secret": SECRET})
    b = opened(owner, {**INPUT, "name": "Other"})
    models = fake_models(
        *[
            item
            for i in range(4)
            for item in (response(call("search", f"read-{i}", {"q": "only parameters"})), "Done")
        ]
    )
    member = browser(world, world.carole, fake, models=models)
    service = member.app.state.tool_servers
    before = len(fake.requests)
    replies = [
        member.post(STREAM, json={"message": "user message private", "tool_server_id": a["id"]})
    ]
    assert all(
        headers["Authorization"] == f"Bearer {SECRET}" for headers, _ in fake.requests[before:]
    )
    fake.failures["tools/call"] = "network"
    replies.append(member.post(STREAM, json={"message": "failure", "tool_server_id": a["id"]}))
    fake.failures["tools/call"] = "slow"
    service.limits = replace(service.limits, call_timeout=0.05)
    replies.append(member.post(STREAM, json={"message": "timeout", "tool_server_id": a["id"]}))
    fake.failures.clear()
    before = len(fake.requests)
    replies.append(member.post(STREAM, json={"message": "other", "tool_server_id": b["id"]}))
    assert all("Authorization" not in headers for headers, _ in fake.requests[before:])
    assert len(sent(fake)) == 4
    for reply in replies:
        assert events(reply)
        assert SECRET not in reply.text
    assert SECRET not in owner.get(ADMIN).text
    assert SECRET not in logged_by_the_platform(caplog)
    assert SECRET not in str(models.received)
    rows = world.query(
        world.acme, "SELECT secret_ciphertext FROM tool_servers WHERE id = %s", a["id"]
    )
    assert rows and SECRET.encode() not in bytes(rows[0]["secret_ciphertext"])
    for headers, payload in fake.requests:
        assert "cookie" not in headers
        assert world.carole.email not in str(payload) and str(world.carole.id) not in str(payload)
        assert str(world.acme) not in str(payload) and "user message private" not in str(payload)
        if payload["method"] == "tools/call":
            assert payload["params"] == {"name": "search", "arguments": {"q": "only parameters"}}
