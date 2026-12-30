"""The segments of the runs of a workflow as SSE streams (spec 018; plan « Événements SSE »,
« Statuts d'une exécution », « Journal »; FR-15, FR-20, FR-25, FR-34, FR-35).

`POST /workflows/{id}/runs` opens the first one: `metadata`, `notice` if any, the steps, then
`approval`, `final` or `error`, and `done`. The route decided the model, wrote the run, set its
maximum aside and committed: no connection is held here but in short transactions, none during a
call to the model, to Google or to the embedding service. No limit of spending stops a run any more.

The end of a run is written ONCE, in one transaction protected from a cancellation: its status, its
answers erased, its entry in the journal, then the rest given back (`_close`). The response itself
sees to it (`events.RunStream`): a page closed, even before the first event, is a run « stopped ».
The run keeps in memory what its end needs: its row goes with its workflow, and it is logged and
paid all the same (R4).

A segment that reaches an approval ends with it: what the run keeps, the time it worked and the rest
of its budget are written in one transaction (`workflow_runs.wait`), then `approval` shows it
(`shown_run`, also given by `GET /workflow-runs/{id}`). From there on, closing the page changes
nothing. What is shown is read each time with the rights of the moment (FR-28): a document out of
reach is not in the list, and a text is hidden as soon as one of the passages it relies on is, also
when Google does not answer; neither is said, nor stops anything.

What the graph gives holds texts of documents: only `outcome` is asked of it (`OUTPUT_KEYS`), and
only the verified text and its sources go to the page. An `error` event comes with a closed code and
the step at work. A step that failed after a text was finished gives a `final` instead: this text,
verified again, « incomplete », and `failed_step` (FR-24). The text of an exception goes neither to
the client nor to the logs, and no trace is logged, only class names and a line of our code.
"""

import logging
import math
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, aclosing, suppress
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID

import anyio
from sse_starlette.sse import EventSourceResponse
from starlette.datastructures import State

from app.agents.blocks.limits import (
    PAGE_CHARACTERS,
    AnalysisStopped,
    ApprovedRun,
    CallFailed,
    LimitReached,
    Limits,
    Meter,
    ModelNotPermitted,
)
from app.agents.blocks.read import shares
from app.agents.blocks.write import AccessLost
from app.agents.rag.citations import VerifiedAnswer
from app.agents.workflow import graph as workflow
from app.agents.workflow.context import (
    DocumentRead,
    Finished,
    Found,
    Held,
    Waiting,
    WorkflowContext,
)
from app.agents.workflow.cost import writing_reserve
from app.agents.workflow.personal import FoundItems
from app.agents.workflow.steps import show_again
from app.api.events import (
    AGENT_ERROR_MESSAGE,
    MODEL_UNAVAILABLE_MESSAGE,
    RunStream,
    drive_scope,
    line_of,
    model_ref,
    sse,
)
from app.core.authz import OrganizationSuspended, OrgContext
from app.core.errors import ApiError
from app.core.llm import ModelEntry, ProviderErrorCategory
from app.core.mail_refs import CalendarRefs, MailRefs
from app.core.seal import SealKey, seal
from app.db.context import RequestDb, organization_transaction
from app.schemas.answer_blocks import AnswerBlock
from app.schemas.calendar import ApprovalEvent, EventSource
from app.schemas.mail import ApprovalEmail, EmailSource
from app.schemas.search import Citation, CitedSource
from app.schemas.workflows import (
    ApprovalDocument,
    ApproveStep,
    ReadStep,
    RunStep,
    WorkflowApproval,
    WorkflowEndedReason,
    WorkflowError,
    WorkflowErrorCode,
    WorkflowFinal,
    WorkflowLimit,
    WorkflowReading,
    WorkflowRun,
    WorkflowRunStarted,
    WorkflowStep,
)
from app.services import organizations, person_runs, shown_sources, workflow_runs
from app.services.answer_blocks import blocks_of
from app.services.calendar_access import CalendarAccess
from app.services.document_access import DocumentAccess, plugged_bases
from app.services.mail_access import MailAccess
from app.services.personal_access import (
    FoundItem,
    ItemCitation,
    PersonalAccess,
    SourceUnavailable,
    source_level_now,
)
from app.services.search import ListedDocument
from app.services.spending import MICROS_PER_DOLLAR, PrepaidAccount, SpendingUnavailable
from app.services.workflow_runs import EndedStatus, Run, Usage

logger = logging.getLogger("forge.agents")

MESSAGES: Final[dict[WorkflowErrorCode, str]] = {
    "model_unavailable": MODEL_UNAVAILABLE_MESSAGE,
    "agent_error": AGENT_ERROR_MESSAGE,
    "access_lost": "Some of the information of this run is no longer available.",
    "model_not_allowed": "The model may no longer be used for these knowledge bases.",
    "run_stopped": "The run was stopped.",
    "mail_disabled": "Mail access is disabled.",
    "mail_not_authorized": "Mail authorization is required.",
    "mail_unreachable": "Mail is temporarily unavailable.",
    "calendar_disabled": "Calendar access is disabled.",
    "calendar_not_authorized": "Calendar authorization is required.",
    "calendar_unreachable": "The calendar is temporarily unavailable.",
    "organization_suspended": "The organization is about to be deleted.",
}
NOTHING_HELD: Final = Held()
# The limits a result can name; that of the searches cannot be reached by a workflow.
_NAMED: Final[tuple[WorkflowLimit, ...]] = ("documents", "volume", "duration", "cost")


@dataclass(frozen=True)
class Segment:
    """A part of a run that is `running`: from its launch, or from an approval, to the next one or
    to the end. `still_permitted`, given by the only caller of `decide()`, says whether the model
    may still receive the bases; it raises `AccessLost` when the person can read none of them any
    more, or lost `workflows:use`. `account`: what was set aside for the run."""

    state: State  # of the application
    ctx: OrgContext
    entry: ModelEntry
    run: Run
    account: PrepaidAccount
    still_permitted: Callable[[], Awaitable[bool]]
    started_at: datetime
    start: int = 0
    held: Held = NOTHING_HELD


def stream(segment: Segment) -> EventSourceResponse:
    """From here on, the segment ends with this response."""
    run = _Stream(segment)
    return RunStream(run.events(), run.interrupted)


def shown_steps(steps: Sequence[WorkflowStep]) -> list[RunStep]:
    return [RunStep(block=step.block, name=step.name) for step in steps]


def access_of(
    state: State, ctx: OrgContext, run: Run, held: Held | None = None
) -> DocumentAccess | PersonalAccess:
    """What the person may read now of the bases of their run."""
    if run.source != "bases":
        kept = held or run.held or NOTHING_HELD
        items = kept.emails or tuple(FoundItem(c.email_id, c.ref) for c in run.item_citations)
        if run.source == "calendar":
            return CalendarAccess(
                ctx.principal,
                run.id,
                items,
                state.calendar,
                state.calendar_client,
                CalendarRefs.from_settings(state.settings),
                state.clock,
            )
        return MailAccess(
            ctx.principal,
            run.id,
            items,
            state.mail,
            state.gmail,
            MailRefs.from_settings(state.settings),
            state.clock,
        )
    return DocumentAccess(
        state.engine,
        ctx.principal,
        ctx.organization_id,
        plugged_bases(run.workflow_id, run.knowledge_base_ids),
        drive=state.drive,
        embedder=state.embedder,
        settings=state.settings,
        clock=state.clock,
    )


@dataclass(frozen=True)
class _Content:
    """What the person of a run that waits is asked to approve, as far as they can read it now."""

    documents: Sequence[ListedDocument] = ()
    emails: Sequence[ApprovalEmail] = ()
    events: Sequence[ApprovalEvent] = ()
    text: VerifiedAnswer | None = None
    sources: Sequence[CitedSource] = ()  # of the text
    blocks: Sequence[AnswerBlock] = ()  # of the text


async def shown_run(state: State, ctx: OrgContext, run: Run) -> WorkflowRun:
    """`run`, for its person. No connection is held: Google may be asked."""
    content = _Content()
    if run.held is not None:
        with suppress(AccessLost, SourceUnavailable):
            if run.source != "bases":
                async with organization_transaction(
                    state.engine, ctx.principal, ctx.organization_id
                ) as db:
                    await source_level_now(db, ctx, run.source)
            content = await _read(state, ctx, run, run.held)
    return _shown(state, run, content)


def _shown(state: State, run: Run, content: _Content) -> WorkflowRun:
    entry = state.catalog.require(run.model_id)
    return WorkflowRun(
        run_id=run.id,
        workflow_id=run.workflow_id,
        status=run.status,
        ended_reason=run.ended_reason,
        steps=shown_steps(run.steps),
        step_index=run.usage.step_index,
        model=model_ref(entry),
        approval=_approval(state, run, entry, content) if run.status == "waiting" else None,
    )


async def _read(state: State, ctx: OrgContext, run: Run, held: Held) -> _Content:
    access = access_of(state, ctx, run)
    if isinstance(held.material, FoundItems):
        wanted = [item.email_id for item in held.material.emails]
        if isinstance(access, CalendarAccess):
            return _Content(events=await access.approval_events(wanted))
        assert isinstance(access, MailAccess)
        return _Content(emails=await access.approval_emails(wanted))
    if isinstance(held.material, Found):
        wanted = [document.document_id for document in held.material.documents]
        found = {d.document_id: d for d in (await access.list_documents(wanted)).documents}
        return _Content(documents=[found[i] for i in wanted if i in found])
    with suppress(AccessLost):
        text = await show_again(access, held.material)
        sources = (
            []
            if run.source != "bases"
            else await shown_sources.shown_apart(state.engine, ctx, text.citations)
        )
        return _Content(text=text, sources=sources, blocks=_blocks(text, held.truncated))
    return _Content()


def _blocks(text: VerifiedAnswer, truncated: bool) -> list[AnswerBlock]:
    """The charts of a text (spec 027), from the passages it cites: never kept."""
    return blocks_of(text.answer, text.citations, text.outcome, truncated)


def _approval(state: State, run: Run, entry: ModelEntry, content: _Content) -> WorkflowApproval:
    step, held = run.steps[run.usage.step_index], run.held
    assert isinstance(step, ApproveStep) and held is not None and run.deadline is not None
    documents, text = content.documents, content.text
    shown = len(content.emails) + len(content.events)
    items = held.material.emails if isinstance(held.material, FoundItems) else ()
    return WorkflowApproval(
        kind=("events" if run.source == "calendar" else "emails")
        if isinstance(held.material, FoundItems)
        else "documents"
        if isinstance(held.material, Found)
        else "text",
        message=step.message,
        deadline=run.deadline,
        documents=[
            ApprovalDocument(
                document_id=d.document_id,
                name=d.name,
                pages=max(1, math.ceil(d.characters / PAGE_CHARACTERS)),
            )
            for d in documents
        ],
        emails=list(content.emails),
        events=list(content.events),
        text=None if text is None else text.answer,
        citations=list(content.sources),
        blocks=list(content.blocks),
        spent_usd=run.usage.spent_micros / MICROS_PER_DOLLAR,
        reserved_usd=max(0, run.max_cost_micros - run.usage.spent_micros) / MICROS_PER_DOLLAR,
        may_stop_early=_may_stop_early(
            state,
            run,
            entry,
            [d.characters for d in documents] or [item.characters for item in items[:shown]],
        ),
    )


def _may_stop_early(state: State, run: Run, entry: ModelEntry, characters: list[int]) -> bool:
    """Whether reading documents of so many characters may take more than what is left of the
    maximum, as the Analyst says it of a plan (`Meter.announce`)."""
    start = run.usage.step_index + 1
    if not characters or not isinstance(run.steps[start], ReadStep):
        return False

    async def permitted() -> bool:  # nothing is called: only the account of the meter is asked
        return False

    meter = _meter(state, entry, run, start, still_permitted=permitted)
    volume = Limits.from_settings(state.settings).characters
    try:
        return meter.announce([max(1, share) for share in shares(characters, volume)])[1]
    except LimitReached:
        return True


def _meter(
    state: State,
    entry: ModelEntry,
    run: Run,
    start: int,
    *,
    still_permitted: Callable[[], Awaitable[bool]],
    approved: ApprovedRun | None = None,
    account: PrepaidAccount | None = None,
) -> Meter:
    """That of the segment of `run` which begins at the step `start`: its maximum is that of the
    whole run, already spent in part."""
    limits = replace(Limits.from_settings(state.settings), cost_micros=run.max_cost_micros)
    writings, writing_time = writing_reserve(entry, run.steps, start, limits)
    return Meter(
        entry,
        limits,
        still_permitted=still_permitted,
        run=approved,
        clock=state.clock,
        spent_micros=run.usage.spent_micros,
        account=account,
        writings=writings,
        writing_time=writing_time,
    )


def not_started(ctx: OrgContext, model_id: str, exc: Exception) -> ApiError:
    """The transaction that starts a segment failed, for example because the account cannot be used:
    nothing is created nor called."""
    _log("agent_error", ctx, model_id, exc)
    return ApiError(500, "agent_error", AGENT_ERROR_MESSAGE)


@dataclass(frozen=True)
class _Ending:
    """How a run ended without a result."""

    code: WorkflowErrorCode
    status: EndedStatus = "failed"
    reason: WorkflowEndedReason | None = None
    category: ProviderErrorCategory | None = None


_STOPPED: Final = _Ending("run_stopped", "stopped")


def _ending(exc: Exception) -> _Ending:
    match exc:
        case AnalysisStopped():
            return _STOPPED
        case OrganizationSuspended():
            return _Ending("organization_suspended", "stopped")
        case AccessLost():
            return _Ending("access_lost", reason="access_lost")
        case SourceUnavailable(reason=reason):
            return _Ending(reason, reason=reason)
        case ModelNotPermitted():
            return _Ending("model_not_allowed", reason="model_not_allowed")
        case CallFailed(category=category) if category is not None:
            return _Ending("model_unavailable", reason="model_unavailable", category=category)
        case _:
            return _Ending("agent_error", reason="agent_error")


@dataclass
class _Items:
    """The sources of a result that comes from the person's own mail or calendar."""

    emails: list[EmailSource] = field(default_factory=list)
    events: list[EventSource] = field(default_factory=list)
    citations: list[ItemCitation] = field(default_factory=list)


class _Stream:
    def __init__(self, segment: Segment) -> None:
        self.segment = segment
        run, state = segment.run, segment.state
        self.meter = _meter(
            state,
            segment.entry,
            run,
            segment.start,
            still_permitted=segment.still_permitted,
            approved=ApprovedRun(
                segment.started_at, self._keep_running, timedelta(seconds=run.worked_seconds)
            ),
            account=segment.account,
        )
        self._step = segment.start
        self._limits = segment.held.limits
        self._ending = _STOPPED  # unless told otherwise, the client went away
        self._ended = False

    async def _keep_running(self) -> bool:
        """Asked as the person of the run, in a transaction of its own (`Meter.check`)."""
        async with self._transaction() as db:
            return await workflow_runs.keep_running(
                db, self.segment.run.id, now=self._now(), step_index=self._step
            )

    async def events(self) -> AsyncGenerator[dict[str, str]]:
        segment = self.segment
        run, state = segment.run, segment.state
        started = WorkflowRunStarted(
            run_id=run.id, steps=shown_steps(run.steps), model=model_ref(segment.entry)
        )
        yield sse("metadata", started.model_dump(mode="json"))
        try:
            drive = await drive_scope(state, segment.ctx, run.knowledge_base_ids)
            if drive.notice is not None:
                yield sse("notice", {"code": "drive_excluded", "reason": drive.notice})
            outcome: Any = None
            graph = state.registry.get(workflow.NAME, segment.entry, segment.account)
            chunks = graph.astream(
                {},
                context=self._context(),
                stream_mode=["custom", "values"],
                output_keys=workflow.OUTPUT_KEYS,  # the state holds texts of documents
            )
            async with aclosing(chunks):
                async for mode, chunk in chunks:
                    if mode == "values":
                        outcome = chunk.get("outcome", outcome)
                    elif chunk.get("event") == "step":
                        self._step = chunk["data"]["step_index"]
                        yield sse("step", chunk["data"])
                    elif chunk.get("event") == "limits":
                        self._limits = chunk["data"]
            if isinstance(outcome, Waiting):
                last = await self._wait(outcome)
            else:
                last = await self._finish(outcome)
        except Exception as exc:
            code = await self._fail(exc)
            error = WorkflowError(code=code, message=MESSAGES[code], step_index=self._step)
            last = sse("error", error.model_dump(mode="json"))
        yield last
        yield sse("done", {})

    def _context(self) -> WorkflowContext:
        run = self.segment.run
        assert run.answers is not None  # it is at work
        return WorkflowContext(
            access=self._access(),
            renew_access=self._access,
            meter=self.meter,
            steps=run.steps,
            answers=run.answers,
            now=run.created_at,
            start=self.segment.start,
            held=self.segment.held,
        )

    def _access(self) -> DocumentAccess | PersonalAccess:
        return access_of(self.segment.state, self.segment.ctx, self.segment.run, self.segment.held)

    # --- an approval ---

    async def _wait(self, outcome: Waiting) -> dict[str, str]:
        """Write the wait of the run; the event that shows it. A wait that cannot be written, or
        paid, is the end of the run. Once written, it is told whatever happens: if what waits cannot
        be read now, it is shown without a list nor a text, and the person reads it again (spec 020,
        FR-22). An error would make them launch, and pay, a second time."""
        segment, now = self.segment, self._now()
        self._step, self._limits = outcome.step_index, outcome.held.limits
        with anyio.CancelScope(shield=True):
            async with self._transaction() as db:
                await organizations.require_open(db)
                if not await workflow_runs.wait(
                    db,
                    segment.run,
                    outcome.held,
                    self._usage(),
                    spent_micros=segment.account.spent_micros,
                    worked=now - segment.started_at,
                    now=now,
                ):
                    raise AnalysisStopped
                run = await workflow_runs.find(db, segment.run.id)
            self._ended = True
        try:
            shown = await shown_run(segment.state, segment.ctx, run)
        except Exception as error:
            self._log("approval_not_shown", error)
            shown = _shown(segment.state, run, _Content())
        return sse("approval", shown.model_dump(mode="json"))

    # --- a result ---

    async def _finish(self, outcome: Finished) -> dict[str, str]:
        """Write the end of a run that gave its result, or found nothing; the event that shows
        it. A step that failed after this text is logged, like a failure without any."""
        if outcome.failure is not None:
            self._log_failure(outcome.failure, _ending(outcome.failure))
        answer = outcome.answer
        source = self.segment.run.source
        if answer is None or source != "bases":
            await self.meter.check()  # a right lost since then is not « nothing found »
        readings = await self._named(outcome.readings)
        citations = [] if answer is None else answer.citations
        sources = (
            []
            if source != "bases"
            else await shown_sources.shown_apart(
                self.segment.state.engine, self.segment.ctx, citations
            )
        )
        items = _Items() if source == "bases" else await self._cited_items(citations)
        self._limits = outcome.limits
        status: EndedStatus = "empty" if answer is None else "completed"
        with anyio.CancelScope(shield=True):
            async with self._transaction() as db:
                await organizations.require_open(db)
                written = await workflow_runs.end(
                    db,
                    self.segment.run.id,
                    status,
                    now=self._now(),
                    usage=self._usage(),
                    citations=[] if source != "bases" else citations,
                    item_citations=items.citations,
                )
                if written != status:  # stopped, by its person or not, during the last step
                    raise AnalysisStopped
                await self._close(
                    db, status, failed_step=outcome.failed_step, readings=outcome.readings
                )
            self._ended = True
        final = WorkflowFinal(
            text="" if answer is None else answer.answer,
            outcome="no_documents" if answer is None else answer.outcome,
            citations=sources,
            source=source,
            email_sources=items.emails,
            event_sources=items.events,
            readings=readings,
            limits=list(outcome.limits),
            incomplete=outcome.incomplete,
            truncated=outcome.truncated,
            blocks=[] if answer is None else _blocks(answer, outcome.truncated),
            failed_step=outcome.failed_step,
            cost_usd=self._spent / MICROS_PER_DOLLAR,
        )
        return sse("final", self._sealed(final).model_dump(mode="json"))

    async def _cited_items(self, citations: Sequence[Citation]) -> "_Items":
        """The items of the person that the result cites, shown as Google has them now."""
        cited, access = _Items(), self._access()
        wanted = {citation.document_id for citation in citations}
        emails: dict[UUID, ApprovalEmail] = {}
        events: dict[UUID, ApprovalEvent] = {}
        if wanted and isinstance(access, MailAccess):
            emails = {email.email_id: email for email in await access.approval_emails(wanted)}
        elif wanted and isinstance(access, CalendarAccess):
            events = {event.event_id: event for event in await access.approval_events(wanted)}
        refs = {item.email_id: item.ref for item in self.segment.held.emails}
        for citation in citations:
            item_id = citation.document_id
            if item_id not in refs or item_id not in (emails or events):
                raise AccessLost
            if item_id in emails:
                cited.emails.append(EmailSource(n=citation.n, **emails[item_id].model_dump()))
            else:
                cited.events.append(EventSource(n=citation.n, **events[item_id].model_dump()))
            cited.citations.append(ItemCitation(citation.chunk_id, item_id, refs[item_id]))
        return cited

    def _sealed(self, final: WorkflowFinal) -> WorkflowFinal:
        """The result with Forge's seal, put last (spec 022, plan P1): for this run, this person
        and this organization. Without the installation's key, it is sent without one."""
        segment = self.segment
        key = SealKey.from_settings(segment.state.settings)
        if key is None:
            return final
        stamp = seal(
            final,
            key=key,
            run_id=segment.run.id,
            user_id=segment.ctx.principal.user_id,
            organization_id=segment.ctx.organization_id,
        )
        return final.model_copy(update={"seal": stamp})

    async def _named(self, readings: Sequence[DocumentRead]) -> list[WorkflowReading]:
        """The names are read now: a document out of reach since then is not listed. An email or an
        event of the person is: nothing to hide from them, and Google no longer names it."""
        if not readings:
            return []
        listing = await self._access().list_documents([d.document_id for d in readings])
        names: dict[UUID, str] = {d.document_id: d.name for d in listing.documents}
        if self.segment.run.source != "bases":
            names = {d.document_id: "" for d in readings} | names
        return [
            WorkflowReading(document_id=i, name=names[i], reading=d.reading)
            for d in readings
            if (i := d.document_id) in names
        ]

    # --- no result ---

    async def interrupted(self) -> None:
        """The stream is over: write its end if that is not done."""
        if not self._ended:
            await self._end()

    async def _fail(self, exc: Exception) -> WorkflowErrorCode:
        self._ending = ending = _ending(exc)
        if isinstance(exc, LimitReached):
            self._limits = tuple(
                limit for limit in _NAMED if limit in self._limits or limit == exc.limit
            )
        if ending.reason in ("agent_error", "model_unavailable"):
            self._log_failure(exc, ending)
        return ending.code if self._ended else await self._end()

    async def _end(self) -> WorkflowErrorCode:
        """Write the end of the run, once; the code to tell. An end that cannot be written is not
        lost: `interrupted` tries again, then the next launch does (`person_runs.at_work`)."""
        ending, run = self._ending, self.segment.run
        with anyio.CancelScope(shield=True):
            try:
                async with self._transaction() as db:
                    written = await workflow_runs.end(
                        db,
                        run.id,
                        ending.status,
                        now=self._now(),
                        reason=ending.reason,
                        usage=self._usage(),
                    )
                    left = await workflow_runs.look(db, run.id)
                    if written != ending.status:  # stopped or replaced, meanwhile
                        ending = _STOPPED
                    if written is None or left is None:
                        # Its end is already logged, by its person who came back or by the worker,
                        # which may have erased its row since: only the rest is given back.
                        await self.segment.account.close(db, now=self._now())
                    else:
                        failed = self._step if ending.status == "failed" else None
                        await self._close(
                            db, ending.status, reason=left.ended_reason, failed_step=failed
                        )
                self._ended = True
            except Exception as error:
                self._log("usage_log_error", error)
        return ending.code

    # --- what both write ---

    async def _close(
        self,
        db: RequestDb,
        status: EndedStatus,
        *,
        reason: WorkflowEndedReason | None = None,
        failed_step: int | None = None,
        readings: Sequence[DocumentRead] | None = None,
    ) -> None:
        """The entry of the run, then the rest of what was set aside is given back: the last steps
        of the transaction that ends it. If the rest cannot be, the end is written all the same, a
        result was paid for: the entry then tells the whole reservation, which stays counted."""

        async def journal() -> None:
            ended = workflow_runs.ended_run(
                self.segment.run,
                status,
                self._usage(),
                reason=reason,
                failed_step=failed_step,
                readings=readings,
            )
            catalog = self.segment.state.catalog
            await person_runs.journal_run(db, ended, catalog=catalog, now=self._now())

        try:
            async with db.connection.begin_nested():
                await journal()
                await self.segment.account.close(db, now=self._now())
        except SpendingUnavailable:
            await journal()

    @property
    def _spent(self) -> int:
        """Of the whole run, in millionths of a dollar."""
        return self.segment.run.usage.spent_micros + self.segment.account.spent_micros

    def _usage(self) -> Usage:
        before, meter = self.segment.run.usage, self.meter
        first = self.segment.start == 0  # a launch counted nothing before

        def total(known: int | None, more: int | None) -> int | None:
            if first:
                return more
            return None if known is None or more is None else known + more

        return Usage(
            step_index=self._step,
            spent_micros=self._spent,
            model_calls=total(before.model_calls, meter.calls),
            input_tokens=total(before.input_tokens, meter.input_tokens),
            output_tokens=total(before.output_tokens, meter.output_tokens),
            limits=self._limits,
        )

    def _now(self) -> datetime:
        now: datetime = self.segment.state.clock.now()
        return now

    def _transaction(self) -> AbstractAsyncContextManager[RequestDb]:
        ctx = self.segment.ctx
        return organization_transaction(
            self.segment.state.engine, ctx.principal, ctx.organization_id
        )

    def _log_failure(self, exc: Exception, ending: _Ending) -> None:
        name = "agent_error" if ending.category is None else "model_error"
        self._log(name, exc, category=ending.category)

    def _log(self, name: str, exc: Exception, **more: str | None) -> None:
        entry, run_id = self.segment.entry, str(self.segment.run.id)
        _log(name, self.segment.ctx, entry.id, exc, provider=entry.provider, run_id=run_id, **more)


def _log(name: str, ctx: OrgContext, model_id: str, exc: Exception, **more: str | None) -> None:
    """Who, where, which model, and the kind of the exception, on `forge.agents`; neither its text
    nor a trace (module docstring)."""
    cause = exc.__cause__
    fields = {
        "agent": workflow.NAME,
        "mode": "stream",
        "organization_id": str(ctx.organization_id),
        "user_id": str(ctx.principal.user_id),
        "model_id": model_id,
        "exception": type(exc).__name__,
        "cause": None if cause is None else type(cause).__name__,
        "at": line_of(exc),
        **more,
    }
    shown = {key: value for key, value in fields.items() if value is not None}
    text = " ".join(f"{key}={value}" for key, value in shown.items())
    logger.error("%s %s", name, text, extra={name: shown})
