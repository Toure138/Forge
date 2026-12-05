"""Agent registry, agent x model (spec 003, T008; plan P10, FR-20, FR-30)."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.assistant import graph as assistant
from app.agents.registry import AGENTS, AgentRegistry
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


def test_registry_builds_nothing_until_asked() -> None:
    models = FakeModels()
    AgentRegistry(models).list()
    assert models.built == []


def test_checkpointer_shared_across_models() -> None:
    checkpointer = InMemorySaver()
    registry = AgentRegistry(FakeModels(), checkpointer=checkpointer)
    for entry in (CLAUDE, GEMINI):
        assert registry.get("assistant", entry).checkpointer is checkpointer
    default = AgentRegistry(FakeModels())
    assert (
        default.get("assistant", CLAUDE).checkpointer
        is default.get("assistant", GEMINI).checkpointer
    )
    assert isinstance(default.get("assistant", CLAUDE).checkpointer, InMemorySaver)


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
    """Spec 004 (plan « Changements pour assistant »): `assistant` keeps its checkpointer and has
    no knowledge base; `rag` works on knowledge bases and keeps its memory as messages, so it is
    compiled WITHOUT any checkpointer (its state holds passage texts, FR-62)."""
    assert AGENTS["assistant"].uses_knowledge_bases is False
    assert AGENTS["assistant"].persistence == "checkpointer"
    assert AGENTS["rag"].uses_knowledge_bases is True
    assert AGENTS["rag"].persistence == "messages"
    assert [spec.name for spec in AgentRegistry(FakeModels()).list()] == ["assistant", "rag"]

    checkpointer = InMemorySaver()
    registry = AgentRegistry(FakeModels(), checkpointer=checkpointer)
    assert registry.get("assistant", CLAUDE).checkpointer is checkpointer
    assert registry.get("rag", CLAUDE).checkpointer is None
    assert registry.get("rag", CLAUDE) is registry.get("rag", CLAUDE)
    assert registry.get("rag", GEMINI) is not registry.get("rag", CLAUDE)
