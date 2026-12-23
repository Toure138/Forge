"""Cost of one model call, in millionths of a dollar (spec 012, plan « Coût maximal »).

A price in dollars per million tokens is also a number of millionths of a dollar per token. Pure
functions of a catalog entry: whoever calls the model reserves `reserved_micros` before the call,
then replaces it by `spent_micros` once the usage is known. Amounts are whole and rounded up.

The bound holds only if a call is ONE request, whose output is capped: `bounded` gives the entry
to build such a model from. It relies on the usage and the maximum declared by the provider,
whose invoice is authoritative (plan, « Ce qui reste une hypothèse »).
"""

import dataclasses
import json
from collections.abc import Iterable, Mapping
from decimal import ROUND_CEILING, Decimal
from typing import Any, Final, Literal

from langchain_core.messages import AIMessage, BaseMessage

from app.core.llm.catalog import ModelCost, ModelEntry
from app.core.llm.errors import refusal_status

# Covers what surrounds the texts of a call: the message structure, the definition of the tools.
INPUT_MARGIN_TOKENS: Final = 2_000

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


def input_bytes(messages: Iterable[BaseMessage]) -> int:
    """UTF-8 bytes of the content of `messages`: a token covers at least one of them."""
    return sum(_content_bytes(message.content) for message in messages)


def _content_bytes(content: Any) -> int:
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    return len(text.encode("utf-8", "surrogatepass"))


def reserved_micros(entry: ModelEntry, size: int) -> int:
    """The most one call of `size` input bytes can cost, with the maximum output of `entry` (an
    entry given by `bounded`)."""
    return _micros(_price(entry), size + INPUT_MARGIN_TOKENS, entry.max_output_tokens)


def spent_micros(entry: ModelEntry, usage: Mapping[str, Any] | None) -> int | None:
    """The cost of a call from its `usage_metadata` (output: reasoning included). None when the
    provider did not say what it used: the whole reservation then stays counted."""
    if usage is None:
        return None
    read, written = usage.get("input_tokens"), usage.get("output_tokens")
    if not isinstance(read, int) or not isinstance(written, int) or read <= 0 or written < 0:
        return None
    return _micros(_price(entry), read, written)


def refused_unbilled(entry: ModelEntry, error: BaseException) -> bool:
    """Whether the provider refused the call without billing it (decision of 2026-12-23): HTTP 429
    for all of them; HTTP 5xx for Google only, which documents it. Any doubt is billed."""
    status = refusal_status(error)
    if status is None:
        return False
    return status == 429 or (entry.provider == "google_genai" and status >= 500)


def output_problem(message: AIMessage) -> OutputProblem | None:
    """Why the output of a call cannot be used as it is: `empty` (neither text nor tool call, for
    example when the reasoning used the whole output), or `cut` by its maximum."""
    if not message.text.strip() and not message.tool_calls:
        return "empty"
    reasons = (message.response_metadata.get(key) for key in _REASON_KEYS)
    cut = any(
        isinstance(reason, str) and any(known in reason.lower() for known in _CUT_REASONS)
        for reason in reasons
    )
    return "cut" if cut else None


def _price(entry: ModelEntry) -> ModelCost:
    if entry.cost is None:
        raise ValueError(f"Model {entry.id!r} has no known price: its cost cannot be bounded.")
    return entry.cost


def _micros(price: ModelCost, input_tokens: int, output_tokens: int) -> int:
    # Through the decimal form of the prices: a float product may fall just under or over.
    amount = input_tokens * Decimal(str(price.input_usd_per_mtok)) + output_tokens * Decimal(
        str(price.output_usd_per_mtok)
    )
    return int(amount.to_integral_value(rounding=ROUND_CEILING))
