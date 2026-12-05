"""The providers' keys never leak (spec 003, FR-27, AC-30, AC-31 for the logs).

Recognizable fake keys (`TEST_KEYS`) are configured for every provider. Every path of the spec is
run: the catalog and the rules, the usable models, successful runs (`invoke` and `stream`), a
refusal, and a REAL provider failure per provider: the application builds the real LangChain
clients (no fake model), pointed at `FakeProviderServer` on the loopback, which answers 401 with
every key in its body (as a provider echoing a bad key would). No key may appear in a response
body, a header, a stream event, a log record (every logger, third parties included) or the
`details` of the audit log.
"""

import json
import logging

import httpx
import pytest

from app.main import create_app
from tests.api.test_conversations import act_as, sse_events
from tests.api.test_model_choice import run
from tests.api.test_model_rules import CLAUDE, GEMINI, LOCAL, OPENAI
from tests.conftest import client_for, settings_for_tests
from tests.factories import World
from tests.fakes.catalog import TEST_CATALOG, TEST_KEYS
from tests.fakes.models import FakeModels, fake_models
from tests.fakes.provider_server import FakeProviderServer

KEYS = tuple(TEST_KEYS.values())
PROVIDER_MODELS = (CLAUDE, GEMINI, OPENAI, LOCAL)  # one per provider
# What a provider answers to a bad key, echoing it (the worst case for a leak).
ECHOED_KEYS = " ".join(KEYS)
UNAUTHORIZED = {
    "error": {
        "type": "authentication_error",
        "code": 401,
        "status": "UNAUTHENTICATED",
        "message": f"invalid x-api-key: {ECHOED_KEYS}",
    },
    "type": "error",
}


def fragments(key: str) -> list[str]:
    """The key, its last 8 characters and the key without its `canary-` prefix."""
    return [key, key[-8:], key.removeprefix("canary-")]


def assert_no_key(label: str, text: str) -> None:
    leaked = [fragment for key in KEYS for fragment in fragments(key) if fragment in text]
    assert leaked == [], f"key in {label}: {leaked}"


def exposed(response: httpx.Response) -> str:
    """Everything the browser receives: status line, headers and body."""
    headers = "\n".join(f"{name}: {value}" for name, value in response.headers.multi_items())
    return f"{response.status_code}\n{headers}\n{response.text}"


def test_provider_keys_never_leak(world: World, caplog: pytest.LogCaptureFixture) -> None:
    """AC-30 (FR-27), AC-31 (logs)."""
    caplog.set_level(logging.INFO)  # every logger, third parties included
    seen: list[tuple[str, httpx.Response]] = []

    # The catalog, the rules, the usable models (Bob, Admin; Carole, Member).
    bob = world.client_as(world.bob, world.acme)
    seen.append(("catalog", bob.get("/api/organization/models")))
    rules = {
        "allowed_model_ids": list(PROVIDER_MODELS),
        "default_model_id": CLAUDE,
        "confidential_model_ids": [],
    }
    seen.append(("rules", bob.put("/api/organization/models", json=rules)))
    models = FakeModels(by_model={CLAUDE: ["Réponse complète", "Réponse en flux"]})
    carole = world.client_as(world.carole, world.acme, models=models)
    seen.append(("usable models", carole.get("/api/agents/assistant/models")))
    # Successful runs and a refusal (fake models).
    seen.append(("invoke", run(carole)))
    seen.append(("stream", run(carole, mode="stream")))
    seen.append(("refusal", run(carole, model_id="openai:not-in-catalog")))
    assert [response.status_code for _, response in seen] == [200, 200, 200, 200, 200, 403]

    # A real provider failure per provider: the real clients, the fake provider's 401.
    with FakeProviderServer(401, UNAUTHORIZED) as provider:
        base_url = provider.base_url
        settings = settings_for_tests(
            anthropic_base_url=base_url,
            google_base_url=base_url,
            openai_base_url=base_url,
            ollama_base_url=base_url,
        )
        app = create_app(  # no `models`: the production factory, `get_chat_model`
            settings=settings,
            catalog=TEST_CATALOG,
            http_transport=httpx.MockTransport(world.fake_google.handler),
            clock=world.clock,
        )
        with client_for(app) as real:
            act_as(real, world.carole, world.acme)
            for model_id in PROVIDER_MODELS:
                for mode in ("invoke", "stream"):
                    response = run(real, "Bonjour", mode=mode, model_id=model_id)
                    seen.append((f"{mode} {model_id} (401)", response))
                    if mode == "invoke":
                        assert response.status_code == 503, response.text
                        assert response.json()["code"] == "model_unavailable"
                    else:
                        events = sse_events(response.text)
                        assert events[1][0] == "error", events
                        assert events[1][1]["code"] == "model_unavailable"
        # Each provider really received its key (the failure is the real one).
        received = [request.headers for request in provider.requests]
        assert len(received) == 2 * len(PROVIDER_MODELS)
    for key in KEYS:
        assert any(key in json.dumps(headers) for headers in received), key

    for label, response in seen:
        assert_no_key(label, exposed(response))
    assert_no_key("logs", caplog.text)
    for record in caplog.records:
        assert_no_key(f"log record {record.name}", record.getMessage())
    model_errors = [r for r in caplog.records if r.name == "forge.agents"]
    assert {r.model_error["provider"] for r in model_errors} == {  # type: ignore[attr-defined]
        "anthropic",
        "google_genai",
        "openai",
        "ollama",
    }
    assert {r.model_error["category"] for r in model_errors} == {"authentication"}  # type: ignore[attr-defined]
    assert_no_key("audit log", json.dumps(world.audit(world.acme), default=str))
    assert_no_key("audit log", json.dumps(world.audit(world.globex), default=str))


def test_embedding_service_key_is_redacted(caplog: pytest.LogCaptureFixture) -> None:
    """Spec 004 (amended after T001): `EMBEDDING_SERVICE_KEY` is masked in `forge.agents` and
    `forge.security` with no new code: the filter of spec 003 takes every `SecretStr`."""
    key = "canary-embedding-service-5e2a9c7d1f3b"
    caplog.set_level(logging.INFO)
    app = create_app(fake_models(), settings=settings_for_tests(embedding_service_key=key))
    with client_for(app):
        for name in ("forge.agents", "forge.security"):
            logging.getLogger(name).error("challenge failed with %s", f"key={key}")
    records = [r for r in caplog.records if r.name in ("forge.agents", "forge.security")]
    assert len(records) == 2
    for record in records:
        assert key not in record.getMessage()
        assert "key=[redacted]" in record.getMessage()
    assert key not in caplog.text
