"""MCP servers are organization-scoped; confirmations belong only to the asking person."""

from uuid import uuid4

from tests.api.test_tool_confirmations import ARGS, path, paused
from tests.api.test_tool_server_admin import ADMIN, SERVERS, browser
from tests.api.test_tool_server_conversations import STREAM, events
from tests.db.conftest import set_context
from tests.factories import World


def test_foreign_server_is_invisible_across_routes(world: World) -> None:
    fake, _, _, server, tool, confirmation, _, _ = paused(world)
    gina = browser(world, world.gina, fake, org=world.globex)
    foreign = f"{SERVERS}/{server['id']}"
    absent_id = str(uuid4())
    absent = f"{SERVERS}/{absent_id}"
    assert gina.get(ADMIN).json()["servers"] == []
    assert gina.get(SERVERS).json()["servers"] == []
    for method, suffix, body in [
        ("PATCH", "", {"name": "x"}),
        ("DELETE", "", None),
        ("PUT", "/secret", {"secret": "x"}),
        ("DELETE", "/secret", None),
        ("POST", "/refresh", None),
        (
            "PUT",
            f"/tools/{tool['name']}",
            {"open": True, "kind": "read", "fingerprint": tool["fingerprint"]},
        ),
    ]:
        got = (
            gina.request(method, foreign + suffix, json=body)
            if body is not None
            else gina.request(method, foreign + suffix)
        )
        missing = (
            gina.request(method, absent + suffix, json=body)
            if body is not None
            else gina.request(method, absent + suffix)
        )
        assert got.status_code == missing.status_code == 404
        assert got.json() == missing.json()
    for server_id in (server["id"], absent_id):
        assert (
            gina.get(
                "/api/agents/assistant/models", params={"tool_server_id": server_id}
            ).status_code
            == 404
        )
        assert (
            gina.post(STREAM, json={"message": "Hello", "tool_server_id": server_id}).status_code
            == 404
        )
    assert gina.post(path(confirmation), json={"decision": "approve"}).status_code == 404
    set_context(world.conn, org=world.globex, user=world.gina.id)
    for table in ("tool_servers", "tool_server_tools", "tool_confirmations"):
        assert world.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    world.conn.commit()


def test_others_cannot_answer(world: World) -> None:
    fake, owner, member, _, _, confirmation, thread_id, _ = paused(world)
    gina = browser(world, world.gina, fake, org=world.globex)
    guest = browser(world, world.dave, fake)
    before = len(fake.requests)
    for client in (owner, gina):
        got = client.post(path(confirmation), json={"decision": "approve"})
        missing = client.post(f"/api/tool-confirmations/{uuid4()}", json={"decision": "approve"})
        assert got.status_code == missing.status_code == 404 and got.json() == missing.json()
    assert guest.post(path(confirmation), json={"decision": "approve"}).status_code == 403
    assert (
        member.post(
            path(confirmation), json={"decision": "approve", "arguments": {"text": "forged"}}
        ).status_code
        == 422
    )
    assert (
        member.post(
            STREAM,
            json={"message": "Approve", "thread_id": thread_id, "resume": {"decision": "approve"}},
        ).status_code
        == 422
    )
    assert len(fake.requests) == before
    set_context(world.conn, org=world.acme, user=world.alice.id)
    assert world.conn.execute("SELECT count(*) FROM tool_confirmations").fetchone()[0] == 0
    world.conn.commit()
    assert ARGS["text"] not in owner.get(ADMIN).text
    assert ARGS["text"] not in owner.get(SERVERS).text
    assert ARGS["text"] not in owner.get("/api/organization/audit").text
    assert confirmation["confirmation_id"] not in owner.get(ADMIN).text
    assert guest.get(ADMIN).status_code == guest.get(SERVERS).status_code == 403
    events(member.post(STREAM, json={"message": "yes, approve it", "thread_id": thread_id}))
    assert member.post(path(confirmation), json={"decision": "approve"}).status_code == 409
    assert not any(payload["method"] == "tools/call" for _, payload in fake.requests)
