"""Cost of a model call: what is reserved before it, what it really cost, and whether its output is
usable (spec 012, FR-11, AC-8; plan « Coût maximal »)."""

import dataclasses
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG, ModelEntry, get_chat_model
from app.core.llm.catalog import ModelCost
from app.core.llm.costs import (
    bounded,
    input_bytes,
    output_problem,
    reserved_micros,
    spent_micros,
)
from tests.fakes.catalog import TEST_CATALOG, TEST_KEYS
from tests.fakes.provider_server import FakeProviderServer

GEMINI = TEST_CATALOG.require("google_genai:gemini-test")
CLAUDE = TEST_CATALOG.require("anthropic:claude-opus-5-5")
OUTPUT = 16_000


def _usage(input_tokens: int, output_tokens: int) -> dict[str, int]:
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }


@pytest.mark.parametrize(
    "entry", [e for e in PLATFORM_CATALOG.entries if not e.retired], ids=lambda e: e.id
)
def test_bounded_entry_caps_output_and_attempts(entry: ModelEntry) -> None:
    """One attempt in all: 1 for Google, whose client counts the total and documents 0 as « the
    default »; no retry for the others. Nothing else of the entry changes."""
    capped = bounded(entry, OUTPUT)
    assert capped.max_output_tokens == min(entry.max_output_tokens, OUTPUT)
    assert capped.max_retries == (1 if entry.provider == "google_genai" else 0)
    changed = {"max_output_tokens": entry.max_output_tokens, "max_retries": entry.max_retries}
    assert dataclasses.replace(capped, **changed) == entry  # type: ignore[arg-type]
    assert bounded(entry, 10**9).max_output_tokens == entry.max_output_tokens  # never raised


@pytest.mark.parametrize("entry", [GEMINI, CLAUDE], ids=lambda e: e.id)
@pytest.mark.parametrize("text", ["", "contrat", "é" * 500, "契約" * 700, "🧾" * 300 + "\ud800"])
def test_reservation_covers_multibyte_input_and_reasoning(entry: ModelEntry, text: str) -> None:
    """A token covers at least one byte: the bytes of every message, plus a margin, bound the
    input; the whole capped output is reserved, since the reasoning is billed as output."""
    capped = bounded(entry, OUTPUT)
    messages = [SystemMessage("Règles"), HumanMessage(text)]
    size = input_bytes(messages)
    assert size == len("Règles".encode()) + len(text.encode("utf-8", "surrogatepass"))
    assert entry.cost is not None
    price_in, price_out = entry.cost.input_usd_per_mtok, entry.cost.output_usd_per_mtok
    reserved = reserved_micros(capped, size)
    assert reserved == (size + 2_000) * price_in + OUTPUT * price_out

    # The worst answer the provider may bill: one token per byte, and nothing but reasoning.
    worst = spent_micros(capped, _usage(size + 2_000, OUTPUT))
    assert worst is not None and worst <= reserved
    # What was used is not known: the caller keeps its whole reservation.
    for unknown in (None, {}, _usage(0, 0), {"input_tokens": 10, "output_tokens": None}):
        assert spent_micros(capped, unknown) is None


def test_amounts_are_whole_and_rounded_up() -> None:
    cheap = dataclasses.replace(
        bounded(GEMINI, 1), cost=ModelCost(input_usd_per_mtok=0.1, output_usd_per_mtok=0.4)
    )
    assert reserved_micros(cheap, 1) == 201  # 200.1 + 0.4 = 200.5
    assert spent_micros(cheap, _usage(1, 1)) == 1  # 0.5
    assert spent_micros(cheap, _usage(6, 1)) == 1  # exactly 1, in decimal (not 1.0000000000000002)
    for unpriced in ("openai:gpt-test", "ollama:local-test"):
        with pytest.raises(ValueError, match="no known price"):
            reserved_micros(TEST_CATALOG.require(unpriced), 1)


# How each installed client reports an output stopped by its maximum (`response_metadata`).
CUT = {
    "google_genai": {"finish_reason": "MAX_TOKENS", "normalized_finish_reason": "length"},
    "anthropic": {"stop_reason": "max_tokens", "normalized_finish_reason": "length"},
    "openai": {"finish_reason": "length", "normalized_finish_reason": "length"},
}
DONE = {
    "google_genai": {"finish_reason": "STOP", "normalized_finish_reason": "stop"},
    "anthropic": {"stop_reason": "end_turn", "normalized_finish_reason": "stop"},
    "openai": {"finish_reason": "stop", "normalized_finish_reason": "stop"},
}


@pytest.mark.parametrize("provider", list(CUT))
def test_cut_or_empty_output_is_detected(provider: str) -> None:
    def answer(content: Any, metadata: dict[str, str], **fields: Any) -> AIMessage:
        return AIMessage(content=content, response_metadata=metadata, **fields)

    call = {"name": "propose", "args": {"numbers": ["d1"]}, "id": "c1"}
    cut, done = CUT[provider], DONE[provider]
    raw = {k: v for k, v in cut.items() if k != "normalized_finish_reason"}
    assert output_problem(answer("Préavis : trois mois [a1b2c3d4]", done)) is None
    assert output_problem(answer("", done, tool_calls=[call])) is None
    assert output_problem(answer("Préavis : tro", cut)) == "cut"
    assert output_problem(answer("Préavis : tro", raw)) == "cut"
    assert output_problem(answer("", cut, tool_calls=[call])) == "cut"  # its arguments may miss
    assert output_problem(answer("", cut)) == "empty"
    assert output_problem(answer(" \n", done)) == "empty"
    # Reasoning is not an answer.
    assert output_problem(answer([{"type": "thinking", "thinking": "Hmm"}], cut)) == "empty"


async def test_gemini_reasoning_that_uses_all_the_output_is_empty_and_billed() -> None:
    """The real Google client: `MAX_TOKENS`, no text, 16 000 tokens of reasoning. The answer is
    empty, and the reasoning is in the usage, so in the cost."""
    body = (
        'data: {"candidates": [{"content": {"role": "model"}, "finishReason": "MAX_TOKENS"}], '
        '"usageMetadata": {"promptTokenCount": 1200, "thoughtsTokenCount": 16000, '
        '"totalTokenCount": 17200}, "modelVersion": "gemini-test"}\r\n\r\n'
    )
    entry = bounded(GEMINI, OUTPUT)
    with FakeProviderServer(200, body, content_type="text/event-stream") as server:
        settings = Settings(_env_file=None, **TEST_KEYS, google_base_url=server.base_url)
        message = await get_chat_model(entry, settings).ainvoke("Relève le préavis.")
    assert output_problem(message) == "empty"
    assert spent_micros(entry, message.usage_metadata) == 1_200 * 1 + 16_000 * 2
