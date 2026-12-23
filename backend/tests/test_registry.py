"""Agent registry, agent x model (spec 003, T008; plan P10, FR-20, FR-30)."""

import dataclasses
import inspect

import pytest

from app.agents import registry as registry_module
from app.agents.assistant import graph as assistant
from app.agents.blocks.limits import OUTPUT_TOKENS
from app.agents.registry import AGENTS, AgentRegistry
from app.core.llm import bounded
from app.db.tables import CONFIGURED_AGENT_NAME
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeModels

CLAUDE = TEST_CATALOG.require("anthropic:claude-opus-5-5")
GEMINI = TEST_CATALOG.require("google_genai:gemini-test")


def test_graph_compiled_once_per_agent_and_model() -> None:
    registry = AgentRegistry(FakeModels())
    claude_graph = registry.get("assistant", CLAUDE)
    assert registry.get("assistant", CLAUDE) is claude_graph
    gemini_graph = registry.get("assistant", GEMINI)
    assert gemini_graph is not claude_graph
    assert registry.get("assistant", GEMINI) is gemini_graph


def test_model_built_once_per_model_id() -> None:
    models = FakeModels()
    registry = AgentRegistry(models)
    for _ in range(3):
        registry.get("assistant", CLAUDE)
        registry.get("assistant", GEMINI)
    assert models.built == [CLAUDE.id, GEMINI.id]
    assert models.calls == []  # building a graph calls no model


def test_model_is_built_once_per_output_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spec 012 (plan « Appels au modèle »): an agent with an output cap runs on a model of its
    own, capped and with a single attempt; the agents without one keep the model of the catalog
    entry, unchanged, and agents with the same cap share theirs."""
    rag = AGENTS["rag"]
    for name, cap in (("capped", 16_000), ("same-cap", 16_000), ("lower-cap", 2_000)):
        spec = dataclasses.replace(rag, name=name, max_output_tokens=cap)
        monkeypatch.setitem(AGENTS, name, spec)
    models = FakeModels()
    registry = AgentRegistry(models)

    for name in ("capped", "rag", "same-cap", "assistant", "lower-cap", "capped"):
        registry.get(name, GEMINI)

    assert models.entries == [bounded(GEMINI, 16_000), GEMINI, bounded(GEMINI, 2_000)]
    assert registry.get("capped", GEMINI) is registry.get("capped", GEMINI)


def test_built_in_agents_have_neither_output_cap_nor_price_requirement() -> None:
    """Spec 012, FR-18: `assistant` and `rag` (and the configured agents, which run on them) keep
    their answers and their models."""
    for name in ("assistant", "rag"):
        assert AGENTS[name].max_output_tokens is None
        assert AGENTS[name].requires_known_price is False


def test_registry_builds_nothing_until_asked() -> None:
    models = FakeModels()
    AgentRegistry(models).list()
    assert models.built == []


def test_assistant_compiled_without_checkpointer() -> None:
    """Spec 004 (FR-61, plan P17): the registry compiles every graph WITHOUT a checkpointer, and
    takes none (no more shared `InMemorySaver`, lost on restart): each run of `assistant` copies
    its graph with a checkpointer of its own, on a dedicated connection
    (`app.agents.checkpoints.conversation_checkpointer`)."""
    registry = AgentRegistry(FakeModels())
    for entry in (CLAUDE, GEMINI):
        assert registry.get("assistant", entry).checkpointer is None
    assert list(inspect.signature(AgentRegistry).parameters) == ["models"]
    assert "InMemorySaver" not in inspect.getsource(registry_module)


def test_assistant_requires_tool_calls() -> None:
    assert frozenset({"tools"}) == assistant.REQUIRED_CAPABILITIES
    assert AGENTS["assistant"].required_capabilities == assistant.REQUIRED_CAPABILITIES
    listed = {spec.name: spec for spec in AgentRegistry(FakeModels()).list()}
    assert listed["assistant"].required_capabilities == frozenset({"tools"})


def test_unknown_agent_raises_key_error() -> None:
    models = FakeModels()
    with pytest.raises(KeyError):
        AgentRegistry(models).get("nope", CLAUDE)
    assert models.built == []


def test_rag_requires_no_capability() -> None:
    """Spec 004, FR-42, AC-69: no tool, so a model without tool calls can run `rag`."""
    from app.agents.rag import graph as rag

    assert frozenset() == rag.REQUIRED_CAPABILITIES
    assert AGENTS["rag"].required_capabilities == frozenset()
    assert (
        AGENTS["rag"].description == "Answers from your knowledge bases, with verified citations."
    )
    local = TEST_CATALOG.require("ollama:local-notools")
    models = FakeModels()
    AgentRegistry(models).get("rag", local)
    assert models.built == [local.id]


def test_agent_specs_declare_knowledge_bases_and_persistence() -> None:
    """Spec 004 (plan « Changements pour assistant »): `assistant` keeps its memory by a
    checkpointer (given per run by the route, T052) and has no knowledge base; `rag` works on
    knowledge bases and keeps its memory as messages, so it never gets any checkpointer (its state
    holds passage texts, FR-62)."""
    assert AGENTS["assistant"].uses_knowledge_bases is False
    assert AGENTS["assistant"].persistence == "checkpointer"
    assert AGENTS["rag"].uses_knowledge_bases is True
    assert AGENTS["rag"].persistence == "messages"
    names = [spec.name for spec in AgentRegistry(FakeModels()).list()]
    assert names == ["assistant", "rag", "analyst"]

    registry = AgentRegistry(FakeModels())
    assert registry.get("rag", CLAUDE).checkpointer is None
    assert registry.get("rag", CLAUDE) is registry.get("rag", CLAUDE)
    assert registry.get("rag", GEMINI) is not registry.get("rag", CLAUDE)


def test_analyst_is_bounded_and_needs_an_approval() -> None:
    """Spec 012 (plan « Coût maximal »): the most a call can cost holds only for a model with a
    known price, capped at the output its meter reserves; and no run reads before an approval."""
    analyst = AGENTS["analyst"]
    assert analyst.uses_knowledge_bases is True
    assert analyst.persistence == "messages"
    assert analyst.required_capabilities == frozenset({"tools"})
    assert analyst.requires_known_price is True
    assert analyst.max_output_tokens == OUTPUT_TOKENS
    assert [spec.name for spec in AGENTS.values() if spec.requires_approval] == ["analyst"]


def test_configured_is_a_reserved_name() -> None:
    """Spec 009 (plan « Modèle de données »): the conversations of the configured agents carry this
    agent name. A built-in agent of that name could continue them, without the checks of
    `require_agent`: `/agents/configured` must stay an unknown agent."""
    assert CONFIGURED_AGENT_NAME == "configured"
    assert CONFIGURED_AGENT_NAME not in AGENTS
    assert all(spec.name != CONFIGURED_AGENT_NAME for spec in AGENTS.values())
