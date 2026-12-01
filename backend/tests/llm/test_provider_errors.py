"""Provider error classification (spec 003, T005; plan « Erreurs de fournisseur », amended
2025-11-25): `ModelError` subclass, then `ollama.ResponseError` by status, then the native
exception of the `__cause__` / `__context__` chain (`TimeoutError`, `ConnectionError`), only
when the chain also holds an exception of a provider client's transport (review m1). The text
of an exception is never read."""

import socket
import typing
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import httpx2  # transitive dependency (anthropic, openai, google-genai): tests only
import langchain_core.exceptions as lc_exceptions
import ollama
import pytest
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

from app.core.llm.errors import ProviderErrorCategory, classify_provider_error

# Mapping recorded in T001 (tasks.md, Journal, point 3): one category per class.
EXPECTED: dict[type[ModelError], ProviderErrorCategory] = {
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
SECRET_TEXT = "canary-provider-error-text sk-secret-in-message"


def _model_error_classes() -> list[type[ModelError]]:
    return sorted(
        (
            cls
            for cls in vars(lc_exceptions).values()
            if isinstance(cls, type) and issubclass(cls, ModelError) and cls is not ModelError
        ),
        key=lambda cls: cls.__name__,
    )


def test_every_model_error_subclass_is_mapped() -> None:
    """A new `ModelError` subclass in langchain-core must be classified consciously."""
    assert set(_model_error_classes()) == set(EXPECTED)


@pytest.mark.parametrize("cls", _model_error_classes(), ids=lambda cls: cls.__name__)
def test_classify(cls: type[ModelError]) -> None:
    exc = cls(SECRET_TEXT)
    assert classify_provider_error(exc) == EXPECTED[cls]

    # Provider classes inherit from the SDK's error AND the `ModelError` subclass (MRO, T001).
    class ProviderSpecificError(RuntimeError, cls):  # type: ignore[valid-type, misc]
        pass

    assert classify_provider_error(ProviderSpecificError(SECRET_TEXT)) == EXPECTED[cls]


def _chained(*layers: Callable[[], BaseException], implicit: bool = False) -> BaseException:
    """Raise `layers[0]`, then each next layer while handling the previous one (`raise ... from`,
    or the implicit `__context__` when `implicit`). Returns the outermost exception."""
    caught: BaseException | None = None
    for make in layers:
        try:
            if caught is None:
                raise make()
            if implicit:
                try:
                    raise caught
                except BaseException:
                    raise make()  # noqa: B904  (implicit `__context__`, on purpose)
            raise make() from caught
        except BaseException as exc:
            caught = exc
    assert caught is not None
    return caught


def test_classify_follows_cause_and_context_chain() -> None:
    # Through `__cause__` and through `__context__`.
    by_cause = _chained(lambda: ModelRateLimitError(SECRET_TEXT), lambda: RuntimeError("wrap"))
    assert by_cause.__cause__ is not None
    assert classify_provider_error(by_cause) == "rate_limit"
    by_context = _chained(
        lambda: ModelAuthenticationError(SECRET_TEXT), lambda: ValueError("wrap"), implicit=True
    )
    assert by_context.__cause__ is None and by_context.__context__ is not None
    assert classify_provider_error(by_context) == "authentication"

    # Bounded depth: a provider error buried very deep is not looked for forever.
    deep: BaseException = ModelAPIError(SECRET_TEXT)
    for _ in range(100):
        outer = RuntimeError("wrap")
        outer.__cause__ = deep
        deep = outer
    assert classify_provider_error(deep) is None

    # A cyclic chain ends (no infinite loop).
    first, second = RuntimeError("a"), RuntimeError("b")
    first.__cause__, second.__context__ = second, first
    assert classify_provider_error(first) is None
    second.__cause__ = ModelTimeoutError(SECRET_TEXT)
    assert classify_provider_error(first) == "timeout"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, "invalid_request"),
        (401, "authentication"),
        (403, "permission"),
        (404, "not_found"),
        (429, "rate_limit"),
        (500, "provider_error"),
        (503, "provider_error"),
        (-1, "provider_error"),
    ],
)
def test_classify_ollama_response_error(status: int, expected: str) -> None:
    exc = ollama.ResponseError(SECRET_TEXT, status_code=status)
    assert classify_provider_error(exc) == expected
    wrapped = _chained(lambda: exc, lambda: RuntimeError("graph node failed"))
    assert classify_provider_error(wrapped) == expected


def _closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


@pytest.fixture(scope="module")
def mute_port() -> Iterator[int]:
    """A listening socket that never answers: the TCP handshake succeeds, the read times out."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    try:
        yield int(sock.getsockname()[1])
    finally:
        sock.close()


def _real_transport_error(module: Any, kind: str, mute_port: int) -> BaseException:
    """The real exception chain of a client of `module` (`httpx` for Ollama, `httpx2` for Gemini),
    on the loopback: connection refused, or read timeout."""
    timeout = module.Timeout(0.3, connect=10.0)
    port = _closed_port() if kind == "connect" else mute_port
    with module.Client(timeout=timeout) as client:
        try:
            client.get(f"http://127.0.0.1:{port}/")
        except Exception as exc:
            return exc
    raise AssertionError("the request should have failed")


@pytest.mark.parametrize(
    ("module", "kind", "expected"),
    [
        (httpx, "connect", "connection"),
        (httpx, "timeout", "timeout"),
        (httpx2, "connect", "connection"),
        (httpx2, "timeout", "timeout"),
    ],
    ids=["httpx-connect", "httpx-timeout", "httpx2-connect", "httpx2-timeout"],
)
def test_classify_transport_errors(module: Any, kind: str, expected: str, mute_port: int) -> None:
    """Chains recorded in T001: `httpx.ConnectError` -> `httpcore.ConnectError` ->
    `ConnectionRefusedError`, `httpx.ReadTimeout` -> `httpcore.ReadTimeout` -> `TimeoutError` (the
    same in `httpx2` / `httpcore2` for Gemini, which `langchain-google-genai` does not wrap)."""
    exc = _real_transport_error(module, kind, mute_port)
    assert type(exc).__module__ == module.__name__
    assert not isinstance(exc, ModelError)
    assert classify_provider_error(exc) == expected
    # Raised again by a graph node: still classified.
    assert classify_provider_error(_chained(lambda: exc, lambda: RuntimeError("node"))) == expected


def _from_module(module: str, native: BaseException) -> BaseException:
    """An exception of a class defined in `module`, raised from `native` (a synthetic stand-in for
    a library's exception, without importing the library)."""
    cls = type("TransportError", (Exception,), {"__module__": module})
    return _chained(lambda: native, lambda: cls("transport"))


@pytest.mark.parametrize(
    "exc",
    [
        ConnectionError("tool"),
        ConnectionRefusedError("tool"),
        ConnectionResetError("tool"),
        TimeoutError("tool"),
        TimeoutError("tool"),
        _chained(lambda: ConnectionRefusedError("tool"), lambda: RuntimeError("tool node")),
        _chained(lambda: TimeoutError("tool"), lambda: ValueError("tool node"), implicit=True),
        _from_module("httpx_tool", ConnectionRefusedError("look-alike module")),
        _from_module("myhttpx", TimeoutError("look-alike module")),
    ],
    ids=[
        "connection",
        "refused",
        "reset",
        "timeout",
        "socket-timeout",
        "refused-in-chain",
        "timeout-in-context",
        "look-alike-module-httpx_tool",
        "look-alike-module-myhttpx",
    ],
)
def test_native_error_without_provider_transport_is_not_a_provider_error(
    exc: BaseException,
) -> None:
    """Review m1: a native `ConnectionError` / `TimeoutError` alone (a tool of the agent, an
    internal deadline) is an agent error. Only one raised under a provider client's transport is
    a provider failure."""
    assert classify_provider_error(exc) is None


@pytest.mark.parametrize(
    "module",
    ["httpx", "httpcore", "httpx2", "httpcore2", "anthropic", "openai", "google.genai", "ollama"],
)
@pytest.mark.parametrize(
    ("native", "expected"),
    [(ConnectionRefusedError, "connection"), (TimeoutError, "timeout")],
    ids=["connection", "timeout"],
)
def test_native_error_under_provider_transport_is_classified(
    module: str, native: type[OSError], expected: str
) -> None:
    """The transport of the provider clients (and their submodules, `httpx._transports`…): the
    native exception under it gives the category, as in `test_classify_transport_errors`."""
    assert classify_provider_error(_from_module(module, native("native"))) == expected
    submodule = _from_module(f"{module}._transport", native("native"))
    assert classify_provider_error(submodule) == expected
    wrapped = _chained(lambda: submodule, lambda: RuntimeError("graph node"))
    assert classify_provider_error(wrapped) == expected


@pytest.mark.parametrize(
    ("model_error", "native", "expected"),
    [
        (ModelConnectionError, TimeoutError, "connection"),
        (ModelTimeoutError, ConnectionRefusedError, "timeout"),
        (ModelAPIError, ConnectionResetError, "provider_error"),
    ],
)
def test_model_error_takes_precedence_over_native_cause(
    model_error: type[ModelError], native: type[OSError], expected: str
) -> None:
    exc = _chained(lambda: native("native"), lambda: model_error(SECRET_TEXT))
    assert isinstance(exc.__cause__, native)
    assert classify_provider_error(exc) == expected


@pytest.mark.parametrize(
    "exc",
    [
        RuntimeError(SECRET_TEXT),
        ValueError(SECRET_TEXT),
        KeyError("x"),
        OSError("disk"),
        _chained(lambda: ValueError("a"), lambda: RuntimeError("b")),
    ],
    ids=["runtime", "value", "key", "oserror", "chain-without-provider-error"],
)
def test_other_exception_is_not_a_provider_error(exc: BaseException) -> None:
    assert classify_provider_error(exc) is None


def test_categories_are_a_closed_list() -> None:
    assert set(typing.get_args(ProviderErrorCategory)) == {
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
    }
    assert set(EXPECTED.values()) == set(typing.get_args(ProviderErrorCategory))


def test_classification_never_reads_the_exception_text() -> None:
    """The same class with another text gives the same category; an exception whose `str()`
    raises is still classified (FR-26: the text may hold a key)."""

    class Unprintable(ModelRateLimitError):
        def __str__(self) -> str:
            raise AssertionError("the text was read")

        def __repr__(self) -> str:
            raise AssertionError("the text was read")

    assert classify_provider_error(Unprintable()) == "rate_limit"
