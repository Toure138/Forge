"""Deleting a conversation removes its stored messages from every readable table."""

from uuid import uuid4

from tests.agents.test_external_calls import sent
from tests.api.test_conversation_reading import seed_rag
from tests.api.test_tool_confirmations import path, paused, status
from tests.api.test_tool_server_conversations import STREAM, events, metadata
from tests.conftest import read_every_context
from tests.db.conftest import insert, org_row, set_context


def _rows(world):
    context = (world.carole.id, world.carole.email, world.acme)
    return read_every_context([context])


def test_delete_removes_question_answer_and_references(world):
    marker = "UNIQUE_CONVERSATION_SECRET_81473"
    thread = seed_rag(world, 1, answer_text=marker)
    before = _rows(world)
    assert marker in str(before)
    client = world.client_as(world.carole, world.acme)
    assert client.delete(f"/api/conversations/{thread}").status_code == 204
    after = _rows(world)
    serialized = str(after)
    assert marker not in serialized
    assert marker.encode().hex() not in serialized
    assert str(thread) not in serialized


def test_delete_removes_assistant_checkpoint_memory(world):
    marker = "ASSISTANT_CHECKPOINT_SECRET_73825"
    client = world.client_as(world.carole, world.acme, replies=[marker])
    thread = metadata(events(client.post(STREAM, json={"message": "Checkpoint question"})))[
        "thread_id"
    ]
    before = str(_rows(world))
    assert marker in before or marker.encode().hex() in before
    assert client.delete(f"/api/conversations/{thread}").status_code == 204
    after = str(_rows(world))
    assert marker not in after
    assert marker.encode().hex() not in after
    assert thread not in after


def test_delete_removes_pending_analysis(world):
    marker = "PENDING_ANALYSIS_SECRET_60147"
    person = world.carole
    conversation = org_row(
        "conversations",
        world.acme,
        person.id,
        agent_name="analyst",
        created_at=world.now,
        last_message_at=world.now,
    )
    analysis = org_row(
        "analyses",
        world.acme,
        person.id,
        conversation_id=conversation["id"],
        request=marker,
        status="pending",
        created_at=world.now,
    )
    set_context(world.conn, org=world.acme, user=person.id)
    insert(world.conn, "conversations", conversation)
    insert(world.conn, "analyses", analysis)
    world.conn.commit()
    assert marker in str(_rows(world))
    client = world.client_as(person, world.acme)
    assert client.delete(f"/api/conversations/{conversation['id']}").status_code == 204
    after = str(_rows(world))
    assert marker not in after
    assert str(analysis["id"]) not in after
    assert str(conversation["id"]) not in after
    assert (
        client.post(
            f"/api/analyses/{analysis['id']}/approve", json={"document_ids": [str(uuid4())]}
        ).status_code
        == 404
    )


def test_delete_removes_configured_agent_messages(world):
    base = world.kb(
        "Contract base", world.acme, members={world.alice: "owner", world.carole: "reader"}
    )
    agent = world.agent(world.alice, [base], shared_with=[world.carole])
    marker = "CONFIGURED_SECRET_82496"
    thread = seed_rag(
        world,
        1,
        agent_name="configured",
        configured_agent_id=agent.id,
        answer_text=marker,
    )
    assert marker in str(_rows(world))
    client = world.client_as(world.carole, world.acme)
    assert client.delete(f"/api/conversations/{thread}").status_code == 204
    after = str(_rows(world))
    assert marker not in after
    assert str(thread) not in after


def test_delete_removes_pending_mcp_confirmation(world):
    fake, _, member, _, _, confirmation, thread, _ = paused(world)
    assert status(world, confirmation) == "pending"
    recorded = world.audit(world.acme)
    assert any(event["action"] == "agent.run" for event in recorded)
    assert member.delete(f"/api/conversations/{thread}").status_code == 204
    assert world.audit(world.acme) == recorded
    reply = member.post(path(confirmation), json={"decision": "approve"})
    assert reply.status_code == 404
    assert not sent(fake)
    after = str(_rows(world))
    assert str(confirmation["confirmation_id"]) not in after
