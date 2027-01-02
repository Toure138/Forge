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
chosen by the server. It is the only one to hold the model of a provider (spec 013, ADR-0015):
an agent receives a `MeteredModel`, which pays each call from the account of the run. The graph is
therefore compiled for each run (a few milliseconds); only the client of the provider, which knows
no one, is kept from one run to the next. `max_output_tokens` caps the output of every call, and
`requires_known_price` leaves out the models that have no price (`model_gateway.decide`).
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.agents.analyst import graph as analyst
from app.agents.assistant import graph as assistant
from app.agents.assistant.external import ExternalTools
from app.agents.blocks.limits import OUTPUT_TOKENS
from app.agents.choice import reader as choice
from app.agents.guide import agent as guide
from app.agents.hands import agent as hands
from app.agents.method import variables
from app.agents.mission import graph as mission
from app.agents.photo import reader as photo
from app.agents.proposal import agent as proposal
from app.agents.rag import graph as rag
from app.agents.workflow import graph as workflow
from app.core.llm.catalog import Capability, ModelEntry
from app.core.llm.closed import ClosedModel
from app.core.llm.costs import bounded
from app.core.llm.factory import ModelFactory
from app.core.llm.metered import RETRY_PAUSES, Account, MeteredModel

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
    # The output cap of each call, reasoning included (specs 012 and 013).
    max_output_tokens: int
    # Spec 012: whether only a model of known price can run it, even one of the platform.
    requires_known_price: bool = False
    # Spec 013: how many times its model asks a busy provider again (0: the agent does it itself).
    retries: int = len(RETRY_PAUSES)
    # Spec 013: whether it calls its model several times at once (sub-agents). A spending limit
    # then ends the run once the calls under way are over (`RunAccount`, `parallel`).
    parallel_calls: bool = False
    # Spec 012: a run only prepares a plan, that the person then approves (`api/plan_runs.py`):
    # there is no full answer to give at once (`invoke`).
    requires_approval: bool = False
    # Specs 018 and 021: whether people talk to it. The graph of the workflows and the proposals are
    # run by their own routes: they are not shown, and a message to them answers like one to an
    # unknown agent.
    listed: bool = True

    def capped(self, entry: ModelEntry) -> ModelEntry:
        """`entry` as this agent calls it: what a call can cost depends on it."""
        return bounded(entry, self.max_output_tokens)


AGENTS: dict[str, AgentSpec] = {
    assistant.NAME: AgentSpec(
        assistant.NAME,
        assistant.DESCRIPTION,
        assistant.build,
        assistant.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=False,
        persistence="checkpointer",
        max_output_tokens=OUTPUT_TOKENS,
        parallel_calls=True,
    ),
    rag.NAME: AgentSpec(
        rag.NAME,
        rag.DESCRIPTION,
        rag.build,
        rag.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=True,
        persistence="messages",
        max_output_tokens=OUTPUT_TOKENS,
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
        retries=0,
        requires_approval=True,
    ),
    # Spec 033: unknown unless `MISSIONS_ENABLED`.
    mission.NAME: AgentSpec(
        mission.NAME,
        mission.DESCRIPTION,
        mission.build,
        mission.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=True,
        persistence="messages",
        max_output_tokens=OUTPUT_TOKENS,
        requires_known_price=True,
        retries=0,
        requires_approval=True,
    ),
    workflow.NAME: AgentSpec(
        workflow.NAME,
        workflow.DESCRIPTION,
        workflow.build,
        workflow.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=True,
        persistence="messages",
        max_output_tokens=OUTPUT_TOKENS,
        requires_known_price=True,
        retries=0,
        listed=False,
    ),
    # Spec 038: not a graph; its route runs it (`choice.FactsReader`), on an entry already capped.
    choice.NAME: AgentSpec(
        choice.NAME,
        choice.DESCRIPTION,
        choice.build,
        choice.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=False,
        persistence="messages",
        max_output_tokens=choice.MOST_OUTPUT,
        requires_known_price=True,
        retries=0,
        listed=False,
    ),
    # Spec 039: not a graph; its route runs it (`variables.VariablesAgent`).
    variables.NAME: AgentSpec(
        variables.NAME,
        variables.DESCRIPTION,
        variables.build,
        variables.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=False,
        persistence="messages",
        max_output_tokens=variables.MOST_OUTPUT,
        requires_known_price=True,
        retries=0,
        listed=False,
    ),
    # Spec 043: not a graph; its route runs it (`hands.HandsAgent`).
    hands.NAME: AgentSpec(
        hands.NAME,
        hands.DESCRIPTION,
        hands.build,
        hands.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=False,
        persistence="messages",
        max_output_tokens=hands.MOST_OUTPUT,
        requires_known_price=True,
        retries=0,
        listed=False,
    ),
    # Spec 048: not a graph; its route runs it (`reader.PhotoReader`).
    photo.NAME: AgentSpec(
        photo.NAME,
        photo.DESCRIPTION,
        photo.build,
        photo.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=False,
        persistence="messages",
        max_output_tokens=photo.MOST_OUTPUT,
        requires_known_price=True,
        retries=0,
        listed=False,
    ),
    # Spec 049: not a graph; its route runs it (`guide.GuideAgent`).
    guide.NAME: AgentSpec(
        guide.NAME,
        guide.DESCRIPTION,
        guide.build,
        guide.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=False,
        persistence="messages",
        max_output_tokens=guide.MOST_OUTPUT,
        requires_known_price=True,
        retries=0,
        listed=False,
    ),
    # Spec 021: not a graph; its route runs it (`proposal.ProposalAgent`).
    proposal.NAME: AgentSpec(
        proposal.NAME,
        proposal.DESCRIPTION,
        proposal.build,
        proposal.REQUIRED_CAPABILITIES,
        uses_knowledge_bases=False,
        persistence="messages",
        max_output_tokens=OUTPUT_TOKENS,
        requires_known_price=True,
        retries=0,
        listed=False,
    ),
}


class AgentRegistry:
    """Builds the client of each model once per (model id, output cap, reasoning), lazily, and each
    agent once per run. The clients stay here: none is given out without an account around it.
    `missions`: whether the agent of the Missions exists here (spec 033). `summary_tokens`: from
    what size on the assistant summarizes its earlier exchanges (spec 038); None: that of
    deepagents."""

    def __init__(
        self, models: ModelFactory, *, missions: bool = False, summary_tokens: int | None = None
    ):
        self._model_factory = models
        self._summary_tokens = summary_tokens
        self._agents = {n: spec for n, spec in AGENTS.items() if missions or n != mission.NAME}
        self._clients: dict[tuple[str, int, str | bool | None], BaseChatModel] = {}

    @property
    def built_model_ids(self) -> list[str]:
        return [model_id for model_id, *_ in self._clients]

    def list(self) -> list[AgentSpec]:
        """The agents to show."""
        return [spec for spec in self._agents.values() if spec.listed]

    def spec(self, name: str) -> AgentSpec | None:
        """The spec of agent `name`, None for an unknown agent (nothing is built)."""
        return self._agents.get(name)

    def get(
        self,
        name: str,
        entry: ModelEntry,
        account: Account | None,
        *,
        external: ExternalTools | None = None,
        alive: Callable[[], Awaitable[None]] | None = None,
    ) -> Any:
        """The graph of agent `name`, compiled for one run on the model of `entry`, whose calls are
        paid by `account`; without any checkpointer. KeyError: unknown agent. ValueError: a paid
        model without an account."""
        spec = self._agents[name]
        if name == assistant.NAME and external is None and entry.provider == "anthropic":
            # Measured on 2027-01-02 with Claude Haiku 5.5: with more effort, a short text can wait
            # 13 s before its first word, 0.6 s at most with this one, for the same length.
            entry = replace(entry, reasoning="medium")
        model = self.model(name, entry, account)
        if external is not None and name != assistant.NAME:
            raise ValueError("External tools are only available for the assistant.")
        if alive is not None and name != assistant.NAME:
            raise ValueError("Conversation guards are only available for the assistant.")
        if name == assistant.NAME:
            return assistant.build(model, None, external, alive, self._summary_tokens)
        return spec.build(model, None)

    def model(self, name: str, entry: ModelEntry, account: Account | None) -> MeteredModel:
        """The model of `entry` as the agent `name` calls it, paid by `account`: for an agent that
        works with several of them (spec 038)."""
        spec = self._agents[name]
        capped = spec.capped(entry)
        return MeteredModel(self._model_client(capped), capped, account, retries=spec.retries)

    def reader(self, name: str) -> Any:
        """Compile only the assistant's graph for state reading, using no provider client."""
        if name != assistant.NAME:
            raise ValueError("Only the assistant has checkpoint history.")
        return assistant.build(ClosedModel(), None)

    def _model_client(self, entry: ModelEntry) -> BaseChatModel:
        key = (entry.id, entry.max_output_tokens, entry.reasoning)
        if key not in self._clients:
            self._clients[key] = self._model_factory(entry)
        return self._clients[key]
