"""Agent registry: the only place the API learns which agents exist.

To add an agent: create `app/agents/<name>/graph.py` exposing NAME, DESCRIPTION,
REQUIRED_CAPABILITIES and `build(model, checkpointer)`, then register it in AGENTS.

Spec 004 (plan « Changements pour assistant »): a spec also says whether the agent works on
knowledge bases (`uses_knowledge_bases`: the routes then require them, and refuse them otherwise)
and how a conversation keeps its memory (`persistence`): `checkpointer` (the graph's state, by the
shared checkpointer) or `messages` (written by the route; the graph is compiled WITHOUT any
checkpointer, since its state holds passage texts that no memory may keep, FR-62).

Agents never build or choose a model (FR-30): the registry receives a model factory
(`ModelEntry -> BaseChatModel`, `app.core.llm.factory.get_chat_model` in production) and the entry
chosen by the server; it compiles one graph per (agent, model) pair (spec 003, plan P10).
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.assistant import graph as assistant
from app.agents.rag import graph as rag
from app.core.llm.catalog import Capability, ModelEntry
from app.core.llm.factory import ModelFactory

Builder = Callable[[BaseChatModel, BaseCheckpointSaver | None], Any]
Persistence = Literal["checkpointer", "messages"]


@dataclass(frozen=True)
class AgentSpec:
    name: str
    description: str
    build: Builder
    # Capabilities a model must have to run this agent (FR-20).
    required_capabilities: frozenset[Capability]
    uses_knowledge_bases: bool
    persistence: Persistence


AGENTS: dict[str, AgentSpec] = {
    assistant.NAME: AgentSpec(
        assistant.NAME,
        assistant.DESCRIPTION,
        assistant.build,
        assistant.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=False,
        persistence="checkpointer",
    ),
    rag.NAME: AgentSpec(
        rag.NAME,
        rag.DESCRIPTION,
        rag.build,
        rag.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=True,
        persistence="messages",
    ),
}


class AgentRegistry:
    """Builds each model once per model id and each agent once per (agent, model id), lazily."""

    def __init__(self, models: ModelFactory, checkpointer: BaseCheckpointSaver | None = None):
        self._models = models
        # In-memory, shared by every graph: a conversation keeps its model, so one checkpoint key
        # never changes graph. Conversations are lost on restart (persistence: spec 004).
        self._checkpointer = checkpointer or InMemorySaver()
        self._built_models: dict[str, BaseChatModel] = {}
        self._compiled: dict[tuple[str, str], Any] = {}

    @property
    def models(self) -> ModelFactory:
        """The model factory (production: `partial(get_chat_model, settings=settings)`)."""
        return self._models

    @property
    def built_model_ids(self) -> list[str]:
        return list(self._built_models)

    def list(self) -> list[AgentSpec]:
        return list(AGENTS.values())

    def spec(self, name: str) -> AgentSpec | None:
        """The spec of agent `name`, None for an unknown agent (nothing is built)."""
        return AGENTS.get(name)

    def get(self, name: str, entry: ModelEntry) -> Any:
        """The compiled graph of agent `name` on the model of `entry`. KeyError: unknown agent."""
        spec = AGENTS[name]
        key = (name, entry.id)
        if key not in self._compiled:
            checkpointer = self._checkpointer if spec.persistence == "checkpointer" else None
            self._compiled[key] = spec.build(self._model(entry), checkpointer)
        return self._compiled[key]

    def _model(self, entry: ModelEntry) -> BaseChatModel:
        if entry.id not in self._built_models:
            self._built_models[entry.id] = self._models(entry)
        return self._built_models[entry.id]
