"""Deleting a conversation removes its stored messages from every readable table."""

from tests.api.test_conversation_reading import seed_rag
from tests.api.test_tool_server_conversations import STREAM, events, metadata
from tests.conftest import read_every_context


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
