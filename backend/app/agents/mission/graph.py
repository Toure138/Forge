"""The graph of a Mission (spec 033, plan P2 and P4; ADR-0026).

    START -- `Preparing` --> plan --> END : an outcome, checked
          -- `Executing` --> task --> END : a verified result
                             task -- another task --> task

- `plan`: the model proposes, `plan.checked` judges. An answer that cannot be used and a plan that
  breaks a rule are the same thing: asked once more, with our words for what was wrong, never with
  the refused plan; then `PlanRejected`;
- `task`: the next task of the approved plan, in its order. Before each: the run is still at work
  and its model permitted (`Meter.check`), the person has the permission of the capability.

The model runs nothing and chooses nothing here: the plan, the bases, the request and the limits
are in the context. A result carries the strictest label of all that made it; a capability that
sends data out never receives a private text (`_may_send`). A task that fails has already been
tried twice by the parts. It is then « failed », and those that wait for it « skipped », except the
last one, which writes with what exists. If the last one fails, the last text finished before it is
shown, verified again. A right on every base, the model or the run itself lost end the Mission.

Each change writes `{"event": "step", "data": MissionProgress}` to the `custom` stream. The state
holds texts of documents, which no memory may keep (FR-25): the graph takes no checkpointer, and
only its output leaves the run.
"""

from collections.abc import Mapping, Sequence
from typing import Any, Final, Literal, TypedDict
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from app.agents.blocks.ask_model import ask
from app.agents.blocks.limits import AnalysisStopped, CallFailed, LimitReached, ModelNotPermitted
from app.agents.blocks.write import AccessLost, show_again
from app.agents.capabilities.labels import Label, may_leave, strictest
from app.agents.capabilities.registry import CAPABILITIES, Declaration, Registry
from app.agents.mission.context import (
    DocumentRead,
    Done,
    Executing,
    Handed,
    PlanRejected,
    Preparing,
)
from app.agents.mission.cost import writing_reserve
from app.agents.mission.plan import Prepared, PrepareMission, Problems, checked
from app.agents.mission.prompts import prepare_messages
from app.agents.mission.tasks import RUNNERS, Runner, Work
from app.agents.rag.citations import VerifiedAnswer
from app.core.llm.catalog import Capability
from app.schemas.analyses import AnalysisLimit, DocumentReading
from app.schemas.missions import MissionLimit, MissionProgress, TaskState

NAME: Final = "mission"
DESCRIPTION: Final = (
    "Plans the tasks of a complex request, then runs them on your knowledge bases once you "
    "approve the plan."
)
REQUIRED_CAPABILITIES: Final[frozenset[Capability]] = frozenset({"tools"})

OUTPUT_KEYS: Final = ("prepared", "done")

# The limits a result names; that on searches is never one: the order of the passages is lost.
_NAMED: Final[dict[AnalysisLimit, MissionLimit]] = {
    "documents": "documents",
    "volume": "volume",
    "duration": "duration",
    "cost": "cost",
}
# The run may not go on: these are not failures of a task.
_OVER: Final = (AnalysisStopped, ModelNotPermitted)
_RANK: Final[tuple[DocumentReading, ...]] = ("unread", "partial", "full")


class SendingNotAgreed(Exception):
    """FR-22: a capability that sends data out would receive a private text."""


class MissionInput(TypedDict):
    """Nothing: everything a run needs is in its context."""


class MissionOutput(TypedDict, total=False):
    prepared: Prepared  # of a preparation
    done: Done  # of a run


class MissionState(MissionOutput, total=False):
    index: int  # of the task to run
    states: list[TaskState]
    handed: dict[int, Handed]  # what the finished tasks give
    readings: list[DocumentRead]
    limits: list[MissionLimit]
    partial: bool  # something is missing that no limit tells
    truncated: bool
    failures: list[Exception]


def _start(state: MissionState, runtime: Runtime[Any]) -> Literal["plan", "task"]:
    return "task" if isinstance(runtime.context, Executing) else "plan"


def _next(state: MissionState) -> Literal["task", "__end__"]:
    return "__end__" if "done" in state else "task"


def _announce(runtime: Runtime[Any], progress: MissionProgress) -> None:
    runtime.stream_writer({"event": "step", "data": progress.model_dump(exclude_none=True)})


def _may_send(declared: Declaration[Any], given: Sequence[Handed]) -> None:
    """Nobody agrees yet to a text written while the Mission runs: only what comes from no private
    data may leave."""
    label = strictest(handed.label for handed in given)
    if declared.sends_out and not may_leave(label, agreed=False):
        raise SendingNotAgreed


def build(
    model: BaseChatModel,
    checkpointer: BaseCheckpointSaver | None = None,
    *,
    capabilities: Registry = CAPABILITIES,
    runners: Mapping[str, Runner] = RUNNERS,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """The graph of the Missions on `model`, built from `bounded(entry, OUTPUT_TOKENS)`. A
    checkpointer is refused (module docstring)."""
    if checkpointer is not None:
        raise ValueError("a Mission takes no checkpointer: its state holds texts of documents")

    async def plan(state: MissionState, runtime: Runtime[Any]) -> dict[str, Any]:
        context = runtime.context
        if not isinstance(context, Preparing):
            raise TypeError("the preparation of a Mission runs only with its context")
        _announce(runtime, MissionProgress())
        return {"prepared": await _prepare(model, context)}

    async def task(state: MissionState, runtime: Runtime[Any]) -> dict[str, Any]:
        context: Executing = runtime.context
        tasks, index = context.plan.tasks, state.get("index", 0)
        current, last = tasks[index], index == len(tasks) - 1
        states: list[TaskState] = list(state.get("states", [])) or ["waiting" for _ in tasks]
        handed, failures = dict(state.get("handed", {})), list(state.get("failures", []))
        limits, readings = list(state.get("limits", [])), list(state.get("readings", []))
        partial, truncated = state.get("partial", False), state.get("truncated", False)
        declared = capabilities[current.capability]
        given = [(tasks[n].name, handed[n]) for n in current.after if n in handed]
        missing = [tasks[n].name for n in current.after if n not in handed]

        async def move(to: TaskState) -> None:
            states[index] = to
            await context.record(states)
            _announce(runtime, MissionProgress(task=index, state=to))

        def on_limits(reached: Sequence[AnalysisLimit]) -> None:
            named = [_NAMED[limit] for limit in reached if limit in _NAMED]
            limits.extend(named)
            context.note((), named)

        def on_read(read: int, total: int) -> None:
            _announce(
                runtime, MissionProgress(task=index, documents_read=read, documents_total=total)
            )

        await context.meter.check()
        if not await context.allowed(declared.permission):
            raise AccessLost
        answer: VerifiedAnswer | None = None
        if missing and (not last or not given):
            await move("skipped")
        else:
            await move("running")
            context.meter.keep_for_writings(
                *writing_reserve(context.meter.entry, tasks[index + 1 :], context.meter.limits)
            )
            taken = {d.document_id for h in handed.values() if h.found for d in h.found.documents}
            try:
                _may_send(declared, [one for _, one in given])
                outcome = await runners[current.capability](
                    Work(
                        model=model,
                        context=context,
                        task=current,
                        given=given,
                        missing=missing,
                        documents_left=max(0, context.meter.max_documents - len(taken)),
                        on_limits=on_limits,
                        on_read=on_read,
                    )
                )
            except _OVER:
                raise
            except Exception as failure:
                if isinstance(failure, LimitReached):
                    on_limits([failure.limit])
                failures.append(failure)
                await move("failed")
            else:
                label = strictest([outcome.handed.label, *(one.label for _, one in given)])
                handed[index] = Handed(
                    label, outcome.handed.found, outcome.handed.notes, outcome.handed.text
                )
                readings.extend(outcome.readings)
                context.note(outcome.readings, ())
                truncated = truncated or outcome.truncated
                partial = partial or outcome.left_out
                answer = outcome.answer if last else None
                await move("done")
        after: dict[str, Any] = {
            "index": index + 1,
            "states": states,
            "handed": handed,
            "readings": readings,
            "limits": list(dict.fromkeys(limits)),
            "partial": partial,
            "truncated": truncated,
            "failures": failures,
        }
        if last:
            label = handed[index].label if index in handed else "public"
            if answer is None:
                answer, label = await _last_text(context, handed, failures)
            after["done"] = _done(after, answer, label)
        return after

    graph = StateGraph(
        MissionState,
        input_schema=MissionInput,
        output_schema=MissionOutput,
    )
    graph.add_node("plan", plan)
    graph.add_node("task", task)
    graph.add_conditional_edges(START, _start, ["plan", "task"])
    graph.add_edge("plan", END)
    graph.add_conditional_edges("task", _next, ["task", END])
    return graph.compile(name=NAME)


async def _prepare(model: BaseChatModel, context: Preparing) -> Prepared:
    """Two calls at most in all, whatever goes wrong with the first."""
    failure: CallFailed | None = None
    problems: Problems = ()
    for _ in range(2):
        messages = prepare_messages(
            context.request,
            context.bases,
            earlier=context.earlier,
            previous=context.previous,
            problems=problems,
        )
        try:
            if failure is not None:
                await context.meter.pause(failure, "prepare")
            answer = await ask(model, context.meter, messages, PrepareMission)
        except CallFailed as failed:
            if failed.fatal:
                raise
            failure = failed
            continue
        failure = None
        bases = [base for base, _ in context.bases]
        found = (
            ("unreadable_answer",)
            if answer is None
            else checked(answer, bases, may_ask=context.may_ask)
        )
        if isinstance(found, Prepared):
            return found
        problems = found
    if failure is not None:
        raise failure
    raise PlanRejected(problems)


async def _last_text(
    context: Executing, handed: Mapping[int, Handed], failures: Sequence[Exception]
) -> tuple[VerifiedAnswer, Label]:
    """The last text finished before the result failed, if it can still be read; the failure
    otherwise: the Mission ends without a result."""
    await context.meter.check()
    for index in sorted(handed, reverse=True):
        text = handed[index].text
        if text is None or not text.sources:
            continue
        try:
            return await show_again(context.open_access(None), text), handed[index].label
        except AccessLost:
            continue
    raise failures[-1] if failures else AccessLost


def _done(state: Mapping[str, Any], answer: VerifiedAnswer, label: Label) -> Done:
    """« Incomplete »: a limit, a text that was cut or left out, a task not done, a document that a
    task « Lire » did not read whole, or one that gave nothing."""
    best: dict[UUID, DocumentRead] = {}
    for one in state["readings"]:
        known = best.get(one.document_id, one)
        best[one.document_id] = max(known, one, key=lambda read: _RANK.index(read.reading))
    read = {d.document_id for h in state["handed"].values() for d in h.notes}
    missing = any(
        one.reading == "unread" or (one.reading == "partial" and one.document_id in read)
        for one in best.values()
    )
    return Done(
        answer=answer,
        states=tuple(state["states"]),
        readings=tuple(best.values()),
        limits=tuple(state["limits"]),
        truncated=state["truncated"],
        incomplete=bool(state["limits"])
        or state["truncated"]
        or state["partial"]
        or missing
        or any(one != "done" for one in state["states"]),
        label=label,
        failures=tuple(state["failures"]),
    )
