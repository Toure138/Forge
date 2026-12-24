"""What `assistant` adds to a conversation (spec 013, T012; plan « Enveloppe d'ouverture »): its
instructions and its tools, written by deepagents, fit in the room set aside for them."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from langchain_core.messages import AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGenerationChunk

from app.agents.assistant.graph import INSTRUCTIONS_BYTES
from app.agents.registry import AgentRegistry
from app.core.llm import get_chat_model, input_bytes
from tests.conftest import settings_for_tests
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.spending import FakeAccount


@pytest.mark.parametrize(
    "model_id", ["google_genai:gemini-test", "anthropic:claude-opus-5-5", "openai:gpt-test"]
)
async def test_instructions_and_tools_fit_in_the_opening(
    model_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first call, with the tools in the form that the real client of each provider gives them:
    without the message, its size is under `INSTRUCTIONS_BYTES`. Nothing is sent."""
    sizes: list[int] = []

    async def answer(
        self: Any, messages: Any, *args: Any, **kwargs: Any
    ) -> AsyncIterator[ChatGenerationChunk]:
        assert kwargs["tools"]
        sizes.append(input_bytes(messages, kwargs["tools"]))
        yield ChatGenerationChunk(message=AIMessageChunk("Trois mois."))

    entry = TEST_CATALOG.require(model_id)
    client = get_chat_model(entry, settings_for_tests())
    monkeypatch.setattr(type(client), "_astream", answer)
    registry = AgentRegistry(lambda _entry: client)
    asked = HumanMessage("Quel est le préavis ?")
    await registry.get("assistant", entry, FakeAccount()).ainvoke({"messages": [asked]})
    (size,) = sizes
    assert 1_000 < size - input_bytes([asked]) <= INSTRUCTIONS_BYTES
