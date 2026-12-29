"""RAG agent: a fixed LangGraph graph without any tool (spec 004; plan P11, « Conception de
l'agent »; FR-41, FR-42, FR-48, FR-50; spec 008, « Conception de l'agent »).

    START -- follow-up --> contextualize --> retrieve
          -- otherwise --------------------> retrieve
    retrieve -- no passage --> no_documents --> END
             -- k passages --> generate --> verify
    verify -- `not_found`, first attempt --> rephrase
           -- otherwise --> END
    rephrase -- another wording --> retrieve_again -- a new passage --> generate
             -- none --> END                       -- none --> END

- `contextualize` (spec 008): one call that makes a follow-up question stand on its own, for the
  search only; skipped without history; on any failure, the question as written is searched;
- `retrieve`: the search bound by the route (`RagContext.search`), at most `top_k` passages, that
  fit in the room paid for them (`prompts.within_room`, spec 013); no call to the chat model
  (AC-71);
- `no_documents`: outcome `no_documents`, without the model (FR-48, AC-54);
- `generate`: the messages of `prompts.build_messages`, then ONE call to the model, WITHOUT
  `bind_tools`; only its text is kept, a tool call it returns anyway is ignored (AC-51); its
  fragments are the only tokens to show (`stream_mode="messages"`, node `generate`). The only node
  that reads the instructions of a configured agent (spec 009) and `as_table` (spec 027);
- `verify`: asks which cited passages are still citable (`RagContext.still_citable`, one call,
  none without citation), then `citations.verify_citations` (pure);
- `rephrase` and `retrieve_again` (spec 008): one other wording and one other search, once. They
  never see a passage nor an answer. The first answer stands, whole (its passages included), unless
  the second attempt is `answered`: no new passage, a failure or a second « not found » keep it.

Spec 013: only `generate` asks for the model marked as the answer (`MeteredModel.for_answer`),
whose first call was paid before the run. The other calls pay for themselves: one that a spending
limit refuses is a step that fails, hence skipped. `truncated` says that the maximum length stopped
the answer.

At most four calls to the model (spec 008, FR-7). Each node writes its step to the `custom`
stream: `{"event": "step", "data": {...}}`, the data of the SSE `step` event (plan « Événements
SSE »). A step of spec 008 that comes to nothing is told as `skipped`, without its cause (spec 026,
FR-10). The dependencies come from the run's context, never from the state; the graph has NO
checkpointer: its state holds passage texts, which no memory may keep (FR-62). The conversation's
memory is written by the route, as messages.
"""

import logging
from functools import partial
from typing import Any, Literal, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from app.agents.rag.citations import cited_chunk_ids, verify_citations
from app.agents.rag.context import ModelCall, QueryEmbeddingError, RagContext, RetrievalError
from app.agents.rag.prompts import (
    build_messages,
    contextualize_messages,
    rephrase_messages,
    within_room,
)
from app.agents.rag.queries import same_query, search_query
from app.core.llm import MeteredModel, stopped_by_maximum
from app.core.llm.catalog import Capability
from app.schemas.search import Citation
from app.services.conversations import ConversationGone
from app.services.search import Passage

logger = logging.getLogger("forge.agents")

NAME = "rag"
DESCRIPTION = "Answers from your knowledge bases, with verified citations."
# No tool (FR-42): any model that answers can run it, the local one without tool calls included.
REQUIRED_CAPABILITIES: frozenset[Capability] = frozenset()

Outcome = Literal["answered", "not_found", "no_source", "no_documents"]


class RagInput(TypedDict):
    question: str
    history: list[tuple[str, str]]  # (question, displayed answer), oldest first


class Attempt(TypedDict):
    """A verified answer with what it stands on."""

    query: str | None
    passages: list[Passage]
    truncated: bool
    answer: str
    outcome: Outcome
    citations: list[Citation]
    citations_removed: int


class RagState(RagInput, total=False):
    query: str | None  # the text searched; None: the question as written
    first: Attempt | None  # set once a second attempt starts
    over: bool  # the second attempt is given up: the first answer stands
    passages: list[Passage]  # found for THIS question, at most `top_k`
    draft: str  # the model's raw text
    truncated: bool  # stopped by its maximum length, even without any text
    answer: str  # the verified answer ("" for `no_source` and `no_documents`)
    outcome: Outcome
    citations: list[Citation]
    citations_removed: int


def _step(name: str, **details: Any) -> dict[str, Any]:
    return {"event": "step", "data": {"name": name, **details}}


def _context(runtime: Runtime[RagContext]) -> RagContext:
    if not isinstance(runtime.context, RagContext):
        raise RetrievalError("the RAG agent runs only with a RagContext")
    return runtime.context


def _start(state: RagState, runtime: Runtime[RagContext]) -> Literal["contextualize", "retrieve"]:
    return "contextualize" if state["history"] and _context(runtime).robust else "retrieve"


def _skipped(name: str) -> dict[str, Any]:
    """The step `name` came to nothing, and the run goes on. The page is never told why: the same
    event whatever the cause."""
    return _step(name, status="skipped")


def _log_skipped(step: str, error: Exception) -> None:
    """A step of spec 008 failed: the run goes on without it. Class name only (FR-12)."""
    logger.warning("rag_step_skipped step=%s error_class=%s", step, type(error).__name__)


async def _found(context: RagContext, query: str | None) -> list[Passage]:
    await context.check_alive()
    return within_room(list(await context.search(query))[: context.top_k])


def _retrieval_start(query: str | None) -> dict[str, Any]:
    details = {} if query is None else {"query": query}
    return _step("retrieval", status="start", **details)


def _retrieval_end(passages: list[Passage]) -> dict[str, Any]:
    documents = len({passage.document_id for passage in passages})
    return _step("retrieval", status="end", passages=len(passages), documents=documents)


async def retrieve(state: RagState, runtime: Runtime[RagContext]) -> dict[str, Any]:
    context = _context(runtime)
    query = state.get("query")
    runtime.stream_writer(_retrieval_start(query))
    try:
        try:
            passages = await _found(context, query)
        except QueryEmbeddingError as error:
            _log_skipped("contextualize", error)
            runtime.stream_writer(_skipped("retrieval"))
            query = None
            runtime.stream_writer(_retrieval_start(query))
            passages = await _found(context, query)
    except ConversationGone:
        raise
    except Exception as error:
        raise RetrievalError("the search of a RAG run failed") from error
    runtime.stream_writer(_retrieval_end(passages))
    return {"query": query, "passages": passages}


async def retrieve_again(state: RagState, runtime: Runtime[RagContext]) -> dict[str, Any]:
    """The second search (spec 008, FR-6): used only if it brings a passage the first lacked."""
    query = state["query"]
    first = state["first"]
    assert first is not None  # set by `rephrase`
    runtime.stream_writer(_retrieval_start(query))
    try:
        passages = await _found(_context(runtime), query)
    except Exception as error:
        _log_skipped("retrieve_again", error)
        runtime.stream_writer(_skipped("retrieval"))
        return {**first, "over": True}
    runtime.stream_writer(_retrieval_end(passages))
    known = {passage.chunk_id for passage in first["passages"]}
    if all(passage.chunk_id in known for passage in passages):
        return {**first, "over": True}
    return {"passages": passages}


def _unless_over(state: RagState, following: str) -> str:
    return END if state.get("over") else following


def _after_retrieve(state: RagState) -> Literal["generate", "no_documents"]:
    return "generate" if state.get("passages") else "no_documents"


async def no_documents(state: RagState) -> dict[str, Any]:
    return {"answer": "", "outcome": "no_documents", "citations": [], "citations_removed": 0}


async def verify(state: RagState, runtime: Runtime[RagContext]) -> dict[str, Any]:
    context = _context(runtime)
    runtime.stream_writer(_step("verification"))
    draft, provided = state["draft"], state["passages"]
    cited = cited_chunk_ids(draft, provided)
    try:
        citable = await context.still_citable(cited) if cited else set()
    except Exception as error:
        raise RetrievalError("the citation check of a RAG run failed") from error
    result = verify_citations(draft, provided, citable)
    first = state.get("first")
    if first is not None and result.outcome != "answered":
        return {**first, "over": True}
    return {
        "answer": result.answer,
        "outcome": result.outcome,
        "citations": result.citations,
        "citations_removed": result.citations_removed,
    }


def _after_verify(state: RagState, runtime: Runtime[RagContext]) -> str:
    """One second chance, only when the model says it does not find (spec 008, FR-5)."""
    first_attempt = state.get("first") is None
    retry = first_attempt and state["outcome"] == "not_found" and _context(runtime).robust
    return "rephrase" if retry else END


def build(
    model: BaseChatModel, checkpointer: BaseCheckpointSaver | None = None
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """The RAG graph on `model`. A checkpointer is refused (module docstring)."""
    if checkpointer is not None:
        raise ValueError("the RAG agent takes no checkpointer: its state holds passage texts")

    # LangGraph Studio gives a plain model: it has no account.
    answering = model.for_answer() if isinstance(model, MeteredModel) else model

    async def ask(
        messages: list[BaseMessage], context: RagContext, asked: BaseChatModel = model
    ) -> AIMessage:
        # No `bind_tools`, no tool in the request: the model can only answer (FR-42, AC-51).
        await context.check_alive()
        response = await asked.ainvoke(messages)
        usage = response.usage_metadata
        context.record_call(
            ModelCall(None, None)
            if usage is None
            else ModelCall(usage["input_tokens"], usage["output_tokens"])
        )
        return response

    async def contextualize(state: RagState, runtime: Runtime[RagContext]) -> dict[str, Any]:
        runtime.stream_writer(_step("contextualization"))
        question = state["question"]
        try:
            messages = contextualize_messages(question, state["history"])
            query = search_query((await ask(messages, _context(runtime))).text)
        except ConversationGone:
            raise
        except Exception as error:
            _log_skipped("contextualize", error)
            query = None
        if query is None:
            runtime.stream_writer(_skipped("contextualization"))
            return {"query": None}
        return {"query": None if same_query(query, question) else query}

    async def generate(state: RagState, runtime: Runtime[RagContext]) -> dict[str, Any]:
        runtime.stream_writer(_step("generation"))
        context = _context(runtime)
        messages = build_messages(
            state["question"],
            state["history"],
            state["passages"],
            context.instructions,
            context.as_table,
        )
        first = state.get("first")
        try:
            response = await ask(messages, context, answering)
        except ConversationGone:
            raise
        except Exception as error:
            if first is None:
                raise
            _log_skipped("generate", error)
            runtime.stream_writer(_skipped("generation"))
            return {**first, "over": True}
        return {"draft": str(response.text), "truncated": stopped_by_maximum(response)}

    async def rephrase(state: RagState, runtime: Runtime[RagContext]) -> dict[str, Any]:
        runtime.stream_writer(_step("rephrasing"))
        searched = state.get("query") or state["question"]
        try:
            response = await ask(rephrase_messages(searched), _context(runtime))
            query = search_query(response.text)
        except ConversationGone:
            raise
        except Exception as error:
            _log_skipped("rephrase", error)
            query = None
        if query is None:
            runtime.stream_writer(_skipped("rephrasing"))
            return {"over": True}
        if same_query(query, searched):
            return {"over": True}
        first = Attempt(
            query=state.get("query"),
            passages=state["passages"],
            truncated=state["truncated"],
            answer=state["answer"],
            outcome=state["outcome"],
            citations=state["citations"],
            citations_removed=state["citations_removed"],
        )
        return {"first": first, "query": query}

    graph = StateGraph(RagState, context_schema=RagContext, input_schema=RagInput)
    graph.add_node("contextualize", contextualize)
    graph.add_node("retrieve", retrieve)
    graph.add_node("no_documents", no_documents)
    graph.add_node("generate", generate)
    graph.add_node("verify", verify)
    graph.add_node("rephrase", rephrase)
    graph.add_node("retrieve_again", retrieve_again)
    graph.add_conditional_edges(START, _start, ["contextualize", "retrieve"])
    graph.add_edge("contextualize", "retrieve")
    graph.add_conditional_edges("retrieve", _after_retrieve, ["generate", "no_documents"])
    graph.add_edge("no_documents", END)
    graph.add_conditional_edges(
        "generate", partial(_unless_over, following="verify"), ["verify", END]
    )
    graph.add_conditional_edges("verify", _after_verify, ["rephrase", END])
    graph.add_conditional_edges(
        "rephrase", partial(_unless_over, following="retrieve_again"), ["retrieve_again", END]
    )
    graph.add_conditional_edges(
        "retrieve_again", partial(_unless_over, following="generate"), ["generate", END]
    )
    return graph.compile(name=NAME)
