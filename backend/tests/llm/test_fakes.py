"""Test catalog and per-entry fake models (spec 003, T006; plan P13, FR-34)."""

import asyncio

import pytest
from langchain_core.exceptions import ModelConnectionError
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage
from langchain_core.runnables import Runnable, RunnableBinding
from langchain_core.tools import tool

from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG, Catalog, model_status
from tests.fakes.catalog import TEST_CATALOG, TEST_CATALOG_V2, TEST_KEYS, retired
from tests.fakes.models import FakeModels, fake_models

QUESTION = [HumanMessage("Bonjour")]


def _settings() -> Settings:
    return Settings(_env_file=None, **TEST_KEYS, ollama_base_url="http://127.0.0.1:11434")


def test_test_catalog_covers_providers_states_and_capabilities() -> None:
    entries = TEST_CATALOG.entries
    assert isinstance(TEST_CATALOG, Catalog)
    assert {e.provider for e in entries} == {"anthropic", "google_genai", "openai", "ollama"}
    # The real platform default entry, unchanged (non-regression of specs 000 and 001).
    assert TEST_CATALOG.require("anthropic:claude-opus-5-5") == PLATFORM_CATALOG.require(
        "anthropic:claude-opus-5-5"
    )
    assert [e.id for e in entries if e.retired] == ["anthropic:claude-retired-test"]
    no_tools = [e for e in entries if "tools" not in e.capabilities]
    assert [e.id for e in no_tools] == ["ollama:local-notools"]
    assert no_tools[0].provider == "ollama" and no_tools[0].pricing == "platform"
    # The three pricing cases (FR-1 amended, review M1).
    assert {e.pricing for e in entries} == {"per_token", "unconfirmed", "platform"}
    unpriced = [e.id for e in entries if e.pricing == "unconfirmed"]
    assert unpriced == ["openai:gpt-unpriced-test"]
    assert TEST_CATALOG.require("ollama:local-test").capabilities >= {"tools"}
    statuses = {model_status(e, _settings()) for e in entries}
    assert statuses == {"available", "retired"}
    assert model_status(
        TEST_CATALOG.require("google_genai:gemini-test"), Settings(_env_file=None)
    ) == ("provider_not_configured")


def test_test_keys_are_recognizable_canaries() -> None:
    assert set(TEST_KEYS) == {"anthropic_api_key", "google_api_key", "openai_api_key"}
    for name, key in TEST_KEYS.items():
        assert key.startswith(f"canary-{name.removesuffix('_api_key')}-"), key
    assert len(set(TEST_KEYS.values())) == len(TEST_KEYS)


def test_catalog_v2_adds_one_gemini_model() -> None:
    v1, v2 = TEST_CATALOG.ids, TEST_CATALOG_V2.ids
    assert v2[: len(v1)] == v1
    added = [TEST_CATALOG_V2.require(model_id) for model_id in v2[len(v1) :]]
    assert [e.id for e in added] == ["google_genai:gemini-test-2"]
    assert added[0].provider == "google_genai" and not added[0].retired


def test_retired_helper_returns_new_catalog() -> None:
    changed = retired(TEST_CATALOG, "google_genai:gemini-test")
    assert changed is not TEST_CATALOG
    assert changed.ids == TEST_CATALOG.ids
    assert changed.require("google_genai:gemini-test").retired
    assert not TEST_CATALOG.require("google_genai:gemini-test").retired  # original untouched
    with pytest.raises(RuntimeError):
        retired(TEST_CATALOG, "google_genai:unknown")


def test_fake_models_give_each_entry_its_own_model() -> None:
    models = FakeModels(
        default=["default answer"],
        by_model={"google_genai:gemini-test": ["gemini answer"]},
    )
    claude = models(TEST_CATALOG.require("anthropic:claude-opus-5-5"))
    gemini = models(TEST_CATALOG.require("google_genai:gemini-test"))
    openai = models(TEST_CATALOG.require("openai:gpt-test"))
    assert claude is not gemini and claude is not openai
    assert gemini.invoke(QUESTION).content == "gemini answer"
    # Each entry has its own copy of the default replies.
    assert claude.invoke(QUESTION).content == "default answer"
    assert openai.invoke(QUESTION).content == "default answer"
    assert models.built == [
        "anthropic:claude-opus-5-5",
        "google_genai:gemini-test",
        "openai:gpt-test",
    ]


def test_calls_record_model_id_per_model_turn() -> None:
    models = fake_models("one", "two")
    claude = models(TEST_CATALOG.require("anthropic:claude-opus-5-5"))
    gemini = models(TEST_CATALOG.require("google_genai:gemini-test"))
    assert models.calls == []
    claude.invoke(QUESTION)
    asyncio.run(gemini.ainvoke(QUESTION))
    chunks = list(claude.stream(QUESTION))  # a streamed turn counts once
    assert "".join(str(c.content) for c in chunks) == "two"
    assert models.calls == [
        "anthropic:claude-opus-5-5",
        "google_genai:gemini-test",
        "anthropic:claude-opus-5-5",
    ]


def test_by_model_exception_is_raised() -> None:
    error = ModelConnectionError("canary-provider-text")
    models = FakeModels(default=["ok"], by_model={"google_genai:gemini-test": error})
    gemini = models(TEST_CATALOG.require("google_genai:gemini-test"))
    with pytest.raises(ModelConnectionError) as raised:
        gemini.invoke(QUESTION)
    assert raised.value is error
    with pytest.raises(ModelConnectionError):
        list(gemini.stream(QUESTION))
    assert models.calls == ["google_genai:gemini-test", "google_genai:gemini-test"]
    assert models(TEST_CATALOG.require("openai:gpt-test")).invoke(QUESTION).content == "ok"


def test_unscripted_call_fails() -> None:
    """No scripted reply left: the call fails (as with `fake_model()` today), with a clear
    message naming the model."""
    model = fake_models()(TEST_CATALOG.require("openai:gpt-test"))
    with pytest.raises(Exception, match="openai:gpt-test"):
        model.invoke(QUESTION)


def test_fake_models_bind_tools() -> None:
    @tool
    def ping() -> str:
        """Answer pong."""
        return "pong"

    call = AIMessage(content="", tool_calls=[{"name": "ping", "args": {}, "id": "c1"}])
    models = fake_models(call)
    bound = models(TEST_CATALOG.require("ollama:local-test")).bind_tools([ping])
    result = bound.invoke(QUESTION)
    assert isinstance(result, AIMessage) and result.tool_calls[0]["name"] == "ping"
    assert models.calls == ["ollama:local-test"]


def test_computed_replies_see_the_messages_and_declare_their_usage() -> None:
    """Spec 012: a model that never stops asking, whose cost can be counted."""

    def ask_again(messages: list[BaseMessage]) -> AIMessage:
        return AIMessage(content=f"encore après « {messages[-1].text} »")

    models = FakeModels(
        default=ask_again,
        by_model={"openai:gpt-test": ["une", "deux"]},
        usage=lambda messages: (len(messages[-1].text), 16_000),
    )
    entry = TEST_CATALOG.require("google_genai:gemini-test")
    gemini = models(entry)
    for question in ("Bonjour", "Et ensuite ?", "Et ensuite ?"):  # never out of replies
        answer = gemini.invoke([HumanMessage(question)])
        assert answer.text == f"encore après « {question} »"
        assert answer.usage_metadata == {
            "input_tokens": len(question),
            "output_tokens": 16_000,
            "total_tokens": len(question) + 16_000,
        }
    # Scripted replies too; a usage given by the reply itself is kept.
    assert models(TEST_CATALOG.require("openai:gpt-test")).invoke(QUESTION).usage_metadata
    own = AIMessage(
        content="x", usage_metadata={"input_tokens": 1, "output_tokens": 2, "total_tokens": 3}
    )
    kept = FakeModels(default=[own], usage=(7, 7))(entry).invoke(QUESTION)
    assert kept.usage_metadata == own.usage_metadata
    assert FakeModels(default=["x"])(entry).invoke(QUESTION).usage_metadata is None
    # The whole entry each model was built from: its cap and its attempts.
    assert [e.id for e in models.entries] == models.built
    assert models.entries[0] is entry


async def test_streamed_reply_keeps_tools_and_usage() -> None:
    """Spec 013: a streamed reply is the reply, its tool calls and its usage included, whether the
    script or `usage` declares it; without any, nothing is declared. The model asked for tools is
    a binding that keeps them, as with the real clients: their size can be measured."""

    @tool
    def ping(host: str) -> str:
        """Answer pong."""
        return "pong"

    call = {"name": "ping", "args": {"host": "é, è"}, "id": "c1", "type": "tool_call"}
    script = AIMessage(content="Je teste la ligne", tool_calls=[call])
    cut = AIMessage(content="", response_metadata={"finish_reason": "MAX_TOKENS"})
    entry = TEST_CATALOG.require("google_genai:gemini-test")
    bound = FakeModels(default=[script, cut], usage=(7, 5))(entry).bind_tools(
        [ping], tool_choice=None
    )
    assert isinstance(bound, RunnableBinding)
    assert [t["function"]["name"] for t in bound.kwargs["tools"]] == ["ping"]

    async def streamed(model: Runnable[LanguageModelInput, AIMessage]) -> AIMessageChunk:
        chunks = [chunk async for chunk in model.astream(QUESTION)]
        whole = chunks[0]
        for chunk in chunks[1:]:
            whole = whole + chunk
        assert isinstance(whole, AIMessageChunk)
        return whole

    answer = await streamed(bound)
    assert (answer.text, answer.tool_calls) == (script.text, [call])
    assert answer.usage_metadata == {"input_tokens": 7, "output_tokens": 5, "total_tokens": 12}
    empty = await streamed(bound)
    assert (empty.text, empty.response_metadata["finish_reason"]) == ("", "MAX_TOKENS")

    silent = await streamed(FakeModels(default=[script])(entry))
    assert (silent.tool_calls, silent.usage_metadata) == ([call], None)
