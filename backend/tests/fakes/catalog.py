"""Test model catalog (spec 003, plan P13, FR-34).

`TEST_CATALOG` covers the four providers, the three statuses (with `TEST_KEYS` and a loopback
`OLLAMA_BASE_URL` set, every entry is available except the retired one) and different
capabilities. It keeps the real platform default entry, `anthropic:claude-opus-5-5`, so that the
tests of specs 000 and 001 run unchanged. `TEST_CATALOG_V2` adds one Gemini model (AC-11).
"""

import dataclasses
from typing import Final, Literal

from app.core.llm import PLATFORM_CATALOG, Catalog, ModelEntry
from app.core.llm.catalog import ModelCost

# Recognizable fake keys (AC-30): a test can assert that none of them leaks anywhere. Keyed by
# `Settings` field: `settings_for_tests(**TEST_KEYS)`.
TEST_KEYS: Final[dict[str, str]] = {
    "anthropic_api_key": "canary-anthropic-7f3c9e1a",
    "google_api_key": "canary-google-4b8d2f6c",
    "openai_api_key": "canary-openai-9a1e5d3b",
}

_COST = ModelCost(input_usd_per_mtok=1.0, output_usd_per_mtok=2.0)

TEST_CATALOG: Final[Catalog] = Catalog(
    (
        PLATFORM_CATALOG.require("anthropic:claude-opus-5-5"),
        ModelEntry(
            id="anthropic:claude-retired-test",
            provider="anthropic",
            model_name="claude-retired-test",
            display_name="Claude retiré (test)",
            description="Modèle Claude retiré du catalogue.",
            capabilities=frozenset({"tools", "streaming", "reasoning"}),
            context_window=200_000,
            max_output_tokens=32_000,
            pricing="per_token",
            cost=_COST,
            data_destination="anthropic",
            refused_settings=frozenset(
                {"temperature", "thinking_budget", "thinking_disabled", "forced_tool_choice"}
            ),
            reasoning=None,
            retired=True,
        ),
        ModelEntry(
            id="google_genai:gemini-test",
            provider="google_genai",
            model_name="gemini-test",
            display_name="Gemini (test)",
            description="Modèle Gemini de test.",
            capabilities=frozenset({"tools", "streaming", "reasoning"}),
            context_window=1_048_576,
            max_output_tokens=65_536,
            pricing="per_token",
            cost=_COST,
            data_destination="google",
            refused_settings=frozenset({"thinking_budget"}),
            reasoning="medium",
            max_retries=3,
        ),
        ModelEntry(
            id="openai:gpt-test",
            provider="openai",
            model_name="gpt-test",
            display_name="GPT (test)",
            description="Modèle OpenAI de test.",
            capabilities=frozenset({"tools", "streaming", "reasoning"}),
            context_window=400_000,
            max_output_tokens=128_000,
            pricing="per_token",
            cost=_COST,
            data_destination="openai",
            refused_settings=frozenset({"temperature"}),
            reasoning="medium",
        ),
        ModelEntry(
            id="openai:gpt-unpriced-test",
            provider="openai",
            model_name="gpt-unpriced-test",
            display_name="GPT sans prix (test)",
            description="Modèle OpenAI de test, au prix non communiqué.",
            capabilities=frozenset({"tools", "streaming", "reasoning"}),
            context_window=400_000,
            max_output_tokens=128_000,
            pricing="unconfirmed",  # « prix non communiqué »: never usable (spec 013, FR-8)
            cost=None,
            data_destination="openai",
            refused_settings=frozenset({"temperature"}),
            reasoning="medium",
        ),
        ModelEntry(
            id="ollama:local-test",
            provider="ollama",
            model_name="local-test",
            display_name="Local (test)",
            description="Modèle local de test, avec appels d'outils.",
            capabilities=frozenset({"tools", "streaming"}),
            context_window=16_384,
            max_output_tokens=8_192,
            pricing="platform",
            cost=None,
            data_destination="platform",
            refused_settings=frozenset(),
            reasoning=False,
        ),
        ModelEntry(
            id="ollama:local-notools",
            provider="ollama",
            model_name="local-notools",
            display_name="Local sans outils (test)",
            description="Modèle local de test, sans appels d'outils.",
            capabilities=frozenset({"streaming"}),
            context_window=8_192,
            max_output_tokens=4_096,
            pricing="platform",
            cost=None,
            data_destination="platform",
            refused_settings=frozenset(),
            reasoning=False,
        ),
    )
)

TEST_CATALOG_V2: Final[Catalog] = Catalog(
    (
        *TEST_CATALOG.entries,
        dataclasses.replace(
            TEST_CATALOG.require("google_genai:gemini-test"),
            id="google_genai:gemini-test-2",
            model_name="gemini-test-2",
            display_name="Gemini 2 (test)",
            description="Modèle Gemini ajouté au catalogue (version 2).",
        ),
    )
)


def retired(catalog: Catalog, model_id: str) -> Catalog:
    """A new catalog where `model_id` is retired (the operator's gesture, FR-5)."""
    catalog.require(model_id)
    return Catalog(
        tuple(
            dataclasses.replace(entry, retired=True) if entry.id == model_id else entry
            for entry in catalog.entries
        )
    )


# A cheap model, that the automatic choice may ask for facts, and one of each strength (spec 038).
FREE_FAST: Final = "google_genai:gemini-fast-test"
FREE_CATALOG: Final = Catalog(
    (
        *TEST_CATALOG.entries,
        dataclasses.replace(
            TEST_CATALOG.require("google_genai:gemini-test"),
            id=FREE_FAST,
            model_name="gemini-fast-test",
            display_name="Gemini rapide (test)",
            cost=ModelCost(input_usd_per_mtok=0.1, output_usd_per_mtok=0.4),
        ),
    )
)
FREE_RANKS: Final[dict[Literal["fast", "balanced", "strong"], str]] = {
    "fast": FREE_FAST,
    "balanced": "google_genai:gemini-test",
    "strong": "anthropic:claude-opus-5-5",
}
