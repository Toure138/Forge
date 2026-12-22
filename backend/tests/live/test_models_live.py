"""Live tests (spec 003, AC-41, AC-42): the REAL providers, through the API. Skipped unless
RUN_LIVE=1.

    $env:RUN_LIVE=1; uv run pytest -m live tests/live/test_models_live.py
    $env:RUN_LIVE=1; uv run pytest -m live -k ollama        # the local model only (free)

What a fake model cannot prove: each catalog entry accepts the request the platform builds (no
refused setting), answers in a stream and, when it is declared with tool calls, calls a tool; a
wrong key reaches the user as a generic "model unavailable" message. The providers' keys (or the
local model's URL) are the developer's real ones (environment, then repo-root `.env`), given as
overrides to `settings_for_tests`: the database is `forge_test`, the model is built by the
production factory (no fake).

An entry declared WITHOUT tool calls is not usable for `assistant` (FR-16, FR-20), the only
built-in agent, which requires them: it only gets the simple question, straight from the
production factory `get_chat_model(entry, settings)`, in a stream (AC-41, decision Q4 revised on
2026-11-27). Today that is the local model.

COST: Claude, Gemini and GPT are paid (two short questions per entry). A case whose provider is not
configured is SKIPPED before any request: with no key and no `OLLAMA_BASE_URL`, `-m live` costs
nothing. The invalid-key case sends a request with a wrong key (refused by the provider: free).
"""

import itertools
import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.routes.agents import AGENT_ERROR_MESSAGE, MODEL_UNAVAILABLE_MESSAGE
from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG, ModelEntry, get_chat_model, model_status
from app.main import create_app
from tests.conftest import client_for, settings_for_tests
from tests.factories import CSRF_HEADER, ORG_HEADER, SESSION_COOKIE, Person, World

pytestmark = pytest.mark.live

AGENT = "assistant"
TOOL = "get_current_time"
SIMPLE_QUESTION = "Réponds en un seul mot : bonjour."

# Every setting that says whether, and where, a provider is reached.
PROVIDER_SETTINGS = (
    "anthropic_api_key",
    "google_api_key",
    "openai_api_key",
    "ollama_base_url",
    "anthropic_base_url",
    "google_base_url",
    "openai_base_url",
)
KEY_SETTING = {
    "anthropic": "anthropic_api_key",
    "google_genai": "google_api_key",
    "openai": "openai_api_key",
}
CONFIGURATION_VARIABLE = {
    "anthropic": "ANTHROPIC_API_KEY",
    "google_genai": "GOOGLE_API_KEY",
    "openai": "OPENAI_API_KEY",
    "ollama": "OLLAMA_BASE_URL",
}
# AC-42: a wrong key, recognizable if it ever came back to the user.
INVALID_KEY = "forge-live-invalid-key-4f1c9a"
# The only messages a user may receive when a run fails (FR-26): never the provider's text.
GENERIC_ERRORS = {
    "model_unavailable": MODEL_UNAVAILABLE_MESSAGE,
    "agent_error": AGENT_ERROR_MESSAGE,
}

ENTRIES = [entry for entry in PLATFORM_CATALOG.entries if not entry.retired]
# `assistant` requires tool calls: an entry without them is never proposed to it (FR-20).
TOOL_ENTRIES = [entry for entry in ENTRIES if "tools" in entry.capabilities]
NO_TOOL_ENTRIES = [entry for entry in ENTRIES if "tools" not in entry.capabilities]


def first_entry_of(provider: str) -> ModelEntry:
    return next(entry for entry in ENTRIES if entry.provider == provider)


@pytest.fixture(scope="module")
def developer_settings() -> Settings:
    """The developer's settings, as the server would read them (environment, then `.env`)."""
    return Settings()


def require_configured(entry: ModelEntry, developer: Settings) -> None:
    """Skip (before any request) when the developer has not configured the entry's provider."""
    if model_status(entry, developer) != "available":
        variable = CONFIGURATION_VARIABLE[entry.provider]
        pytest.skip(f"{entry.provider} is not configured: set {variable} in .env to run this case")


def live_settings(developer: Settings, **overrides: Any) -> Settings:
    """`settings_for_tests` (forge_test, fake Google) with the developer's real providers."""
    real = {name: getattr(developer, name) for name in PROVIDER_SETTINGS}
    real |= {"llm_effort": developer.llm_effort, "llm_max_tokens": developer.llm_max_tokens}
    return settings_for_tests(**(real | overrides))


LiveClient = Callable[[Person, Settings], TestClient]


@pytest.fixture
def live_client(world: World) -> Iterator[LiveClient]:
    """`live_client(person, settings)`: `person`'s browser in Acme, on an application that builds
    its models with the production factory (`get_chat_model`) and the platform catalog."""
    clients: list[TestClient] = []

    def make(person: Person, settings: Settings) -> TestClient:
        app = create_app(
            settings=settings,
            catalog=PLATFORM_CATALOG,
            http_transport=httpx.MockTransport(world.fake_google.handler),
            clock=world.clock,
        )
        client = client_for(app)
        client.__enter__()
        clients.append(client)
        client.cookies.set(SESSION_COOKIE, person.session_token)
        client.headers[CSRF_HEADER] = person.csrf_token
        client.headers[ORG_HEADER] = str(world.acme)
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


def allow_only(client: TestClient, entry: ModelEntry) -> None:
    """Bob (Admin) makes `entry` the only allowed model of Acme, and its default."""
    response = client.put(
        "/api/organization/models",
        json={
            "allowed_model_ids": [entry.id],
            "default_model_id": entry.id,
            "confidential_model_ids": [],
        },
    )
    assert response.status_code == 200, response.text


def sse_events(raw: str) -> list[tuple[str, dict[str, Any]]]:
    lines = raw.splitlines()
    return [
        (line.removeprefix("event: ").strip(), json.loads(data.removeprefix("data: ")))
        for line, data in itertools.pairwise(lines)
        if line.startswith("event:")
    ]


def stream(client: TestClient, message: str, **body: str) -> tuple[str, list[tuple[str, Any]]]:
    response = client.post(f"/api/agents/{AGENT}/stream", json={"message": message, **body})
    assert response.status_code == 200, response.text
    return response.text, sse_events(response.text)


def answer_of(events: list[tuple[str, Any]]) -> str:
    return "".join(data["text"] for name, data in events if name == "token")


def assert_completed(events: list[tuple[str, Any]], entry: ModelEntry) -> None:
    """One whole run: metadata with the chosen model, an answer, no error, then done."""
    errors = [data for name, data in events if name == "error"]
    assert not errors, f"{entry.id}: the run failed (refused setting? see forge.agents): {errors}"
    assert events[0][0] == "metadata"
    assert events[0][1]["model"]["id"] == entry.id
    assert events[-1] == ("done", {})
    assert answer_of(events).strip(), f"{entry.id}: empty answer"


@pytest.mark.parametrize("entry", TOOL_ENTRIES, ids=[entry.id for entry in TOOL_ENTRIES])
def test_assistant_answers_and_calls_tool(
    entry: ModelEntry, developer_settings: Settings, world: World, live_client: LiveClient
) -> None:
    """AC-41: for each configured provider, an allowed model of it answers a simple question, then
    a question that needs a tool call, in a stream, without any refused-setting error."""
    require_configured(entry, developer_settings)
    settings = live_settings(developer_settings)
    allow_only(live_client(world.bob, settings), entry)
    carole = live_client(world.carole, settings)

    _, first = stream(carole, SIMPLE_QUESTION, model_id=entry.id)
    assert_completed(first, entry)

    thread_id = first[0][1]["thread_id"]
    _, second = stream(
        carole,
        f"Quelle heure est-il en UTC ? Utilise ton outil {TOOL}, puis réponds en une phrase.",
        thread_id=thread_id,
    )
    assert_completed(second, entry)
    assert ("tool", {"name": TOOL, "status": "end"}) in second, second
    assert second[0][1]["thread_id"] == thread_id


@pytest.mark.parametrize("entry", NO_TOOL_ENTRIES, ids=[entry.id for entry in NO_TOOL_ENTRIES])
async def test_model_answers_simple_question(
    entry: ModelEntry, developer_settings: Settings
) -> None:
    """AC-41 (decision Q4 revised on 2026-11-27): an entry declared without tool calls answers a
    simple question in a stream, built by the production factory with the request the platform
    prepares (no refused setting). No built-in agent accepts it (`assistant` requires tools), so
    the model is called directly: no database, no agent, no tool."""
    require_configured(entry, developer_settings)
    model = get_chat_model(entry, live_settings(developer_settings))

    chunks = [chunk.text async for chunk in model.astream(SIMPLE_QUESTION)]

    answer = "".join(chunks)
    assert [text for text in chunks if text], f"{entry.id}: nothing streamed"
    assert answer.strip(), f"{entry.id}: empty answer"
    if entry.reasoning is False:
        assert "<think>" not in answer, f"{entry.id}: reasoning tags in the text: {answer!r}"


@pytest.mark.parametrize("provider", list(KEY_SETTING))
def test_invalid_key_gives_unavailable_without_leak(
    provider: str, developer_settings: Settings, world: World, live_client: LiveClient
) -> None:
    """AC-42: with a wrong key, Carole gets the generic "model unavailable" (or agent error)
    message; neither the key nor the provider's error text reaches her."""
    entry = first_entry_of(provider)
    require_configured(entry, developer_settings)
    settings = live_settings(developer_settings, **{KEY_SETTING[provider]: INVALID_KEY})
    allow_only(live_client(world.bob, settings), entry)
    carole = live_client(world.carole, settings)

    raw, events = stream(carole, "Bonjour.", model_id=entry.id)

    assert [name for name, _ in events] == ["metadata", "error", "done"], events
    error = events[1][1]
    # Exactly one of our fixed messages: no part of the provider's error text can be in it.
    assert error["code"] in GENERIC_ERRORS, error
    assert error == {"code": error["code"], "message": GENERIC_ERRORS[error["code"]]}
    assert INVALID_KEY not in raw
