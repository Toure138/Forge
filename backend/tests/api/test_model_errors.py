"""Unavailable models and provider failures (spec 003, FR-19, FR-24 to FR-26): a retired model or a
deconfigured provider leaves the organization's rules untouched but makes the model unusable;
an unusable default is refused, never replaced; a provider failure is reported as « model
temporarily unavailable », without the provider's text.

The same database is seen by several applications (another catalog, other settings): the
operator's gestures (retiring a model, removing a key, then restarting the server, R8).
"""

import logging
from typing import Any

import pytest
from langchain_core.exceptions import ModelConnectionError
from langchain_core.messages import AIMessage

from app.agents.assistant.tools import get_current_time
from tests.api.test_conversations import sse_events
from tests.api.test_model_choice import (
    GEMINI_REF,
    MODEL_NOT_ALLOWED,
    NonStreamingModels,
    answer,
    assert_refused_before_anything,
    ids,
    model_of_conversation,
    run,
    usable,
)
from tests.api.test_model_rules import CLAUDE, GEMINI, NO_TOOLS, models_by_id, rules_of, set_rules
from tests.factories import World
from tests.fakes.catalog import TEST_CATALOG, retired
from tests.fakes.models import FakeModels

GEMINI_DECONFIGURED = {"google_api_key": None}


def rules_audit(world: World) -> list[dict[str, Any]]:
    return [e for e in world.audit(world.acme) if e["action"] == "models.rules_updated"]


# --- T025: retired model, deconfigured provider, unusable default ---


def test_retired_default_model_keeps_rules_and_blocks_use(world: World) -> None:
    """AC-26 (API, FR-24, FR-5): Acme's default is Gemini; Gemini is retired from the catalog. The
    rules stay as they are; the Models screen flags « allowed but unavailable, default »; Members
    are no longer offered it; a conversation with it cannot go on."""
    set_rules(world, world.acme, [CLAUDE, GEMINI], GEMINI)
    models = FakeModels(by_model={GEMINI: ["Avant le retrait"]})
    before = world.client_as(world.carole, world.acme, models=models)
    thread_id, _, _ = answer(run(before), "invoke")
    catalog = retired(TEST_CATALOG, GEMINI)

    bob = world.client_as(world.bob, world.acme, catalog=catalog)
    carole = world.client_as(world.carole, world.acme, models=models, catalog=catalog)
    screen = bob.get("/api/organization/models")
    offered = usable(carole)
    continued = run(carole, "Suite", thread_id=thread_id)

    assert rules_of(world, world.acme) == {
        "allowed_model_ids": [CLAUDE, GEMINI],
        "default_model_id": GEMINI,
    }
    gemini = models_by_id(screen.json())[GEMINI]
    assert (gemini["allowed"], gemini["status"], gemini["is_default"]) == (True, "retired", True)
    assert screen.json()["default_model_id"] == GEMINI
    assert (ids(offered), offered["default_model_id"]) == ([CLAUDE], None)
    assert continued.status_code == 409
    assert continued.json()["code"] == "conversation_model_unavailable"
    assert models.calls == [GEMINI]  # the first run only
    assert model_of_conversation(world, thread_id) == GEMINI  # its name stays
    assert rules_audit(world) == []


def test_deconfigured_then_reconfigured_provider(world: World) -> None:
    """AC-27 (FR-24): Gemini allowed; its key removed (a restart without `GOOGLE_API_KEY`): Gemini
    is unusable; the key back: usable again, without any action of Acme. The rules never change."""
    set_rules(world, world.acme, [CLAUDE, GEMINI], CLAUDE)
    models = FakeModels(by_model={GEMINI: ["De retour"]})

    without_key = world.client_as(
        world.carole, world.acme, models=models, settings=GEMINI_DECONFIGURED
    )
    offered_without = usable(without_key)
    refused = run(without_key, model_id=GEMINI)
    with_key = world.client_as(world.carole, world.acme, models=models)
    offered_with = usable(with_key)
    _, model, text = answer(run(with_key, model_id=GEMINI), "invoke")

    assert ids(offered_without) == [CLAUDE]
    assert refused.status_code == 403
    assert refused.json() == MODEL_NOT_ALLOWED
    assert ids(offered_with) == [CLAUDE, GEMINI]
    assert (model, text, models.calls) == (GEMINI_REF, "De retour", [GEMINI])
    assert rules_of(world, world.acme) == {
        "allowed_model_ids": [CLAUDE, GEMINI],
        "default_model_id": CLAUDE,
    }
    assert rules_audit(world) == []


def test_unusable_default_refused_without_choice(world: World) -> None:
    """AC-28 (FR-25, FR-19): Acme's default (Gemini) is unavailable and Claude is allowed: without
    a choice, refused (« default model unavailable »), no model called, never Claude instead; with
    Claude chosen explicitly, the conversation goes on."""
    set_rules(world, world.acme, [CLAUDE, GEMINI], GEMINI)
    models = FakeModels(by_model={CLAUDE: ["Avec Claude"]})
    carole = world.client_as(world.carole, world.acme, models=models, settings=GEMINI_DECONFIGURED)

    for mode in ("invoke", "stream"):
        response = run(carole, mode=mode)
        assert_refused_before_anything(response, 409, "default_model_unavailable", models)
        assert response.json() == {
            "code": "default_model_unavailable",
            "message": "The default model of your organization is unavailable. Choose another "
            "model or contact an administrator.",
        }
    _, model, text = answer(run(carole, model_id=CLAUDE), "invoke")

    assert (model["id"], text, models.calls) == (CLAUDE, "Avec Claude", [CLAUDE])
    last_refusal = [e for e in world.audit(world.acme) if e["outcome"] == "denied"][-1]
    assert last_refusal["details"]["reason"] == "default_model_unavailable"
    assert last_refusal["details"]["model_id"] == GEMINI


def test_no_usable_model_without_choice(world: World) -> None:
    """FR-20: Acme allows only a model without tool calls: no model is usable for `assistant`."""
    set_rules(world, world.acme, [NO_TOOLS], NO_TOOLS)
    models = FakeModels(default=["Jamais"])
    carole = world.client_as(world.carole, world.acme, models=models)

    response = run(carole)

    assert_refused_before_anything(response, 409, "no_usable_model", models)
    assert response.json() == {
        "code": "no_usable_model",
        "message": "No model is usable for this agent in your organization. Contact an "
        "administrator.",
    }
    last = world.audit(world.acme)[-1]
    assert (last["action"], last["outcome"]) == ("agent.run", "denied")
    assert last["details"] == {
        "model_id": None,
        "provider": None,
        "mode": "invoke",
        "result": "refused",
        "reason": "no_usable_model",
    }


# --- T026: a provider failure is « model temporarily unavailable », logged without its text ---

PROVIDER_TEXT = "upstream 503: cluster gmn-eu-7 overloaded, key canary-google-4b8d2f6c"
CAROLE_MESSAGE = "Mon IBAN est FR76 3000 6000 0112 3456 7890 189"
MODEL_UNAVAILABLE = {
    "code": "model_unavailable",
    "message": "The model is temporarily unavailable. Try again later or start a conversation "
    "with another model.",
}


@pytest.mark.parametrize("mode", ["invoke", "stream"])
def test_provider_failure_reported_as_unavailable(
    world: World, mode: str, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-29 (FR-26, FR-19, R11): Gemini's fake model fails like an unreachable provider, with a
    recognizable text. Carole gets « model temporarily unavailable », without that text; no other
    model is tried; the server log names the provider, the model and the category, without
    Carole's message, the provider's text or a traceback."""
    set_rules(world, world.acme, [CLAUDE, GEMINI], GEMINI)
    models = FakeModels(
        default=["Un autre modèle ne doit jamais répondre"],
        by_model={GEMINI: ModelConnectionError(PROVIDER_TEXT)},
    )
    carole = world.client_as(world.carole, world.acme, models=models)
    caplog.set_level(logging.DEBUG)

    response = run(carole, CAROLE_MESSAGE, mode=mode)

    if mode == "invoke":
        assert response.status_code == 503
        assert response.headers["content-type"] == "application/json"
        assert response.json() == MODEL_UNAVAILABLE
    else:
        assert response.status_code == 200
        events = sse_events(response.text)
        assert [name for name, _ in events] == ["metadata", "error", "done"]
        assert events[1] == ("error", MODEL_UNAVAILABLE)
    assert PROVIDER_TEXT not in response.text and "gmn-eu-7" not in response.text
    assert "ModelConnectionError" not in response.text
    assert models.calls == [GEMINI]  # once: no other model, no new attempt by the route

    [record] = [r for r in caplog.records if r.name == "forge.agents"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is None and record.exc_text is None
    assert record.model_error == {  # type: ignore[attr-defined]
        "agent": "assistant",
        "mode": mode,
        "organization_id": str(world.acme),
        "user_id": str(world.carole.id),
        "model_id": GEMINI,
        "provider": "google_genai",
        "category": "connection",
        "exception": "ModelConnectionError",
    }
    logged = logging.Formatter().format(record)
    for field in (GEMINI, "google_genai", "category=connection", "ModelConnectionError"):
        assert field in logged
    for forbidden in (PROVIDER_TEXT, "gmn-eu-7", "canary-google", CAROLE_MESSAGE, "FR76"):
        assert forbidden not in logged
        assert forbidden not in caplog.text


# --- review m1: a network failure of a TOOL is not a provider failure ---

TOOL_TEXT = "tool backend kb-eu-2 refused the connection"
AGENT_ERROR = {"code": "agent_error", "message": "The agent encountered an error."}


@pytest.mark.parametrize("native", [ConnectionRefusedError, TimeoutError])
@pytest.mark.parametrize("mode", ["invoke", "stream"])
def test_tool_network_error_is_an_agent_error(
    world: World,
    mode: str,
    native: type[OSError],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Review m1 (FR-26): the model asks for a tool, and the tool fails on the network with a
    native `ConnectionError` / `TimeoutError`. The model is fine: Carole gets the generic agent
    error, not « model temporarily unavailable »; the log and the usage entry say `agent_error`."""

    def unreachable() -> str:
        raise native(TOOL_TEXT)

    monkeypatch.setattr(get_current_time, "func", unreachable)
    tool_call = AIMessage(
        content="", tool_calls=[{"name": "get_current_time", "args": {}, "id": "call_1"}]
    )
    # Not streaming: the fake model drops the tool calls of a streamed message (Journal, T027).
    models = NonStreamingModels(by_model={CLAUDE: [tool_call, "Jamais atteint"]})
    carole = world.client_as(world.carole, world.acme, models=models)
    caplog.set_level(logging.DEBUG)

    response = run(carole, CAROLE_MESSAGE, mode=mode)

    if mode == "invoke":
        assert response.status_code == 500
        assert response.json() == AGENT_ERROR
    else:
        assert response.status_code == 200
        events = sse_events(response.text)
        assert [name for name, _ in events] == ["metadata", "tool", "error", "done"]
        assert events[2] == ("error", AGENT_ERROR)
    assert TOOL_TEXT not in response.text and "kb-eu-2" not in response.text
    assert models.calls == [CLAUDE]

    [record] = [r for r in caplog.records if r.name == "forge.agents"]
    assert record.levelno == logging.ERROR
    assert getattr(record, "model_error", None) is None
    trace = logging.Formatter().format(record)
    assert f"HiddenText: {native.__name__}" in trace and TOOL_TEXT not in trace
    assert getattr(record, "agent_error", None) == {
        "agent": "assistant",
        "mode": mode,
        "organization_id": str(world.acme),
        "user_id": str(world.carole.id),
        "model_id": CLAUDE,
        "provider": "anthropic",
    }
    [entry] = [e for e in world.audit(world.acme) if e["action"] == "agent.run"]
    assert (entry["outcome"], entry["details"]) == (
        "error",
        {
            "model_id": CLAUDE,
            "provider": "anthropic",
            "mode": mode,
            "result": "agent_error",
            # Spec 013: the call that asked for the tool is finished, and paid.
            "model_calls": 1,
            "cost_micros": world.spending(world.acme)[world.carole.id],
        },
    )
