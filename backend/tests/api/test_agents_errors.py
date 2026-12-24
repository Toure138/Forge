"""Agent errors (constitution VIII, FR-41, FR-47; review m1): an exception raised while the agent
runs is logged on the server (logger `forge.agents`: the class of the exception and its trace, the
agent, the organization and the user, never the user's message nor the exception's text, which may
quote it: spec 009, T019), and the client only gets a generic message: an SSE
`error` event for `stream`, a 500 `agent_error` for `invoke`. The exception's own text (an internal
detail) never reaches the client either.

The same holds when the agent's graph cannot be built for the decided model (review m2): 500
`agent_error` or an SSE `error` event, and an `agent.run` entry `agent_error`."""

import logging
from collections.abc import Iterator
from pprint import pformat
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.llm import ModelEntry
from app.core.security_log import HiddenText
from app.main import create_app
from tests.api.test_conversations import act_as, sse_events
from tests.conftest import FakeToolModel, client_for, settings_for_tests
from tests.factories import World

INTERNAL_DETAIL = "upstream said: key sk-internal-9f8e7d is over quota"
USER_MESSAGE = "Mon numéro de carte est 4970-1234"
GENERIC = "The agent encountered an error."


class FailingModel(FakeToolModel):
    """Fake model that fails on every call, with an internal detail in the exception."""

    def _generate(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(INTERNAL_DETAIL)

    def _stream(self, *args: Any, **kwargs: Any) -> Iterator[Any]:
        raise RuntimeError(INTERNAL_DETAIL)


@pytest.fixture
def failing_client(world: World) -> Iterator[TestClient]:
    """Carole (Member of Acme) on an application whose model always fails."""
    failing = FailingModel(messages=iter([]))
    app = create_app(
        lambda _entry: failing,
        settings=settings_for_tests(),
        http_transport=httpx.MockTransport(world.fake_google.handler),
        clock=world.clock,
    )
    with client_for(app) as client:
        yield act_as(client, world.carole, world.acme)


def failing_build(_entry: ModelEntry) -> Any:
    """A model factory that fails: the graph of (agent, model) cannot be built (review m2)."""
    raise RuntimeError(INTERNAL_DETAIL)


@pytest.fixture
def unbuildable_client(world: World) -> Iterator[TestClient]:
    """Carole (Member of Acme) on an application whose model cannot be built."""
    app = create_app(
        failing_build,
        settings=settings_for_tests(),
        http_transport=httpx.MockTransport(world.fake_google.handler),
        clock=world.clock,
    )
    with client_for(app) as client:
        yield act_as(client, world.carole, world.acme)


@pytest.fixture(autouse=True)
def _capture_agent_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="forge.agents")


# Attributes of a record worth showing when an assertion on the log fails (review m3).
_EXTRA_FIELDS = ("agent_error", "model_error")


def describe(records: list[logging.LogRecord]) -> str:
    """The records as a readable list: logger, level, message, exception class and `extra`."""
    return pformat(
        [
            {
                "logger": r.name,
                "level": r.levelname,
                "message": r.getMessage(),
                "exception": type(r.exc_info[1]).__name__ if r.exc_info else None,
                **{field: getattr(r, field) for field in _EXTRA_FIELDS if hasattr(r, field)},
            }
            for r in records
        ],
        width=100,
    )


def assert_logged(caplog: pytest.LogCaptureFixture, world: World, mode: str) -> None:
    """One ERROR record on `forge.agents`, with the class and the trace of the exception and who /
    where it happened; neither its text, the user's message nor a session secret in it."""
    records = [r for r in caplog.records if r.name == "forge.agents"]
    # On failure, show what was logged (on `forge.agents`, and the warnings of any other logger)
    # instead of a bare unpacking error (review m3).
    others = [
        r for r in caplog.records if r.name != "forge.agents" and r.levelno >= logging.WARNING
    ]
    received = describe(records + others)
    assert len(records) == 1, f"expected one record on forge.agents, received:\n{received}"
    [record] = records
    assert record.levelno == logging.ERROR, received
    assert record.exc_info is not None, received
    assert isinstance(record.exc_info[1], HiddenText), received
    assert getattr(record, "agent_error", None) == {
        "agent": "assistant",
        "mode": mode,
        "organization_id": str(world.acme),
        "user_id": str(world.carole.id),
        # spec 003: the model of the run (the platform default, sole model of the world)
        "model_id": "anthropic:claude-opus-5-5",
        "provider": "anthropic",
    }, received
    logged = logging.Formatter().format(record)
    # What failed and where is on the server side, without the text of the exception.
    assert "HiddenText: RuntimeError" in logged and "raise RuntimeError(INTERNAL_DETAIL)" in logged
    assert INTERNAL_DETAIL not in logged
    for field in ("assistant", str(world.acme), str(world.carole.id), "anthropic:claude-opus-5-5"):
        assert field in record.getMessage()
    for forbidden in (USER_MESSAGE, "4970", world.carole.session_token, world.carole.csrf_token):
        assert forbidden not in logged


def test_stream_agent_error_is_logged_and_generic(
    world: World, failing_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with failing_client.stream(
        "POST", "/api/agents/assistant/stream", json={"message": USER_MESSAGE}
    ) as streamed:
        assert streamed.status_code == 200
        raw = "".join(streamed.iter_text())

    events = sse_events(raw)
    assert [name for name, _ in events] == ["metadata", "error", "done"]
    # spec 003 (FR-26): `code` tells an agent error from an unavailable model.
    assert events[1] == ("error", {"code": "agent_error", "message": GENERIC})
    assert "sk-internal" not in raw and "quota" not in raw and "RuntimeError" not in raw
    assert_logged(caplog, world, "stream")


def test_invoke_agent_error_is_logged_and_generic(
    world: World, failing_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    response = failing_client.post("/api/agents/assistant/invoke", json={"message": USER_MESSAGE})

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"code": "agent_error", "message": GENERIC}
    assert "sk-internal" not in response.text and "quota" not in response.text
    assert_logged(caplog, world, "invoke")


# --- review m2: the graph of (agent, model) cannot be built ---


def agent_runs(world: World) -> list[tuple[str, dict[str, Any]]]:
    return [
        (e["outcome"], e["details"]) for e in world.audit(world.acme) if e["action"] == "agent.run"
    ]


def agent_error_run(mode: str) -> tuple[str, dict[str, Any]]:
    details = {
        "model_id": "anthropic:claude-opus-5-5",
        "provider": "anthropic",
        "mode": mode,
        "result": "agent_error",
        # Spec 013: no model was called, and the opening is given back.
        "model_calls": 0,
        "cost_micros": 0,
    }
    return ("error", details)


def test_invoke_build_failure_is_an_agent_error(
    world: World, unbuildable_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Review m2 (FR-27, FR-29): building the graph fails after the model was decided. Carole gets
    the generic 500 `agent_error`, the failure is logged with its traceback on the server, and the
    run is journaled `agent_error`; neither the exception's text nor a traceback is sent."""
    response = unbuildable_client.post(
        "/api/agents/assistant/invoke", json={"message": USER_MESSAGE}
    )

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"code": "agent_error", "message": GENERIC}
    for forbidden in ("sk-internal", "quota", "RuntimeError", "Traceback"):
        assert forbidden not in response.text
    assert_logged(caplog, world, "invoke")
    assert agent_runs(world) == [agent_error_run("invoke")]


def test_stream_build_failure_is_an_agent_error(
    world: World, unbuildable_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Review m2, in a stream: the refusals are over (the model is decided), so the failure is an
    SSE `error` event `agent_error`, after `metadata`, then `done`; journaled `agent_error`."""
    with unbuildable_client.stream(
        "POST", "/api/agents/assistant/stream", json={"message": USER_MESSAGE}
    ) as streamed:
        assert streamed.status_code == 200
        raw = "".join(streamed.iter_text())

    events = sse_events(raw)
    assert [name for name, _ in events] == ["metadata", "error", "done"]
    assert events[1] == ("error", {"code": "agent_error", "message": GENERIC})
    for forbidden in ("sk-internal", "quota", "RuntimeError", "Traceback"):
        assert forbidden not in raw
    assert_logged(caplog, world, "stream")
    assert agent_runs(world) == [agent_error_run("stream")]
