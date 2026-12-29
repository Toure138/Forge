"""MCP audit contains only closed details, not the contents of the conversation."""

import logging
from dataclasses import replace

import pytest
from psycopg import sql

from tests.agents.test_external_calls import CREATE, call, response
from tests.agents.test_external_injection import open_all
from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_tool_server_admin import INPUT, SERVERS, browser
from tests.api.test_tool_server_conversations import STREAM, events
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes.mcp_server import HOST, SEARCH, FakeMcpServer
from tests.fakes.models import fake_models

PARAM = "MCP_PARAM_MARKER"
RESULT = "MCP_RESULT_MARKER"
MESSAGE = "MCP_MESSAGE_MARKER"
SECRET = "MCP_LOG_SECRET_MARKER"
ADDRESS = "MCP_FULL_ADDRESS_MARKER"
MARKERS = (PARAM, RESULT, MESSAGE, SECRET, ADDRESS)


def test_tool_call_logs_and_storage(world: World, caplog: pytest.LogCaptureFixture) -> None:
    fake = FakeMcpServer(pages=[[SEARCH, CREATE]])
    owner = browser(world, world.alice, fake)
    caplog.set_level(logging.DEBUG)
    created = owner.post(
        SERVERS, json={**INPUT, "url": f"https://{HOST}/mcp?opaque={ADDRESS}", "secret": SECRET}
    )
    assert created.status_code == 201 and SECRET not in created.text
    server = open_all(owner, created.json())
    scripts = []
    for i, size in enumerate((1, 1, 1, 1, 10001)):
        args = {"q": PARAM + "x" * (size - 1)}
        scripts.extend([response(call("search", f"read-{i}", args)), "Done"])
    scripts.extend(
        [
            response(call("create", "refuse", {"q": PARAM})),
            "Done",
            response(call("create", "expire", {"q": PARAM})),
            response(call("create", "withdraw", {"q": PARAM})),
        ]
    )
    member = browser(world, world.carole, fake, models=fake_models(*scripts))
    service = member.app.state.tool_servers
    fake.tool_result = {"content": [{"type": "text", "text": RESULT}]}
    for failure in (None, "network", "slow", None, None):
        fake.failures.clear()
        if failure is not None:
            fake.failures["tools/call"] = failure
        if failure == "slow":
            service.limits = replace(service.limits, call_timeout=0.05)
        if (
            failure is None
            and len([e for e in world.audit(world.acme) if e["action"] == "agent.run"]) >= 3
        ):
            fake.tool_result = {"content": [{"type": "text", "text": RESULT * 2000}]}
        reply = member.post(STREAM, json={"message": MESSAGE, "tool_server_id": server["id"]})
        events(reply)
        assert SECRET not in reply.text and ADDRESS not in reply.text and RESULT not in reply.text
    fake.failures.clear()
    items = events(member.post(STREAM, json={"message": MESSAGE, "tool_server_id": server["id"]}))
    confirmation = next(data for event, data in items if event == "confirmation")
    events(
        member.post(
            f"/api/tool-confirmations/{confirmation['confirmation_id']}",
            json={"decision": "refuse"},
        )
    )
    items = events(member.post(STREAM, json={"message": MESSAGE, "tool_server_id": server["id"]}))
    confirmation = next(data for event, data in items if event == "confirmation")
    world.clock.advance(hours=1, seconds=1)
    assert (
        member.post(
            f"/api/tool-confirmations/{confirmation['confirmation_id']}",
            json={"decision": "approve"},
        ).status_code
        == 409
    )
    items = events(member.post(STREAM, json={"message": MESSAGE, "tool_server_id": server["id"]}))
    confirmation = next(data for event, data in items if event == "confirmation")
    tool = next(t for t in server["tools"] if t["name"] == "create")
    assert (
        owner.put(
            f"{SERVERS}/{server['id']}/tools/create",
            json={"open": False, "kind": "action", "fingerprint": tool["fingerprint"]},
        ).status_code
        == 200
    )
    assert (
        member.post(
            f"/api/tool-confirmations/{confirmation['confirmation_id']}",
            json={"decision": "approve"},
        ).status_code
        == 409
    )
    owner.app.state.tool_servers.settings.mcp_allowed_hosts.append("other.example.com")
    owner.app.state.tool_servers.resolver.addresses["other.example.com"] = ["8.8.8.8"]
    assert (
        owner.patch(
            f"{SERVERS}/{server['id']}",
            json={"url": f"https://other.example.com/mcp?opaque={ADDRESS}"},
        ).status_code
        == 200
    )
    audits = world.audit(world.acme)
    outcomes = {
        value
        for row in audits
        for key, value in row["details"].items()
        if key.startswith("tool_") and key.endswith("_outcome")
    }
    assert {
        "succeeded",
        "failed",
        "timed_out",
        "truncated",
        "refused_by_limit",
        "awaiting_confirmation",
        "refused_by_person",
        "expired",
        "withdrawn",
    } <= outcomes
    changed = next(row for row in reversed(audits) if row["action"] == "tool_server.updated")
    assert (
        changed["details"]["host_before"] == HOST
        and changed["details"]["host_after"] == "other.example.com"
    )
    for marker in MARKERS:
        assert marker not in str(audits) and marker not in logged_by_the_platform(caplog)
    # Inspect all tables readable under the caller's context. The pinned endpoint is intentionally
    # stored in tool_servers.url. The personal checkpointer alone holds conversation content.
    set_context(world.conn, org=world.acme, user=world.carole.id)
    table_names = world.conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
        "AND has_table_privilege(current_user, format('%I.%I', schemaname, tablename), 'SELECT')"
    ).fetchall()
    for (name,) in table_names:
        if name.startswith("checkpoint"):
            continue
        # The title of a conversation is its first question (spec 014): there, and nowhere else.
        left_out = {"tool_servers": ["url"], "conversations": ["title", "title_key"]}
        expression = sql.SQL("(to_jsonb(t) - {}::text[])::text").format(left_out.get(name, []))
        rows = world.conn.execute(
            sql.SQL("SELECT {} FROM {} t").format(expression, sql.Identifier(name))
        ).fetchall()
        for marker in MARKERS:
            assert marker not in str(rows), name
    world.conn.commit()
    assert not any(row["target_id"] == server["id"] for row in world.audit(world.globex))
