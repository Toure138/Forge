"""Platform model catalog (spec 003, T003): entries, status computed from `Settings` only,
immutability, shipped ids never removed, consistency with the LangChain model profiles."""

import dataclasses
import importlib.util
from pathlib import Path
from typing import Any

import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI

from app.api.usable_models import catalog_model
from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG, Catalog, ModelEntry, model_status
from app.core.llm.catalog import LongPromptCost, ModelCost, provider_configured
from tests.fakes.catalog import TEST_CATALOG

PROVIDER_ENV = (
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
    "OPENAI_API_KEY",
    "OLLAMA_BASE_URL",
    "ANTHROPIC_BASE_URL",
    "GOOGLE_BASE_URL",
    "OPENAI_BASE_URL",
)
PROVIDER_CLASSES: tuple[type[BaseChatModel], ...] = (
    ChatAnthropic,
    ChatGoogleGenerativeAI,
    ChatOpenAI,
    ChatOllama,
)
# Every model id ever shipped (P3): an entry is retired, never removed. Append, never edit.
SHIPPED_MODEL_IDS = (
    "anthropic:claude-opus-5-5",
    "google_genai:gemini-3.5-flash",
    "openai:gpt-5.5",
    # Replaced `ollama:qwen3:8b` on 2026-11-26 (user decision, disk space): that one was never
    # shipped (unmerged branch), so it was replaced, not retired (plan, « Remarques sur la spec »).
    "ollama:qwen3:1.7b",
    # 2026-12-22: the current models of each provider.
    "anthropic:claude-fable-5-2",
    "anthropic:claude-opus-5-6",
    "anthropic:claude-sonnet-5-6",
    "anthropic:claude-haiku-5-5",
    "google_genai:gemini-4-carbon",
    "google_genai:gemini-4-neon",
    "google_genai:gemini-4-hydrogen",
    "google_genai:gemini-helium",
    "google_genai:gemini-3.8-flash",
    "google_genai:gemini-3.5-flash-lite",
    "openai:gpt-6.3-astra",
    "openai:gpt-6.2-sol",
    "openai:gpt-6.1-terra",
    "openai:gpt-6-luna",
)
# The setting that makes each provider "configured" (FR-4).
PROVIDER_SETTING = {
    "anthropic": "anthropic_api_key",
    "google_genai": "google_api_key",
    "openai": "openai_api_key",
    "ollama": "ollama_base_url",
}


@pytest.fixture(autouse=True)
def _no_provider_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in PROVIDER_ENV:
        monkeypatch.delenv(var, raising=False)


def _settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)


def _entry(provider: str) -> ModelEntry:
    return next(e for e in PLATFORM_CATALOG.entries if e.provider == provider)


def test_platform_catalog_has_each_provider_and_opus_default() -> None:
    """AC-1 (unit), FR-1, FR-2."""
    entries = PLATFORM_CATALOG.entries
    assert {e.provider for e in entries} == {"anthropic", "google_genai", "openai", "ollama"}
    opus = PLATFORM_CATALOG.require("anthropic:claude-opus-5-5")
    assert opus.provider == "anthropic"
    assert opus.model_name == "claude-opus-5-5"
    assert _settings().llm_model == opus.id  # the platform default is in the catalog

    ids = [e.id for e in entries]
    assert len(ids) == len(set(ids))
    for entry in entries:
        assert entry.id == f"{entry.provider}:{entry.model_name}"
        assert entry.display_name and entry.description
        assert entry.capabilities, entry.id
        assert entry.context_window > 0 and 0 < entry.max_output_tokens <= entry.context_window
        assert entry.data_destination
        if entry.provider == "ollama":
            assert entry.pricing == "platform"  # hosted by the platform, no per-token billing
            assert entry.data_destination == "platform"
        else:
            assert entry.pricing in ("per_token", "unconfirmed")
            assert entry.data_destination != "platform"
        if entry.pricing == "per_token":
            assert entry.cost is not None
            assert entry.cost.input_usd_per_mtok > 0 and entry.cost.output_usd_per_mtok > 0
        else:
            assert entry.cost is None


def test_retired_entries() -> None:
    """T051, FR-5: Google deprecates Gemini 3.5 Flash and routes its requests to another model. The
    platform would name a model that did not answer (FR-19, FR-29): the entry is retired."""
    retired = {e.id for e in PLATFORM_CATALOG.entries if e.retired}
    assert retired == {"google_genai:gemini-3.5-flash"}
    providers = {e.provider for e in PLATFORM_CATALOG.entries if not e.retired}
    assert providers == {"anthropic", "google_genai", "openai", "ollama"}  # FR-2 still holds


def test_openai_models_without_reachable_tools() -> None:
    """T050, FR-20: the platform calls OpenAI through Chat Completions. The GPT-6 models are not
    declared with tool calls (Responses API only, or not proven for Astra), so that `assistant`
    never proposes them. A live test comes before giving `tools` back."""
    with_tools = {
        e.model_name
        for e in PLATFORM_CATALOG.entries
        if e.provider == "openai" and "tools" in e.capabilities
    }
    assert with_tools == {"gpt-5.5"}


def _status_cases() -> list[Any]:
    cases = []
    for provider, setting in PROVIDER_SETTING.items():
        value = "http://127.0.0.1:11434" if provider == "ollama" else f"canary-{provider}-key"
        cases.append(
            pytest.param(provider, {setting: value}, False, "available", id=f"{provider}-set")
        )
        cases.append(
            pytest.param(provider, {}, False, "provider_not_configured", id=f"{provider}-absent")
        )
        cases.append(
            pytest.param(
                provider, {setting: ""}, False, "provider_not_configured", id=f"{provider}-empty"
            )
        )
        cases.append(
            pytest.param(provider, {setting: value}, True, "retired", id=f"{provider}-retired")
        )
    # Another provider's key does not configure this one.
    cases.append(
        pytest.param(
            "google_genai",
            {"anthropic_api_key": "canary-anthropic-key", "openai_api_key": "canary-openai-key"},
            False,
            "provider_not_configured",
            id="google_genai-other-keys-only",
        )
    )
    return cases


@pytest.mark.parametrize(("provider", "values", "retired", "expected"), _status_cases())
def test_status_comes_from_configuration_only(
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    values: dict[str, str],
    retired: bool,
    expected: str,
) -> None:
    """AC-2 (unit), FR-4: status is a pure function of the entry and `Settings`. No model is built
    (any provider class would raise), and the network guard is active."""

    def refuse(self: Any, *args: Any, **kwargs: Any) -> None:
        raise AssertionError(f"{type(self).__name__} built while computing a status")

    for cls in PROVIDER_CLASSES:
        monkeypatch.setattr(cls, "__init__", refuse)

    entry = dataclasses.replace(_entry(provider), retired=retired)
    settings = _settings(**values)
    assert model_status(entry, settings) == expected
    assert provider_configured(entry.provider, settings) is (expected != "provider_not_configured")


def test_local_model_is_declared_without_tools() -> None:
    """FR-34, AC-41, decision Q4 revised on 2026-11-27 ("honest catalog"): in the T039 measure,
    `qwen3:1.7b` did not call the tool and made the time up. It streams, but is declared without
    tool calls until a live test proves otherwise."""
    entry = PLATFORM_CATALOG.require("ollama:qwen3:1.7b")
    assert entry.capabilities == frozenset({"streaming"})


def test_only_confirmed_prices_are_in_the_catalog() -> None:
    """FR-1 amended (decision of 2026-11-29, review M1): a price is shown only once read on the
    provider's official pricing page and dated. Gemini 3.5 Flash, no longer on Google's page:
    « prix non communiqué », no figure at all; the others were read on 2026-12-22 (Claude Opus
    5.5: 2026-11-26); the local model is hosted by the platform. Spec 013: the higher price of a
    long prompt is declared too, or its cost would be counted too low."""

    def gpt(read: float, written: float) -> ModelCost:  # twice the input, half more the output
        above = LongPromptCost(272_000, 2 * read, 1.5 * written)
        return ModelCost(read, written, above)

    def claude(read: float, written: float, *, cache: float) -> ModelCost:  # spec 038
        return ModelCost(read, written, cache_read_ratio=cache)

    assert {e.id: (e.pricing, e.cost) for e in PLATFORM_CATALOG.entries} == {
        "anthropic:claude-opus-5-5": (
            "per_token",
            claude(4.0, 20.0, cache=0.05),
        ),
        "google_genai:gemini-3.5-flash": ("unconfirmed", None),
        "openai:gpt-5.5": ("per_token", gpt(5.0, 30.0)),
        "anthropic:claude-fable-5-2": ("per_token", claude(8.0, 40.0, cache=0.025)),
        "anthropic:claude-opus-5-6": ("per_token", claude(4.0, 20.0, cache=0.05)),
        "anthropic:claude-sonnet-5-6": ("per_token", claude(2.0, 10.0, cache=0.05)),
        "anthropic:claude-haiku-5-5": (
            "per_token",
            ModelCost(0.1, 0.5, LongPromptCost(100_000, 0.5, 2.5), 0.1),
        ),
        "google_genai:gemini-4-carbon": ("per_token", ModelCost(4.0, 20.0)),
        "google_genai:gemini-4-neon": ("per_token", ModelCost(3.0, 15.0)),
        "google_genai:gemini-4-hydrogen": ("per_token", ModelCost(1.5, 7.5)),
        "google_genai:gemini-helium": ("per_token", ModelCost(1.5, 7.5)),
        "google_genai:gemini-3.8-flash": ("per_token", ModelCost(1.5, 7.5)),
        "google_genai:gemini-3.5-flash-lite": ("per_token", ModelCost(0.3, 2.5)),
        "openai:gpt-6.3-astra": ("per_token", gpt(8.0, 40.0)),
        "openai:gpt-6.2-sol": ("per_token", gpt(2.0, 10.0)),
        "openai:gpt-6.1-terra": ("per_token", gpt(1.0, 5.0)),
        "openai:gpt-6-luna": ("per_token", gpt(0.1, 0.5)),
        "ollama:qwen3:1.7b": ("platform", None),
    }


def test_shown_price_is_the_published_one() -> None:
    """The contract of `/api/models` does not change: the price of a long prompt only counts."""
    haiku = PLATFORM_CATALOG.require("anthropic:claude-haiku-5-5")
    shown = catalog_model(haiku, _settings()).cost
    assert shown is not None
    assert shown.model_dump() == {"input_usd_per_mtok": 0.1, "output_usd_per_mtok": 0.5}


@pytest.mark.parametrize(
    ("pricing", "cost"),
    [
        ("per_token", None),
        ("unconfirmed", ModelCost(input_usd_per_mtok=1.0, output_usd_per_mtok=2.0)),
        ("platform", ModelCost(input_usd_per_mtok=1.0, output_usd_per_mtok=2.0)),
    ],
    ids=["per_token-without-cost", "unconfirmed-with-cost", "platform-with-cost"],
)
def test_entry_cost_must_agree_with_pricing(pricing: str, cost: ModelCost | None) -> None:
    """An entry cannot carry a figure for a price that is not published, nor lack one for a
    published price: the catalog refuses it when it is written."""
    with pytest.raises(ValueError, match="cost"):
        dataclasses.replace(PLATFORM_CATALOG.entries[0], pricing=pricing, cost=cost)


def test_catalog_is_immutable() -> None:
    """AC-3 (unit), FR-3: no code path can change the catalog in place."""
    entry = PLATFORM_CATALOG.entries[0]
    assert isinstance(PLATFORM_CATALOG.entries, tuple)
    assert isinstance(entry.capabilities, frozenset)
    assert isinstance(entry.refused_settings, frozenset)
    with pytest.raises(dataclasses.FrozenInstanceError):
        entry.retired = True  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        entry.id = "anthropic:other"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        PLATFORM_CATALOG.entries = ()  # type: ignore[misc]
    if entry.cost is not None:
        with pytest.raises(dataclasses.FrozenInstanceError):
            entry.cost.input_usd_per_mtok = 0  # type: ignore[misc]


def test_no_shipped_model_id_was_removed() -> None:
    """P3, FR-5: a shipped entry is retired (`retired=True`), never removed."""
    ids = {e.id for e in PLATFORM_CATALOG.entries}
    missing = [model_id for model_id in SHIPPED_MODEL_IDS if model_id not in ids]
    assert not missing, (
        f"shipped model ids removed from the catalog (retire them instead): {missing}"
    )


def test_require_unknown_id_raises_clear_error() -> None:
    assert PLATFORM_CATALOG.get("anthropic:unknown") is None
    with pytest.raises(RuntimeError) as raised:
        PLATFORM_CATALOG.require("anthropic:unknown")
    message = str(raised.value)
    assert "anthropic:unknown" in message
    for model_id in SHIPPED_MODEL_IDS:
        assert model_id in message


def test_catalog_refuses_duplicate_ids() -> None:
    entry = PLATFORM_CATALOG.entries[0]
    with pytest.raises(ValueError, match="duplicate"):
        Catalog((entry, entry))


# Models newer than the installed LangChain packages, which hold no profile for them: their entry
# comes from the provider's page alone. Remove a name once an update of the package knows it.
WITHOUT_PROFILE = {"claude-opus-5-6", "claude-sonnet-5-6", "gemini-helium", "gpt-6.3-astra"}
# Tool calls exist at the provider, but not with the API and the settings of the platform.
TOOLS_NOT_REACHABLE = {"gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"}

HOSTED_CLASSES: dict[str, type[BaseChatModel]] = {
    "anthropic": ChatAnthropic,
    "google_genai": ChatGoogleGenerativeAI,
    "openai": ChatOpenAI,
}


@pytest.mark.parametrize(
    "entry",
    [e for e in PLATFORM_CATALOG.entries if e.provider in HOSTED_CLASSES],
    ids=lambda e: e.id,
)
def test_entries_match_provider_profiles(entry: ModelEntry) -> None:
    """AC-5 (consistency), plan « Catalogue »: the LangChain package's profile (read offline, under
    the network guard) agrees with the entry. For `temperature`, an implication, not an equality:
    a profile that refuses it forces the entry to refuse it; the entry may refuse more (GPT-5.5
    accepts it only with the effort `none`, the catalog fixes `medium`; tasks.md, T001 point 6)."""
    model: Any = HOSTED_CLASSES[entry.provider](model=entry.model_name, api_key="canary-profile")
    profile = model.profile
    assert bool(profile) is (entry.model_name not in WITHOUT_PROFILE), entry.model_name
    if not profile:
        return
    tools = "tools" in entry.capabilities
    assert profile["tool_calling"] is (tools or entry.model_name in TOOLS_NOT_REACHABLE)
    assert "vision" not in entry.capabilities or profile["image_inputs"]  # spec 048
    assert profile["max_input_tokens"] == entry.context_window
    assert entry.max_output_tokens <= profile["max_output_tokens"]
    if profile.get("temperature") is False:
        assert "temperature" in entry.refused_settings


def test_gemini_entry_limits_retries() -> None:
    """Amendments of 2025-11-25 / 2026-11-26: Gemini's `max_retries` counts TOTAL attempts at
    Google; 3 gives at most 3 requests (2 retries, like Anthropic and OpenAI). The others keep
    their SDK default (`None`)."""
    for entry in PLATFORM_CATALOG.entries:
        expected = 3 if entry.provider == "google_genai" else None
        assert entry.max_retries == expected, entry.id


MIGRATION_0003 = Path(__file__).resolve().parents[2] / "migrations/versions/0003_model_gateway.py"


def test_migration_default_is_a_catalog_entry() -> None:
    """Plan « Données et persistance », R6: the model id frozen in migration 0003 (rules of the
    organizations and model of the conversations that existed before spec 003) stays an entry of
    the platform catalog. Entries are retired, never removed (P3)."""
    spec = importlib.util.spec_from_file_location("migration_0003_model_gateway", MIGRATION_0003)
    assert spec is not None and spec.loader is not None, MIGRATION_0003
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    assert migration.INITIAL_MODEL_ID in PLATFORM_CATALOG.ids
    assert PLATFORM_CATALOG.require(migration.INITIAL_MODEL_ID).provider == "anthropic"


MIGRATION_0004 = Path(__file__).resolve().parents[2] / "migrations/versions/0004_knowledge_bases.py"


@pytest.mark.parametrize(
    "catalog", [PLATFORM_CATALOG, TEST_CATALOG], ids=["platform_catalog", "test_catalog"]
)
def test_migration_confidential_rule_matches_catalog(catalog: Catalog) -> None:
    """Plan R18 (spec 004): migration 0004 cannot read the catalog (code), so it recognizes the
    models whose data stay on the platform by their id prefix. For every entry: prefix ⇔
    `data_destination == "platform"`, so the migration and the creation of an organization (which
    reads the entry's destination) give the same models for confidential bases (FR-53)."""
    spec = importlib.util.spec_from_file_location("migration_0004_knowledge_bases", MIGRATION_0004)
    assert spec is not None and spec.loader is not None, MIGRATION_0004
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    prefix = migration.LOCAL_MODEL_PREFIX
    assert prefix == "ollama:"
    for entry in catalog.entries:
        assert entry.id.startswith(prefix) == (entry.data_destination == "platform"), entry.id
