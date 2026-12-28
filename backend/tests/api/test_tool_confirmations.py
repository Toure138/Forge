"""One-use decisions of MCP actions through the real API (spec 024 T016)."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from psycopg.rows import dict_row

from tests.agents.test_external_calls import CREATE, call, response, sent
from tests.api.test_tool_server_admin import INPUT, SERVERS, browser
from tests.api.test_tool_server_conversations import STREAM, events, metadata
from tests.conftest import RequestDbFactory
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes.mcp_server import FakeMcpServer
from tests.fakes.models import fake_models

ARGS = {"text": "exact private text", "count": 2}


def paused(world: World):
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
    models = fake_models(response(call("create", "action-1", ARGS)), "Done", "Next")
    member = browser(world, world.carole, fake, models=models)
    items = events(
        member.post(STREAM, json={"message": "Create a ticket", "tool_server_id": server["id"]})
    )
    confirmation = next(data for event, data in items if event == "confirmation")
    assert not sent(fake)
    return fake, owner, member, server, tool, confirmation, metadata(items)["thread_id"], models


def path(confirmation):
    return f"/api/tool-confirmations/{confirmation['confirmation_id']}"


def status(world: World, confirmation) -> str:
    set_context(world.conn, org=world.acme, user=world.carole.id)
    with world.conn.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute(
            "SELECT status FROM tool_confirmations WHERE id = %s",
            (confirmation["confirmation_id"],),
        ).fetchone()
    world.conn.commit()
    assert row is not None
    return row["status"]


def test_shown_then_sent_once_exactly(world: World) -> None:
    fake, _, member, _, _, confirmation, _, _ = paused(world)
    assert {item["name"]: item["value"] for item in confirmation["arguments"]} == {
        "text": ARGS["text"],
        "count": "2",
    }
    items = events(member.post(path(confirmation), json={"decision": "approve"}))
    assert len(sent(fake)) == 1 and sent(fake)[0]["params"]["arguments"] == ARGS
    assert any(event == "external_call" and value["status"] == "ended" for event, value in items)
    assert status(world, confirmation) == "approved"
    denied = member.post(path(confirmation), json={"decision": "approve"})
    assert denied.status_code == 409 and denied.json()["code"] == "confirmation_closed"
    assert len(sent(fake)) == 1


def test_refused_nothing_sent(world: World) -> None:
    fake, _, member, _, _, confirmation, _, models = paused(world)
    items = events(member.post(path(confirmation), json={"decision": "refuse"}))
    assert not sent(fake) and status(world, confirmation) == "refused"
    assert any("refused" in str(message.content).lower() for message in models.received[-1])
    assert any(event == "token" for event, _ in items)


def test_double_click_one_call(world: World) -> None:
    fake, _, member, _, _, confirmation, _, _ = paused(world)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(
            pool.map(
                lambda _: member.post(path(confirmation), json={"decision": "approve"}), range(2)
            )
        )
    assert sorted(reply.status_code for reply in replies) == [200, 409]
    assert len(sent(fake)) == 1


@pytest.mark.parametrize(
    "change,code",
    [
        ("message", "confirmation_closed"),
        ("hour", "confirmation_expired"),
        ("closed", "confirmation_withdrawn"),
        ("kind", "confirmation_withdrawn"),
        ("changed", "confirmation_withdrawn"),
        ("level", "conversation_model_not_confidential"),
    ],
)
def test_closed_by_message_hour_or_change(world: World, change: str, code: str) -> None:
    fake, owner, member, server, tool, confirmation, thread_id, _ = paused(world)
    server_path = f"{SERVERS}/{server['id']}"
    if change == "message":
        events(member.post(STREAM, json={"message": "New message", "thread_id": thread_id}))
    elif change == "hour":
        world.clock.advance(hours=1, seconds=1)
    elif change == "changed":
        fake.pages = [[{**CREATE, "description": "Changed externally"}]]
        assert owner.post(f"{server_path}/refresh").status_code == 200
    elif change == "level":
        assert owner.patch(server_path, json={"level": "confidential"}).status_code == 200
    else:
        assert (
            owner.put(
                f"{server_path}/tools/{tool['name']}",
                json={
                    "open": change != "closed",
                    "kind": "read" if change == "kind" else "action",
                    "fingerprint": tool["fingerprint"],
                },
            ).status_code
            == 200
        )
    denied = member.post(path(confirmation), json={"decision": "approve"})
    assert denied.status_code == 409 and denied.json()["code"] == code, denied.text
    assert not sent(fake)


def test_server_removed_while_pending(world: World) -> None:
    fake, owner, member, server, _, confirmation, _, _ = paused(world)
    assert owner.delete(f"{SERVERS}/{server['id']}").status_code == 204
    denied = member.post(path(confirmation), json={"decision": "approve"})
    assert denied.status_code == 409 and denied.json()["code"] == "confirmation_withdrawn"
    assert not sent(fake)


def test_spending_refusal_does_not_consume_confirmation(world: World) -> None:
    fake, _, member, _, _, confirmation, _, _ = paused(world)
    world.execute(
        world.acme,
        "UPDATE organizations SET organization_limit_micros = 1 WHERE id = %s",
        world.acme,
    )
    denied = member.post(path(confirmation), json={"decision": "approve"})
    assert denied.status_code == 409 and denied.json()["code"] == "spending_limit_reached"
    assert status(world, confirmation) == "pending" and not sent(fake)


async def test_consume_guard(world: World, request_db_factory: RequestDbFactory) -> None:
    from uuid import UUID

    from app.services.tool_confirmations import consume

    _, _, _, _, _, confirmation, _, _ = paused(world)
    confirmation_id = UUID(confirmation["confirmation_id"])
    async with request_db_factory() as db:
        await db.set_user(world.carole.id, world.carole.email)
        await db.set_organization(world.acme)
        assert await consume(db, confirmation_id, "approved", world.clock.now())
        assert not await consume(db, confirmation_id, "refused", world.clock.now())
    assert status(world, confirmation) == "approved"
