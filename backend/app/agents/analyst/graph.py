"""Analyst agent: a fixed LangGraph graph (spec 012; ADR-0014; plan « Conception de l'agent »;
FR-3 to FR-8, FR-11, FR-12, FR-16, FR-19 to FR-23).

    START -- `Preparing` --> understand --> search --> select --> END : a proposal
          -- `Analyzing` --> read --> write --> verify --> END : a verified result
                             read -- another document --> read

- `understand`: what the person asks for, and what to search for. The only step that is given the
  previous exchanges;
- `search`: the documents this person may read, then the searches; no call to the model;
- `select`: the model chooses among the numbers it was given, for this run only. The code drops
  any other, reads the rights and the sizes again, keeps the first ones, shares the volume.

- `read`: one document of the approved plan, in its order, until the last one or the first limit;
- `write`: from the notes, with every document of the plan, read or not;
- `verify`: the citations, with the rights of the moment. The draft stays in the state until then.

While preparing, the model answers by a call to a tool: its arguments are read, no tool exists to
run. An answer that cannot be used is asked once more, then the preparation fails (C1). Whatever
the model or a document asks, only the documents of the plan are read. An exception of a part (a
right, a limit, a key refused, a stop) ends the run, without a result.

Every call to the model and every reading goes through the parts (`agents/blocks/`), which check
the rights and the limits themselves. Each node first writes its step to the `custom` stream:
`{"event": "step", "data": {...}}`, the data of the SSE `step` event. The state holds texts of
documents, which no memory may keep (FR-22): the graph takes no checkpointer, and only its output
(`AnalystOutput`) may leave the run.
"""

import math
from collections.abc import Sequence
from itertools import zip_longest
from typing import Any, Final, Literal, TypedDict
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from pydantic import BaseModel, ValidationError

from app.agents.analyst.context import (
    AnalystContext,
    Analyzed,
    Analyzing,
    Candidate,
    PreparationFailed,
    Preparing,
    Proposal,
)
from app.agents.analyst.prompts import (
    ChooseDocuments,
    ProposeSearches,
    select_messages,
    understand_messages,
)
from app.agents.blocks.limits import CallFailed, LimitReached, Meter
from app.agents.blocks.read import DocumentNotes, notes_share, read_document
from app.agents.blocks.search import ranking_vector, search_passages
from app.agents.blocks.write import Draft, write
from app.agents.blocks.write import verify as verify_draft
from app.core.llm import output_problem
from app.core.llm.catalog import Capability
from app.schemas.analyses import (
    MAX_UNDERSTANDING_CHARACTERS,
    AnalysisLimit,
    AnalysisProgress,
    PlannedDocument,
)
from app.services.analyses import AGENT_NAME, NewPlan, PlannedReading
from app.services.document_access import MAX_LISTED_DOCUMENTS
from app.services.search import ListedDocument, Passage

NAME: Final = AGENT_NAME
DESCRIPTION: Final = (
    "Reads whole documents of your knowledge bases, once you approve its plan, and writes a "
    "summary or a comparison with verified citations."
)
REQUIRED_CAPABILITIES: Final[frozenset[Capability]] = frozenset({"tools"})  # Q6

PAGE_CHARACTERS: Final = 3_000


class AnalystInput(TypedDict):
    """Nothing: everything a run needs is in its context."""


class AnalystOutput(TypedDict, total=False):
    proposal: Proposal  # of a preparation
    result: Analyzed  # of an analysis


class AnalystState(AnalystOutput, total=False):
    understanding: str
    searches: list[str]
    candidates: list[Candidate]
    listing_incomplete: bool
    limits: list[AnalysisLimit]  # reached by the searches
    near: list[float] | None  # what ranks the passages of the documents that are too long
    notes: list[DocumentNotes]  # of the documents read so far, in the order of the plan
    draft: Draft


def _announce(runtime: Runtime[AnalystContext], progress: AnalysisProgress) -> None:
    runtime.stream_writer({"event": "step", "data": progress.model_dump(exclude_none=True)})


def _preparing(runtime: Runtime[AnalystContext]) -> Preparing:
    if not isinstance(runtime.context, Preparing):
        raise TypeError("the preparation of the Analyst runs only with its context")
    return runtime.context


def _analyzing(runtime: Runtime[AnalystContext]) -> Analyzing:
    if not isinstance(runtime.context, Analyzing):
        raise TypeError("the analysis of the Analyst runs only with its context")
    return runtime.context


def _start(state: AnalystState, runtime: Runtime[AnalystContext]) -> Literal["understand", "read"]:
    return "read" if isinstance(runtime.context, Analyzing) else "understand"


# --- the preparation ---


async def _propose[T: BaseModel](
    model: BaseChatModel, meter: Meter, messages: list[BaseMessage], tool: type[T]
) -> T:
    """The arguments of the call to `tool` that the model answers with, asked twice at most."""
    failure: Exception = PreparationFailed()
    for _ in range(2):
        try:
            if isinstance(failure, CallFailed):
                await meter.pause(failure, "prepare")
            answer = await meter.call(model, messages, stage="prepare", tools=[tool])
        except CallFailed as failed:
            if failed.fatal:
                raise
            failure = failed
            continue
        found = _arguments(answer, tool)
        if found is not None:
            return found
        failure = PreparationFailed()
    raise failure


def _arguments[T: BaseModel](answer: AIMessage, tool: type[T]) -> T | None:
    if output_problem(answer) is not None:
        return None
    for call in answer.tool_calls:
        if call["name"] == tool.__name__:
            try:
                return tool.model_validate(call["args"])
            except ValidationError:
                return None
    return None


def _one_line(text: str) -> str:
    """`text` as it can be stored and shown: neither control nor direction characters."""
    shown = "".join(c if c.isprintable() else " " for c in text)
    return " ".join(shown.split())[:MAX_UNDERSTANDING_CHARACTERS].strip()


async def search(state: AnalystState, runtime: Runtime[AnalystContext]) -> dict[str, Any]:
    _announce(runtime, AnalysisProgress(step="search"))
    context = _preparing(runtime)
    listing = await context.access.list_documents()
    found: list[list[Passage]] = []
    limits: list[AnalysisLimit] = []
    if listing.documents:
        try:
            for text in state["searches"]:
                found.append(await search_passages(context.access, context.meter, text))
        except LimitReached as reached:
            limits.append(reached.limit)
    return {
        "candidates": _candidates(found, listing.documents),
        "listing_incomplete": listing.incomplete,
        "limits": limits,
    }


def _candidates(
    found: Sequence[Sequence[Passage]], listed: Sequence[ListedDocument]
) -> list[Candidate]:
    """The documents where something was found, best passages first, then the others by name."""
    names: dict[UUID, str] = {}
    passages: dict[UUID, dict[UUID, Passage]] = {}
    for rank in zip_longest(*found):
        for passage in rank:
            if passage is not None:
                names.setdefault(passage.document_id, passage.document_name)
                kept = passages.setdefault(passage.document_id, {})
                kept.setdefault(passage.chunk_id, passage)
    for document in listed:
        names.setdefault(document.document_id, document.name)
    return [
        Candidate(document_id, name, tuple(passages.get(document_id, {}).values()))
        for document_id, name in names.items()
    ]


def numbered(numbers: Sequence[str], shown: int) -> list[int]:
    """The places, from 0, of the documents that `numbers` name, each once, in their order; what
    is not one of the numbers `d1` to `d{shown}` is dropped."""
    known = {f"d{n + 1}": n for n in range(shown)}
    asked = (number.strip().lower() for number in numbers)
    return list(dict.fromkeys(known[number] for number in asked if number in known))


def shares(sizes: Sequence[int], volume: int) -> list[int]:
    """How many characters to read of documents of `sizes`: the shortest ones whole, the long ones
    sharing the rest equally (plan « Répartition du volume »)."""
    given = [0] * len(sizes)
    for n, place in enumerate(sorted(range(len(sizes)), key=lambda place: sizes[place])):
        given[place] = min(sizes[place], volume // (len(sizes) - n))
        volume -= given[place]
    return given


def _pages(characters: int) -> int:
    return math.ceil(characters / PAGE_CHARACTERS)


def _proposal(
    context: Preparing, state: AnalystState, chosen: Sequence[ListedDocument], incomplete: bool
) -> Proposal:
    """The plan of the documents `chosen`, in the order they will be read."""
    meter = context.meter
    limits: list[AnalysisLimit] = []
    if len(chosen) > meter.max_documents:
        limits.append("documents")
        chosen = chosen[: meter.max_documents]
    planned = [
        (document, share)
        for document, share in zip(
            chosen, shares([d.characters for d in chosen], meter.characters_left), strict=True
        )
        if share > 0
    ]
    if any(share < document.characters for document, share in planned):
        limits.append("volume")
    maximum, may_stop = meter.spent_micros, False
    if planned:
        maximum, may_stop = meter.announce([share for _, share in planned])
    return Proposal(
        plan=NewPlan(
            request=context.request,
            understanding=state["understanding"],
            documents=[
                PlannedReading(d.document_id, d.knowledge_base_id, share, d.characters)
                for d, share in planned
            ],
            searches_used=meter.searches_used,
            spent_micros=meter.spent_micros,
            max_cost_micros=maximum,
            limits=[*limits, *state["limits"]],
        ),
        documents=[
            PlannedDocument(
                document_id=d.document_id,
                name=d.name,
                pages=_pages(d.characters),
                planned_pages=_pages(share),
                partial=share < d.characters,
            )
            for d, share in planned
        ],
        may_stop_early=may_stop,
        listing_incomplete=incomplete,
    )


# --- the analysis ---


def _after_read(state: AnalystState, runtime: Runtime[AnalystContext]) -> Literal["read", "write"]:
    """At the first limit, what was read serves to write (FR-12)."""
    notes = state["notes"]
    over = notes[-1].limits or len(notes) == len(_analyzing(runtime).plan.documents)
    return "write" if over else "read"


async def verify(state: AnalystState, runtime: Runtime[AnalystContext]) -> dict[str, Any]:
    _announce(runtime, AnalysisProgress(step="verify"))
    context = _analyzing(runtime)
    result = await verify_draft(context.access, state["draft"])
    reached = (limit for document in result.documents for limit in document.limits)
    limits = list(dict.fromkeys([*context.plan.limits, *reached]))
    readings = {document.document_id: document.reading for document in result.documents}
    whole = all(reading == "full" for reading in readings.values())
    return {
        "result": Analyzed(
            answer=result.answer,
            readings=readings,
            limits=limits,
            truncated=result.truncated,
            incomplete=bool(limits) or result.truncated or not whole,
        )
    }


def build(
    model: BaseChatModel, checkpointer: BaseCheckpointSaver | None = None
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """The graph of the Analyst on `model`, built from `bounded(entry, OUTPUT_TOKENS)`. A
    checkpointer is refused (module docstring)."""
    if checkpointer is not None:
        raise ValueError("the Analyst takes no checkpointer: its state holds texts of documents")

    async def understand(state: AnalystState, runtime: Runtime[AnalystContext]) -> dict[str, Any]:
        _announce(runtime, AnalysisProgress(step="understand"))
        context = _preparing(runtime)
        messages = understand_messages(context.request, context.history)
        found = await _propose(model, context.meter, messages, ProposeSearches)
        understanding = _one_line(found.understanding) or _one_line(context.request)
        return {"understanding": understanding, "searches": found.searches or [understanding]}

    async def select(state: AnalystState, runtime: Runtime[AnalystContext]) -> dict[str, Any]:
        _announce(runtime, AnalysisProgress(step="select"))
        context, candidates = _preparing(runtime), state["candidates"]
        chosen: list[ListedDocument] = []
        incomplete = state["listing_incomplete"]
        if candidates:
            messages, shown = select_messages(context.request, state["understanding"], candidates)
            incomplete = incomplete or shown < len(candidates)
            found = await _propose(model, context.meter, messages, ChooseDocuments)
            wanted = [candidates[n].document_id for n in numbered(found.documents, shown)]
            wanted = wanted[:MAX_LISTED_DOCUMENTS]
            if wanted:
                # The rights and the sizes of the moment; the order of the model.
                listing = await context.access.list_documents(wanted)
                readable = {document.document_id: document for document in listing.documents}
                chosen = [readable[i] for i in wanted if i in readable and readable[i].characters]
        return {"proposal": _proposal(context, state, chosen, incomplete)}

    async def read(state: AnalystState, runtime: Runtime[AnalystContext]) -> dict[str, Any]:
        context = _analyzing(runtime)
        plan, notes = context.plan, state.get("notes", [])
        total = len(plan.documents)
        done = sum(document.reading != "unread" for document in notes)
        _announce(
            runtime, AnalysisProgress(step="read", documents_read=done, documents_total=total)
        )
        understanding = plan.understanding or plan.request
        near = state.get("near")
        too_long = any(d.planned_characters < d.total_characters for d in plan.documents)
        if not notes and too_long:
            near = await ranking_vector(context.access, context.meter, understanding)
        found = await read_document(
            model,
            context.access,
            context.meter,
            plan.documents[len(notes)],
            understanding=understanding,
            near=near,
            notes_bytes=notes_share(total),
        )
        context.record_reading(found.document_id, found.reading, found.limits)
        return {"near": near, "notes": [*notes, found]}

    async def write_result(state: AnalystState, runtime: Runtime[AnalystContext]) -> dict[str, Any]:
        _announce(runtime, AnalysisProgress(step="write"))
        context = _analyzing(runtime)
        plan, notes = context.plan, state["notes"]
        left = [DocumentNotes(d.document_id) for d in plan.documents[len(notes) :]]
        draft = await write(
            model,
            context.access,
            context.meter,
            request=plan.request,
            understanding=plan.understanding,
            documents=[*notes, *left],
        )
        return {"draft": draft}

    graph = StateGraph(
        AnalystState,
        context_schema=AnalystContext,
        input_schema=AnalystInput,
        output_schema=AnalystOutput,
    )
    graph.add_node("understand", understand)
    graph.add_node("search", search)
    graph.add_node("select", select)
    graph.add_node("read", read)
    graph.add_node("write", write_result)
    graph.add_node("verify", verify)
    graph.add_conditional_edges(START, _start, ["understand", "read"])
    graph.add_edge("understand", "search")
    graph.add_edge("search", "select")
    graph.add_edge("select", END)
    graph.add_conditional_edges("read", _after_read, ["read", "write"])
    graph.add_edge("write", "verify")
    graph.add_edge("verify", END)
    return graph.compile(name=NAME)
