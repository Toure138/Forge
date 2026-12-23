"""Provider error classification (spec 003, FR-26; plan « Erreurs de fournisseur », P12, amended
2026-11-25 after the T001 spike; ADR-0004 point 2).

Order, over the exception and its `__cause__` / `__context__` chain (bounded depth, cycles cut):

1. a subclass of `langchain_core.exceptions.ModelError` (Anthropic, Google, OpenAI integrations);
2. `ollama.ResponseError`, by HTTP status;
3. the native exception of the chain: `TimeoutError` -> `timeout`, `ConnectionError` ->
   `connection`, ONLY when the chain also holds an exception of a provider client's transport
   (`httpx`, `httpcore`, `httpx2`, `httpcore2`, or the `anthropic`, `openai`, `google.genai`,
   `ollama` SDKs), recognized by the module of its class (review m1). This covers `httpx`
   (Ollama) and `httpx2` (Gemini: `langchain-google-genai` does not wrap transport errors),
   without importing `httpx2`. A native exception alone (a tool of the agent that fails on the
   network, an internal deadline) is an agent error.

A `SpendingError` (spec 013) is a `ModelError` too, so that nobody tries the call again, but it is
no failure of the provider, which was not called: it is recognized before the rest, None.

Only types and the HTTP status are read, never the text of an exception: it may hold a key.
"""

from collections.abc import Iterator
from typing import Final, Literal

import ollama
from langchain_core.exceptions import (
    ContextOverflowError,
    ModelAPIError,
    ModelAuthenticationError,
    ModelConnectionError,
    ModelError,
    ModelInvalidRequestError,
    ModelNotFoundError,
    ModelPermissionDeniedError,
    ModelRateLimitError,
    ModelRefusalError,
    ModelTimeoutError,
)

ProviderErrorCategory = Literal[
    "authentication",
    "permission",
    "invalid_request",
    "not_found",
    "rate_limit",
    "provider_error",
    "connection",
    "timeout",
    "context_overflow",
    "refusal",
]

MAX_CHAIN_DEPTH: Final = 16

# Top-level packages of the provider clients' transport (their submodules included).
_TRANSPORT_PACKAGES: Final = (
    "httpx",
    "httpcore",
    "httpx2",
    "httpcore2",
    "anthropic",
    "openai",
    "google.genai",
    "ollama",
)

_MODEL_ERRORS: Final[dict[type[ModelError], ProviderErrorCategory]] = {
    ModelAuthenticationError: "authentication",
    ModelPermissionDeniedError: "permission",
    ModelInvalidRequestError: "invalid_request",
    ModelNotFoundError: "not_found",
    ModelRateLimitError: "rate_limit",
    ModelAPIError: "provider_error",
    ModelConnectionError: "connection",
    ModelTimeoutError: "timeout",
    ContextOverflowError: "context_overflow",
    ModelRefusalError: "refusal",
}

_OLLAMA_STATUS: Final[dict[int, ProviderErrorCategory]] = {
    400: "invalid_request",
    401: "authentication",
    403: "permission",
    404: "not_found",
    408: "timeout",
    429: "rate_limit",
}


class SpendingError(ModelError):
    """The call did not take place: a spending limit is reached, or the account cannot be used
    (`app/services/spending.py`). `is_retryable` stays False: `SummarizationMiddleware` tries again
    whatever is not a `ModelError` that says so."""


def classify_provider_error(exc: BaseException) -> ProviderErrorCategory | None:
    """Category of a provider failure, or None for any other exception (an agent error)."""
    chain = list(_chain(exc))
    for item in chain:
        if isinstance(item, SpendingError):
            return None
        if isinstance(item, ModelError):
            return _model_error_category(item)
    for item in chain:
        if isinstance(item, ollama.ResponseError):
            return _OLLAMA_STATUS.get(item.status_code, "provider_error")
    if not any(_from_provider_transport(item) for item in chain):
        return None
    for item in chain:
        # `TimeoutError` first: both are `OSError`, and neither is the other's subclass.
        if isinstance(item, TimeoutError):
            return "timeout"
        if isinstance(item, ConnectionError):
            return "connection"
    return None


def refusal_status(exc: BaseException) -> int | None:
    """The HTTP status (4xx or 5xx) a provider refused the whole request with, None for any other
    failure. The category is not enough: the client of Google reports an answer that began
    (HTTP 200), then broke off in the stream, with the class and the code of a refusal."""
    item: BaseException | None = exc
    for _ in range(MAX_CHAIN_DEPTH):
        if item is None:
            break
        status = getattr(getattr(item, "response", None), "status_code", None)
        if isinstance(status, int):
            return status if status >= 400 else None
        item = item.__cause__
    return None


def _from_provider_transport(exc: BaseException) -> bool:
    """Whether the class of `exc` comes from a provider client's transport (module name only)."""
    module = type(exc).__module__
    return any(module == pkg or module.startswith(f"{pkg}.") for pkg in _TRANSPORT_PACKAGES)


def _chain(exc: BaseException) -> Iterator[BaseException]:
    """The exception, then its causes and contexts, depth-first, at most `MAX_CHAIN_DEPTH`."""
    seen: set[int] = set()
    pending: list[tuple[BaseException, int]] = [(exc, 0)]
    while pending:
        item, depth = pending.pop()
        if id(item) in seen or depth >= MAX_CHAIN_DEPTH:
            continue
        seen.add(id(item))
        yield item
        for linked in (item.__context__, item.__cause__):  # popped in reverse: cause first
            if linked is not None:
                pending.append((linked, depth + 1))


def _model_error_category(exc: ModelError) -> ProviderErrorCategory:
    for cls in type(exc).__mro__:  # the most specific class first
        if cls in _MODEL_ERRORS:
            return _MODEL_ERRORS[cls]  # type: ignore[index]
    return "provider_error"  # a future `ModelError` subclass: still a provider failure
