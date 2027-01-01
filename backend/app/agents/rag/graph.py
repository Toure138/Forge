"""RAG agent: a fixed LangGraph graph without any tool (spec 004; plan P11, « Conception de
l'agent »; FR-41, FR-42, FR-48, FR-50; spec 008, « Conception de l'agent »).

    START -- a page alone (spec 042) --> generate
          -- follow-up --> contextualize --> retrieve
          -- otherwise --------------------> retrieve
    retrieve -- no passage --> no_documents --> END
             -- a sheet is attached (spec 048) --> calculate --> generate
             -- k passages --> generate --> verify
    verify -- `not_found`, first attempt, nothing calculated --> rephrase
           -- otherwise --> END
    rephrase -- another wording --> retrieve_again -- a new passage --> generate
             -- none --> END                       -- none --> END

- `contextualize` (spec 008): one call that makes a follow-up question stand on its own, for the
  search only; skipped without history; on any failure, the question as written is searched;
- `retrieve`: the search bound by the route (`RagContext.search`), at most `top_k` passages, that
  fit in the room paid for them (`prompts.within_room`, spec 013); no call to the chat model
  (AC-71);
- `no_documents`: outcome `no_documents`, without the model (FR-48, AC-54);
- `calculate` (spec 048): the model fills in a form, never run: which operations to make on the
  attached sheets, or none. Forge checks them, then calculates (`RagContext.calculator`). Whatever
  goes wrong is told to `generate`, that then may give no total;
- `generate`: the messages of `prompts.build_messages`, then ONE call to the model, WITHOUT
  `bind_tools`; only its text is kept, a tool call it returns anyway is ignored (AC-51); its
  fragments are the only tokens to show (`stream_mode="messages"`, node `generate`). The only node
  that reads the instructions of a configured agent (spec 009) and `as_table` (spec 027);
- `verify`: asks which cited passages are still citable (`RagContext.still_citable`, one call,
  none without citation), then `citations.verify_citations` (pure);
- `rephrase` and `retrieve_again` (spec 008): one other wording and one other search, once. They
  never see a passage nor an answer. The first answer stands, whole (its passages included), unless
  the second attempt is `answered`: no new passage, a failure or a second « not found » keep it.

Spec 042: a page shared by the browser copilot comes with the context, never in the state.
`generate` gives it to the model beside the passages; `verify` accepts its citations, which have no
right to check, and gives their text apart (`page_excerpts`). With a page, and only then, an answer
without any citation is kept without its markers, as `unsourced` (FR-11); not when it cited a
passage of a base that can no longer be read. What writes the text of a search never reads the page,
nor a past answer that may hold it (`RagContext.questions_only`).

Spec 013: only `generate` asks for the model marked as the answer (`MeteredModel.for_answer`),
whose first call was paid before the run. The other calls pay for themselves: one that a spending
limit refuses is a step that fails, hence skipped. `truncated` says that the maximum length stopped
the answer.

At most four calls to the model (spec 008, FR-7), and two more before each answer to calculate. Each
node writes its step to the `custom` stream: `{"event": "step", "data": {...}}`, the data of the SSE
`step` event (plan « Événements SSE »). A step of spec 008 that comes to nothing is told as
`skipped`, without its cause (spec 026, FR-10). The dependencies come from the run's context, never
from the state; the graph has NO checkpointer: its state holds passage texts, which no memory may
keep (FR-62). The
conversation's memory is written by the route, as messages.
"""

import logging
from functools import partial
from typing import Any, Literal, NotRequired, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import Runnable
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from pydantic import BaseModel

from app.agents.rag.citations import (
    asks_about,
    cited_chunk_ids,
    strip_citation_markers,
    verify_citations,
)
from app.agents.rag.context import (
    MadeCalculation,
    ModelCall,
    QueryEmbeddingError,
    RagContext,
    RetrievalError,
    RunClosed,
)
from app.agents.rag.page import PAGE_DOCUMENT
from app.agents.rag.prompts import (
    build_messages,
    contextualize_messages,
    rephrase_messages,
    within_room,
)
from app.agents.rag.queries import same_query, search_query
from app.core.authz import OrganizationSuspended
from app.core.llm import MeteredModel, stopped_by_maximum
from app.core.llm.catalog import Capability
from app.schemas.copilot import PageExcerpt
from app.schemas.search import Citation
from app.services.conversations import ConversationGone
from app.services.search import Passage

logger = logging.getLogger("forge.agents")

# What ends a run at once, whatever the step at work: never skipped, never taken for its failure.
ENDS_THE_RUN = (ConversationGone, OrganizationSuspended, RunClosed)

NAME = "rag"
DESCRIPTION = "Answers from your knowledge bases, with verified citations."
# No tool (FR-42): any model that answers can run it, the local one without tool calls included.
REQUIRED_CAPABILITIES: frozenset[Capability] = frozenset()

Outcome = Literal["answered", "not_found", "no_source", "no_documents", "unsourced"]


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
    page_excerpts: NotRequired[list[PageExcerpt]]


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
    page_excerpts: list[PageExcerpt]  # cited of the shared page; only with one
    calculation: MadeCalculation | None  # spec 048: made or failed; None: nothing to calculate


def _step(name: str, **details: Any) -> dict[str, Any]:
    return {"event": "step", "data": {"name": name, **details}}


def _context(runtime: Runtime[RagContext]) -> RagContext:
    if not isinstance(runtime.context, RagContext):
        raise RetrievalError("the RAG agent runs only with a RagContext")
    return runtime.context


def _page_alone(context: RagContext) -> bool:
    return context.page is not None and context.page.alone


def _start(
    state: RagState, runtime: Runtime[RagContext]
) -> Literal["contextualize", "retrieve", "generate"]:
    context = _context(runtime)
    if _page_alone(context):
        return "generate"
    return "contextualize" if state["history"] and context.robust else "retrieve"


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
    except ENDS_THE_RUN:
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


def _after_retrieve(
    state: RagState, runtime: Runtime[RagContext]
) -> Literal["generate", "calculate", "no_documents"]:
    context = _context(runtime)
    if not state.get("passages") and context.page is None:
        return "no_documents"
    return "generate" if context.calculator is None or context.page else "calculate"


async def no_documents(state: RagState) -> dict[str, Any]:
    return {"answer": "", "outcome": "no_documents", "citations": [], "citations_removed": 0}


async def verify(state: RagState, runtime: Runtime[RagContext]) -> dict[str, Any]:
    context = _context(runtime)
    runtime.stream_writer(_step("verification"))
    if context.about is not None and asks_about(state["draft"]):
        # Nothing that the model wrote is kept: it has no source to check (spec 061, FR-6).
        return {
            "answer": await context.about(),
            "outcome": "unsourced",
            "citations": [],
            "citations_removed": 0,
            "calculation": None,
            "truncated": False,
        }
    draft, page, made = state["draft"], context.page, state.get("calculation")
    of_page = () if page is None else page.passages
    provided = [*state.get("passages", ()), *of_page]
    if made is not None:
        draft, provided = made.sourced(draft), [*provided, *made.sources]
    shared = {passage.chunk_id for passage in of_page}
    cited = [chunk for chunk in cited_chunk_ids(draft, provided) if chunk not in shared]
    try:
        citable = set(await context.still_citable(cited)) if cited else set()
    except Exception as error:
        raise RetrievalError("the citation check of a RAG run failed") from error
    result = verify_citations(draft, provided, citable | shared)
    if made is not None:
        result = made.settled(result)
    first = state.get("first")
    if first is not None and result.outcome != "answered":
        return {**first, "over": True}
    verified: dict[str, Any] = {
        "answer": result.answer,
        "outcome": result.outcome,
        "citations": [c for c in result.citations if c.document_id != PAGE_DOCUMENT],
        "citations_removed": result.citations_removed,
    }
    if page is None:
        return verified
    # A draft that cites a passage which is no longer citable may tell what it said: not kept.
    if result.outcome == "no_source" and not cited and (unsourced := strip_citation_markers(draft)):
        verified |= {"answer": unsourced, "outcome": "unsourced"}
    verified["page_excerpts"] = [
        PageExcerpt(n=c.n, text=c.text) for c in result.citations if c.document_id == PAGE_DOCUMENT
    ]
    return verified


def _after_verify(state: RagState, runtime: Runtime[RagContext]) -> str:
    """One second chance, only when the model says it does not find (spec 008, FR-5)."""
    context = _context(runtime)
    made = state.get("calculation")
    # A sheet of the base that Forge cannot read takes nothing from a question about a text.
    told = made is not None and made.asked
    searched = context.robust and not _page_alone(context) and not told
    retry = searched and state.get("first") is None and state["outcome"] == "not_found"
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
        messages: list[BaseMessage],
        context: RagContext,
        asked: Runnable[Any, AIMessage] = model,
    ) -> AIMessage:
        # No tool in the request, but for the form of `calculate`, which is read and never run: the
        # model can only answer (FR-42, AC-51).
        await context.check_alive()
        response = await asked.ainvoke(messages)
        usage = response.usage_metadata
        read, written = (
            (None, None) if usage is None else (usage["input_tokens"], usage["output_tokens"])
        )
        context.record_call(ModelCall(read, written, preparing=asked is context.preparing))
        return response

    async def prepared(messages: list[BaseMessage], context: RagContext) -> str:
        """The words of a search, by the model that prepares them."""
        return (await ask(messages, context, context.preparing or model)).text

    async def contextualize(state: RagState, runtime: Runtime[RagContext]) -> dict[str, Any]:
        runtime.stream_writer(_step("contextualization"))
        question, history = state["question"], state["history"]
        if _context(runtime).questions_only:
            history = [(past_question, "") for past_question, _ in history]
        try:
            messages = contextualize_messages(question, history)
            query = search_query(await prepared(messages, _context(runtime)))
        except ENDS_THE_RUN:
            raise
        except Exception as error:
            _log_skipped("contextualize", error)
            query = None
        if query is None:
            runtime.stream_writer(_skipped("contextualization"))
            return {"query": None}
        return {"query": None if same_query(query, question) else query}

    async def calculate(state: RagState, runtime: Runtime[RagContext]) -> dict[str, Any]:
        context = _context(runtime)
        assert context.calculator is not None  # `_after_retrieve`

        async def filled(messages: list[BaseMessage], form: type[BaseModel]) -> AIMessage:
            return await ask(messages, context, model.bind_tools([form]))

        def begin() -> None:
            runtime.stream_writer(_step("calculation"))

        question, passages = state.get("query") or state["question"], state.get("passages", [])
        made = await context.calculator.make(question, passages, filled, begin)
        return {"calculation": made}

    async def generate(state: RagState, runtime: Runtime[RagContext]) -> dict[str, Any]:
        runtime.stream_writer(_step("generation"))
        context, made = _context(runtime), state.get("calculation")
        messages = build_messages(
            state["question"],
            state["history"],
            state.get("passages", []),
            context.instructions,
            context.as_table,
            context.page,
            None if made is None else (made.rule, made.zone),
            about=context.about is not None,
        )
        first = state.get("first")
        try:
            response = await ask(messages, context, answering)
        except ENDS_THE_RUN:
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
            query = search_query(await prepared(rephrase_messages(searched), _context(runtime)))
        except ENDS_THE_RUN:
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
        if "page_excerpts" in state:
            first["page_excerpts"] = state["page_excerpts"]
        return {"first": first, "query": query}

    graph = StateGraph(RagState, context_schema=RagContext, input_schema=RagInput)
    graph.add_node("contextualize", contextualize)
    graph.add_node("retrieve", retrieve)
    graph.add_node("no_documents", no_documents)
    graph.add_node("calculate", calculate)
    graph.add_node("generate", generate)
    graph.add_node("verify", verify)
    graph.add_node("rephrase", rephrase)
    graph.add_node("retrieve_again", retrieve_again)
    graph.add_conditional_edges(START, _start, ["contextualize", "retrieve", "generate"])
    graph.add_edge("contextualize", "retrieve")
    graph.add_conditional_edges(
        "retrieve", _after_retrieve, ["generate", "calculate", "no_documents"]
    )
    graph.add_edge("calculate", "generate")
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
