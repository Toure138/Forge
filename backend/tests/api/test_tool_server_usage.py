"""MCP calls' closed usage and settled spending (spec 024 T017)."""

from tests.api.test_tool_confirmations import ARGS, path, paused
from tests.api.test_tool_server_conversations import events
from tests.db.conftest import set_context
from tests.factories import World


def reservations(world: World):
    set_context(world.conn, org=world.acme, user=world.carole.id)
    rows = world.conn.execute(
        "SELECT id, amount_micros, spent_micros, settled_at FROM spending_reservations ORDER BY id"
    ).fetchall()
    world.conn.commit()
    assert rows and all(
        spent is not None and 0 <= spent <= amount and settled is not None
        for _, amount, spent, settled in rows
    )
    return rows


def test_outcomes_and_reserves(world: World) -> None:
    fake, _, member, server, _, confirmation, _, _ = paused(world)
    waiting = world.audit(world.acme)[-1]["details"]
    assert waiting["result"] == "awaiting_confirmation"
    assert waiting["tool_server_id"] == server["id"] and waiting["tool_calls"] == 1
    assert (
        waiting["tool_1_name"] == "create"
        and waiting["tool_1_kind"] == "action"
        and waiting["tool_1_outcome"] == "awaiting_confirmation"
    )
    first = reservations(world)
    fake.tool_result = {"content": [{"type": "text", "text": "x" * 25000}]}
    events(member.post(path(confirmation), json={"decision": "approve"}))
    finished = world.audit(world.acme)[-1]["details"]
    assert finished["mode"] == "confirmation" and finished["result"] == "completed"
    assert finished["tool_1_outcome"] == "truncated"
    second = reservations(world)
    assert {row[0] for row in first} < {row[0] for row in second}
    assert ARGS["text"] not in str(world.audit(world.acme)) and "x" * 100 not in str(
        world.audit(world.acme)
    )
    _, _, member, _, _, expired, _, _ = paused(world)
    world.clock.advance(hours=1, seconds=1)
    assert member.post(path(expired), json={"decision": "approve"}).status_code == 409
    denied = world.audit(world.acme)[-1]
    assert denied["outcome"] == "denied" and denied["details"]["tool_1_outcome"] == "expired"
