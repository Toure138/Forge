"""Agent registry, agent x model (spec 003, T008; plan P10, FR-20, FR-30)."""

import asyncio
import dataclasses
import inspect
from typing import Any
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatResult

from app.agents import registry as registry_module
from app.agents.assistant import graph as assistant
from app.agents.blocks.limits import OUTPUT_TOKENS
from app.agents.registry import AGENTS, AgentRegistry
from app.core.llm import MeteredModel, ModelEntry, bounded
from app.db.tables import CONFIGURED_AGENT_NAME
from app.services.spending import SpendingRefused
from tests.factories import World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeEntryModel, FakeModels
from tests.fakes.spending import FakeAccount

CLAUDE = TEST_CATALOG.require("anthropic:claude-opus-5-5")
GEMINI = TEST_CATALOG.require("google_genai:gemini-test")


async def test_each_run_gets_its_own_account() -> None:
    """Spec 013 (FR-6, FR-9, AC-4): the client of the provider is shared, never the account: two
    people who write at the same time each pay for their own calls, and the limit of one does not
    stop the other."""
    both = asyncio.Barrier(2)

    class Together(FakeEntryModel):
        async def _agenerate(self, *args: Any, **kwargs: Any) -> ChatResult:
            await both.wait()
            return self._generate(*args, **kwargs)

    built: list[Together] = []

    def models(entry: ModelEntry) -> Together:
        built.append(Together(model_id=entry.id, messages=iter([AIMessage("Bonjour")] * 9)))
        return built[-1]

    registry = AgentRegistry(models)
    eve, carole, dan = FakeAccount(), FakeAccount(), FakeAccount(calls_left=0)
    short, long = "Bonjour", "Bonjour " * 1_000
    graphs = [registry.get("assistant", GEMINI, account) for account in (eve, carole, dan)]
    await asyncio.gather(
        *(
            graph.ainvoke({"messages": [HumanMessage(text)]})
            for graph, text in zip(graphs[:2], (short, long), strict=True)
        )
    )
    assert len(built) == 1
    assert len(eve.events) == len(carole.events) == 2 and not eve.open and not carole.open
    assert carole.reserved[0] - eve.reserved[0] == len(long) - len(short)  # 1 $ per million

    with pytest.raises(SpendingRefused):
        await graphs[2].ainvoke({"messages": [HumanMessage(short)]})
    assert len(built[0]._calls) == 2
    assert len({id(graph) for graph in graphs}) == 3


@pytest.mark.parametrize("name", list(AGENTS))
def test_every_agent_receives_a_metered_model(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-8, AC-6: whatever the agent, its model carries the account; a paid model without one
    does not reach it. The Analyst tries again by itself, under the approved maximum (R3)."""
    given: list[Any] = []
    spec = dataclasses.replace(AGENTS[name], build=lambda model, _: given.append(model))
    monkeypatch.setitem(AGENTS, name, spec)
    # The assistant is built apart, with its external tools (spec 024).
    monkeypatch.setattr(assistant, "build", lambda model, *_: given.append(model))
    registry, account = AgentRegistry(FakeModels(), missions=True), FakeAccount()
    registry.get(name, GEMINI, account)
    with pytest.raises(ValueError, match="needs an account"):
        registry.get(name, GEMINI, None)
    (model,) = given
    assert isinstance(model, MeteredModel)
    assert model._account is account
    assert model._retries == (0 if name not in ("assistant", "rag") else 2)
    assert model.max_output_tokens == _MOST.get(name, 16_000)


_MOST = {"choice": 1_000, "variables": 4_000, "hands": 8_000, "photo": 12_000, "guide": 4_000}


def test_model_built_once_per_model_id() -> None:
    models = FakeModels()
    registry = AgentRegistry(models)
    for _ in range(3):
        registry.get("assistant", CLAUDE, FakeAccount())
        registry.get("rag", GEMINI, FakeAccount())
    assert models.built == [CLAUDE.id, GEMINI.id]
    assert models.calls == []  # building a graph calls no model


def test_model_is_built_once_per_output_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spec 012 (plan « Appels au modèle »), spec 013: every agent runs on a capped model, with a
    single attempt; the agents with the same cap share theirs."""
    rag = AGENTS["rag"]
    for name, cap in (("same-cap", 16_000), ("lower-cap", 2_000)):
        spec = dataclasses.replace(rag, name=name, max_output_tokens=cap)
        monkeypatch.setitem(AGENTS, name, spec)
    models = FakeModels()
    registry = AgentRegistry(models)

    for name in ("rag", "same-cap", "assistant", "lower-cap", "rag"):
        registry.get(name, GEMINI, FakeAccount())

    assert models.entries == [bounded(GEMINI, 16_000), bounded(GEMINI, 2_000)]


def test_built_in_agents_are_capped_and_may_run_on_a_platform_model() -> None:
    """Spec 013, Q6: an answer of `assistant` and `rag` (and of the configured agents, which run on
    it) is at most 16 000 tokens long. A model of the platform, without a price, still runs them:
    a paid model needs one whatever the agent (`model_gateway`)."""
    for name in ("assistant", "rag"):
        assert AGENTS[name].max_output_tokens == 16_000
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
        assert registry.get("assistant", entry, FakeAccount()).checkpointer is None
    assert list(inspect.signature(AgentRegistry).parameters) == [
        "models",
        "missions",
        "summary_tokens",
    ]
    assert "InMemorySaver" not in inspect.getsource(registry_module)


def test_assistant_requires_tool_calls() -> None:
    assert frozenset({"tools"}) == assistant.REQUIRED_CAPABILITIES
    assert AGENTS["assistant"].required_capabilities == assistant.REQUIRED_CAPABILITIES
    listed = {spec.name: spec for spec in AgentRegistry(FakeModels()).list()}
    assert listed["assistant"].required_capabilities == frozenset({"tools"})


def test_unknown_agent_raises_key_error() -> None:
    models = FakeModels()
    with pytest.raises(KeyError):
        AgentRegistry(models).get("nope", CLAUDE, FakeAccount())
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
    AgentRegistry(models).get("rag", local, None)  # of the platform: no account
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
    assert registry.get("rag", CLAUDE, FakeAccount()).checkpointer is None


def test_analyst_is_bounded_and_needs_an_approval() -> None:
    """Spec 012 (plan « Coût maximal »): the most a call can cost holds only for a model with a
    known price, capped at the output its meter reserves; and no run reads before an approval."""
    analyst = AGENTS["analyst"]
    assert analyst.uses_knowledge_bases is True
    assert analyst.persistence == "messages"
    assert analyst.required_capabilities == frozenset({"tools"})
    assert analyst.requires_known_price is True
    assert analyst.max_output_tokens == OUTPUT_TOKENS
    assert [spec.name for spec in AGENTS.values() if spec.requires_approval] == [
        "analyst",
        "mission",
    ]


@pytest.mark.parametrize("call", ["invoke", "stream"])
def test_unlisted_agent_is_unknown_to_its_callers(world: World, call: str) -> None:
    """Spec 018 (plan « Registre »; FR-3): the graph of the workflows has its models and its account
    like any agent, but it runs a workflow only: `/agents` does not show it, and a message to it
    answers exactly as to an agent that does not exist, whatever the message."""
    spec = AGENTS["workflow"]
    assert (spec.listed, spec.requires_known_price, spec.retries) == (False, True, 0)
    assert spec.required_capabilities == frozenset()
    assert spec.max_output_tokens == OUTPUT_TOKENS
    hidden = [name for name, known in AGENTS.items() if not known.listed]
    assert hidden == [
        "workflow",
        "choice",
        "variables",
        "hands",
        "photo",
        "guide",
        "workflow-proposal",
    ]
    assert AgentRegistry(FakeModels()).get("workflow", GEMINI, FakeAccount()).checkpointer is None

    carole = world.client_as(world.carole, world.acme)
    names = [agent["name"] for agent in carole.get("/api/agents").json()]
    assert names == ["assistant", "rag", "analyst"]
    base = str(world.kb("Contrats", world.acme, members={world.carole: "owner"}).id)
    for body in (
        {"message": "Bonjour"},
        {"message": "Bonjour", "knowledge_base_ids": [base]},
        {"message": "Bonjour", "knowledge_base_ids": [base], "thread_id": str(uuid4())},
        {"message": ""},
    ):
        known, unknown = (
            carole.post(f"/api/agents/{name}/{call}", json=body) for name in ("workflow", "nope")
        )
        assert unknown.status_code == (404 if body["message"] else 422)
        assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
        assert known.headers["content-type"] == unknown.headers["content-type"]
    assert world.query(world.acme, "SELECT * FROM conversations") == []

    models = carole.get("/api/agents/workflow/models", params={"knowledge_base_ids": base})
    assert models.status_code == 200
    ids = [model["id"] for model in models.json()["models"]]
    assert CLAUDE.id in ids
    assert "ollama:local-notools" not in ids  # no known price


def test_configured_is_a_reserved_name() -> None:
    """Spec 009 (plan « Modèle de données »): the conversations of the configured agents carry this
    agent name. A built-in agent of that name could continue them, without the checks of
    `require_agent`: `/agents/configured` must stay an unknown agent."""
    assert CONFIGURED_AGENT_NAME == "configured"
    assert CONFIGURED_AGENT_NAME not in AGENTS
    assert all(spec.name != CONFIGURED_AGENT_NAME for spec in AGENTS.values())


@pytest.mark.parametrize(("tokens", "summaries"), [(None, 0), (5_000, 1)])
async def test_the_assistant_summarizes_from_the_size_that_is_set(
    tokens: int | None, summaries: int
) -> None:
    """Spec 038, FR-11: about 12 000 tokens of earlier exchanges, then what their summary leaves."""
    long = "Le bail prévoit un préavis de trois mois. " * 200
    models = FakeModels(default=lambda messages: AIMessage("D'accord"), usage=(1_000, 50))
    registry = AgentRegistry(models, summary_tokens=tokens)
    turns = [m for _ in range(6) for m in (HumanMessage(long), AIMessage("Noté"))]
    graph = registry.get("assistant", GEMINI, FakeAccount())
    await graph.ainvoke({"messages": [*turns, HumanMessage("Quel est le préavis ?")]})
    assert len(models.received) == 1 + summaries
    sent = "".join(message.text for message in models.received[-1])
    assert (sent.count(long) < 6) is bool(summaries)
