"""Cost of one model call, in millionths of a dollar (spec 012, plan « Coût maximal »; spec 013,
plan « Coût maximal d'un appel »).

A price in dollars per million tokens is also a number of millionths of a dollar per token. Pure
functions of a catalog entry: whoever calls the model reserves `reserved_micros` before the call,
then replaces it by `spent_micros` once the usage is known. Amounts are whole and rounded up.

The bound holds only if a call is ONE request, whose output is capped: `bounded` gives the entry
to build such a model from. It relies on the usage and the maximum declared by the provider,
whose invoice is authoritative (plan, « Ce qui reste une hypothèse »).
"""

import dataclasses
import json
from collections.abc import Callable, Iterable, Mapping
from decimal import ROUND_CEILING, Decimal
from typing import Any, Final, Literal

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool

from app.core.llm.catalog import ModelCost, ModelEntry
from app.core.llm.errors import refusal_status

# Covers the structure around what `input_bytes` counts: roles, separators, names of the fields.
INPUT_MARGIN_TOKENS: Final = 2_000
# An image of 1 568 pixels a side at most, as Forge makes them (spec 048): above what any provider
# of the catalog counts for one. Its bytes are not text: they say nothing of its tokens.
IMAGE_TOKENS: Final = 10_000
# What Anthropic bills for an input that it keeps, five minutes or one hour (spec 038): compared
# with the others. Forge only asks for five minutes.
CACHE_WRITE_RATIO: Final = Decimal("1.25")
CACHE_WRITE_HOUR_RATIO: Final = Decimal(2)

# A tool, as given to `bind_tools` or already in the form of a provider.
Tool = dict[str, Any] | type | Callable[..., Any] | BaseTool
OutputProblem = Literal["empty", "cut"]

# What the clients report when the maximum stopped the output: `MAX_TOKENS` (Google), `max_tokens`
# (Anthropic), `length` (OpenAI, Ollama, and the normalized form of all of them); and the context
# window that is full (Anthropic).
_REASON_KEYS = ("normalized_finish_reason", "finish_reason", "stop_reason", "done_reason")
_CUT_REASONS = ("length", "max_tokens", "context_window_exceeded", "context_exceeded")


def bounded(entry: ModelEntry, output_tokens: int) -> ModelEntry:
    """A copy of `entry` for calls whose cost can be bounded: at most `output_tokens` of output,
    reasoning included, and a single attempt (at Google `max_retries` counts every attempt, and
    its client documents 0 as « the default »)."""
    return dataclasses.replace(
        entry,
        max_output_tokens=min(entry.max_output_tokens, output_tokens),
        max_retries=1 if entry.provider == "google_genai" else 0,
    )


def input_bytes(messages: Iterable[BaseMessage], tools: Iterable[Tool] = ()) -> int:
    """UTF-8 bytes of what a call sends: a token covers at least one of them. The only measure of
    a call (spec 013, R8). Whole messages: content, tool calls, the result a tool gave back and
    the fields a client added (signatures, for example); then the definition of the tools, the
    same whether they were already put in the form of a provider. A call that a client writes
    twice in a message is counted twice: too much, never too little."""
    return sum(map(_message_bytes, messages)) + sum(
        _bytes(convert_to_openai_tool(tool)) for tool in tools
    )


def _message_bytes(message: BaseMessage) -> int:
    around: list[Any] = [message.name, message.additional_kwargs]
    if isinstance(message, AIMessage):
        around += [message.tool_calls, message.invalid_tool_calls]
    if isinstance(message, ToolMessage):
        around.append(message.tool_call_id)
    images, content = 0, message.content
    if isinstance(message, HumanMessage) and isinstance(content, list):
        kept = [part for part in content if not _is_image(part)]
        images, content = len(content) - len(kept), kept
    return images * IMAGE_TOKENS + _bytes(content) + sum(_bytes(field) for field in around if field)


def _is_image(part: Any) -> bool:
    return isinstance(part, dict) and part.get("type") == "image" and "base64" in part


def _bytes(value: Any) -> int:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return len(text.encode("utf-8", "surrogatepass"))


def reserved_micros(entry: ModelEntry, size: int) -> int:
    """The most one call of `size` input bytes can cost, with the maximum output of `entry` (an
    entry given by `bounded`). All of its input may have to be written in the cache."""
    size += INPUT_MARGIN_TOKENS
    counted = size * CACHE_WRITE_RATIO if entry.cached else Decimal(size)
    return _micros(_price(entry), size, entry.max_output_tokens, counted)


def spent_micros(entry: ModelEntry, usage: Mapping[str, Any] | None) -> int | None:
    """The cost of a call from its `usage_metadata` (output: reasoning included). None when the
    provider did not say what it used: the whole reservation then stays counted."""
    if usage is None:
        return None
    read, written = usage.get("input_tokens"), usage.get("output_tokens")
    if not isinstance(read, int) or not isinstance(written, int) or read <= 0 or written < 0:
        return None
    return _micros(_price(entry), read, written, _counted(entry, read, usage))


def _counted(entry: ModelEntry, read: int, usage: Mapping[str, Any]) -> Decimal:
    """`read` input tokens, those of the cache at their price: as many tokens at the full one."""
    ratio, told = _price(entry).cache_read_ratio, usage.get("input_token_details") or {}
    if ratio is None:
        return Decimal(read)

    def of(name: str) -> int:
        value = told.get(name)
        return value if isinstance(value, int) and value > 0 else 0

    again, hour = of("cache_read"), of("ephemeral_1h_input_tokens")
    kept = of("cache_creation") + of("ephemeral_5m_input_tokens")
    if again + kept + hour > read:  # the parts do not agree with the whole
        return Decimal(read)
    return (
        (read - again - kept - hour)
        + again * Decimal(str(ratio))
        + kept * CACHE_WRITE_RATIO
        + hour * CACHE_WRITE_HOUR_RATIO
    )


def refused_unbilled(entry: ModelEntry, error: BaseException) -> bool:
    """Whether the provider refused the call without billing it: any HTTP 4xx, for all of them
    (spec 013, decision P2: documented by Google, assumed for Anthropic and OpenAI); HTTP 5xx for
    Google only, which documents it. Any doubt is billed."""
    status = refusal_status(error)
    if status is None:
        return False
    return status < 500 or entry.provider == "google_genai"


def output_problem(message: AIMessage) -> OutputProblem | None:
    """Why the output of a call cannot be used as it is: `empty` (neither text nor tool call, for
    example when the reasoning used the whole output), or `cut` by its maximum."""
    if not message.text.strip() and not message.tool_calls:
        return "empty"
    return "cut" if stopped_by_maximum(message) else None


def stopped_by_maximum(message: AIMessage) -> bool:
    """Whether its maximum stopped the output, even without any text: the reasoning may have used
    all of it (spec 013, FR-13)."""
    reasons = (message.response_metadata.get(key) for key in _REASON_KEYS)
    return any(
        isinstance(reason, str) and any(known in reason.lower() for known in _CUT_REASONS)
        for reason in reasons
    )


def told_its_end(metadata: Mapping[str, Any]) -> bool:
    """Whether the provider says, in the metadata of a message, why its output ended. A stream that
    stops without saying it was cut: the usage it told so far is not the whole one."""
    return any(bool(metadata.get(key)) for key in _REASON_KEYS)


def _price(entry: ModelEntry) -> ModelCost:
    if entry.cost is None:
        raise ValueError(f"Model {entry.id!r} has no known price: its cost cannot be bounded.")
    return entry.cost


def _micros(
    price: ModelCost, input_tokens: int, output_tokens: int, counted: Decimal | None = None
) -> int:
    """`counted`: the input tokens at the full price, when some of them have another one."""
    long = price.long_prompt
    rate = long if long is not None and input_tokens > long.over_tokens else price
    # Through the decimal form of the prices: a float product may fall just under or over.
    read = Decimal(input_tokens) if counted is None else counted
    amount = read * Decimal(str(rate.input_usd_per_mtok)) + output_tokens * Decimal(
        str(rate.output_usd_per_mtok)
    )
    return int(amount.to_integral_value(rounding=ROUND_CEILING))
