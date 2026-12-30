"""The tasks of a Mission at work, several at a time (spec 033, plan P4; spec 034, plan P1 to P4;
FR-1 to FR-3, FR-5, FR-6).

A task starts once those it waits for are over, `Executing.parallel` of them at most. What each may
take (documents, volume) is shared out before anything runs, and what they give is held by its
position: the order in which they end changes nothing.

Before each task: the run is still at work and its model permitted (`Meter.check`), the person has
the permission of the capability. The first task to learn that the run is over halts the meter: the
others finish the call under way, and make no other. A task that fails has already been tried twice
by the parts. It is « failed », and those that wait for it « skipped », except the last one, which
writes with what exists.

Each task works with the model of its strength (`crew`). A calculation or a writing whose model gave
no usable answer, twice, is done once again with the one of the rank above, if what is left holds
the most that it can cost (spec 038, FR-8): never for a failure of the provider, a limit or a right.
"""

import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final, get_args
from uuid import UUID

from app.agents.blocks.limits import AnalysisStopped, Halted, LimitReached, ModelNotPermitted
from app.agents.blocks.read import shares
from app.agents.blocks.write import AccessLost, WritingFailed
from app.agents.capabilities.labels import Label, label_of, may_leave, strictest
from app.agents.capabilities.registry import (
    SERVICES,
    SHOWN_FIRST,
    WEB,
    WEB_READ,
    Declaration,
    Registry,
)
from app.agents.mission.context import Executing, SendingNotAgreed
from app.agents.mission.cost import again_micros, writing_reserve
from app.agents.mission.crew import Team, strength_of
from app.agents.mission.tasks import NoUsableRecipe, Outcome, Runner, Work
from app.core.llm import ModelEntry
from app.schemas.analyses import AnalysisLimit
from app.schemas.missions import (
    MissionLimit,
    MissionProgress,
    MissionRevision,
    MissionTask,
    TaskState,
)
from app.services.outside import BASES
from app.services.web_access import WEB_BASE

# The limits a result names; that on searches is never one: the order of the passages is lost.
_NAMED: Final[dict[AnalysisLimit, MissionLimit]] = {
    "documents": "documents",
    "volume": "volume",
    "duration": "duration",
    "cost": "cost",
}
# The run may not go on: these are not failures of a task.
_OVER: Final = (AnalysisStopped, ModelNotPermitted)
_ENDED: Final[frozenset[TaskState]] = frozenset({"done", "failed", "skipped", "avoided"})

Announce = Callable[[MissionProgress], None]


@dataclass
class Progress:
    """Where a Mission is: its tasks, those of its revisions last (`first`: the first one of the
    last revision, 0 before any), and what each gave, in memory only (FR-25). `floor`: the label of
    all that the model read to write the tasks added."""

    tasks: list[MissionTask]
    states: list[TaskState] = field(default_factory=list)
    outcomes: dict[int, Outcome] = field(default_factory=dict)
    failures: dict[int, Exception] = field(default_factory=dict)
    reached: set[MissionLimit] = field(default_factory=set)
    first: int = 0
    floor: Label = "public"
    levels: dict[UUID, str] | None = None  # when it started, if something may leave
    revisions: list[MissionRevision] = field(default_factory=list)
    finals: list[int] = field(default_factory=list)  # the task that gives the result, each time
    enough: int | None = None  # the text that already holds all that was expected
    settled: bool = False  # no revision may follow

    def __post_init__(self) -> None:
        self.states = self.states or ["waiting" for _ in self.tasks]
        self.finals = self.finals or [len(self.tasks) - 1]

    @property
    def limits(self) -> tuple[MissionLimit, ...]:
        return tuple(limit for limit in get_args(MissionLimit) if limit in self.reached)

    @property
    def found(self) -> set[UUID]:
        """The documents found until now."""
        handed = [outcome.handed for outcome in self.outcomes.values()]
        return {d.document_id for one in handed if one.found for d in one.found.documents}


def may_send(declared: Declaration[Any], given: Sequence[Label]) -> None:
    """Only what comes from no private data may leave. The web alone may ask the person first, and
    does (`web.cleared`)."""
    asks = declared.name in SHOWN_FIRST
    if declared.sends_out and not asks and not may_leave(strictest(given), agreed=False):
        raise SendingNotAgreed


class Running:
    """One run of the tasks of `progress` that are not over. `enough`: whether the text of a task
    already holds all that was expected."""

    def __init__(
        self,
        team: Team,
        context: Executing,
        progress: Progress,
        *,
        capabilities: Registry,
        runners: Mapping[str, Runner],
        announce: Announce,
        enough: Callable[[int], bool],
    ) -> None:
        self.team, self.context, self.progress = team, context, progress
        self._capabilities, self._runners = capabilities, runners
        self._announce, self._enough = announce, enough
        self._places = asyncio.Semaphore(context.parallel)
        self._moving = asyncio.Lock()
        tasks, meter = progress.tasks, context.meter
        self._last = len(tasks) - 1
        self._waits = [
            set(task.after) | self._reads_before(n) | self._web_before(n)
            for n, task in enumerate(tasks)
        ]
        left = [n for n, state in enumerate(progress.states) if state not in _ENDED]
        opened = {"search", WEB_READ.name, *SERVICES}
        searches = [n for n in left if tasks[n].capability in opened]
        room = max(0, meter.max_documents - len(progress.found))
        asked = [tasks[n].max_documents or room for n in searches]
        self._documents = dict(zip(searches, shares(asked, room), strict=True))
        reads = sum(tasks[n].capability == "read" for n in left)
        self._characters = meter.characters_left // max(1, reads)

    def _bases(self, n: int) -> set[UUID]:
        """Those that the documents received by a reading may come from."""
        tasks = self.progress.tasks
        found = {base for waited in tasks[n].after for base in tasks[waited].knowledge_base_ids}
        given = {tasks[waited].capability for waited in tasks[n].after}
        found |= {BASES[one] for one in given if one in BASES}
        return found | {WEB_BASE} if WEB_READ.name in given else found

    def _web_before(self, n: int) -> set[int]:
        """In the plan, the web comes first: nothing private is read yet (spec 037, spec 044)."""
        tasks = self.progress.tasks
        if tasks[n].capability not in {"search", *SERVICES}:
            return set()
        planned = range(len(self.context.plan.tasks))
        return {other for other in planned if tasks[other].capability in WEB}

    def _read_by_the_plan(self) -> set[UUID]:
        """The bases, and the services."""
        tasks = self.context.plan.tasks
        bases = {b for task in tasks for b in task.knowledge_base_ids}
        return bases | {BASES[task.capability] for task in tasks if task.capability in BASES}

    async def _raised(self) -> Label:
        """Of what the plan reads whose level went up, or is out of reach, since the start."""
        before, now = self.progress.levels or {}, await self.context.levels()
        return strictest(
            label_of(now.get(base))
            for base in self._read_by_the_plan() & before.keys()
            if now.get(base) != before[base]
        )

    async def _read_until_now(self) -> Label:
        """Of all that a revision may owe something to: every result, the bases and the services of
        the plan."""
        levels, bases = await self.context.levels(), self._read_by_the_plan()
        return strictest(
            [
                *(outcome.handed.label for outcome in self.progress.outcomes.values()),
                *(label_of(levels.get(base)) for base in bases),
            ]
        )

    def _receives_a_text(self, n: int) -> bool:
        tasks = self.progress.tasks
        return any(tasks[waited].capability == "write" for waited in tasks[n].after)

    def _reads_before(self, n: int) -> set[int]:
        """The readings to wait for: a text changes what is asked of a document, which is read only
        once. So a reading that receives one keeps its place among those that may read the same."""
        tasks = self.progress.tasks
        if tasks[n].capability != "read":
            return set()
        return {
            before
            for before in range(n)
            if tasks[before].capability == "read"
            and self._bases(before) & self._bases(n)
            and (self._receives_a_text(before) or self._receives_a_text(n))
        }

    def _readers(self, n: int) -> list[MissionTask]:
        """The tasks for which `n` reads, in their order: those that may receive its documents."""
        tasks = self.progress.tasks
        return [
            task
            for other, task in enumerate(tasks)
            if task.capability == "read" and (other == n or self._bases(other) & self._bases(n))
        ]

    async def run(self) -> None:
        """Until every task is over, or the result is there. Raises what ends the Mission."""
        progress, meter = self.progress, self.context.meter
        running: dict[asyncio.Task[None], int] = {}
        over: BaseException | None = None
        sends = self.context.web is not None or self.context.outside is not None
        if sends and progress.levels is None:
            progress.levels = dict(await self.context.levels())
        try:
            while True:
                for n in self._ready(running.values()) if over is None else ():
                    if progress.enough is None and len(running) < self.context.parallel:
                        running[asyncio.ensure_future(self._one(n))] = n
                if not running:
                    break
                ended, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
                for task in sorted(ended, key=running.__getitem__):
                    n = running.pop(task)
                    failure = task.exception()
                    if failure is not None:
                        if over is None or isinstance(over, Halted):
                            over = failure
                        meter.halt()
                    elif progress.enough is None and n != self._last and self._enough(n):
                        progress.enough = n
                        meter.halt()
        finally:
            meter.resume()
            for task in running:  # the run itself was cut
                task.cancel()
            if running:
                await asyncio.gather(*running, return_exceptions=True)
        if progress.enough is not None and (over is None or isinstance(over, Halted)):
            await self._avoid_the_rest()
        elif over is not None:
            raise over

    def _ready(self, running: Any) -> list[int]:
        states, busy = self.progress.states, set(running)
        return [
            n
            for n, state in enumerate(states)
            if state == "waiting"
            and n not in busy
            and all(states[waited] in _ENDED for waited in self._waits[n])
        ]

    async def _avoid_the_rest(self) -> None:
        for n, state in enumerate(self.progress.states):
            if state not in _ENDED:
                await self._move(n, "avoided")

    async def _move(self, n: int, to: TaskState) -> None:
        async with self._moving:  # one after the other: the last state written is the last one
            self.progress.states[n] = to
            await self.context.record(self.progress.states, self.progress.revisions)
            self._announce(MissionProgress(task=n, state=to))

    async def _one(self, n: int) -> None:
        context, progress, meter = self.context, self.progress, self.context.meter
        tasks, outcomes = progress.tasks, progress.outcomes
        current, last = tasks[n], n == self._last
        declared = self._capabilities[current.capability]
        given = [(tasks[w].name, outcomes[w].handed) for w in current.after if w in outcomes]
        missing = [tasks[w].name for w in current.after if w not in outcomes]

        def on_limits(reached: Sequence[AnalysisLimit]) -> None:
            named = [_NAMED[limit] for limit in reached if limit in _NAMED]
            progress.reached.update(named)
            context.note((), named)

        def on_read(read: int, total: int) -> None:
            self._announce(MissionProgress(task=n, documents_read=read, documents_total=total))

        await meter.check()
        if not await context.allowed(declared.permission):
            raise AccessLost
        if missing and (not last or not given):
            await self._move(n, "skipped")
            return
        await self._move(n, "running")
        self._keep_for_writings()
        floor: list[Label] = [progress.floor] if n >= progress.first else []
        try:
            labels = [*floor, *(one.label for _, one in given)]
            may_send(declared, labels)
            added = 0 < progress.first <= n
            if added and declared.name in SHOWN_FIRST:
                labels.append(await self._read_until_now())
            outcome = await self._work(
                Work(
                    model=self.team.model(self._entry(n)),
                    context=context,
                    task=current,
                    given=given,
                    missing=missing,
                    documents=self._documents.get(n, 0),
                    characters=self._characters,
                    places=self._places,
                    on_limits=on_limits,
                    on_read=on_read,
                    readers=self._readers(n) if current.capability == "read" else (),
                    place=n,
                    last=last,
                    label=strictest(labels),
                    added=added,
                    raised=self._raised,
                )
            )
        except _OVER:
            raise
        except Exception as failure:
            if isinstance(failure, LimitReached):
                on_limits([failure.limit])
            progress.failures[n] = failure
            await self._move(n, "failed")
        else:
            label = strictest([outcome.handed.label, *floor, *(one.label for _, one in given)])
            outcomes[n] = replace(outcome, handed=replace(outcome.handed, label=label))
            context.note(outcome.readings, ())
            await self._move(n, "done")
        self._keep_for_writings()

    @property
    def _items(self) -> int:
        return len(self.context.plan.expected_items)

    def _entry(self, n: int) -> ModelEntry:
        return self.team.crew.of(strength_of(self.progress.tasks, n, items=self._items))

    async def _work(self, work: Work) -> Outcome:
        """The task, and once more with the rank above (module docstring)."""
        run = self._runners[work.task.capability]
        try:
            return await run(work)
        except (NoUsableRecipe, WritingFailed) as failure:
            n, crew = work.place, self.team.crew
            above = crew.above(strength_of(self.progress.tasks, n, items=self._items))
            if above is None or not self._has_room(n, again_micros(above, work.task)):
                raise
            await self.context.redone(n)
            self._announce(MissionProgress(task=n, redone=True))
            try:
                return await run(replace(work, model=self.team.model(above)))
            except LimitReached:
                raise failure from None

    def _has_room(self, n: int, micros: int) -> bool:
        """What the writings after `n` need is not for it."""
        self._keep_for_writings(but=n)
        room = self.context.meter.has_room(micros)
        self._keep_for_writings()
        return room

    def _keep_for_writings(self, but: int | None = None) -> None:
        progress, meter = self.progress, self.context.meter
        left = [n for n, state in enumerate(progress.states) if state not in _ENDED and n != but]
        micros, time = writing_reserve(
            self.team.crew, progress.tasks, left, meter.limits, items=self._items
        )
        meter.keep(micros if but is None or left else 0, time)
