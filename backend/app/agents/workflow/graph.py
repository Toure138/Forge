"""The graph of a workflow (spec 018, plan « Le graphe »; FR-3, FR-4, FR-15, FR-16, FR-20, FR-23,
FR-25): one node, `step`, that runs the current step, then the next one.

A run of the graph is ONE segment of the execution: from a start (the launch, or the step after an
approval) to the next approval, or to the end. The steps, the answers, the access of the person and
the meter are in its context: neither the model nor a document can change them. Before each step the
run is checked: a deleted workflow, whose bases are then empty, stops, and never « finds nothing ».

Each step first writes itself to the `custom` stream, like the Analyst: `{"event": "step", "data":
WorkflowProgress}`, again after each document read. The state holds texts of documents, which no
memory may keep: the graph takes no checkpointer, and only `outcome` leaves the run. The mode
`values` of a stream would give all of it: whoever streams passes `output_keys=OUTPUT_KEYS`.

- `Waiting`: the approval reached, and what the step after it will take up (`Held`: identifiers,
  sizes and a verified text). To go on: a new run, `start` right after it, with this `held`.
- `Finished`: the result, already verified; nothing found; or a text without any valid source,
  which ends the run wherever it was written (FR-20).

A step that fails is tried a second time, never a third (FR-24): the parts do it for each call to
the model, and `_twice` for the search service. A failure then ends the run by its exception, the
last event telling which step was at work; but a text already finished is shown, verified again,
in a `Finished` which names the step (`_last_text`). A right lost, a model no longer permitted and
a run stopped are not failures: they always end the run without any text (FR-28, FR-30, FR-32).

`{"event": "limits", "data": [...]}`, also in the `custom` stream, tells the limits reached by
« Lire » at once: whoever streams still knows them for the journal if the run fails.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from typing import Any, Final, Literal, TypedDict, cast

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from app.agents.blocks.limits import AnalysisStopped, LimitReached, ModelNotPermitted
from app.agents.blocks.read import DocumentNotes, notes_share, shares
from app.agents.blocks.search import ranking_vector
from app.agents.blocks.write import AccessLost, NothingRead, WrittenText, to_keep, verify
from app.agents.rag.citations import VerifiedAnswer
from app.agents.workflow.context import (
    DocumentRead,
    Finished,
    Found,
    FoundDocument,
    Held,
    Waiting,
    WorkflowContext,
    request_of,
)
from app.agents.workflow.mail import FoundEmails, find_mail
from app.agents.workflow.search import find, topic
from app.agents.workflow.steps import read_step, show_again, write_step
from app.core.llm.catalog import Capability
from app.drive.mail_text import MAILBOX
from app.schemas.analyses import AnalysisLimit
from app.schemas.workflows import (
    ApproveStep,
    AskStep,
    ReadStep,
    SearchStep,
    WorkflowLimit,
    WorkflowProgress,
    WriteStep,
)
from app.services.document_access import DocumentAccess, PlannedReading
from app.services.mail_access import MailAccess, MailSearchFailed, MailUnavailable

NAME: Final = "workflow"
DESCRIPTION: Final = "Runs the steps of a workflow, one segment at a time."
REQUIRED_CAPABILITIES: Final[frozenset[Capability]] = frozenset()  # no tool

OUTPUT_KEYS: Final = ["outcome"]  # of `astream`, which ignores the output schema

# The limits a result names. That of the searches cannot be reached: one, and one to rank.
_NAMED: Final[dict[AnalysisLimit, WorkflowLimit]] = {
    "documents": "documents",
    "volume": "volume",
    "duration": "duration",
    "cost": "cost",
}

# The run may not go on: these are not failures of a step.
_OVER: Final = (AnalysisStopped, AccessLost, ModelNotPermitted, MailUnavailable)


class WorkflowGraphInput(TypedDict):
    """Nothing: everything a run needs is in its context."""


class WorkflowGraphOutput(TypedDict, total=False):
    outcome: Waiting | Finished


class WorkflowState(WorkflowGraphOutput, total=False):
    index: int  # of the step to run
    held: Held
    notes: list[DocumentNotes]  # of « Lire », for the « Rédiger » that follows


def _announce(runtime: Runtime[WorkflowContext], progress: WorkflowProgress) -> None:
    runtime.stream_writer({"event": "step", "data": progress.model_dump(exclude_none=True)})


def _next(state: WorkflowState) -> Literal["step", "__end__"]:
    return "__end__" if state.get("outcome") is not None else "step"


async def _twice[Given](
    context: WorkflowContext, attempt: Callable[[DocumentAccess | MailAccess], Awaitable[Given]]
) -> Given:
    """What the search service gives, for free. The second attempt has an access of its own."""
    try:
        return await attempt(context.access)
    except _OVER:
        raise
    except Exception:
        return await attempt(context.renew_access())


async def _search(context: WorkflowContext, step: SearchStep) -> dict[str, Any]:
    if step.mode == "mail":
        try:
            emails = await _twice(
                context,
                lambda access: find_mail(
                    cast(MailAccess, access), context.meter, step, context.answers, now=context.now
                ),
            )
        except MailSearchFailed:
            raise MailUnavailable("mail_unreachable") from None
        if not emails.emails:
            return {"outcome": _finished(context, None, Held())}
        return {"held": Held(emails, emails=emails.emails)}
    found = await _twice(
        context,
        lambda access: find(
            cast(DocumentAccess, access), context.meter, step, context.answers, now=context.now
        ),
    )
    if not found.documents:
        return {"outcome": _finished(context, None, Held())}
    return {"held": Held(found, limits=("documents",) if found.limited else ())}


async def _read(
    model: BaseChatModel, runtime: Runtime[WorkflowContext], index: int, step: ReadStep, held: Held
) -> dict[str, Any]:
    """Every document found, in order, up to the first limit: what was read then serves to write
    (FR-23). `NothingRead`: not one document, this step failed."""
    context = runtime.context
    access, meter = context.access, context.meter
    assert isinstance(held.material, (Found, FoundEmails))  # a rule of FR-5
    documents = (
        tuple(
            FoundDocument(email.email_id, MAILBOX, email.characters, ())
            for email in held.material.emails
        )
        if isinstance(held.material, FoundEmails)
        else held.material.documents
    )
    given = shares([document.characters for document in documents], meter.characters_left)
    too_long = any(share < d.characters for share, d in zip(given, documents, strict=True))
    near = None
    if too_long:
        held = _tell(runtime, _reached(held, ["volume"]))
        search = next(s for s in context.steps if isinstance(s, SearchStep))
        if search.mode == "topic":
            wanted = topic(search, context.answers)
            near = await _twice(
                context, lambda again: ranking_vector(cast(DocumentAccess, again), meter, wanted)
            )

    request = request_of(step, context.steps, context.answers)
    notes: list[DocumentNotes] = []
    for document, share in zip(documents, given, strict=True):
        found = await read_step(
            model,
            access,
            meter,
            request,
            PlannedReading(
                document.document_id, document.knowledge_base_id, share, document.characters
            ),
            near=near,
            notes_bytes=notes_share(len(documents)),
        )
        notes.append(found)
        read = sum(document.reading != "unread" for document in notes)
        _announce(runtime, _reading(index, read, len(documents)))
        if found.limits:
            held = _tell(runtime, _reached(held, found.limits))
            break
    if all(document.reading == "unread" for document in notes):
        if isinstance(held.material, FoundEmails):
            raise NothingRead
        ids = [document.document_id for document in documents]
        listing = await context.renew_access().list_documents(ids)
        raise NothingRead if listing.documents else AccessLost
    left = [DocumentNotes(document.document_id) for document in documents[len(notes) :]]
    return {"held": held, "notes": [*notes, *left]}


async def _write(
    model: BaseChatModel,
    context: WorkflowContext,
    index: int,
    step: WriteStep,
    held: Held,
    notes: list[DocumentNotes],
) -> dict[str, Any]:
    """The text, verified. How the documents were read is told by the first writing, which was given
    them; the next ones only know the text they take up, shown as it is if they fail."""
    request = request_of(step, context.steps, context.answers)
    assert not isinstance(held.material, FoundEmails) or notes
    material = notes or cast(Found | WrittenText, held.material)
    try:
        draft = await write_step(model, context.access, context.meter, request, material)
        result = await verify(context.access, draft)
    except _OVER:
        raise
    except Exception as failure:
        if not isinstance(held.material, WrittenText):
            raise
        return {"outcome": await _last_text(context, index, held, held.material, failure)}
    readings = held.readings
    if not isinstance(held.material, WrittenText):
        readings = tuple(DocumentRead(d.document_id, d.reading) for d in result.documents)
    held = Held(
        to_keep(draft, result),
        readings,
        held.limits,
        truncated=held.truncated or result.truncated,
        emails=held.emails,
    )
    if index == len(context.steps) - 1 or result.answer.outcome != "answered":
        return {"outcome": _finished(context, result.answer, held)}
    return {"held": held, "notes": []}


async def _last_text(
    context: WorkflowContext, index: int, held: Held, text: WrittenText, failure: Exception
) -> Finished:
    """The end of a run whose step `index` failed after `text` was finished (FR-24)."""
    await context.meter.check()
    answer = await show_again(context.access, text)
    if isinstance(failure, LimitReached):
        held = _reached(held, [failure.limit])
    ended = _finished(context, answer, held)
    return replace(ended, incomplete=True, failed_step=index, failure=failure)


def _tell(runtime: Runtime[WorkflowContext], held: Held) -> Held:
    runtime.stream_writer({"event": "limits", "data": held.limits})
    return held


def _reached(held: Held, limits: Sequence[AnalysisLimit]) -> Held:
    named = [_NAMED[limit] for limit in limits if limit in _NAMED]
    return Held(
        held.material,
        held.readings,
        tuple(dict.fromkeys([*held.limits, *named])),
        held.truncated,
        held.emails,
    )


def _finished(context: WorkflowContext, answer: VerifiedAnswer | None, held: Held) -> Finished:
    """« Incomplete »: a limit, a text that was cut, a document left unread, or one read in part by
    « Lire ». Without this step, the useful passages are all that was asked of a document."""
    reads = any(isinstance(step, ReadStep) for step in context.steps)
    missing = ("unread", "partial") if reads else ("unread",)
    return Finished(
        answer=answer,
        readings=held.readings,
        limits=held.limits,
        truncated=held.truncated,
        incomplete=bool(held.limits)
        or held.truncated
        or any(document.reading in missing for document in held.readings),
    )


def _reading(index: int, read: int, total: int) -> WorkflowProgress:
    return WorkflowProgress(
        step_index=index, block="read", documents_read=read, documents_total=total
    )


def build(
    model: BaseChatModel, checkpointer: BaseCheckpointSaver | None = None
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """The graph of the workflows on `model`, built from `bounded(entry, OUTPUT_TOKENS)`, the same
    for every step. A checkpointer is refused (module docstring)."""
    if checkpointer is not None:
        raise ValueError("a workflow takes no checkpointer: its state holds texts of documents")

    async def step(state: WorkflowState, runtime: Runtime[WorkflowContext]) -> dict[str, Any]:
        context = runtime.context
        if not isinstance(context, WorkflowContext):
            raise TypeError("a workflow runs only with its context")
        index, held = state.get("index", context.start), state.get("held", context.held)
        current = context.steps[index]
        await context.meter.check()
        after: dict[str, Any] = {"index": index + 1}
        match current:
            case AskStep():  # answered at the launch
                return after
            case ApproveStep():
                return {"outcome": Waiting(index, held)}
            case SearchStep():
                _announce(runtime, WorkflowProgress(step_index=index, block=current.block))
                return after | await _search(context, current)
            case ReadStep():
                assert isinstance(held.material, (Found, FoundEmails))
                total = (
                    len(held.material.emails)
                    if isinstance(held.material, FoundEmails)
                    else len(held.material.documents)
                )
                _announce(runtime, _reading(index, 0, total))
                return after | await _read(model, runtime, index, current, held)
            case WriteStep():
                _announce(runtime, WorkflowProgress(step_index=index, block=current.block))
                notes = state.get("notes", [])
                return after | await _write(model, context, index, current, held, notes)

    graph = StateGraph(
        WorkflowState,
        context_schema=WorkflowContext,
        input_schema=WorkflowGraphInput,
        output_schema=WorkflowGraphOutput,
    )
    graph.add_node("step", step)
    graph.add_edge(START, "step")
    graph.add_conditional_edges("step", _next, ["step", END])
    return graph.compile(name=NAME)
