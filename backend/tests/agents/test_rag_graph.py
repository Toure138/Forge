"""The RAG agent's fixed graph (spec 004, T045; plan P11, « Conception de l'agent »; FR-41,
FR-42, FR-48, FR-50, AC-51, AC-54; review m1 of spec 003).

`retrieve` -> (`no_documents` | `generate` -> `verify`) -> end. No tool and no `bind_tools`: a
tool call returned by the model is ignored. The dependencies (search, still citable) come from the
run's context (`RagContext`), never from the state. Steps are written to the `custom` stream;
tokens come only from `generate`. A failure of the search or of the check becomes a
`RetrievalError`, which is neither a `ConnectionError` nor a `TimeoutError` (so it is never taken
for a provider failure).
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, fields
from typing import Any, get_type_hints
from uuid import UUID

import pytest
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, SystemMessage
from langchain_core.outputs import ChatResult
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import PrivateAttr

from app.agents.rag import graph as rag
from app.agents.rag.citations import short_id
from app.agents.rag.context import RagContext, RetrievalError
from app.agents.rag.graph import RagState
from app.agents.registry import AgentRegistry
from app.core.llm import ModelEntry, classify_provider_error
from app.services.search import Passage
from tests.agents import make_passage
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeEntryModel

USABLE = [entry for entry in TEST_CATALOG.entries if not entry.retired]
CLAUDE = TEST_CATALOG.require("anthropic:claude-opus-5-5")


class RecordingModel(FakeEntryModel):
    """A fake model that records `bind_tools` and every request it receives."""

    _bound: list[Any] = PrivateAttr(default_factory=list)
    _requests: list[tuple[list[BaseMessage], dict[str, Any]]] = PrivateAttr(default_factory=list)

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "RecordingModel":
        self._bound.append((tools, kwargs))
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self._requests.append((list(messages), dict(kwargs)))
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


class RecordingModels:
    """Model factory: every model answers `replies` (its own copy) and records its requests."""

    def __init__(self, *replies: AIMessage | str) -> None:
        self.replies = replies
        self.calls: list[str] = []
        self.models: dict[str, RecordingModel] = {}

    def __call__(self, entry: ModelEntry) -> BaseChatModel:
        model = RecordingModel(
            model_id=entry.id,
            messages=iter([r if isinstance(r, AIMessage) else AIMessage(r) for r in self.replies]),
        )
        model._calls = self.calls
        self.models[entry.id] = model
        return model


@dataclass
class Probe:
    """The dependencies of a run, scripted: what `search` returns, what is still citable."""

    passages: list[Passage]
    citable: set[UUID] | None = None  # None: every passage found
    search_error: Exception | None = None
    citable_error: Exception | None = None
    searches: int = 0
    asked: list[list[UUID]] = field(default_factory=list)

    async def search(self) -> Sequence[Passage]:
        self.searches += 1
        if self.search_error is not None:
            raise self.search_error
        return self.passages

    async def still_citable(self, chunk_ids: Sequence[UUID]) -> Collection[UUID]:
        self.asked.append(list(chunk_ids))
        if self.citable_error is not None:
            raise self.citable_error
        citable = {p.chunk_id for p in self.passages} if self.citable is None else self.citable
        return citable & set(chunk_ids)

    def context(self, top_k: int = 8) -> RagContext:
        return RagContext(search=self.search, still_citable=self.still_citable, top_k=top_k)


def _ref(passage: Passage) -> str:
    return f"[{short_id(passage.chunk_id)}]"


def _graph(models: RecordingModels, entry: ModelEntry = CLAUDE) -> Any:
    return AgentRegistry(models).get("rag", entry)


def _input(question: str = "Quel est le préavis ?") -> dict[str, Any]:
    return {"question": question, "history": []}


@pytest.mark.parametrize("entry", USABLE, ids=[entry.id for entry in USABLE])
async def test_no_tool_is_offered(entry: ModelEntry) -> None:
    """AC-51: for every usable model, nothing is bound and no tool reaches the model."""
    passage = make_passage()
    models = RecordingModels(f"Trois mois {_ref(passage)}.")
    graph = _graph(models, entry)

    state = await graph.ainvoke(_input(), context=Probe([passage]).context())

    model = models.models[entry.id]
    assert model._bound == []
    assert models.calls == [entry.id]
    ((messages, kwargs),) = model._requests
    assert not {"tools", "tool_choice", "functions", "function_call"} & set(kwargs)
    assert isinstance(messages[0], SystemMessage)
    assert state["outcome"] == "answered"
    assert set(graph.get_graph().nodes) == {
        "__start__",
        "retrieve",
        "no_documents",
        "generate",
        "verify",
        "__end__",
    }


async def test_tool_calls_from_model_are_ignored() -> None:
    """AC-51: a tool call returned anyway executes nothing, and the answer follows FR-45."""
    passage = make_passage()
    call = {"name": "delete_document", "args": {"id": str(passage.document_id)}, "id": "c1"}
    models = RecordingModels(
        AIMessage(content=f"Trois mois {_ref(passage)}.", tool_calls=[call]),
        AIMessage(content="", tool_calls=[call]),
    )
    graph = _graph(models)

    updates = [
        update
        async for update in graph.astream(
            _input(), context=Probe([passage]).context(), stream_mode="updates"
        )
    ]
    assert [next(iter(update)) for update in updates] == ["retrieve", "generate", "verify"]
    final = updates[-1]["verify"]
    assert final["outcome"] == "answered"
    assert final["answer"] == "Trois mois [1]."
    assert models.calls == [CLAUDE.id]  # one model turn: no tool loop

    only_call = await graph.ainvoke(_input(), context=Probe([passage]).context())
    assert only_call["outcome"] == "no_source"
    assert only_call["answer"] == ""
    assert models.calls == [CLAUDE.id, CLAUDE.id]


async def test_no_passage_goes_to_no_documents_without_model() -> None:
    """FR-48, AC-54 (graph side): no passage -> `no_documents`, no model, no check."""
    models = RecordingModels("jamais appelé")
    probe = Probe([])
    graph = _graph(models)

    updates = [
        update
        async for update in graph.astream(_input(), context=probe.context(), stream_mode="updates")
    ]

    assert [next(iter(update)) for update in updates] == ["retrieve", "no_documents"]
    assert updates[-1]["no_documents"] == {
        "answer": "",
        "outcome": "no_documents",
        "citations": [],
        "citations_removed": 0,
    }
    assert models.calls == []
    assert probe.searches == 1
    assert probe.asked == []


async def test_steps_emitted_in_order() -> None:
    """FR-50: the steps, with the number of passages and of documents found."""
    first = make_passage("un")
    same_document = make_passage("deux", document_id=first.document_id)
    other = make_passage("trois")
    models = RecordingModels(f"Trois mois {_ref(first)}.")
    graph = _graph(models)

    steps = [
        chunk
        async for chunk in graph.astream(
            _input(), context=Probe([first, same_document, other]).context(), stream_mode="custom"
        )
    ]
    assert steps == [
        {"event": "step", "data": {"name": "retrieval", "status": "start"}},
        {
            "event": "step",
            "data": {"name": "retrieval", "status": "end", "passages": 3, "documents": 2},
        },
        {"event": "step", "data": {"name": "generation"}},
        {"event": "step", "data": {"name": "verification"}},
    ]

    empty = [
        chunk
        async for chunk in graph.astream(
            _input(), context=Probe([]).context(), stream_mode="custom"
        )
    ]
    assert empty == [
        {"event": "step", "data": {"name": "retrieval", "status": "start"}},
        {
            "event": "step",
            "data": {"name": "retrieval", "status": "end", "passages": 0, "documents": 0},
        },
    ]


async def test_tokens_only_from_generate_node() -> None:
    """The streamed fragments all come from `generate`, between the generation and the
    verification steps; the verified answer comes with the end of the run."""
    passage = make_passage()
    draft = f"Le préavis est de trois mois {_ref(passage)}."
    graph = _graph(RecordingModels(draft))

    events: list[tuple[str, Any]] = []
    async for mode, chunk in graph.astream(
        _input(), context=Probe([passage]).context(), stream_mode=["messages", "custom", "values"]
    ):
        events.append((mode, chunk))

    tokens = [chunk for mode, chunk in events if mode == "messages"]
    assert len(tokens) > 1
    assert all(meta["langgraph_node"] == "generate" for _, meta in tokens)
    assert all(isinstance(message, AIMessageChunk) for message, _ in tokens)
    assert "".join(str(message.text) for message, _ in tokens) == draft
    kinds = [
        chunk["data"]["name"] if mode == "custom" else mode
        for mode, chunk in events
        if mode in {"custom", "messages"}
    ]
    first_token, last_token = (
        kinds.index("messages"),
        len(kinds) - 1 - kinds[::-1].index("messages"),
    )
    assert kinds.index("generation") < first_token
    assert kinds.index("verification") > last_token
    final = [chunk for mode, chunk in events if mode == "values"][-1]
    assert final["answer"] == "Le préavis est de trois mois [1]."
    assert final["draft"] == draft


async def test_verify_checks_only_cited_passages_and_drops_deleted_ones() -> None:
    """AC-42 (graph side): `still_citable` is asked about the cited passages, once; a passage
    deleted since the search is not cited."""
    kept, deleted, unused = make_passage("un"), make_passage("deux"), make_passage("trois")
    probe = Probe([kept, deleted, unused], citable={kept.chunk_id, unused.chunk_id})
    graph = _graph(RecordingModels(f"A {_ref(deleted)}, B {_ref(kept)} [7]."))

    state = await graph.ainvoke(_input(), context=probe.context())

    assert probe.asked == [[deleted.chunk_id, kept.chunk_id]]
    assert state["answer"] == "A, B [1]."
    assert [c.chunk_id for c in state["citations"]] == [kept.chunk_id]
    assert state["citations_removed"] == 2

    probe_not_found = Probe([kept])
    graph = _graph(RecordingModels(f"[NOT_FOUND] Rien {_ref(kept)}."))
    state = await graph.ainvoke(_input(), context=probe_not_found.context())
    assert state["outcome"] == "not_found"
    assert probe_not_found.asked == []  # nothing cited, nothing to ask


async def test_passages_bounded_by_top_k() -> None:
    """Never more than `top_k` passages reach the model, whatever the search returns."""
    passages = [make_passage(f"passage {i}") for i in range(10)]
    models = RecordingModels(f"A {_ref(passages[0])}.")
    graph = _graph(models)

    state = await graph.ainvoke(_input(), context=Probe(passages).context(top_k=3))

    assert state["passages"] == passages[:3]
    ((messages, _),) = models.models[CLAUDE.id]._requests
    assert str(messages[-1].content).count("<passage ") == 3


def test_retrieval_error_is_neither_connection_nor_timeout_error() -> None:
    assert issubclass(RetrievalError, Exception)
    assert not issubclass(RetrievalError, ConnectionError)
    assert not issubclass(RetrievalError, TimeoutError)
    assert not issubclass(RetrievalError, OSError)


@pytest.mark.parametrize(
    ("where", "error"),
    [
        ("search", ConnectionError("database unreachable")),
        ("search", TimeoutError()),
        ("still_citable", TimeoutError()),
        ("still_citable", ConnectionResetError()),
        ("search", RuntimeError("anything")),
    ],
    ids=["search-connection", "search-timeout", "check-timeout", "check-reset", "search-other"],
)
async def test_retrieval_failure_is_a_retrieval_error(where: str, error: Exception) -> None:
    """Review m1 of spec 003 (defense in depth): a failure of the search or of the check is a
    `RetrievalError`, never classified as a provider failure."""
    passage = make_passage()
    models = RecordingModels(f"Trois mois {_ref(passage)}.")
    probe = Probe([passage])
    setattr(probe, f"{'search' if where == 'search' else 'citable'}_error", error)

    with pytest.raises(RetrievalError) as raised:
        await _graph(models).ainvoke(_input(), context=probe.context())

    assert classify_provider_error(raised.value) is None
    assert str(error) not in str(raised.value) or not str(error)
    assert models.calls == ([] if where == "search" else [CLAUDE.id])


async def test_missing_context_is_a_retrieval_error() -> None:
    """LangGraph Studio runs the graph without any `RagContext`: refused before any model."""
    models = RecordingModels("jamais appelé")
    with pytest.raises(RetrievalError, match="RagContext"):
        await _graph(models).ainvoke(_input())
    # A dict (what Studio sends) is turned into a `RagContext` by LangGraph itself, which fails
    # before any node: still no model call.
    with pytest.raises(TypeError, match="RagContext"):
        await _graph(models).ainvoke(_input(), context={"top_k": 8})
    assert models.calls == []


def _plain_data(value: Any) -> bool:
    """Whether `value` is data only: no callable, no context, no connection."""
    if isinstance(value, RagContext) or callable(value):
        return False
    if isinstance(value, dict):
        return all(_plain_data(v) for v in value.values())
    if isinstance(value, list | tuple | set):
        return all(_plain_data(v) for v in value)
    return True


async def test_dependencies_live_in_context_not_state() -> None:
    """The state holds data only (a checkpointer would serialize it); the search and the check
    come from the run's context. The graph has no checkpointer at all: its state holds passage
    texts, which no memory may keep (FR-62)."""
    assert set(get_type_hints(RagState)) == {
        "question",
        "history",
        "passages",
        "draft",
        "answer",
        "outcome",
        "citations",
        "citations_removed",
    }
    assert {f.name for f in fields(RagContext)} == {"search", "still_citable", "top_k"}

    passage = make_passage()
    graph = _graph(RecordingModels(f"Trois mois {_ref(passage)}."))
    assert graph.builder.context_schema is RagContext
    assert graph.checkpointer is None

    state = await graph.ainvoke(_input(), context=Probe([passage]).context())
    assert set(state) <= set(get_type_hints(RagState))
    assert _plain_data(state)

    with pytest.raises(ValueError, match="checkpointer"):
        rag.build(RecordingModels("x")(CLAUDE), InMemorySaver())
