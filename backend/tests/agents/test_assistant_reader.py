from uuid import UUID

from app.agents.checkpoints import conversation_checkpointer, kept_messages
from app.services.conversation_reading import assistant_turns
from app.services.conversations import checkpoint_key
from tests.agents.test_external_calls import call, response
from tests.api.test_tool_server_admin import INPUT, browser
from tests.api.test_tool_server_choices import opened
from tests.api.test_tool_server_conversations import STREAM, events, metadata
from tests.fakes.mcp_server import FakeMcpServer
from tests.fakes.models import fake_models


def test_reader_reconstructs_real_assistant_state(world) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    server = opened(owner, INPUT)
    models = fake_models(
        response(call("search", "read", {"q": "PRIVATE_PARAM"})), "Found", "Next answer"
    )
    member = browser(world, world.carole, fake, models=models)
    thread = metadata(
        events(
            member.post(STREAM, json={"message": "First question", "tool_server_id": server["id"]})
        )
    )["thread_id"]
    events(member.post(STREAM, json={"message": "Second question", "thread_id": thread}))
    registry = member.app.state.registry
    before_calls = list(models.calls)
    before_built = list(models.built)

    async def read():
        graph = registry.reader("assistant")
        key = checkpoint_key(world.acme, world.carole.id, UUID(thread))
        async with conversation_checkpointer(
            member.app.state.settings, world.acme, world.carole.id
        ) as saver:
            return await kept_messages(
                graph.copy(update={"checkpointer": saver}), {"configurable": {"thread_id": key}}
            )

    assert member.portal is not None
    messages = member.portal.call(read)
    turns = assistant_turns(messages)
    assert [turn.question for turn in turns] == ["First question", "Second question"]
    assert [turn.answer.text for turn in turns] == ["Found", "Next answer"]
    assert "PRIVATE_PARAM" not in repr(turns)
    assert models.calls == before_calls
    assert models.built == before_built
