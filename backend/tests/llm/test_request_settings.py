"""Refused settings are absent from the request REALLY sent (spec 003, T007; AC-4, AC-5).

The real LangChain clients, built by `get_chat_model`, run the real `assistant` agent (deepagents
middlewares included) against `FakeProviderServer` on the loopback: the test reads the HTTP body
the provider would receive. No network, no LLM (the network guard is active), fake keys.
"""

import socket
import time
from collections.abc import Iterator
from typing import Any

import pytest
from langchain_core.tools import StructuredTool

from app.agents.assistant import graph as assistant
from app.agents.assistant.tools import get_current_time
from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG, ModelEntry, get_chat_model
from app.core.llm.catalog import GenerationSetting, Provider
from app.core.llm.costs import bounded
from app.core.llm.errors import classify_provider_error
from app.tool_servers.portable import portable_schema
from tests.fakes.catalog import TEST_KEYS
from tests.fakes.provider_server import (
    FakeProviderServer,
    RecordedRequest,
    refused_setting_present,
    supported_settings,
)
from tests.test_tool_portable_schemas import REAL

PROVIDER_ENV = (
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "OLLAMA_BASE_URL",
    "OLLAMA_HOST",
    "ANTHROPIC_BASE_URL",
    "GOOGLE_BASE_URL",
    "OPENAI_BASE_URL",
)
QUESTION = {"messages": [{"role": "user", "content": "Quelle heure est-il ?"}]}
# A retired entry is never built (`get_chat_model` refuses it).
ENTRIES = tuple(e for e in PLATFORM_CATALOG.entries if not e.retired)
PROVIDERS: tuple[Provider, ...] = ("anthropic", "google_genai", "openai", "ollama")


@pytest.fixture(autouse=True)
def _no_provider_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in PROVIDER_ENV:
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def server() -> Iterator[FakeProviderServer]:
    with FakeProviderServer(400) as fake:
        yield fake


def _settings(base_url: str) -> Settings:
    return Settings(
        _env_file=None,
        **TEST_KEYS,
        anthropic_base_url=base_url,
        google_base_url=base_url,
        openai_base_url=base_url,
        ollama_base_url=base_url,
    )


def _entry(provider: str) -> ModelEntry:
    return next(e for e in ENTRIES if e.provider == provider)


async def _run(entry: ModelEntry, base_url: str, mode: str) -> BaseException:
    """Run the real `assistant` agent on the real client of `entry`; return the error raised."""
    agent = assistant.build(get_chat_model(entry, _settings(base_url)))
    try:
        if mode == "invoke":
            await agent.ainvoke(QUESTION)
        else:
            async for _ in agent.astream(QUESTION, stream_mode="messages"):
                pass
    except Exception as exc:
        return exc
    raise AssertionError("the fake provider server answers with an error")


def _model_request(server: FakeProviderServer) -> RecordedRequest:
    requests = server.requests
    assert len(requests) == 1, [r.path for r in requests]
    assert isinstance(requests[0].json, dict), requests[0].body[:200]
    return requests[0]


# --- the tools of external servers (spec 057) ---------------------------------------------------


async def _never(**_: Any) -> None:
    raise AssertionError


@pytest.mark.parametrize("provider", PROVIDERS)
async def test_an_external_tool_leaves_with_what_it_requires_and_no_more(
    server: FakeProviderServer, provider: str
) -> None:
    """At every depth: a filter called optional by its server must not be filled by the model."""
    schema = portable_schema(REAL)
    external = StructuredTool(name="ext_x", description="d", args_schema=schema, coroutine=_never)
    model = get_chat_model(_entry(provider), _settings(server.base_url))
    with pytest.raises(Exception):  # noqa: B017 - the fake provider answers with an error
        await model.bind_tools([external, get_current_time]).ainvoke("Hello")
    body = _model_request(server).json
    assert isinstance(body, dict)
    if provider == "google_genai":
        first, second = body["tools"][0]["functionDeclarations"]
        assert "parameters" not in first and "parameters_json_schema" not in second
        sent = first["parameters_json_schema"]
    elif provider == "anthropic":
        sent = body["tools"][0]["input_schema"]
    else:
        sent = body["tools"][0]["function"]["parameters"]
    assert sent["required"] == ["query"]
    if provider == "ollama":  # its client sends nothing below the root
        return
    filters = sent["properties"]["filters"]
    assert not filters.get("required")
    assert filters["properties"]["created"]["required"] == ["start"]


# --- the detector itself (guard: seen red on synthetic bodies) ---------------------------------

SYNTHETIC: dict[tuple[str, str], dict[str, Any]] = {
    ("anthropic", "temperature"): {"temperature": 0.2},
    ("anthropic", "thinking_budget"): {"thinking": {"type": "enabled", "budget_tokens": 2048}},
    ("anthropic", "thinking_disabled"): {"thinking": {"type": "disabled"}},
    ("anthropic", "forced_tool_choice"): {"tool_choice": {"type": "any"}},
    ("google_genai", "temperature"): {"generationConfig": {"temperature": 0.7}},
    ("google_genai", "thinking_budget"): {
        "generationConfig": {"thinkingConfig": {"thinkingBudget": 1024}}
    },
    ("google_genai", "thinking_disabled"): {
        "generationConfig": {"thinkingConfig": {"thinking_budget": 0}}
    },
    ("google_genai", "forced_tool_choice"): {
        "toolConfig": {"functionCallingConfig": {"mode": "ANY"}}
    },
    ("openai", "temperature"): {"temperature": 1.0},
    ("openai", "thinking_disabled"): {"reasoning_effort": "none"},
    ("openai", "forced_tool_choice"): {"tool_choice": "required"},
    ("ollama", "temperature"): {"options": {"temperature": 0.8}},
}
# Bodies that look close but are allowed (the formats recorded in T001).
CLEAN: dict[str, dict[str, Any]] = {
    "anthropic": {
        "model": "claude-opus-5-5",
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": "high"},
        "tool_choice": {"type": "auto"},
        "cache_control": {"type": "ephemeral", "ttl": "5m"},
    },
    "google_genai": {
        "generationConfig": {"candidateCount": 1, "thinkingConfig": {"thinking_level": "MEDIUM"}},
        "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}},
    },
    "openai": {"reasoning_effort": "medium", "tool_choice": "auto", "max_completion_tokens": 10},
    "ollama": {"options": {"num_ctx": 16384, "num_predict": 10}, "think": False, "stream": True},
}


def test_every_supported_pair_has_a_synthetic_case() -> None:
    assert {(p, s) for p in PROVIDERS for s in supported_settings(p)} == set(SYNTHETIC)


@pytest.mark.parametrize(("provider", "setting"), list(SYNTHETIC), ids=lambda v: str(v))
def test_refused_setting_detector_flags_synthetic_bodies(provider: Provider, setting: str) -> None:
    assert refused_setting_present(provider, setting, SYNTHETIC[(provider, setting)]) is True
    assert refused_setting_present(provider, setting, CLEAN[provider]) is False
    assert refused_setting_present(provider, setting, {}) is False


def test_detector_refuses_an_unknown_pair() -> None:
    """A setting the detector cannot read for a provider fails loudly, never passes silently."""
    with pytest.raises(ValueError, match="forced_tool_choice"):
        refused_setting_present("ollama", "forced_tool_choice", {})


# --- the request really sent by the agent --------------------------------------------------------


@pytest.mark.parametrize("mode", ["invoke", "stream"])
async def test_opus_request_has_no_refused_setting(server: FakeProviderServer, mode: str) -> None:
    """AC-4: no temperature, no thinking budget, no thinking disabled, no forced tool choice."""
    entry = PLATFORM_CATALOG.require("anthropic:claude-opus-5-5")
    await _run(entry, server.base_url, mode)
    body = _model_request(server).json
    assert body["model"] == "claude-opus-5-5"
    assert body["tools"], "the agent's tools are in the request"
    for setting in ("temperature", "thinking_budget", "thinking_disabled", "forced_tool_choice"):
        assert not refused_setting_present("anthropic", setting, body), setting
    assert "temperature" not in body and "top_p" not in body and "top_k" not in body
    assert body["thinking"] == {"type": "adaptive"}


@pytest.mark.parametrize("mode", ["invoke", "stream"])
@pytest.mark.parametrize("entry", ENTRIES, ids=lambda e: e.id)
async def test_prepared_request_has_no_refused_setting(
    server: FakeProviderServer, entry: ModelEntry, mode: str
) -> None:
    """AC-5: for EACH entry of the catalog (a new entry joins this test by itself), every setting
    the entry declares refused is absent from the body actually sent."""
    await _run(entry, server.base_url, mode)
    body = _model_request(server).json
    refused: set[GenerationSetting] = set(entry.refused_settings)
    for setting in sorted(refused):
        assert not refused_setting_present(entry.provider, setting, body), setting


@pytest.mark.parametrize("provider", PROVIDERS)
async def test_one_request_per_model_call(server: FakeProviderServer, provider: str) -> None:
    """With the SDKs' retry settings (Gemini: 3 attempts), a 400 is sent once, never retried."""
    for mode in ("invoke", "stream"):
        server.reset()
        await _run(_entry(provider), server.base_url, mode)
        assert server.request_count == 1, (mode, [r.path for r in server.requests])


@pytest.mark.parametrize("provider", PROVIDERS)
async def test_fake_server_400_is_classified_invalid_request(
    server: FakeProviderServer, provider: str
) -> None:
    for mode in ("invoke", "stream"):
        error = await _run(_entry(provider), server.base_url, mode)
        assert classify_provider_error(error) == "invalid_request", (mode, type(error))


@pytest.mark.parametrize("mode", ["invoke", "stream"])
async def test_gemini_500_sends_at_most_3_requests(server: FakeProviderServer, mode: str) -> None:
    """Gemini's entry limits the attempts to 3 (default: 6, ~33 s)."""
    server.respond(500, {"error": {"code": 500, "message": "fake", "status": "INTERNAL"}})
    error = await _run(_entry("google_genai"), server.base_url, mode)
    assert 1 <= server.request_count <= 3
    assert classify_provider_error(error) == "provider_error"


# Where each provider's request carries its maximum output.
OUTPUT_CAP: dict[str, tuple[str, ...]] = {
    "anthropic": ("max_tokens",),
    "google_genai": ("generationConfig", "maxOutputTokens"),
    "openai": ("max_completion_tokens",),
}


@pytest.mark.parametrize("mode", ["invoke", "stream"])
@pytest.mark.parametrize("provider", list(OUTPUT_CAP))
async def test_bounded_model_sends_one_request(
    server: FakeProviderServer, provider: str, mode: str
) -> None:
    """Spec 012 (FR-11): the hidden retries of the SDKs are off, else a call would cost several
    times what was reserved for it; the output is capped in the request itself."""
    server.respond(500, {"error": {"code": 500, "message": "fake", "status": "INTERNAL"}})
    error = await _run(bounded(_entry(provider), 16_000), server.base_url, mode)
    assert classify_provider_error(error) == "provider_error"
    body: Any = _model_request(server).json  # exactly one request
    for key in OUTPUT_CAP[provider]:
        body = body[key]
    assert body == 16_000


def _closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


@pytest.mark.parametrize("mode", ["invoke", "stream"])
async def test_gemini_unreachable_is_classified_connection(mode: str) -> None:
    """Port closed on the loopback: `langchain-google-genai` raises a bare `httpx2.ConnectError`,
    classified `connection` through the native exception of its chain (amendment of T001)."""
    started = time.monotonic()
    error = await _run(_entry("google_genai"), f"http://127.0.0.1:{_closed_port()}", mode)
    assert classify_provider_error(error) == "connection", type(error)
    assert time.monotonic() - started < 30  # ~9 s with 3 attempts (default: ~46 s)
