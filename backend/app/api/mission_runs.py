"""The Missions as SSE streams (spec 033, plan P4 and P6; spec 034, plan P9 and
P12; ADR-0026). How they are paid, how they end
and what is logged is in `plan_runs.py`, shared with the Analyst.

`preparation` is opened by `POST /agents/mission/stream`: `metadata`, `notice` if any, `step`, then
`mission` (`MissionView`, whose status tells questions, a plan, a simple or an impossible request)
and `done`. When neither answer of the model can be proposed: `error` `mission_not_planned`, with
`problems`, and nothing is recorded. `execution` is opened by `POST /missions/{id}/approve`:
`metadata`, `notice` if any, `step` for each change of a task, `revision` when
tasks are added, `final`, `done`.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sse_starlette.sse import EventSourceResponse

from app.agents.blocks.limits import AnalysisStopped, ApprovedRun, LimitReached, Meter
from app.agents.mission.calculations import to_keep
from app.agents.mission.context import DocumentRead, Done, Executing, PlanRejected, Preparing
from app.agents.mission.plan import Prepared
from app.api.events import sse
from app.api.plan_runs import (
    COMMON_MESSAGES,
    ApprovedStream,
    Codes,
    Ending,
    PlanRun,
    PreparationStream,
    Unfinished,
    response,
)
from app.core.authz import OrganizationPermission, permissions_now
from app.db.context import RequestDb
from app.schemas.missions import (
    MissionEnding,
    MissionFinal,
    MissionLimit,
    MissionPlan,
    MissionReading,
    MissionRevision,
    MissionView,
    TaskState,
)
from app.services import galleries, knowledge_bases, missions, shown_sources
from app.services.answer_blocks import blocks_of
from app.services.calculations import Calculated, NotCalculable, refs_of
from app.services.missions import Mission, Preparation
from app.services.model_gateway import AnalysisRunUsage, CalculationUsage, TasksUsage
from app.services.spending import PrepaidAccount, RunAccount

CODES: Final = Codes("mission_stopped", "mission_access_lost", "mission_model_not_allowed")
MESSAGES: Final[dict[str, str]] = COMMON_MESSAGES | {
    "mission_access_lost": "You can no longer read what this Mission needs.",
    "mission_model_not_allowed": "The model may no longer be used for these knowledge bases.",
    "mission_stopped": "The Mission was stopped.",
    "mission_not_planned": "No plan could be made for this request.",
    "mission_table_too_large": "The tables are too large, or too many, to be read whole.",
    "mission_no_table": "No table could be read in these documents.",
    "mission_not_calculable": "The calculation could not be made.",
}

# A Mission as its person may see it now, with its offer: given by the route, the only caller of
# `decide()`.
Shown = Callable[[RequestDb, Mission], Awaitable[MissionView]]


def preparation(
    run: PlanRun,
    asked: Preparation,
    bases: Sequence[tuple[UUID, str]],
    shown: Shown,
    account: RunAccount,
) -> EventSourceResponse:
    """The stream that ends with a plan to approve, questions, or neither. `bases`: those of the
    conversation that the person can read, with their names. `account` holds the opening of the
    first call: the stream closes it."""
    return response(_Preparation(run, asked, bases, shown, account))


def execution(
    run: PlanRun, mission: Mission, approved_at: datetime, account: PrepaidAccount
) -> EventSourceResponse:
    """The stream of a Mission that is `running`: from here on, it ends with this response.
    `account` holds what its approval set aside."""
    return response(_Execution(run, mission, approved_at, account))


def _tasks(
    plan: MissionPlan,
    states: Sequence[TaskState] | None = None,
    revisions: Sequence[MissionRevision] = (),
    ending: MissionEnding | None = None,
    calculated: Sequence[Calculated | NotCalculable] = (),
) -> TasksUsage | None:
    if not plan.tasks:
        return None
    return TasksUsage(
        capabilities=sorted({task.capability for task in plan.tasks}),
        tasks=len(plan.tasks),
        dependencies=sum(len(task.after) for task in plan.tasks),
        failed=None if states is None else sum(state in ("failed", "skipped") for state in states),
        avoided=None if states is None else sum(state == "avoided" for state in states),
        revisions=None if states is None else len(revisions),
        ending=ending,
        calculation=_calculation(calculated),
    )


def _calculation(calculated: Sequence[Calculated | NotCalculable]) -> CalculationUsage | None:
    made = [one.result for one in calculated if isinstance(one, Calculated)]
    if made:
        operations = sorted({name for one in made for name in one.operations})
        return CalculationUsage("done", operations, max(one.rows_read for one in made))
    failed = [one for one in calculated if isinstance(one, NotCalculable)]
    return CalculationUsage(failed[-1].cause) if failed else None


class _Preparation(PreparationStream):
    agent_name = missions.AGENT_NAME
    outputs = ("prepared",)
    codes, messages = CODES, MESSAGES

    def __init__(
        self,
        run: PlanRun,
        asked: Preparation,
        bases: Sequence[tuple[UUID, str]],
        shown: Shown,
        account: RunAccount,
    ) -> None:
        super().__init__(run, account)
        self._asked, self._bases, self._shown = asked, bases, shown

    def _context(self) -> Preparing:
        asked = self._asked
        return Preparing(
            self.meter,
            asked.full_request,
            self._bases,
            earlier=asked.earlier,
            previous=asked.previous,
            may_ask=not asked.asked,
        )

    def _ending_of(self, exc: Exception) -> Ending:
        if isinstance(exc, PlanRejected):
            return Ending("mission_not_planned", "agent_error")
        return super()._ending_of(exc)

    def _told(self, exc: Exception) -> dict[str, Any]:
        if isinstance(exc, PlanRejected):
            return {"problems": list(exc.problems)}
        return super()._told(exc)

    async def _record(self, db: RequestDb, output: dict[str, Any]) -> dict[str, str]:
        prepared: Prepared = output["prepared"]
        state = self.run.state
        await self._journal(db, None, tasks=_tasks(prepared.plan))
        mission = await missions.record(
            db,
            self.run.conversation_id,
            self._asked,
            prepared.outcome,
            prepared.plan,
            catalog=state.catalog,
            now=state.clock.now(),
        )
        shown = await self._shown(db, mission)
        return sse("mission", shown.model_dump(mode="json"))


class _Execution(ApprovedStream):
    agent_name = missions.AGENT_NAME
    stage = "mission"
    outputs = ("done",)
    told = frozenset({"step", "revision"})
    codes, messages = CODES, MESSAGES

    def __init__(
        self, run: PlanRun, mission: Mission, approved_at: datetime, account: PrepaidAccount
    ) -> None:
        state = run.state
        meter = Meter(
            run.entry,
            missions.limits_of(mission, run.entry, state.settings),
            still_permitted=run.still_permitted,
            run=ApprovedRun(approved_at, self._still_running),
            clock=state.clock,
            account=account,
        )
        super().__init__(run, meter)
        self.account = account
        self._mission, self._approved_at = mission, approved_at
        self._states: Sequence[TaskState] = mission.task_states
        self._revisions: Sequence[MissionRevision] = ()
        self._names: dict[UUID, str] = {}
        self._ended_as: MissionEnding | None = None
        self._read: list[UUID] = []  # what the model was given, even if a right was lost since
        self._limits: list[MissionLimit] = []
        self._readings: list[MissionReading] = []
        self._calculated: list[Calculated | NotCalculable] = []

    async def _keep_row(self, db: RequestDb, now: datetime) -> bool:
        return await missions.keep_running(db, self._mission.id, now=now)

    async def _close_row(
        self, db: RequestDb, status: Unfinished, now: datetime
    ) -> Unfinished | None:
        return await missions.close(db, self._mission.id, status, now=now)

    def _context(self) -> Executing:
        settings = self.run.state.settings
        return Executing(
            meter=self.meter,
            plan=self._mission.plan,
            request=self._mission.full_request,
            now=self._approved_at,
            open_access=self._open_access,
            levels=self._levels,
            allowed=self._allowed,
            record=self._record_states,
            note=self._note,
            names=self._names,
            parallel=settings.missions_parallel,
            verifying=settings.missions_verify,
            calculations=self.run.state.calculations,
            calculated=self._calculated.append,
        )

    def _ending_of(self, exc: Exception) -> Ending:
        if isinstance(exc, NotCalculable):
            return Ending(f"mission_{exc.cause}", "stopped")
        return super()._ending_of(exc)

    async def _levels(self) -> dict[UUID, str]:
        run = self.run
        async with self._transaction() as db:
            readable = await knowledge_bases.readable_now(db, run.ctx, run.knowledge_base_ids)
        self._names.update({base.knowledge_base_id: base.name for base in readable})
        return {base.knowledge_base_id: base.level for base in readable}

    async def _allowed(self, permission: OrganizationPermission) -> bool:
        ctx = self.run.ctx
        async with self._transaction() as db:
            return permission in await permissions_now(
                db, ctx.organization_id, ctx.principal.user_id
            )

    async def _record_states(
        self, states: Sequence[TaskState], revisions: Sequence[MissionRevision]
    ) -> None:
        self._states, self._revisions = tuple(states), tuple(revisions)
        async with self._transaction() as db:
            await missions.record_states(db, self._mission.id, states, revisions)

    def _note(self, readings: Sequence[DocumentRead], limits: Sequence[MissionLimit]) -> None:
        self._read += [one.document_id for one in readings if one.reading != "unread"]
        self._limits += limits

    def _usage(self, **more: Any) -> AnalysisRunUsage:
        return super()._usage(
            limits=list(dict.fromkeys(self._limits)),
            document_ids=list(dict.fromkeys(self._read)),
            tasks=_tasks(
                self._mission.plan,
                self._states,
                self._revisions,
                self._ended_as,
                self._calculated,
            ),
            **more,
        )

    async def _before_recording(self, output: Mapping[str, Any]) -> None:
        """The names of the documents are read now: one out of reach since then is not listed. A
        task that failed, in a Mission that gives a result all the same, is logged."""
        done: Done = output["done"]
        for failure in done.failures:
            ending = self._ending_of(failure)
            if ending.code in ("agent_error", "model_unavailable") and not isinstance(
                failure, LimitReached
            ):
                self._report(ending, failure)
        if done.readings:
            listing = await self._open_access().list_documents(
                [one.document_id for one in done.readings]
            )
            names = {document.document_id: document.name for document in listing.documents}
            self._readings = [
                MissionReading(
                    document_id=one.document_id, name=names[one.document_id], reading=one.reading
                )
                for one in done.readings
                if one.document_id in names
            ]
        await super()._before_recording(output)

    async def _record(self, db: RequestDb, output: dict[str, Any]) -> dict[str, str]:
        done: Done = output["done"]
        answer = done.answer
        kept = to_keep(done.calculations, done.drawable)
        message_id = await missions.finish(
            db,
            self._mission,
            answer=answer.answer,
            outcome=answer.outcome,
            citations=answer.citations,
            states=done.states,
            readings=done.readings,
            limits=done.limits,
            ending=done.ending,
            findings=done.findings,
            revisions=done.revisions,
            label=done.label,
            calculations=kept,
            now=self.run.state.clock.now(),
        )
        if message_id is None:  # stopped, or replaced, during the last step
            raise AnalysisStopped
        self._ended_as = done.ending
        await self._journal(db, None, citations=(answer.citations_kept, answer.citations_removed))
        charts = blocks_of(
            answer.answer,
            answer.citations,
            answer.outcome,
            done.truncated,
            {one.n: one.right for one in kept},
        )
        gallery = await galleries.of_answer(db, self.run.ctx, answer.citations, answer.outcome)
        final = MissionFinal(
            text=answer.answer,
            outcome=answer.outcome,
            citations=await shown_sources.shown(db, answer.citations),
            message_id=message_id,
            states=list(done.states),
            ending=done.ending,
            findings=list(done.findings),
            readings=self._readings,
            limits=list(done.limits),
            incomplete=done.incomplete,
            truncated=done.truncated,
            blocks=[*charts, *gallery],
            calculations=refs_of(kept),
        )
        return sse("final", final.model_dump(mode="json"))
