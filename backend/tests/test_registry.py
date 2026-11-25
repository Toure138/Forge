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
