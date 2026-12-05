"""RAG agent: a fixed LangGraph graph without any tool (spec 004; plan P11, « Conception de
l'agent »; FR-41, FR-42, FR-48, FR-50).

    START -> retrieve -- no passage --> no_documents -> END
                      -- k passages --> generate -> verify -> END

- `retrieve`: the search bound by the route (`RagContext.search`), at most `top_k` passages; no
  call to the chat model (AC-71);
- `no_documents`: outcome `no_documents`, without the model (FR-48, AC-54);
- `generate`: the messages of `prompts.build_messages`, then ONE call to the model, WITHOUT
  `bind_tools`; only its text is kept, a tool call it returns anyway is ignored (AC-51); its
  fragments are the only tokens of the run (`stream_mode="messages"`, node `generate`);
- `verify`: asks which cited passages are still citable (`RagContext.still_citable`, one call,
  none without citation), then `citations.verify_citations` (pure).

Each node writes its step to the `custom` stream: `{"event": "step", "data": {...}}`, the data of
the SSE `step` event (plan « Événements SSE »). The dependencies come from the run's context,
never from the state; the graph has NO checkpointer: its state holds passage texts, which no
memory may keep (FR-62). The conversation's memory is written by the route, as messages.
"""

from typing import Any, Literal, TypedDict

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from app.agents.rag.citations import cited_chunk_ids, verify_citations
from app.agents.rag.context import RagContext, RetrievalError
from app.agents.rag.prompts import build_messages
from app.core.llm.catalog import Capability
from app.schemas.search import Citation
from app.services.search import Passage

NAME = "rag"
DESCRIPTION = "Answers from your knowledge bases, with verified citations."
# No tool (FR-42): any model that answers can run it, the local one without tool calls included.
REQUIRED_CAPABILITIES: frozenset[Capability] = frozenset()

Outcome = Literal["answered", "not_found", "no_source", "no_documents"]


class RagInput(TypedDict):
    question: str
    history: list[tuple[str, str]]  # (question, displayed answer), oldest first


class RagState(RagInput, total=False):
    passages: list[Passage]  # found for THIS question, at most `top_k`
    draft: str  # the model's raw text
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


async def retrieve(state: RagState, runtime: Runtime[RagContext]) -> dict[str, Any]:
    context = _context(runtime)
    runtime.stream_writer(_step("retrieval", status="start"))
    try:
        found = await context.search()
    except Exception as error:
        raise RetrievalError("the search of a RAG run failed") from error
    passages = list(found)[: context.top_k]
    documents = len({passage.document_id for passage in passages})
    runtime.stream_writer(
        _step("retrieval", status="end", passages=len(passages), documents=documents)
    )
    return {"passages": passages}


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
    return {
        "answer": result.answer,
        "outcome": result.outcome,
        "citations": result.citations,
        "citations_removed": result.citations_removed,
    }


def build(
    model: BaseChatModel, checkpointer: BaseCheckpointSaver | None = None
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """The RAG graph on `model`. A checkpointer is refused (module docstring)."""
    if checkpointer is not None:
        raise ValueError("the RAG agent takes no checkpointer: its state holds passage texts")

    async def generate(state: RagState, runtime: Runtime[RagContext]) -> dict[str, Any]:
        runtime.stream_writer(_step("generation"))
        messages = build_messages(state["question"], state["history"], state["passages"])
        # No `bind_tools`, no tool in the request: the model can only answer (FR-42, AC-51).
        response = await model.ainvoke(messages)
        return {"draft": str(response.text)}

    graph = StateGraph(RagState, context_schema=RagContext, input_schema=RagInput)
    graph.add_node("retrieve", retrieve)
    graph.add_node("no_documents", no_documents)
    graph.add_node("generate", generate)
    graph.add_node("verify", verify)
    graph.add_edge(START, "retrieve")
    graph.add_conditional_edges("retrieve", _after_retrieve, ["generate", "no_documents"])
    graph.add_edge("no_documents", END)
    graph.add_edge("generate", "verify")
    graph.add_edge("verify", END)
    return graph.compile(name=NAME)
