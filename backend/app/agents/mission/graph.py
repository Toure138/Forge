"""The graph of a Mission (spec 033, plan P2 and P4; spec 034, plan P1 and P6 to P9; ADR-0026).

    START -- `Preparing` --> plan --> END : an outcome, checked
          -- `Executing` --> execute --> verify --> END : a verified result
                                ^          | something expected is missing, twice at most
                                +- revise -+ refused: verify ends it

- `plan`: the model proposes, `plan.checked` judges. An answer that cannot be used and a plan that
  breaks a rule are the same thing: asked once more, with our words for what was wrong, never with
  the refused plan; then `PlanRejected`;
- `execute`: the tasks of the approved plan, several at a time (`running`);
- `verify`: rules hold the result to what was expected (`checks`), without any model. One may then
  add doubts, never remove one;
- `revise`: the model adds a few tasks, that `revision.revised` holds to what was approved. What
  succeeded is never done again. Refused, it is not asked again.

The model runs nothing and chooses nothing alone: the plan, the bases, the request and the limits
are in the context. A result carries the strictest label of all that made it, a revised plan that of
the text the model read to write it. Of several results, the one with the fewest findings is
shown; if none was finished, the last text before it, verified again. A right on every base, the
model or the run itself lost end the Mission.

Each change writes `{"event": "step", "data": MissionProgress}` to the `custom` stream, and a
revision `{"event": "revision", "data": MissionRevision}`. A plan that wants emails has
them prepared once the result is there (`emails`). The state holds texts of documents, which no
memory may keep (FR-25): the graph takes no checkpointer, and only its output leaves the run.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final, Literal, TypedDict
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from app.agents.blocks.ask_model import ask
from app.agents.blocks.limits import CallFailed, LimitReached
from app.agents.blocks.write import AccessLost, read_again, show_again
from app.agents.capabilities.labels import Label, strictest
from app.agents.capabilities.registry import CAPABILITIES, WEB, Registry
from app.agents.mission.calculations import Numbered, as_passage, numbered
from app.agents.mission.checks import check, ending_of, surely_right
from app.agents.mission.context import (
    DocumentRead,
    Done,
    Executing,
    PlanRejected,
    Preparing,
    SendingNotAgreed,
)
from app.agents.mission.cost import opinion_micros, tasks_micros
from app.agents.mission.crew import Team
from app.agents.mission.emails import Written, prepared
from app.agents.mission.frozen import executed
from app.agents.mission.plan import (
    Prepared,
    PrepareMission,
    PrepareServicesMission,
    PrepareWebMission,
    Problems,
    checked,
)
from app.agents.mission.prompts import opinion_messages, prepare_messages, revise_messages
from app.agents.mission.revision import (
    MAY_BE_REVISED,
    Opinion,
    RevisePlan,
    RevisePlanWithWeb,
    revised,
    worth_revising,
)
from app.agents.mission.running import Progress, Running
from app.agents.mission.services import ALL_RUNNERS
from app.agents.mission.tasks import Outcome, Runner
from app.agents.rag.citations import VerifiedAnswer, verify_citations
from app.core.llm.catalog import Capability
from app.outgoing.batch import Batch
from app.schemas.analyses import DocumentReading
from app.schemas.emails import NoEmails
from app.schemas.missions import (
    MAX_REVISIONS,
    Finding,
    MissionCause,
    MissionEnding,
    MissionProgress,
    MissionRevision,
    MissionTask,
)
from app.services.calculations import NotCalculable
from app.services.outside import ServiceNotUsed
from app.web.addresses import written_by_a_person
from app.web.errors import WebError
from app.web.session import MAX_PAGES

NAME: Final = "mission"
DESCRIPTION: Final = (
    "Plans the tasks of a complex request, then runs them on your knowledge bases once you "
    "approve the plan."
)
REQUIRED_CAPABILITIES: Final[frozenset[Capability]] = frozenset({"tools"})

OUTPUT_KEYS: Final = ("prepared", "done")

_RANK: Final[tuple[DocumentReading, ...]] = ("unread", "partial", "full")


class MissionInput(TypedDict):
    """Nothing: everything a run needs is in its context."""


class MissionOutput(TypedDict, total=False):
    prepared: Prepared  # of a preparation
    done: Done  # of a run


class MissionState(MissionOutput, total=False):
    progress: Progress  # of a run


def _start(state: MissionState, runtime: Runtime[Any]) -> Literal["plan", "execute"]:
    return "execute" if isinstance(runtime.context, Executing) else "plan"


def _verified(state: MissionState) -> Literal["revise", "__end__"]:
    return "__end__" if "done" in state else "revise"


def _revised(state: MissionState) -> Literal["execute", "verify"]:
    return "verify" if state["progress"].settled else "execute"


def _announce(runtime: Runtime[Any], progress: MissionProgress) -> None:
    runtime.stream_writer({"event": "step", "data": progress.model_dump(exclude_none=True)})


def _team(model: BaseChatModel, context: Executing) -> Team:
    """`model` alone, unless the run was given one for each strength (spec 038)."""
    return context.team or Team.alone(model, context.meter.entry)


def build(
    model: BaseChatModel,
    checkpointer: BaseCheckpointSaver | None = None,
    *,
    capabilities: Registry = CAPABILITIES,
    runners: Mapping[str, Runner] = ALL_RUNNERS,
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

    async def execute(state: MissionState, runtime: Runtime[Any]) -> dict[str, Any]:
        context: Executing = runtime.context
        progress = state.get("progress") or Progress(list(context.plan.tasks))

        def enough(n: int) -> bool:
            """The rules only: a doubt would not stop anything (FR-6)."""
            outcome = progress.outcomes.get(n)
            if not _verifies(context) or outcome is None or outcome.answer is None:
                return False
            return not _short(progress, n) and not _findings(context, outcome, "not_found")

        await Running(
            _team(model, context),
            context,
            progress,
            capabilities=capabilities,
            runners=runners,
            announce=lambda moved: _announce(runtime, moved),
            enough=enough,
        ).run()
        return {"progress": progress}

    async def verify(state: MissionState, runtime: Runtime[Any]) -> dict[str, Any]:
        context: Executing = runtime.context
        progress = state["progress"]
        shown = await _shown(context, progress)
        if _verifies(context):
            if _may_revise(progress, shown):
                return {"progress": progress}
            team = _team(model, context)
            shown = await _doubted(team.model(team.crew.balanced), context, progress, shown)
        done = _done(context, progress, shown)
        if context.plan.emails:
            emails = await _emails(_team(model, context), context, progress, done, shown.place)
            shown = await _read_again(context, progress, shown)
            done = replace(_done(context, progress, shown), emails=emails)
        return {"done": done}

    async def revise(state: MissionState, runtime: Runtime[Any]) -> dict[str, Any]:
        context: Executing = runtime.context
        progress = state["progress"]
        change = await _revise(_team(model, context), context, progress)
        if change is None:
            progress.settled = True
        else:
            runtime.stream_writer({"event": "revision", "data": change.model_dump(mode="json")})
        return {"progress": progress}

    graph = StateGraph(
        MissionState,
        input_schema=MissionInput,
        output_schema=MissionOutput,
    )
    graph.add_node("plan", plan)
    graph.add_node("execute", execute)
    graph.add_node("verify", verify)
    graph.add_node("revise", revise)
    graph.add_conditional_edges(START, _start, ["plan", "execute"])
    graph.add_edge("plan", END)
    graph.add_edge("execute", "verify")
    graph.add_conditional_edges("verify", _verified, ["revise", END])
    graph.add_conditional_edges("revise", _revised, ["execute", "verify"])
    return graph.compile(name=NAME)


async def _prepare(model: BaseChatModel, context: Preparing) -> Prepared:
    """Two calls at most in all, whatever goes wrong with the first. Questions asked once more wait
    for a plan; without one, the person reads them rather than an error (spec 058, FR-3)."""
    failure: CallFailed | None = None
    asked_again: Prepared | None = None
    problems: Problems = ()
    addresses = written_by_a_person(context.request) if context.web else ()
    tool = PrepareWebMission if context.web else PrepareMission
    if context.offered.is_told:
        tool = PrepareServicesMission
    for _ in range(2):
        messages = prepare_messages(
            context.request,
            context.bases,
            earlier=context.earlier,
            previous=context.previous,
            problems=problems,
            web=context.web,
            addresses=addresses,
            offered=context.offered,
            today=context.today,
            files=context.files,
        )
        try:
            if failure is not None:
                await context.meter.pause(failure, "prepare")
            answer = await ask(model, context.meter, messages, tool)
        except CallFailed as failed:
            if failed.fatal:
                raise
            failure = failed
            continue
        failure = None
        bases = [base for base, _ in context.bases]
        if answer is not None and answer.outcome == "questions" and not context.may_ask:
            questions = checked(answer, bases, may_ask=True, offered=context.offered)
            asked_again = questions if isinstance(questions, Prepared) else asked_again
        found = (
            ("unreadable_answer",)
            if answer is None
            else checked(
                answer,
                bases,
                may_ask=context.may_ask,
                web=context.web,
                addresses=addresses,
                offered=context.offered,
            )
        )
        if isinstance(found, Prepared):
            return found
        problems = found
    if asked_again is not None:
        return asked_again
    if failure is not None:
        raise failure
    raise PlanRejected(problems)


# --- the result, and what is wrong with it ---


@dataclass(frozen=True)
class _Shown:
    """The text to show, that of the task `place`, and what the rules found."""

    place: int
    answer: VerifiedAnswer
    label: Label
    findings: tuple[Finding, ...]


def _verifies(context: Executing) -> bool:
    return context.verifying and bool(context.plan.expected_items)


def _findings(
    context: Executing,
    outcome: Outcome,
    unanswered: MissionCause,
    answer: VerifiedAnswer | None = None,
) -> tuple[Finding, ...]:
    plan, shown = context.plan, answer or outcome.answer
    assert shown is not None
    counted = numbered(shown, outcome.handed.calculations)
    return check(
        plan.expected_items,
        plan.language,
        counted.answer,
        outcome.claims,
        unanswered=unanswered,
        calculated=_passages(counted),
    )


def _passages(counted: Numbered) -> dict[int, tuple[str, str]]:
    return {n: (one.id, as_passage(one)) for n, one in counted.calculations.items()}


async def _shown(context: Executing, progress: Progress) -> _Shown:
    """The best of the results: the one with the fewest findings, the last of them if they are
    equal. None finished: the last text before them. The failure when there is nothing at all: the
    Mission ends without a result."""
    await context.meter.check()
    outcomes = progress.outcomes
    finals = [progress.enough] if progress.enough is not None else progress.finals
    unanswered = await _why_unanswered(context, progress) if _verifies(context) else "not_found"

    def judged(place: int, answer: VerifiedAnswer) -> _Shown:
        outcome = outcomes[place]
        findings = _findings(context, outcome, unanswered, answer) if _verifies(context) else ()
        return _Shown(place, answer, outcome.handed.label, findings)

    written = [n for n in finals if n in outcomes and outcomes[n].answer is not None]
    found: list[_Shown] = []
    for place in written:
        answer = outcomes[place].answer
        if progress.settled or place != max(outcomes):  # time went by: its rights are read again
            answer = await _again(context, outcomes[place])
        if answer is not None:
            found.append(judged(place, answer))
    if found:
        return min(reversed(found), key=lambda one: len(one.findings))

    for place in sorted(outcomes, reverse=True):
        text = outcomes[place].handed.text
        if text is not None and text.sources:
            answer = await _again(context, outcomes[place])
            if answer is not None:
                return judged(place, answer)
    for place in reversed(written):
        answer = await _with_the_rights_now(context, outcomes[place])
        if answer is not None:
            return judged(place, answer)
    raise progress.failures[max(progress.failures)] if progress.failures else AccessLost


async def _again(context: Executing, outcome: Outcome) -> VerifiedAnswer | None:
    """A finished text with the rights of the moment; None once one of its documents is lost."""
    text, access = outcome.handed.text, context.open_access(None)
    if text is None:
        return None
    try:
        if text.sources:
            return _counted(outcome, await show_again(access, text))
        await read_again(access, text)  # it cites nothing, but was written from documents
        return outcome.answer
    except AccessLost:
        return None


async def _with_the_rights_now(context: Executing, outcome: Outcome) -> VerifiedAnswer | None:
    """A result just before it is shown: like after its writing (`blocks.write.verify`), only the
    citations of what can still be read are kept. None: there is none left."""
    text = outcome.handed.text
    if text is None or not text.sources:
        return outcome.answer
    passages = await context.open_access(None).passages(list(text.sources))
    answer = verify_citations(text.text, passages, {passage.chunk_id for passage in passages})
    return _counted(outcome, answer) if answer.outcome == "answered" else None


def _counted(outcome: Outcome, answer: VerifiedAnswer) -> VerifiedAnswer:
    """A text verified once more: what the first check removed is no longer in it, but counts."""
    before = outcome.answer.citations_removed if outcome.answer is not None else 0
    return replace(answer, citations_removed=answer.citations_removed + before)


async def _why_unanswered(context: Executing, progress: Progress) -> MissionCause:
    """Why an item has no answer. A right that was lost says « not found », like something that is
    not in the documents (FR-10)."""
    if progress.reached:
        return "limit"
    for failure in progress.failures.values():
        if isinstance(failure, NotCalculable):
            return failure.cause
        if isinstance(failure, WebError | SendingNotAgreed):
            return "no_web"
        if isinstance(failure, ServiceNotUsed):
            return "no_service"
    if any(not isinstance(failure, AccessLost) for failure in progress.failures.values()):
        return "task_failed"
    unread = [one.document_id for one in _readings(progress) if one.reading == "unread"]
    if unread and (await context.open_access(None).list_documents(unread)).documents:
        return "not_read"
    return "not_found"


def _readings(progress: Progress, place: int | None = None) -> list[DocumentRead]:
    """How each document was read, at best, in the order of the tasks. In part, when the text of
    the task `place` was not given all that was noted of it."""
    used = _made_of(progress, place) if place is not None else set()
    cut = {i for n in used if n in progress.outcomes for i in progress.outcomes[n].cut}
    best: dict[UUID, DocumentRead] = {}
    for place in sorted(progress.outcomes):
        for one in progress.outcomes[place].readings:
            known = best.get(one.document_id, one)
            best[one.document_id] = max(known, one, key=lambda read: _RANK.index(read.reading))
    return [
        replace(one, reading="partial") if one.document_id in cut and one.reading == "full" else one
        for one in best.values()
    ]


def _made_of(progress: Progress, place: int) -> set[int]:
    """The task and all those that it owes something to."""
    owed, left = set[int](), [place]
    while left:
        n = left.pop()
        if n not in owed:
            owed.add(n)
            left += progress.tasks[n].after
    return owed


def _short(progress: Progress, place: int) -> bool:
    """Whether something is missing that no expected item tells: a limit, a text that was cut or
    left out, a task not done that no revision replaced, a document that a task « Lire » did not
    read whole, or one that gave nothing."""
    outcomes, states = progress.outcomes, progress.states
    used = [outcomes[n] for n in _made_of(progress, place) if n in outcomes]
    noted = {d.document_id for outcome in outcomes.values() for d in outcome.handed.notes}
    replaced = progress.first if set(states[progress.first :]) <= {"done", "avoided"} else 0
    return (
        bool(progress.reached)
        or any(outcome.truncated or outcome.left_out for outcome in used)
        or any(state in ("failed", "skipped") for state in states[replaced:])
        or any(
            one.reading == "unread" or (one.reading == "partial" and one.document_id in noted)
            for one in _readings(progress, place)
        )
    )


def _done(context: Executing, progress: Progress, shown: _Shown) -> Done:
    outcomes = progress.outcomes
    used = [outcomes[n] for n in _made_of(progress, shown.place) if n in outcomes]
    items = context.plan.expected_items if _verifies(context) else ()
    short = _short(progress, shown.place) or shown.place not in (
        progress.finals[-1],
        progress.enough,
    )
    ending: MissionEnding = ending_of(items, shown.findings, short=short)
    counted = numbered(shown.answer, outcomes[shown.place].handed.calculations)
    return Done(
        answer=counted.answer,
        calculations=counted.calculations,
        drawable=surely_right(counted.answer, _passages(counted)),
        states=tuple(progress.states),
        readings=tuple(_readings(progress, shown.place)),
        limits=progress.limits,
        truncated=any(outcome.truncated for outcome in used),
        ending=ending,
        label=shown.label,
        findings=shown.findings,
        revisions=tuple(progress.revisions),
        executed=executed(context.plan, progress.tasks, outcomes.keys(), shown.place)
        if ending == "complete"
        else None,
        failures=tuple(progress.failures[n] for n in sorted(progress.failures)),
    )


# --- what a model may add: a doubt, a few tasks ---


async def _doubted(
    model: BaseChatModel, context: Executing, progress: Progress, shown: _Shown
) -> _Shown:
    """`shown` with the doubts of the model, if it has any (FR-9): about items that the rules find
    answered, never the other way round. Without an opinion, for whatever reason, nothing changes.
    The rights are then read again."""
    items = context.plan.expected_items
    clean = set(range(len(items))) - {finding.item for finding in shown.findings}
    if not clean or shown.answer.outcome != "answered":
        return shown
    messages = opinion_messages(context.request, items, shown.answer.answer)
    try:
        opinion = await ask(model, context.meter, messages, Opinion)
    except (CallFailed, LimitReached):
        return shown
    doubts = [n for n in opinion.positions(len(items)) if n in clean] if opinion else []
    found = [*shown.findings, *(Finding(item=n, cause="doubt") for n in doubts)]
    last = len(items)
    found.sort(key=lambda one: last if one.item is None else one.item)
    return replace(await _read_again(context, progress, shown), findings=tuple(found))


async def _read_again(context: Executing, progress: Progress, shown: _Shown) -> _Shown:
    """After a call: the result with the rights of the moment."""
    answer = await _with_the_rights_now(context, progress.outcomes[shown.place])
    if answer is None:
        raise AccessLost
    return replace(shown, answer=answer)


async def _emails(
    team: Team, context: Executing, progress: Progress, done: Done, place: int
) -> Batch | NoEmails:
    """What the person asked to send, from what is shown of the result (spec 041)."""
    text = progress.outcomes[place].handed.text
    sources = () if text is None else text.sources
    result = Written(done.answer.answer, sources, done.label)
    return await prepared(team, context, progress.outcomes, result)


def _may_revise(progress: Progress, shown: _Shown) -> bool:
    fatal = any(isinstance(f, CallFailed) and f.fatal for f in progress.failures.values())
    return (
        not progress.settled
        and not progress.reached
        and not fatal
        and len(progress.revisions) < MAX_REVISIONS
        and worth_revising(
            shown.findings, revisions=len(progress.revisions), something_read=bool(progress.found)
        )
    )


async def _revise(team: Team, context: Executing, progress: Progress) -> MissionRevision | None:
    """Add the tasks of a revision to `progress`; None: refused, impossible, or useless. Asked
    once, of the strong model, and paid by what the approval set aside."""
    crew = team.crew
    plan, meter, tasks = context.plan, context.meter, progress.tasks
    shown = await _shown(context, progress)
    readable = await context.levels()
    searched = dict.fromkeys(base for task in plan.tasks for base in task.knowledge_base_ids)
    bases = [base for base in searched if base in readable and base in context.names]
    documents = max(0, meter.max_documents - len(progress.found))
    web = any(task.capability in WEB for task in plan.tasks)
    pages = 0 if context.web is None else MAX_PAGES - context.web.sent.pages
    messages = revise_messages(
        context.request,
        [context.names[base] for base in bases],
        [
            (task, state, _gave(progress.outcomes.get(n)))
            for n, (task, state) in enumerate(zip(tasks, progress.states, strict=True))
        ],
        plan.expected_items,
        shown.findings,
        shown.answer.answer,
        documents=documents,
        web=web,
    )
    tool = RevisePlanWithWeb if web else RevisePlan
    try:
        answer = await ask(team.model(crew.strong), meter, messages, tool)
    except (CallFailed, LimitReached):
        return None

    def affordable(wanted: Sequence[MissionTask]) -> bool:
        items = len(plan.expected_items)
        most = tasks_micros(crew, wanted, meter.max_documents, items=items, first=len(tasks))
        left = meter.limits.cost_micros - meter.spent_micros - opinion_micros(crew.balanced)
        return most <= left

    found = revised(
        answer,
        plan,
        bases,
        tasks,
        progress.outcomes,
        documents=documents,
        pages=pages,
        affordable=affordable,
    )
    if not isinstance(found, list):
        return None
    missing = [f for f in shown.findings if f.item is not None and f.cause in MAY_BE_REVISED]
    change = MissionRevision(
        items=tuple(f.item for f in missing if f.item is not None),
        causes=tuple(dict.fromkeys(f.cause for f in missing)),
        added=tuple(task.capability for task in found),
    )
    progress.first = len(tasks)
    progress.floor = strictest([progress.floor, shown.label])
    progress.tasks += found
    progress.states += ["waiting" for _ in found]
    progress.finals.append(len(progress.tasks) - 1)
    progress.revisions.append(change)
    return change


def _gave(outcome: Outcome | None) -> str:
    """What a task gave, in numbers: the words of its result are not told here."""
    if outcome is None:
        return ""
    handed = outcome.handed
    if handed.links:
        return f", {len(handed.links)} links found"
    if handed.found is not None:
        return f", {len(handed.found.documents)} documents found"
    if handed.text is not None:
        return ", a text"
    if handed.tables:
        return f", {len(handed.tables)} tables"
    if handed.calculations:
        return ", a calculation"
    return f", notes on {sum(bool(d.lines) for d in handed.notes)} documents"
