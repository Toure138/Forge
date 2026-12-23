"""Agent registry: the only place the API learns which agents exist.

To add an agent: create `app/agents/<name>/graph.py` exposing NAME, DESCRIPTION,
REQUIRED_CAPABILITIES and `build(model, checkpointer)`, then register it in AGENTS.

Spec 004 (plan « Changements pour assistant »): a spec also says whether the agent works on
knowledge bases (`uses_knowledge_bases`: the routes then require them, and refuse them otherwise)
and how a conversation keeps its memory (`persistence`): `checkpointer` (the graph's state, by an
`AsyncPostgresSaver` that the route gives each run, on a connection of its own: T052,
`app.agents.checkpoints`) or `messages` (written by the route; the graph never gets any
checkpointer, since its state holds passage texts that no memory may keep, FR-62). The registry
compiles every graph WITHOUT a checkpointer: the route copies it with the run's
(`graph.copy(update={"checkpointer": saver})`).

Agents never build or choose a model (FR-30): the registry receives a model factory
(`ModelEntry -> BaseChatModel`, `app.core.llm.factory.get_chat_model` in production) and the entry
chosen by the server; it compiles one graph per (agent, model) pair (spec 003, plan P10). An agent
whose cost is bounded (spec 012) runs on a model of its own: `max_output_tokens` caps its output,
and `requires_known_price` leaves out the models that have no price (`model_gateway.decide`).
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.agents.analyst import graph as analyst
from app.agents.assistant import graph as assistant
from app.agents.blocks.limits import OUTPUT_TOKENS
from app.agents.rag import graph as rag
from app.core.llm.catalog import Capability, ModelEntry
from app.core.llm.costs import bounded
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
    # Spec 012: the output cap of each call, reasoning included, with a single attempt per call
    # (None: those of the catalog entry), and whether only a model of known price can run it.
    max_output_tokens: int | None = None
    requires_known_price: bool = False
    # Spec 012: a run only prepares a plan, that the person then approves (`api/analysis_runs.py`):
    # there is no full answer to give at once (`invoke`).
    requires_approval: bool = False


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
    analyst.NAME: AgentSpec(
        analyst.NAME,
        analyst.DESCRIPTION,
        analyst.build,
        analyst.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=True,
        persistence="messages",
        max_output_tokens=OUTPUT_TOKENS,
        requires_known_price=True,
        requires_approval=True,
    ),
}


class AgentRegistry:
    """Builds each model once per (model id, output cap) and each agent once per (agent, model id),
    lazily."""

    def __init__(self, models: ModelFactory):
        self._models = models
        self._built_models: dict[tuple[str, int | None], BaseChatModel] = {}
        self._compiled: dict[tuple[str, str], Any] = {}

    @property
    def models(self) -> ModelFactory:
        """The model factory (production: `partial(get_chat_model, settings=settings)`)."""
        return self._models

    @property
    def built_model_ids(self) -> list[str]:
        return [model_id for model_id, _ in self._built_models]

    def list(self) -> list[AgentSpec]:
        return list(AGENTS.values())

    def spec(self, name: str) -> AgentSpec | None:
        """The spec of agent `name`, None for an unknown agent (nothing is built)."""
        return AGENTS.get(name)

    def get(self, name: str, entry: ModelEntry) -> Any:
        """The compiled graph of agent `name` on the model of `entry`, without any checkpointer.
        KeyError: unknown agent."""
        spec = AGENTS[name]
        key = (name, entry.id)
        if key not in self._compiled:
            self._compiled[key] = spec.build(self._model(entry, spec.max_output_tokens), None)
        return self._compiled[key]

    def _model(self, entry: ModelEntry, output_cap: int | None) -> BaseChatModel:
        key = (entry.id, output_cap)
        if key not in self._built_models:
            self._built_models[key] = self._models(
                entry if output_cap is None else bounded(entry, output_cap)
            )
        return self._built_models[key]
