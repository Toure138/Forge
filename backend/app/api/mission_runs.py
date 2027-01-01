"""The Missions as SSE streams (spec 033, plan P4 and P6; spec 034, plan P9 and
P12; ADR-0026). How they are paid, how they end
and what is logged is in `plan_runs.py`, shared with the Analyst.

`preparation` is opened by `POST /agents/mission/stream`: `metadata`, `notice` if any, `step`, then
`mission` (`MissionView`, whose status tells questions, a plan, a simple or an impossible request)
and `done`. When neither answer of the model can be proposed: `error` `mission_not_planned`, with
`problems`, and nothing is recorded. `execution` is opened by `POST /missions/{id}/approve`:
`metadata`, `notice` if any, `step` for each change of a task, `revision` when
tasks are added, `final`, `done`. `sending` (`MissionSending`, spec 037) asks the person whether an
exact text may leave for the web, or which emails, events or calls they agree to (spec 044),
answered by `POST /missions/{id}/sending`; `sending_over` says that it is not asked any more.

The run goes on without the page (`following.py`, spec 059): only `POST /missions/{id}/stop`, its
own end or that of the server ends it. `GET /missions/{id}/follow` gives the same events again.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID, uuid4

from langgraph.config import get_stream_writer
from sse_starlette.sse import EventSourceResponse

from app.agents.blocks.limits import AnalysisStopped, ApprovedRun, LimitReached, Meter
from app.agents.capabilities.registry import SERVICES, WEB
from app.agents.mission.calculations import to_keep
from app.agents.mission.context import (
    DocumentRead,
    Done,
    Executing,
    Listed,
    PlanRejected,
    Preparing,
    Proposed,
    SendingNotAgreed,
)
from app.agents.mission.crew import Team
from app.agents.mission.offered import NOTHING, Offered
from app.agents.mission.plan import Prepared
from app.api.events import sse
from app.api.following import FollowedRun, FollowingResponse, RunsAtWork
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
from app.outgoing.rule import ApprovedRule
from app.schemas.calendar import ApprovalEvent
from app.schemas.mail import ApprovalEmail
from app.schemas.missions import (
    AnswerSending,
    MissionEnding,
    MissionFinal,
    MissionLimit,
    MissionPlan,
    MissionReading,
    MissionRevision,
    MissionSending,
    MissionView,
    TaskState,
)
from app.schemas.outside import KeptItem, KeptOutside, OutsideItem, OutsideUse, ToolSource
from app.schemas.web import WebSource, WebUse
from app.services import (
    analyses,
    email_rules,
    galleries,
    knowledge_bases,
    mission_services,
    missions,
    shown_sources,
    web_settings,
)
from app.services.answer_blocks import blocks_of
from app.services.calculations import Calculated, NotCalculable, refs_of
from app.services.document_access import DocumentAccess
from app.services.missions import Mission, Preparation
from app.services.model_gateway import (
    AnalysisRunUsage,
    CalculationUsage,
    ServicesUsage,
    TasksUsage,
    WebUsage,
)
from app.services.outside import Counts, Outside, OutsideAccess, ServiceNotUsed, is_outside
from app.services.spending import PrepaidAccount, RunAccount
from app.services.web_access import WebAccess, is_web
from app.web.addresses import written_by_a_person
from app.web.errors import WebError
from app.web.session import WebRules, WebSession

CODES: Final = Codes("mission_stopped", "mission_access_lost", "mission_model_not_allowed")
MESSAGES: Final[dict[str, str]] = COMMON_MESSAGES | {
    "mission_access_lost": "You can no longer read what this Mission needs.",
    "mission_model_not_allowed": "The model may no longer be used for these knowledge bases.",
    "mission_stopped": "The Mission was stopped.",
    "mission_not_planned": "No plan could be made for this request.",
    "mission_table_too_large": "The tables are too large, or too many, to be read whole.",
    "mission_no_table": "No table could be read in these documents.",
    "mission_not_calculable": "The calculation could not be made.",
    "mission_no_web": "The web could not be used, and this Mission had nothing else.",
    "mission_no_service": "The mail, the calendar or the tool could not be used, and this Mission "
    "had nothing else.",
}

# How long a text waits for the agreement of its person (spec 037, Q6), half of the time left at
# most; the answer is looked for each `SENDING_POLL`, and the lease extended now and then.
SENDING_SECONDS: Final = 600
SENDING_POLL: Final = 1.0
_CHECK_EVERY: Final = 5

# A Mission as its person may see it now, with its offer: given by the route, the only caller of
# `decide()`.
Shown = Callable[[RequestDb, Mission], Awaitable[MissionView]]


def preparation(
    run: PlanRun,
    asked: Preparation,
    bases: Sequence[tuple[UUID, str]],
    shown: Shown,
    account: RunAccount,
    *,
    web: bool = False,
    offered: Offered = NOTHING,
    files: Sequence[tuple[UUID, str]] = (),
) -> EventSourceResponse:
    """The stream that ends with a plan to approve, questions, or neither. `bases`: those of the
    conversation that the person can read, with their names. `account` holds the opening of the
    first call: the stream closes it. `web`: the plan may use it (spec 037); `offered`: the services
    that it may use too (spec 044). `files`: of these bases, for their names (spec 058)."""
    return response(_Preparation(run, asked, bases, shown, account, web, offered, files))


def execution(
    run: PlanRun,
    mission: Mission,
    approved_at: datetime,
    account: PrepaidAccount,
    rule: ApprovedRule | None = None,
) -> EventSourceResponse:
    """The stream of a Mission that is `running`: it starts with this response, and goes on without
    it. `account` holds what its approval set aside; `rule`: the one its emails may leave by."""
    followed = followed_run(run, mission, approved_at, account, rule)
    at_work: RunsAtWork = run.state.runs_at_work
    return FollowingResponse(followed, lambda: at_work.start(mission.id, followed))


def followed_run(
    run: PlanRun,
    mission: Mission,
    approved_at: datetime,
    account: PrepaidAccount,
    rule: ApprovedRule | None = None,
) -> FollowedRun:
    """The same, without a page: a regular task starts it (spec 063)."""
    stream = _Execution(run, mission, approved_at, account, rule)
    stopped = {"code": CODES.stopped, "message": MESSAGES[CODES.stopped]}
    followed = FollowedRun(
        stream.events(), stream.interrupted, (sse("error", stopped), sse("done", {}))
    )
    stream.is_followed = lambda: followed.is_followed
    return followed


def _tasks(
    plan: MissionPlan,
    states: Sequence[TaskState] | None = None,
    revisions: Sequence[MissionRevision] = (),
    ending: MissionEnding | None = None,
    calculated: Sequence[Calculated | NotCalculable] = (),
    web: WebSession | None = None,
    outside: Outside | None = None,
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
        web=None
        if web is None
        else WebUsage(len(web.sent.searches), web.sent.pages, web.sent.asked, web.sent.refused),
        services=None if outside is None else _services(outside.counts),
    )


def _services(counts: Counts) -> ServicesUsage:
    return ServicesUsage(
        counts.found, counts.kept, counts.calls, counts.failed, counts.asked, counts.refused
    )


def _calculation(calculated: Sequence[Calculated | NotCalculable]) -> CalculationUsage | None:
    made = [one.result for one in calculated if isinstance(one, Calculated)]
    if made:
        operations = sorted({name for one in made for name in one.operations})
        return CalculationUsage("done", operations, max(one.rows_read for one in made))
    failed = [one for one in calculated if isinstance(one, NotCalculable)]
    return CalculationUsage(failed[-1].cause) if failed else None


def _is_a_document(knowledge_base_id: UUID | None) -> bool:
    """Of the organization: neither a page of the web, nor what a service gave."""
    return not is_web(knowledge_base_id) and not is_outside(knowledge_base_id)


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
        web: bool,
        offered: Offered,
        files: Sequence[tuple[UUID, str]],
    ) -> None:
        super().__init__(run, account)
        self._files = files
        self._web, self._offered = web, offered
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
            web=self._web,
            offered=self._offered,
            today=self.run.state.clock.now().date(),
            files=self._files,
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
            by=analyses.PreparedBy(self.run.entry.id, self.run.automatic),
        )
        shown = await self._shown(db, mission)
        return sse("mission", shown.model_dump(mode="json"))


class _Execution(ApprovedStream):
    agent_name = missions.AGENT_NAME
    stage = "mission"
    outputs = ("done",)
    told = frozenset({"step", "revision", "sending", "sending_over"})
    codes, messages = CODES, MESSAGES
    is_followed: Callable[[], bool]  # a page shows it now: its end is seen (spec 059)

    def __init__(
        self,
        run: PlanRun,
        mission: Mission,
        approved_at: datetime,
        account: PrepaidAccount,
        rule: ApprovedRule | None = None,
    ) -> None:
        state = run.state
        meter = Meter(
            run.entry,
            missions.limits_of(mission, run.models, state.settings),
            still_permitted=run.still_permitted,
            run=ApprovedRun(approved_at, self._still_running),
            clock=state.clock,
            account=account,
        )
        super().__init__(run, meter)
        self.account = account
        self._mission, self._approved_at, self._rule = mission, approved_at, rule
        self._states: Sequence[TaskState] = mission.task_states
        self._revisions: Sequence[MissionRevision] = ()
        self._names: dict[UUID, str] = {}
        self._ended_as: MissionEnding | None = None
        self._read: list[UUID] = []  # what the model was given, even if a right was lost since
        self._limits: list[MissionLimit] = []
        self._readings: list[MissionReading] = []
        self._calculated: list[Calculated | NotCalculable] = []
        self._models = missions.models_of(mission.plan, run.models)
        self._redone: list[int] = []
        self._asking = asyncio.Lock()  # one text at a time is shown to the person
        self._shown: Mapping[UUID, ApprovalEmail | ApprovalEvent] = {}
        self._outside: Outside | None = None
        if any(task.capability in SERVICES for task in mission.plan.tasks):
            self._outside = mission_services.outside(state, run.ctx, mission.id, self._transaction)
        self._web: WebSession | None = None
        if state.web_engine is not None and any(t.capability in WEB for t in mission.plan.tasks):
            self._web = WebSession(
                engine=state.web_engine,
                fetcher=state.web_fetcher(),
                rules=self._web_rules,
                pay=meter.pay,
                now=state.clock.now,
                written=written_by_a_person(mission.full_request),
            )

    def _open_access(self, knowledge_base_ids: Sequence[UUID] | None = None) -> DocumentAccess:
        """With the pages of the run, if it uses the web, and what it took from the services."""
        documents = super()._open_access(knowledge_base_ids)
        if self._outside is not None:
            documents = OutsideAccess(self._outside, documents)
        return documents if self._web is None else WebAccess(self._web.pages, documents)

    async def _web_rules(self) -> WebRules:
        async with self._transaction() as db:
            return await web_settings.rules_now(db, self.run.ctx.principal.user_id)

    async def _agree(self, proposed: Proposed) -> tuple[str, ...] | None:
        """What the person lets leave of these exact texts (spec 037, FR-7)."""
        answer = await self._ask(kind=proposed.kind, texts=list(proposed.texts))
        if answer is None:
            return None
        if proposed.kind == "search" and answer.words is not None:
            return (answer.words,)
        return proposed.texts

    async def _approve(self, listed: Listed) -> frozenset[int] | None:
        """The lines that the person keeps of a list (spec 044, FR-4, FR-9)."""
        answer = await self._ask(
            kind=listed.kind,
            emails=list(listed.emails),
            events=list(listed.events),
            tool=None if listed.tool is None else missions.tool_view(listed.tool),
        )
        if answer is None:
            return None
        return frozenset(range(listed.lines) if answer.kept is None else answer.kept)

    async def _ask(self, **shown: Any) -> AnswerSending | None:
        """Show `shown` to the person and wait for their agreement; None without it. It goes to
        their screen and nowhere else; only the answer goes through the database."""
        async with self._asking:
            await self.meter.check()
            seconds = int(min(SENDING_SECONDS, self.meter.seconds_left / 2))
            if seconds < 1:
                return None
            sending_id, tell = uuid4(), get_stream_writer()
            until = self.run.state.clock.now() + timedelta(seconds=seconds)
            async with self._transaction() as db:
                if not await missions.ask_sending(db, self._mission.id, sending_id):
                    raise AnalysisStopped
            asked = MissionSending(sending_id=sending_id, seconds=seconds, **shown)
            tell({"event": "sending", "data": asked.model_dump(mode="json")})
            answer = await self._answer_to(sending_id, until)
            tell({"event": "sending_over", "data": {"sending_id": str(sending_id)}})
        return answer if answer is not None and answer.agreed else None

    async def _answer_to(self, sending_id: UUID, until: datetime) -> AnswerSending | None:
        """None: no answer in time. `AnalysisStopped`: the person left, or stopped the Mission."""
        turns = 0
        while True:
            await asyncio.sleep(SENDING_POLL)
            turns += 1
            if turns % _CHECK_EVERY == 0:
                await self.meter.check()
            over = self.run.state.clock.now() >= until
            async with self._transaction() as db:
                answer = await missions.take_sending(db, self._mission.id, sending_id, last=over)
            if answer is not None or over:
                return answer

    async def _keep_row(self, db: RequestDb, now: datetime) -> bool:
        return await missions.keep_running(db, self._mission.id, now=now)

    async def _close_row(
        self, db: RequestDb, status: Unfinished, now: datetime
    ) -> Unfinished | None:
        return await missions.close(
            db, self._mission.id, status, unseen=not self.is_followed(), now=now
        )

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
            fixed_shares=settings.context_shares,
            calculations=self.run.state.calculations,
            calculated=self._calculated.append,
            web=self._web,
            agree=self._agree,
            outside=self._outside,
            approve=self._approve,
            team=self._team(),
            redone=self._record_redone,
            emails=self._most_emails,
            rule=self._rule,
        )

    async def _most_emails(self) -> int | None:
        async with self._transaction() as db:
            return await mission_services.most_emails(db, self.run.ctx, self.run.state)

    def _team(self) -> Team | None:
        """The clients of the models agreed to, all paid by the account of the run."""
        run, crew = self.run, self.run.models
        if crew.is_alone:
            return None
        registry = run.state.registry
        clients = {e.id: registry.model(self.agent_name, e, self.account) for e in crew.entries}
        return Team(crew, clients)

    async def _record_redone(self, task: int) -> None:
        self._redone.append(task)
        assert self._models is not None  # there is a rank above
        models = self._models.model_copy(update={"redone": tuple(self._redone)})
        async with self._transaction() as db:
            await missions.record_models(db, self._mission.id, models)

    def _ending_of(self, exc: Exception) -> Ending:
        if isinstance(exc, NotCalculable):
            return Ending(f"mission_{exc.cause}", "stopped")
        if isinstance(exc, WebError | SendingNotAgreed):
            return Ending("mission_no_web", "stopped")
        if isinstance(exc, ServiceNotUsed):
            return Ending("mission_no_service", "stopped")
        return super()._ending_of(exc)

    async def _levels(self) -> dict[UUID, str]:
        run = self.run
        async with self._transaction() as db:
            readable = await knowledge_bases.readable_now(db, run.ctx, run.knowledge_base_ids)
            services = None
            if self._outside is not None:
                services = await mission_services.now(db, run.ctx, run.state, self._mission.plan)
        self._names.update({base.knowledge_base_id: base.name for base in readable})
        return {base.knowledge_base_id: base.level for base in readable} | (
            {} if services is None else services.by_base
        )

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
        self._read += [
            one.document_id
            for one in readings
            if one.reading != "unread" and _is_a_document(one.knowledge_base_id)
        ]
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
                self._web,
                self._outside,
            ),
            redone=len(self._redone) if self.run.automatic else None,
            method_id=self._mission.method_id,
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
        readings = [one for one in done.readings if _is_a_document(one.knowledge_base_id)]
        if readings:
            listing = await self._open_access().list_documents(
                [one.document_id for one in readings]
            )
            names = {document.document_id: document.name for document in listing.documents}
            self._readings = [
                MissionReading(
                    document_id=one.document_id, name=names[one.document_id], reading=one.reading
                )
                for one in readings
                if one.document_id in names
            ]
        if self._outside is not None:  # what each one is, read now, for the person only
            cited = {c.document_id for c in done.answer.citations}
            self._shown = await self._outside.shown(cited & self._outside.kept.keys())
        await super()._before_recording(output)

    def _outside_use(self, done: Done) -> tuple[OutsideUse, KeptOutside] | None:
        """What the result cites of the services: as its person sees it now, and as it is kept."""
        if self._outside is None:
            return None
        outside, counts = self._outside, self._outside.counts
        items, kept, tools = list[OutsideItem](), list[KeptItem](), list[ToolSource]()
        for one in done.answer.citations:
            found, reply = outside.item(one.document_id), outside.replies.get(one.document_id)
            if found is not None:
                source, item = found
                shown = self._shown.get(one.document_id)
                items.append(
                    OutsideItem(
                        n=one.n,
                        source=source,
                        item_id=one.document_id,
                        email=shown if isinstance(shown, ApprovalEmail) else None,
                        event=shown if isinstance(shown, ApprovalEvent) else None,
                    )
                )
                kept.append(
                    KeptItem(
                        n=one.n,
                        source=source,
                        item_id=item.email_id,
                        chunk_id=one.chunk_id,
                        ref=item.ref,
                    )
                )
            elif reply is not None:
                tools.append(
                    ToolSource(
                        n=one.n,
                        server=reply.server,
                        tool=reply.tool,
                        called_at=reply.called_at,
                        extract=one.text,
                        cut=reply.is_cut,
                    )
                )
        return OutsideUse(items=items, tools=tools, not_sent=counts.not_sent), KeptOutside(
            items=kept, tools=tools, not_sent=counts.not_sent, services=sorted(outside.used)
        )

    def _web_use(self, done: Done) -> WebUse | None:
        """What left and what the result cites of it, for its author."""
        if self._web is None:
            return None
        sent, pages = self._web.sent, self._web.pages
        cited = [(c, pages[c.document_id]) for c in done.answer.citations if c.document_id in pages]
        return WebUse(
            searches=sent.searches,
            sites=sent.sites,
            not_sent=sent.refused,
            sources=[
                WebSource(
                    n=citation.n,
                    site=page.site,
                    title=page.title,
                    address=page.address,
                    read_at=page.read_at,
                    extract=citation.text,
                )
                for citation, page in cited
            ],
        )

    async def _record(self, db: RequestDb, output: dict[str, Any]) -> dict[str, str]:
        done: Done = output["done"]
        answer = done.answer
        kept, web = to_keep(done.calculations, done.drawable), self._web_use(done)
        outside = self._outside_use(done)
        citations = [c for c in answer.citations if _is_a_document(c.knowledge_base_id)]
        message_id = await missions.finish(
            db,
            self._mission,
            answer=answer.answer,
            outcome=answer.outcome,
            citations=citations,
            states=done.states,
            readings=[one for one in done.readings if _is_a_document(one.knowledge_base_id)],
            limits=done.limits,
            ending=done.ending,
            findings=done.findings,
            revisions=done.revisions,
            label=done.label,
            calculations=kept,
            web=web,
            outside=None if outside is None else outside[1],
            executed=done.executed,
            unseen=not self.is_followed(),
            now=self.run.state.clock.now(),
        )
        if message_id is None:  # stopped, or replaced, during the last step
            raise AnalysisStopped
        self._ended_as = done.ending
        no_emails = None
        if done.emails is not None:
            no_emails = await email_rules.settle(
                db, self.run.ctx, self.run.state, self._mission, done.emails
            )
        await self._journal(db, None, citations=(answer.citations_kept, answer.citations_removed))
        charts = blocks_of(
            answer.answer,
            citations,
            answer.outcome,
            done.truncated,
            {one.n: one.right for one in kept},
            {c.n: c.text for c in answer.citations if not _is_a_document(c.knowledge_base_id)},
        )
        gallery = await galleries.of_answer(db, self.run.ctx, citations, answer.outcome)
        final = MissionFinal(
            text=answer.answer,
            outcome=answer.outcome,
            citations=await shown_sources.shown(db, citations),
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
            web=web,
            outside=None if outside is None else outside[0],
            no_emails=no_emails,
        )
        return sse("final", final.model_dump(mode="json"))
