"""`get_chat_model(entry, settings)` (spec 003, T004): one explicit LangChain integration per
provider, settings fixed per entry, key passed explicitly from `Settings`. No model built here
makes a network call (the autouse network guard is active)."""

import dataclasses
from typing import Any

import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI

from app.agents.registry import AgentRegistry
from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG, ModelEntry, get_chat_model
from tests.fakes.spending import FakeAccount

KEYS = {
    "anthropic_api_key": "canary-anthropic-factory-key",
    "google_api_key": "canary-google-factory-key",
    "openai_api_key": "canary-openai-factory-key",
}
OLLAMA_URL = "http://127.0.0.1:11434"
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
    "OPENAI_API_BASE",
    "ANTHROPIC_API_URL",
)
CLASSES: dict[str, type[BaseChatModel]] = {
    "anthropic": ChatAnthropic,
    "google_genai": ChatGoogleGenerativeAI,
    "openai": ChatOpenAI,
    "ollama": ChatOllama,
}
ENTRIES = tuple(e for e in PLATFORM_CATALOG.entries if not e.retired)
HOSTED = [e for e in ENTRIES if e.provider != "ollama"]


@pytest.fixture(autouse=True)
def _no_provider_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The key must come from `Settings`: pydantic-settings reads `.env` into `Settings` but does
    not export it to `os.environ`, where the SDKs would otherwise look."""
    for var in PROVIDER_ENV:
        monkeypatch.delenv(var, raising=False)


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {**KEYS, "ollama_base_url": OLLAMA_URL}
    return Settings(_env_file=None, **(values | overrides))


def _entry(provider: str) -> ModelEntry:
    return next(e for e in ENTRIES if e.provider == provider)


def _ids(entry: ModelEntry) -> str:
    return entry.id


@pytest.mark.parametrize("entry", ENTRIES, ids=_ids)
def test_builds_provider_class(entry: ModelEntry) -> None:
    model = get_chat_model(entry, _settings())
    assert isinstance(model, CLASSES[entry.provider])
    name = getattr(model, "model_name", None) or getattr(model, "model", None)
    assert name in (entry.model_name, f"models/{entry.model_name}")


def test_retired_entry_is_refused() -> None:
    entry = dataclasses.replace(_entry("anthropic"), retired=True)
    with pytest.raises(RuntimeError, match="retired"):
        get_chat_model(entry, _settings())


KEY_FIELDS = {
    "anthropic": ("anthropic_api_key", "anthropic_api_key"),
    "google_genai": ("google_api_key", "google_api_key"),
    "openai": ("openai_api_key", "openai_api_key"),
}


@pytest.mark.parametrize("provider", list(KEY_FIELDS))
def test_key_comes_from_settings(provider: str) -> None:
    """Formerly `tests/test_llm.py`: no key variable in the environment, the key comes from
    `Settings` (a `SecretStr`), passed explicitly to the client."""
    setting, model_field = KEY_FIELDS[provider]
    model = get_chat_model(_entry(provider), _settings())
    assert getattr(model, model_field).get_secret_value() == KEYS[setting]


def test_ollama_uses_base_url_from_settings() -> None:
    model = get_chat_model(_entry("ollama"), _settings(ollama_base_url="http://127.0.0.1:12345"))
    assert isinstance(model, ChatOllama)
    assert model.base_url == "http://127.0.0.1:12345"


# Field holding the output cap on each class: Ollama has no `max_tokens` (it is `num_predict`).
MAX_TOKENS_FIELD = {
    "anthropic": "max_tokens",
    "google_genai": "max_output_tokens",
    "openai": "max_tokens",
    "ollama": "num_predict",
}


@pytest.mark.parametrize("cap", [1_000, 1_000_000], ids=["settings-cap", "entry-cap"])
@pytest.mark.parametrize("entry", ENTRIES, ids=_ids)
def test_max_tokens_is_min_of_entry_and_settings(entry: ModelEntry, cap: int) -> None:
    model = get_chat_model(entry, _settings(llm_max_tokens=cap))
    assert getattr(model, MAX_TOKENS_FIELD[entry.provider]) == min(entry.max_output_tokens, cap)


def test_fixed_settings_applied_claude() -> None:
    model = get_chat_model(_entry("anthropic"), _settings(llm_effort="low"))
    assert isinstance(model, ChatAnthropic)
    assert model.thinking == {"type": "adaptive"}
    assert model.output_config == {"effort": "low"}  # LLM_EFFORT
    assert model.streaming is True


def test_a_short_call_to_claude_asks_for_less_reasoning() -> None:
    entry = dataclasses.replace(_entry("anthropic"), reasoning="low")
    model = get_chat_model(entry, _settings(llm_effort="high"))
    assert isinstance(model, ChatAnthropic)
    assert model.output_config == {"effort": "low"}


@pytest.mark.parametrize(("setting", "asked"), [("high", "medium"), ("low", "low")])
def test_a_direct_answer_of_claude_does_not_wait(setting: str, asked: str) -> None:
    """Less effort than the setting, never more; the other agents keep the setting."""
    settings = _settings(llm_effort=setting)
    efforts = list[dict[str, str]]()

    def built(entry: ModelEntry) -> BaseChatModel:
        model = get_chat_model(entry, settings)
        assert isinstance(model, ChatAnthropic)
        efforts.append(model.output_config or {})
        return model

    agents = AgentRegistry(built)
    account = FakeAccount()
    agents.get("assistant", _entry("anthropic"), account)
    agents.get("rag", _entry("anthropic"), account)
    assert efforts == [{"effort": asked}, {"effort": setting}]


def test_fixed_settings_applied_gemini() -> None:
    model = get_chat_model(_entry("google_genai"), _settings())
    assert isinstance(model, ChatGoogleGenerativeAI)
    # `thinking_level` is an alias of the `reasoning_effort` field (tasks.md, T001 point 2).
    assert model.reasoning_effort == "medium"
    assert model.thinking_budget is None
    assert model.streaming is True


def test_fixed_settings_applied_openai() -> None:
    model = get_chat_model(_entry("openai"), _settings())
    assert isinstance(model, ChatOpenAI)
    assert model.reasoning_effort == "medium"
    assert model.use_responses_api is False  # Chat Completions
    assert model.streaming is True


def test_fixed_settings_applied_ollama() -> None:
    model = get_chat_model(_entry("ollama"), _settings())
    assert isinstance(model, ChatOllama)
    assert model.num_ctx == 16_384
    assert model.reasoning is False
    # `ChatOllama` has no `streaming` field: it always streams (`"stream": true` in the body).
    assert "streaming" not in ChatOllama.model_fields


@pytest.mark.parametrize("entry", ENTRIES, ids=_ids)
def test_max_retries_comes_from_entry(entry: ModelEntry) -> None:
    """Gemini: 3 total attempts (entry). Claude and OpenAI: the class default (2 and `None`, the
    SDK then retries twice). Ollama: no such field, its client never retries."""
    model = get_chat_model(entry, _settings())
    match entry.provider:
        case "google_genai":
            assert model.max_retries == 3  # type: ignore[attr-defined]
        case "anthropic" | "openai":
            default = CLASSES[entry.provider].model_fields["max_retries"].default
            assert model.max_retries == default  # type: ignore[attr-defined]
        case "ollama":
            assert "max_retries" not in ChatOllama.model_fields


SAMPLING = ("temperature", "top_p", "top_k")
NEVER_IN_KWARGS = {*SAMPLING, "tool_choice", "thinking_budget", "budget_tokens"}


@pytest.mark.parametrize("entry", ENTRIES, ids=_ids)
def test_never_sets_temperature_top_p_or_tool_choice(entry: ModelEntry) -> None:
    """FR-6: no sampling setting, forced tool choice or thinking budget, for any model (the body
    actually sent is checked in `tests/llm/test_request_settings.py`)."""
    model = get_chat_model(entry, _settings())
    for name in SAMPLING:
        assert getattr(model, name, None) is None, name
    kwargs = getattr(model, "model_kwargs", None) or {}
    assert not NEVER_IN_KWARGS & set(kwargs), kwargs
    assert getattr(model, "thinking_budget", None) is None


BASE_URL_FIELDS = {
    "anthropic": ("anthropic_base_url", "anthropic_api_url"),
    "google_genai": ("google_base_url", "base_url"),
    "openai": ("openai_base_url", "openai_api_base"),
}


@pytest.mark.parametrize("provider", list(BASE_URL_FIELDS))
def test_base_url_override_is_passed(provider: str) -> None:
    setting, model_field = BASE_URL_FIELDS[provider]
    url = "http://127.0.0.1:9"
    assert (
        getattr(get_chat_model(_entry(provider), _settings(**{setting: url})), model_field) == url
    )
    # Not set: the client keeps its own default endpoint.
    assert getattr(get_chat_model(_entry(provider), _settings()), model_field) != url


@pytest.mark.parametrize(
    ("provider", "setting", "variable"),
    [
        ("anthropic", "anthropic_api_key", "ANTHROPIC_API_KEY"),
        ("google_genai", "google_api_key", "GOOGLE_API_KEY"),
        ("openai", "openai_api_key", "OPENAI_API_KEY"),
        ("ollama", "ollama_base_url", "OLLAMA_BASE_URL"),
    ],
)
def test_unconfigured_provider_is_refused_without_key_in_message(
    provider: str, setting: str, variable: str
) -> None:
    settings = _settings(**{setting: None})
    with pytest.raises(RuntimeError) as raised:
        get_chat_model(_entry(provider), settings)
    message = str(raised.value)
    assert variable in message
    for key in KEYS.values():
        assert key not in message
