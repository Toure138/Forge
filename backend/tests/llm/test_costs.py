"""Cost of a model call: what is reserved before it, what it really cost, and whether its output is
usable (spec 012, FR-11, AC-8; plan « Coût maximal »; spec 013, FR-7, FR-13)."""

import dataclasses
import json
import math
from typing import Any

import pytest
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import tool

from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG, ModelEntry, get_chat_model
from app.core.llm.catalog import ModelCost
from app.core.llm.costs import (
    INPUT_MARGIN_TOKENS,
    bounded,
    input_bytes,
    output_problem,
    refused_unbilled,
    reserved_micros,
    spent_micros,
    stopped_by_maximum,
)
from tests.fakes.catalog import TEST_CATALOG, TEST_KEYS
from tests.fakes.provider_server import FakeProviderServer

GEMINI = TEST_CATALOG.require("google_genai:gemini-test")
CLAUDE = TEST_CATALOG.require("anthropic:claude-opus-5-5")
GPT = TEST_CATALOG.require("openai:gpt-test")
OUTPUT = 16_000


def _client(entry: ModelEntry, server: FakeProviderServer) -> Any:
    """The real client of `entry`, one request per call, on the fake server."""
    url = server.base_url
    settings = Settings(
        _env_file=None,
        **TEST_KEYS,
        anthropic_base_url=url,
        google_base_url=url,
        openai_base_url=url,
    )
    return get_chat_model(bounded(entry, OUTPUT), settings)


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


@tool
def propose(numbers: list[str], reason: str) -> str:
    """Propose les documents à lire, déjà numérotés dans la liste."""
    return ""


# A conversation of `assistant`: long arguments, their result, and fields added by a client. The
# margin alone could not hide one of them.
LONG = "契約é" * 1_000
CONVERSATION: list[BaseMessage] = [
    SystemMessage("Règles"),
    HumanMessage("Lis les contrats 🧾"),
    AIMessage(
        "Je cherche",
        tool_calls=[{"name": "propose", "args": {"numbers": ["d1"], "reason": LONG}, "id": "c1"}],
    ),
    ToolMessage(LONG, tool_call_id="c1", name="propose"),
    HumanMessage("Continue"),
]


@pytest.mark.parametrize("entry", [GEMINI, CLAUDE, GPT], ids=lambda e: e.provider)
def test_reservation_covers_tools_and_long_prompts(entry: ModelEntry) -> None:
    """FR-7, plan « Coût maximal d'un appel » (R8): the size of a call covers all that the real
    client sends (messages, tool calls, results, tools), in the format of the provider. One size
    whatever the form of the tools: given as they are, or already put in the provider's form."""
    with FakeProviderServer() as server:
        asked = _client(entry, server).bind_tools([propose])
        with pytest.raises(Exception, match="fake provider server"):
            asked.invoke(CONVERSATION)
        (request,) = server.requests
    size = input_bytes(CONVERSATION, [propose])
    assert size == input_bytes(CONVERSATION, asked.kwargs["tools"])
    keys = ("system", "systemInstruction", "messages", "contents", "tools")
    sent = {key: request.json[key] for key in keys if key in request.json}
    assert len(sent) >= 2
    bytes_sent = len(json.dumps(sent, ensure_ascii=False, separators=(",", ":")).encode())
    assert bytes_sent <= size + INPUT_MARGIN_TOKENS

    # Each part counts by itself: the arguments, the result, the fields a client added.
    long = len(LONG.encode())
    assert size - input_bytes(CONVERSATION) > 150
    assert size > 2 * long
    signed = AIMessage("Je cherche", additional_kwargs={"signature": LONG})
    assert input_bytes([signed]) - input_bytes([AIMessage("Je cherche")]) >= long


HAIKU = PLATFORM_CATALOG.require("anthropic:claude-haiku-5-5")
GPT_5_5 = PLATFORM_CATALOG.require("openai:gpt-5.5")


@pytest.mark.parametrize(
    ("entry", "threshold", "below", "above"),
    [
        (HAIKU, 100_000, (0.10, 0.50), (0.50, 2.50)),
        (GPT_5_5, 272_000, (5.0, 30.0), (10.0, 45.0)),
    ],
    ids=["claude-haiku-5-5", "gpt-5.5"],
)
def test_long_prompt_costs_its_own_price(
    entry: ModelEntry, threshold: int, below: tuple[float, float], above: tuple[float, float]
) -> None:
    """Plan « Suppléments »: beyond the threshold, the whole call has another price: from the
    bytes for the reservation, from the declared tokens for the real cost."""
    capped = bounded(entry, OUTPUT)

    def cost(price: tuple[float, float], read: int, written: int) -> int:
        return math.ceil(round(read * price[0] + written * price[1], 6))

    at = threshold - INPUT_MARGIN_TOKENS
    assert reserved_micros(capped, at) == cost(below, threshold, OUTPUT)
    assert reserved_micros(capped, at + 1) == cost(above, threshold + 1, OUTPUT)
    assert spent_micros(capped, _usage(threshold, 100)) == cost(below, threshold, 100)
    assert spent_micros(capped, _usage(threshold + 1, 100)) == cost(above, threshold + 1, 100)
    for size in (at - 1, at, at + 1, threshold, 2 * threshold):
        worst = spent_micros(capped, _usage(size + INPUT_MARGIN_TOKENS, OUTPUT))
        assert worst is not None and worst <= reserved_micros(capped, size), size


# A stream that began (HTTP 200), then broke off with the error of a refusal.
BROKEN_OFF = {
    "google_genai": (
        'data: {"candidates": [{"content": {"role": "model", "parts": [{"text": "Trois"}]}}]}\n\n'
        'data: {"error": {"code": 429, "message": "fake", "status": "RESOURCE_EXHAUSTED"}}\n\n'
    ),
    "anthropic": (
        'event: message_start\ndata: {"type": "message_start", "message": {"id": "m", "type": '
        '"message", "role": "assistant", "content": [], "model": "claude", "stop_reason": null, '
        '"stop_sequence": null, "usage": {"input_tokens": 9, "output_tokens": 1}}}\n\n'
        'event: error\ndata: {"type": "error", "error": {"type": "rate_limit_error", '
        '"message": "fake"}}\n\n'
    ),
    "openai": (
        'data: {"id": "c", "object": "chat.completion.chunk", "created": 1, "model": "gpt", '
        '"choices": [{"index": 0, "delta": {"role": "assistant", "content": "Trois"}}]}\n\n'
        'data: {"error": {"code": 429, "message": "fake", "type": "rate_limit"}}\n\n'
    ),
}


@pytest.mark.parametrize("entry", [GEMINI, CLAUDE, GPT], ids=lambda e: e.provider)
async def test_refused_call_is_not_billed(entry: ModelEntry) -> None:
    """FR-7, decision P2: a request refused with any HTTP 4xx costs nothing, for every provider;
    with a 5xx, for Google only, which documents it. An answer that began is billed, even when it
    breaks off with the error of a refusal; so is a failure without any HTTP answer."""
    with FakeProviderServer() as server:
        model = _client(entry, server)

        async def failure() -> BaseException:
            with pytest.raises(Exception) as raised:
                await model.ainvoke("Relève le préavis.")
            return raised.value

        for status in (400, 401, 403, 404, 429, 500, 503):
            server.respond(status, {"error": {"code": status, "message": "fake", "status": "FAKE"}})
            expected = status < 500 or entry.provider == "google_genai"
            assert refused_unbilled(entry, await failure()) is expected, status
        server.respond(200, BROKEN_OFF[entry.provider], "text/event-stream")
        assert refused_unbilled(entry, await failure()) is False
    assert refused_unbilled(entry, ConnectionError("fake")) is False


def test_amounts_are_whole_and_rounded_up() -> None:
    cheap = dataclasses.replace(
        bounded(GEMINI, 1), cost=ModelCost(input_usd_per_mtok=0.1, output_usd_per_mtok=0.4)
    )
    assert reserved_micros(cheap, 1) == 201  # 200.1 + 0.4 = 200.5
    assert spent_micros(cheap, _usage(1, 1)) == 1  # 0.5
    assert spent_micros(cheap, _usage(6, 1)) == 1  # exactly 1, in decimal (not 1.0000000000000002)
    for unpriced in ("openai:gpt-unpriced-test", "ollama:local-test"):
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


@pytest.mark.parametrize("provider", list(CUT))
def test_output_cut_by_the_maximum_is_told_even_when_empty(provider: str) -> None:
    """FR-13, R7: when the reasoning used the whole output, the answer is empty for
    `output_problem`, and it was still stopped by its maximum."""
    for content in ("Préavis : tro", "", [{"type": "thinking", "thinking": "Hmm"}]):
        stopped = AIMessage(content=content, response_metadata=CUT[provider])
        assert stopped_by_maximum(stopped) is True
        assert stopped_by_maximum(AIMessage(content, response_metadata=DONE[provider])) is False
    assert stopped_by_maximum(AIMessage("Trois mois")) is False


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


def test_an_image_counts_for_a_fixed_number_of_tokens() -> None:
    """Spec 048, FR-9: the bytes of an image are not tokens; elsewhere, everything still counts."""

    def said(size: int) -> list[Any]:
        image = {"type": "image", "base64": "A" * size, "mime_type": "image/jpeg"}
        return [{"type": "text", "text": "Lis."}, image]

    small, large = (input_bytes([HumanMessage(said(size))]) for size in (10, 1_000_000))
    assert small == large
    assert 10_000 < small < 10_100
    assert input_bytes([ToolMessage(said(50_000), tool_call_id="c1")]) > 50_000
