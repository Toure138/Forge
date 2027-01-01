"""Platform model catalog (spec 003, plan P1-P3, ADR-0004).

The catalog is versioned code: an immutable tuple of frozen `ModelEntry`. An entry is NEVER
removed, only retired (`retired=True`), so that its id stays readable in conversations and logs
(FR-5; `tests/llm/test_catalog.py::test_no_shipped_model_id_was_removed`). Adding a model of an
already integrated provider = one entry here; the parametrized tests cover it automatically.

The status of an entry is a pure function of the entry and `Settings` (FR-4): a provider is
"configured" when its key (the local model: its URL) is set. No network call, no model built.
Model names and generation settings live in `app/core/llm/` only (constitution V).
"""

from dataclasses import dataclass, field, replace
from typing import Final, Literal

from pydantic import SecretStr

from app.core.config import Settings

Provider = Literal["anthropic", "google_genai", "openai", "ollama"]
# "vision": reads an image given in a message (spec 048).
Capability = Literal["tools", "streaming", "reasoning", "vision"]
ModelStatus = Literal["available", "provider_not_configured", "retired"]
DataDestination = Literal["anthropic", "google", "openai", "platform"]
# How the price of a model is shown (FR-1, amended 2026-11-29 after review M1): a published price
# read on the provider's official pricing page and dated ("per_token", with its `cost`); a price
# not confirmed yet ("unconfirmed": « prix non communiqué », no figure at all); a model hosted by
# the platform, without per-token billing ("platform").
ModelPricing = Literal["per_token", "unconfirmed", "platform"]
GenerationSetting = Literal[
    "temperature", "thinking_budget", "thinking_disabled", "forced_tool_choice"
]


@dataclass(frozen=True)
class LongPromptCost:
    """The price of a whole call, input and output, once its prompt is over `over_tokens`."""

    over_tokens: int
    input_usd_per_mtok: float
    output_usd_per_mtok: float


@dataclass(frozen=True)
class ModelCost:
    """Indicative public price, in US dollars per million tokens. `long_prompt`: the higher price
    some providers publish for a long prompt (spec 013), None when there is a single price.
    `cache_read_ratio`: what an input read again from the cache costs, compared with the others;
    None when it is not confirmed, or when nothing is to be marked (spec 038): it then counts as
    any other, never less than what is billed."""

    input_usd_per_mtok: float
    output_usd_per_mtok: float
    long_prompt: LongPromptCost | None = None
    cache_read_ratio: float | None = None


@dataclass(frozen=True)
class ModelEntry:
    id: str  # "<provider>:<model_name>", stable forever
    provider: Provider
    model_name: str  # the provider's model id
    display_name: str
    description: str  # short, in French: shown as is in the UI (plan R12)
    capabilities: frozenset[Capability]
    context_window: int
    max_output_tokens: int
    pricing: ModelPricing
    cost: ModelCost | None  # set for "per_token" only: never a figure that is not confirmed
    data_destination: DataDestination
    refused_settings: frozenset[GenerationSetting]
    # Provider-specific reasoning level fixed by the platform. None for Claude: `LLM_EFFORT`,
    # unless a short call asks for less (the facts of a request).
    reasoning: str | bool | None
    retired: bool = False
    # SDK retries on the SAME model; None = the SDK's default. At Google it counts TOTAL attempts.
    max_retries: int | None = None
    # Spec 038: whether the beginning of its messages is marked for the cache (`core.llm.cache`).
    # What a call can cost depends on it (`costs`); set by `Catalog.cached`, never here.
    cached: bool = False

    def __post_init__(self) -> None:
        if (self.pricing == "per_token") != (self.cost is not None):
            raise ValueError(
                f"{self.id}: a cost is given for a published price (pricing='per_token') and only "
                f"for it, not for pricing={self.pricing!r}"
            )


@dataclass(frozen=True)
class Catalog:
    entries: tuple[ModelEntry, ...]
    _by_id: dict[str, ModelEntry] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        by_id: dict[str, ModelEntry] = {}
        for entry in self.entries:
            if entry.id in by_id:
                raise ValueError(f"duplicate model id in the catalog: {entry.id!r}")
            by_id[entry.id] = entry
        object.__setattr__(self, "_by_id", by_id)

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(entry.id for entry in self.entries)

    def get(self, model_id: str) -> ModelEntry | None:
        return self._by_id.get(model_id)

    def cached(self) -> "Catalog":
        """The same models, those whose cache has a known price using it (`CONTEXT_CACHE`)."""
        return Catalog(
            tuple(
                replace(entry, cached=True)
                if entry.cost is not None and entry.cost.cache_read_ratio is not None
                else entry
                for entry in self.entries
            )
        )

    def require(self, model_id: str) -> ModelEntry:
        entry = self.get(model_id)
        if entry is None:
            raise RuntimeError(
                f"Unknown model id {model_id!r}: not in the model catalog "
                f"(app/core/llm/catalog.py). Valid ids: {', '.join(self.ids)}."
            )
        return entry


_CLAUDE_REFUSED: frozenset[GenerationSetting] = frozenset(
    {"temperature", "thinking_budget", "thinking_disabled", "forced_tool_choice"}
)

_TOOLS: Final[frozenset[Capability]] = frozenset({"tools", "streaming", "reasoning", "vision"})


# Entries of 2026-12-22: limits and prices read that day on each provider's official pages
# (platform.claude.com, aistudio.google.com/docs, developers.openai.com). Only current models:
# those a provider deprecates, reroutes, keeps in preview or restricts are left out. The ratios of
# the cache: Claude API reference (its version of 2026-12-10), read on 2026-12-30.
def _claude(
    model: str,
    name: str,
    description: str,
    price: tuple[float, float],
    long_prompt: LongPromptCost | None = None,
    *,
    cache_read_ratio: float,
) -> ModelEntry:
    return ModelEntry(
        id=f"anthropic:{model}",
        provider="anthropic",
        model_name=model,
        display_name=name,
        description=description,
        capabilities=_TOOLS,
        context_window=1_000_000,
        max_output_tokens=128_000,
        pricing="per_token",
        cost=ModelCost(*price, long_prompt, cache_read_ratio),
        data_destination="anthropic",
        refused_settings=_CLAUDE_REFUSED,
        reasoning=None,
    )


def _gemini(model: str, name: str, description: str, price: tuple[float, float]) -> ModelEntry:
    return ModelEntry(
        id=f"google_genai:{model}",
        provider="google_genai",
        model_name=model,
        display_name=name,
        description=description,
        capabilities=_TOOLS,
        context_window=1_048_576,
        max_output_tokens=65_536,
        pricing="per_token",
        cost=ModelCost(*price),
        data_destination="google",
        # Google asks to remove the temperature: ignored, or HTTP 400 out of its range.
        refused_settings=frozenset({"thinking_budget", "temperature"}),
        reasoning="medium",
        max_retries=3,
    )


def _gpt_cost(read: float, written: float) -> ModelCost:
    """Above 272,000 tokens, input costs twice as much and output half more."""
    return ModelCost(read, written, LongPromptCost(272_000, 2 * read, 1.5 * written))


def _gpt(
    model: str,
    name: str,
    description: str,
    price: tuple[float, float],
    capabilities: frozenset[Capability],
) -> ModelEntry:
    return ModelEntry(
        id=f"openai:{model}",
        provider="openai",
        model_name=model,
        display_name=name,
        description=description,
        capabilities=capabilities,
        context_window=1_050_000,
        max_output_tokens=128_000,
        pricing="per_token",
        cost=_gpt_cost(*price),
        data_destination="openai",
        refused_settings=frozenset({"temperature"}),
        reasoning="medium",
    )


# GPT-6.2 Sol, GPT-6.1 Terra and GPT-6 Luna call tools through the Responses API only (or, for
# Luna, without reasoning): the platform uses Chat Completions with reasoning, so no "tools" here.
# GPT-6.3 Astra: not documented, the same limit is assumed until a live test proves otherwise.
_NO_TOOLS: Final[frozenset[Capability]] = frozenset({"streaming", "reasoning"})

PLATFORM_CATALOG: Final[Catalog] = Catalog(
    (
        ModelEntry(
            id="anthropic:claude-opus-5-5",
            provider="anthropic",
            model_name="claude-opus-5-5",
            display_name="Claude Opus 5.5",
            description="Modèle d'Anthropic pour le raisonnement et les agents.",
            capabilities=_TOOLS,
            context_window=1_000_000,
            max_output_tokens=128_000,
            # Anthropic first-party price, from the Claude API reference (cached 2026-11-03),
            # read on 2026-11-26.
            pricing="per_token",
            cost=ModelCost(input_usd_per_mtok=4.0, output_usd_per_mtok=20.0, cache_read_ratio=0.05),
            data_destination="anthropic",
            # Opus 5.5 rejects (HTTP 400) temperature, budget_tokens, thinking disabled and a
            # forced tool_choice (`any` / `tool`).
            refused_settings=_CLAUDE_REFUSED,
            reasoning=None,
        ),
        _claude(
            "claude-fable-5-2",
            "Claude Fable 5.2",
            "Modèle haut de gamme d'Anthropic, pour les tâches les plus difficiles.",
            (8.0, 40.0),
            cache_read_ratio=0.025,
        ),
        _claude(
            "claude-opus-5-6",
            "Claude Opus 5.6",
            "Successeur d'Opus 5.5, pour le raisonnement et les agents.",
            (4.0, 20.0),
            cache_read_ratio=0.05,
        ),
        _claude(
            "claude-sonnet-5-6",
            "Claude Sonnet 5.6",
            "Modèle équilibré d'Anthropic, moitié moins cher qu'Opus.",
            (2.0, 10.0),
            cache_read_ratio=0.05,
        ),
        # Prompts over 100,000 tokens cost five times more.
        _claude(
            "claude-haiku-5-5",
            "Claude Haiku 5.5",
            "Modèle rapide et économique d'Anthropic (prix valable jusqu'à 100 000 tokens).",
            (0.10, 0.50),
            LongPromptCost(100_000, 0.50, 2.50),
            cache_read_ratio=0.1,
        ),
        ModelEntry(
            id="google_genai:gemini-3.5-flash",
            provider="google_genai",
            model_name="gemini-3.5-flash",
            display_name="Gemini 3.5 Flash",
            description="Modèle rapide de Google, avec réflexion et appels d'outils.",
            capabilities=_TOOLS,
            context_window=1_048_576,
            max_output_tokens=65_536,
            # Not shown until read on Google's official pricing page and dated (decision of
            # 2026-11-29, review M1).
            pricing="unconfirmed",
            cost=None,
            data_destination="google",
            # `thinking_level` is fixed: a thinking budget is incompatible with it.
            refused_settings=frozenset({"thinking_budget"}),
            reasoning="medium",
            # 3 requests at most on 429 / 5xx (default: 6, ~33 s); tasks.md, 2026-11-26.
            max_retries=3,
            # Deprecated by Google, which routes its requests to another model (2026-12-22, T051).
            retired=True,
        ),
        # First current entry of Google: the alias `gemini` of the evaluations names it.
        # The price from 2027-01-01 (0.75 / 3.75 until then).
        _gemini(
            "gemini-3.8-flash",
            "Gemini 3.8 Flash",
            "Modèle rapide de Google, avec réflexion et appels d'outils.",
            (1.50, 7.50),
        ),
        _gemini(
            "gemini-4-carbon",
            "Gemini 4 Carbon",
            "Modèle le plus capable de Google.",
            (4.0, 20.0),
        ),
        _gemini(
            "gemini-4-neon",
            "Gemini 4 Neon",
            "Modèle avancé de Google, un peu moins cher que Carbon.",
            (3.0, 15.0),
        ),
        _gemini(
            "gemini-4-hydrogen",
            "Gemini 4 Hydrogen",
            "Modèle intermédiaire de Google, quatrième génération.",
            (1.50, 7.50),
        ),
        _gemini(
            "gemini-helium",
            "Gemini Helium",
            "Modèle intermédiaire de Google.",
            (1.50, 7.50),
        ),
        _gemini(
            "gemini-3.5-flash-lite",
            "Gemini 3.5 Flash-Lite",
            "Modèle économique de Google, pour les réponses courtes.",
            (0.30, 2.50),
        ),
        ModelEntry(
            id="openai:gpt-5.5",
            provider="openai",
            model_name="gpt-5.5",
            display_name="GPT-5.5",
            description="Modèle de raisonnement d'OpenAI, avec appels d'outils.",
            capabilities=_TOOLS,
            context_window=1_050_000,
            max_output_tokens=128_000,
            # OpenAI's official pricing page, read on 2026-12-22.
            pricing="per_token",
            cost=_gpt_cost(5.0, 30.0),
            data_destination="openai",
            # GPT-5 reasoning models refuse a temperature with a reasoning effort above `none`.
            refused_settings=frozenset({"temperature"}),
            reasoning="medium",
        ),
        _gpt(
            "gpt-6.3-astra",
            "GPT-6.3 Astra",
            "Modèle le plus capable d'OpenAI, sans appels d'outils dans Forge.",
            (8.0, 40.0),
            _NO_TOOLS,
        ),
        _gpt(
            "gpt-6.2-sol",
            "GPT-6.2 Sol",
            "Modèle équilibré d'OpenAI, sans appels d'outils dans Forge.",
            (2.0, 10.0),
            _NO_TOOLS,
        ),
        _gpt(
            "gpt-6.1-terra",
            "GPT-6.1 Terra",
            "Modèle économique d'OpenAI, sans appels d'outils dans Forge.",
            (1.0, 5.0),
            _NO_TOOLS,
        ),
        _gpt(
            "gpt-6-luna",
            "GPT-6 Luna",
            "Modèle le moins cher d'OpenAI, sans appels d'outils dans Forge.",
            (0.10, 0.50),
            _NO_TOOLS,
        ),
        ModelEntry(
            id="ollama:qwen3:1.7b",
            provider="ollama",
            model_name="qwen3:1.7b",
            display_name="Qwen3 1.7B (local)",
            description="Modèle local hébergé par la plateforme : les messages ne la quittent pas.",
            # No "tools": in the T039 live measure (2026-11-27) it did not call the tool and made
            # the answer up. Declared only once a live test proves it (decision Q4, revised).
            capabilities=frozenset({"streaming"}),
            context_window=16_384,  # `num_ctx`, fixed by the platform (CPU-friendly)
            max_output_tokens=8_192,
            pricing="platform",
            cost=None,
            data_destination="platform",
            refused_settings=frozenset(),
            reasoning=False,  # no <think> tags in the text, faster on CPU (plan R13)
        ),
    )
)


def _is_set(value: SecretStr | str | None) -> bool:
    if isinstance(value, SecretStr):
        return bool(value.get_secret_value().strip())
    return bool(value and value.strip())


def provider_configured(provider: Provider, settings: Settings) -> bool:
    """FR-4: a provider is configured when its key (the local model: its URL) is set."""
    match provider:
        case "anthropic":
            return _is_set(settings.anthropic_api_key)
        case "google_genai":
            return _is_set(settings.google_api_key)
        case "openai":
            return _is_set(settings.openai_api_key)
        case "ollama":
            return _is_set(settings.ollama_base_url)


def model_status(entry: ModelEntry, settings: Settings) -> ModelStatus:
    """Status of an entry, without any network call (FR-4, P2)."""
    if entry.retired:
        return "retired"
    if not provider_configured(entry.provider, settings):
        return "provider_not_configured"
    return "available"
