"""The runs of the Analyst as SSE streams (spec 012; plan « Flux d'une analyse », « Événements
SSE », « Journal d'usage »; FR-3, FR-6, FR-9, FR-14, FR-18, FR-22, FR-24; ADR-0014).

`preparation` is opened by `POST /agents/analyst/stream`: `metadata`, `notice` if any, the steps,
then `plan`, or `final` when there is no document to read, and `done`. `analysis` is opened by
`POST /analyses/{id}/approve`: `metadata`, `notice` if any, the steps, `final`, `done`. The route
has decided the model and committed its transaction before: no connection is held here but in short
transactions, none during a call to the model, to Google or to the embedding service.

The calls are paid by the account given with the run (spec 013). That of a preparation holds the
opening of its first call; the next ones pay for themselves, and a limit reached on the way is an
`error` `spending_limit_reached`, with `spending`, without a plan. An analysis is paid in one go by
what its approval set aside: no limit stops it any more, and the rest is given back in the
transaction that writes its end.

The end of a run is written ONCE, with its entry in the usage log, in one transaction protected
from a cancellation: by `_record` with what it gives, by `_close` otherwise. The response itself
sees to it (`events.RunStream`), even if the stream was cut before its first event. An `error` event
comes after that transaction, with a closed code: the text of an exception goes neither to the
client nor to the logs, and `CallFailed` keeps the provider's as its cause, so no trace is logged,
only class names and a line of our code.
"""

import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, aclosing
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, ClassVar, Final, Literal
from uuid import UUID

import anyio
from sse_starlette.sse import EventSourceResponse
from starlette.datastructures import State

from app.agents.analyst.context import AnalystContext, Analyzed, Analyzing, Preparing, Proposal
from app.agents.blocks.limits import (
    AnalysisStopped,
    ApprovedRun,
    CallFailed,
    LimitReached,
    Limits,
    Meter,
    ModelNotPermitted,
)
from app.agents.blocks.write import AccessLost
from app.api.events import (
    AGENT_ERROR_MESSAGE,
    MODEL_UNAVAILABLE_MESSAGE,
    SPENDING_LIMIT_MESSAGE,
    RunStream,
    line_of,
    model_ref,
    spending_refusal,
    sse,
)
from app.core.aio import whatever_happens
from app.core.authz import OrganizationSuspended, OrgContext
from app.core.config import Settings
from app.core.llm import ModelEntry, ProviderErrorCategory
from app.db.context import RequestDb, organization_transaction
from app.schemas.agents import PartialAccess
from app.schemas.analyses import (
    AnalysisErrorCode,
    AnalysisFinal,
    AnalysisLimit,
    AnalysisPlan,
    DocumentReading,
    DocumentReadingResult,
)
from app.schemas.spending import SpendingLimit
from app.services import analyses, conversations, galleries, model_gateway, shown_sources
from app.services.analyses import Analysis
from app.services.answer_blocks import blocks_of
from app.services.document_access import DocumentAccess
from app.services.drive_access import CheckBudget
from app.services.model_gateway import AnalysisRunUsage, RunResult
from app.services.spending import (
    PrepaidAccount,
    RunAccount,
    SpendingRefused,
    SpendingUnavailable,
)

logger = logging.getLogger("forge.agents")

MESSAGES: Final[dict[AnalysisErrorCode, str]] = {
    "model_unavailable": MODEL_UNAVAILABLE_MESSAGE,
    "agent_error": AGENT_ERROR_MESSAGE,
    "analysis_access_lost": "You can no longer read the documents of this analysis.",
    "analysis_model_not_allowed": "The model may no longer be used for these knowledge bases.",
    "analysis_stopped": "The analysis was stopped.",
    "conversation_deleted": "The conversation was deleted.",
    "organization_suspended": "The organization is about to be deleted.",
    "spending_limit_reached": SPENDING_LIMIT_MESSAGE,
}


@dataclass(frozen=True)
class AnalystRun:
    """A run whose model is decided and whose conversation exists. `knowledge_base_ids`: those of
    the conversation that the person can read when it starts. `still_permitted`, given by the only
    caller of `decide()`, says whether the model may still receive them; it raises `AccessLost`
    when the person can read none of them any more. `free_model_available`: told with a spending
    limit reached (FR-11 of the spec 013)."""

    state: State  # of the application
    ctx: OrgContext
    entry: ModelEntry
    free_model_available: bool
    conversation_id: UUID
    knowledge_base_ids: Sequence[UUID]
    partial_access: PartialAccess | None
    drive_may_be_missing: bool  # a folder is mounted, whatever it holds (FR-17)
    still_permitted: Callable[[], Awaitable[bool]]
    preparation_budget: CheckBudget | None = None


def preparation(
    run: AnalystRun,
    request: str,
    history: Sequence[tuple[str, str | None]],
    account: RunAccount,
) -> EventSourceResponse:
    """The stream that ends with a plan to approve, or without any document. `account` holds the
    opening of the first call: the stream closes it."""
    return _response(_Preparation(run, request, history, account))


def analysis(
    run: AnalystRun, plan: Analysis, approved_at: datetime, account: PrepaidAccount
) -> EventSourceResponse:
    """The stream of an analysis that is `running`: from here on, it ends with this response.
    `account` holds what its approval set aside (`left_to_pay`)."""
    return _response(_Analysis(run, plan, approved_at, account))


def _approved_limits(plan: Analysis, settings: Settings) -> Limits:
    """The maximum shown to the person is the one that is kept, unless the operator lowered theirs
    since."""
    limits = Limits.from_settings(settings)
    return replace(limits, cost_micros=min(plan.max_cost_micros, limits.cost_micros))


def left_to_pay(plan: Analysis, settings: Settings) -> int:
    """The most the analysis of `plan` can cost, in millionths of a dollar: what its meter allows,
    less what the preparation spent, already counted."""
    return max(0, _approved_limits(plan, settings).cost_micros - plan.spent_micros)


def _response(stream: "_Stream") -> EventSourceResponse:
    return RunStream(stream.events(), stream.interrupted)


@dataclass(frozen=True)
class _Ending:
    """How a run ended without what it was for."""

    code: AnalysisErrorCode
    result: RunResult
    category: ProviderErrorCategory | None = None
    limit: SpendingLimit | None = None  # of `spending_limit_reached`


_STOPPED: Final = _Ending("analysis_stopped", "interrupted")


def _ending(exc: Exception) -> _Ending:
    match exc:
        case AnalysisStopped():
            return _STOPPED
        case conversations.ConversationGone():
            return _Ending("conversation_deleted", "stopped")
        case OrganizationSuspended():
            return _Ending("organization_suspended", "stopped")
        case AccessLost():
            return _Ending("analysis_access_lost", "stopped")
        case ModelNotPermitted():
            return _Ending("analysis_model_not_allowed", "stopped")
        case SpendingRefused(limit=limit):
            return _Ending("spending_limit_reached", "stopped", limit=limit)
        case CallFailed(category=category) if category is not None:
            return _Ending("model_unavailable", "provider_error", category)
        case _:
            return _Ending("agent_error", "agent_error")


class _Stream(ABC):
    stage: ClassVar[Literal["preparation", "analysis"]]

    account: RunAccount | PrepaidAccount

    def __init__(self, run: AnalystRun, meter: Meter) -> None:
        self.run, self.meter = run, meter
        state, ctx = run.state, run.ctx
        self.access = DocumentAccess(
            state.engine,
            ctx.principal,
            ctx.organization_id,
            run.knowledge_base_ids,
            drive=state.drive,
            embedder=state.embedder,
            settings=state.settings,
            clock=state.clock,
            preparation_budget=run.preparation_budget,
        )
        self._reached: list[AnalysisLimit] = []
        self._ended = False
        self._ending = _STOPPED  # unless told otherwise, the client went away

    @abstractmethod
    def _context(self) -> AnalystContext: ...

    async def _before_recording(self) -> None:
        """A last check, once the graph is over and before the transaction."""
        await self._alive()

    async def _alive(self) -> None:
        async with self._transaction() as db:
            await conversations.require_alive(db, self.run.conversation_id)

    async def _before_ending(self) -> None:
        """Before the transaction that writes the end, whatever that end."""
        return None

    @abstractmethod
    async def _record(self, db: RequestDb, output: dict[str, Any]) -> dict[str, str]:
        """Write what the graph gave, with its entry in the usage log; the event that shows it."""

    async def _close(
        self, db: RequestDb, status: Literal["interrupted", "failed"]
    ) -> Literal["interrupted", "failed"] | None:
        """End the run without a result: how it ended, None if that is already logged."""
        return status

    def _usage(self, **more: Any) -> AnalysisRunUsage:
        meter = self.meter
        return AnalysisRunUsage(
            self.stage,
            self.run.knowledge_base_ids,
            model_calls=meter.calls,
            input_tokens=meter.input_tokens,
            output_tokens=meter.output_tokens,
            cost_micros=self.account.spent_micros,
            **more,
        )

    async def events(self) -> AsyncGenerator[dict[str, str]]:
        run = self.run
        model = model_ref(run.entry).model_dump()
        yield sse("metadata", {"thread_id": str(run.conversation_id), "model": model})
        if run.partial_access is not None:
            yield sse("notice", {"code": "partial_access", **run.partial_access.model_dump()})
        if run.drive_may_be_missing:
            yield sse("notice", {"code": "drive_may_be_missing"})
        try:
            output: dict[str, Any] = {}
            graph = run.state.registry.get(analyses.AGENT_NAME, run.entry, self.account)
            # Never the mode `messages`: it would show the notes and the draft.
            chunks = graph.astream({}, context=self._context(), stream_mode=["custom", "values"])
            async with aclosing(chunks):
                async for mode, chunk in chunks:
                    if mode == "values":  # texts of documents: only what the run gives is kept
                        output = {k: chunk[k] for k in ("proposal", "result") if k in chunk}
                    elif chunk.get("event") == "step":
                        yield sse("step", chunk["data"])
            await self._before_recording()
            with anyio.CancelScope(shield=True):
                await self._before_ending()
                async with self._transaction() as db:
                    last = await self._record(db, output)
                self._ended = True
        except Exception as exc:
            code = await self._fail(exc)
            told: dict[str, Any] = {"code": code, "message": MESSAGES[code]}
            if isinstance(exc, SpendingRefused):
                refusal = spending_refusal(exc, free_model_available=run.free_model_available)
                told["spending"] = refusal.model_dump(mode="json", exclude_none=True)
            last = sse("error", told)
        yield last
        yield sse("done", {})

    async def interrupted(self) -> None:
        """The stream is over: write its end if that is not done."""
        if not self._ended:
            await self._end()

    async def _fail(self, exc: Exception) -> AnalysisErrorCode:
        self._ending = ending = _ending(exc)
        if isinstance(exc, LimitReached):
            self._reached.append(exc.limit)
        if ending.result in ("agent_error", "provider_error"):
            self._report(ending, exc)
        return ending.code if self._ended else await self._end()

    async def _end(self) -> AnalysisErrorCode:
        """Write the end of the run, once; the code to tell. An end that cannot be written is not
        lost: `interrupted` tries again, then the next approval does (`analyses.approve`)."""
        ending = self._ending
        with anyio.CancelScope(shield=True):
            try:
                await self._before_ending()
                async with self._transaction() as db:
                    # Spec 030: as if its person had stopped it.
                    stopped = (
                        ending.result == "interrupted" or ending.code == "organization_suspended"
                    )
                    status: Literal["interrupted", "failed"] = (
                        "interrupted" if stopped else "failed"
                    )
                    written = await self._close(db, status)
                    if written != status and ending.code != "conversation_deleted":
                        ending = _STOPPED
                    if written is not None or ending.code == "conversation_deleted":
                        await self._journal(db, ending)
                self._ended = True
            except Exception as error:
                self._log("usage_log_error", error)
        return ending.code

    async def _journal(self, db: RequestDb, ending: _Ending | None, **more: Any) -> None:
        """The `agent.run` entry of the run, with `more` of its usage; `ending` None: completed. The
        last step of its transaction."""
        result = "completed" if ending is None else ending.result
        details = model_gateway.run_details(
            self.run.entry, "stream", result, None if ending is None else ending.category
        ) | model_gateway.analysis_run_details(self._usage(**more))
        if ending is not None and result == "stopped":
            details["reason"] = ending.code
            if ending.limit is not None:
                details |= model_gateway.spending_stop_details(ending.limit)
        await model_gateway.journal_run(
            db,
            agent=analyses.AGENT_NAME,
            result=result,
            details=details,
            now=self.run.state.clock.now(),
        )

    def _transaction(self) -> AbstractAsyncContextManager[RequestDb]:
        ctx = self.run.ctx
        return organization_transaction(self.run.state.engine, ctx.principal, ctx.organization_id)

    def _report(self, ending: _Ending, exc: Exception) -> None:
        name = "agent_error" if ending.category is None else "model_error"
        self._log(name, exc, category=ending.category)

    def _log(self, name: str, exc: Exception, **more: str | None) -> None:
        """Who, where, which model, and the kind of the exception, on `forge.agents`; neither its
        text nor a trace (module docstring)."""
        cause = exc.__cause__
        fields = {
            "agent": analyses.AGENT_NAME,
            "mode": "stream",
            "stage": self.stage,
            "organization_id": str(self.run.ctx.organization_id),
            "user_id": str(self.run.ctx.principal.user_id),
            "model_id": self.run.entry.id,
            "provider": self.run.entry.provider,
            "exception": type(exc).__name__,
            "cause": None if cause is None else type(cause).__name__,
            "at": line_of(exc),
            **more,
        }
        shown = {key: value for key, value in fields.items() if value is not None}
        text = " ".join(f"{key}={value}" for key, value in shown.items())
        logger.error("%s %s", name, text, extra={name: shown})


class _Preparation(_Stream):
    """An interrupted or failed preparation records nothing but its entry in the usage log."""

    stage = "preparation"

    def __init__(
        self,
        run: AnalystRun,
        request: str,
        history: Sequence[tuple[str, str | None]],
        account: RunAccount,
    ) -> None:
        state = run.state

        async def still_permitted() -> bool:
            async with organization_transaction(
                state.engine, run.ctx.principal, run.ctx.organization_id
            ) as db:
                await conversations.require_alive(db, run.conversation_id)
            return await run.still_permitted()

        meter = Meter(
            run.entry,
            Limits.from_settings(state.settings),
            still_permitted=still_permitted,
            run=None,
            clock=state.clock,
        )
        super().__init__(run, meter)
        self.account: RunAccount = account
        self._request, self._history = request, history

    def _context(self) -> Preparing:
        return Preparing(self.access, self.meter, self._request, self._history)

    async def _before_recording(self) -> None:
        # The rights lost since the last call: not the same thing as « no document found ».
        await self.meter.check()
        await super()._before_recording()

    async def _before_ending(self) -> None:
        # The opening, if it paid for nothing: in a transaction of its own.
        await whatever_happens(self.account.close())

    async def _record(self, db: RequestDb, output: dict[str, Any]) -> dict[str, str]:
        proposal: Proposal = output["proposal"]
        plan, state = proposal.plan, self.run.state
        await self._journal(db, None)
        if not plan.documents:
            message_id = await analyses.record_empty(
                db,
                self.run.conversation_id,
                plan,
                answer="",
                outcome="no_documents",
                catalog=state.catalog,
                now=state.clock.now(),
            )
            final = AnalysisFinal(
                text="",
                outcome="no_documents",
                citations=[],
                message_id=message_id,
                readings=[],
                limits=list(plan.limits),
                incomplete=bool(plan.limits),
                truncated=False,
            )
            return sse("final", final.model_dump(mode="json"))
        recorded = await analyses.record_plan(
            db, self.run.conversation_id, plan, catalog=state.catalog, now=state.clock.now()
        )
        shown = AnalysisPlan(
            analysis_id=recorded.id,
            understanding=recorded.understanding,
            documents=proposal.documents,
            model=model_ref(self.run.entry),
            max_cost_usd=recorded.max_cost_micros / 1_000_000,
            limits=recorded.limits,
            may_stop_early=proposal.may_stop_early,
            listing_incomplete=proposal.listing_incomplete,
            expires_at=recorded.expires_at,
        )
        return sse("plan", shown.model_dump(mode="json"))


class _Analysis(_Stream):
    """Its row leaves `running` with its entry in the usage log, whatever the end: a result
    (`analyses.finish`) or none (`analyses.close`)."""

    stage = "analysis"

    def __init__(
        self, run: AnalystRun, plan: Analysis, approved_at: datetime, account: PrepaidAccount
    ) -> None:
        state = run.state
        meter = Meter(
            run.entry,
            _approved_limits(plan, state.settings),
            still_permitted=run.still_permitted,
            run=ApprovedRun(approved_at, self._keep_running),
            clock=state.clock,
            spent_micros=plan.spent_micros,
            searches_used=plan.searches_used,
            account=account,
        )
        super().__init__(run, meter)
        self.account: PrepaidAccount = account
        self._plan = plan
        self._reached += plan.limits
        self._read: list[UUID] = []  # what the model was given, even if a right was lost since

    async def _keep_running(self) -> bool:
        """Asked as the person of the run, in a transaction of its own (`Meter.check`)."""
        async with self._transaction() as db:
            await conversations.require_alive(db, self.run.conversation_id)
            return await analyses.keep_running(db, self._plan.id, now=self.run.state.clock.now())

    def _context(self) -> Analyzing:
        return Analyzing(self.access, self.meter, self._plan, self._note_reading)

    def _note_reading(
        self, document_id: UUID, reading: DocumentReading, limits: Sequence[AnalysisLimit]
    ) -> None:
        self._reached += limits
        if reading != "unread":
            self._read.append(document_id)

    def _usage(self, **more: Any) -> AnalysisRunUsage:
        limits = list(dict.fromkeys(self._reached))
        return super()._usage(limits=limits, document_ids=self._read, **more)

    async def _record(self, db: RequestDb, output: dict[str, Any]) -> dict[str, str]:
        result: Analyzed = output["result"]
        answer = result.answer
        message_id = await analyses.finish(
            db,
            self._plan,
            answer=answer.answer,
            outcome=answer.outcome,
            citations=answer.citations,
            readings=result.readings,
            limits=result.limits,
            now=self.run.state.clock.now(),
        )
        if message_id is None:  # stopped, or replaced, during the last step
            raise AnalysisStopped
        citations = (answer.citations_kept, answer.citations_removed)
        await self._journal(db, None, citations=citations)
        charts = blocks_of(answer.answer, answer.citations, answer.outcome, result.truncated)
        gallery = await galleries.of_answer(db, self.run.ctx, answer.citations, answer.outcome)
        final = AnalysisFinal(
            text=answer.answer,
            outcome=answer.outcome,
            citations=await shown_sources.shown(db, answer.citations),
            message_id=message_id,
            readings=[
                DocumentReadingResult(
                    document_id=document.document_id, reading=result.readings[document.document_id]
                )
                for document in self._plan.documents
            ],
            limits=result.limits,
            incomplete=result.incomplete,
            truncated=result.truncated,
            blocks=[*charts, *gallery],
        )
        return sse("final", final.model_dump(mode="json"))

    async def _close(
        self, db: RequestDb, status: Literal["interrupted", "failed"]
    ) -> Literal["interrupted", "failed"] | None:
        now = self.run.state.clock.now()
        written = await analyses.close(db, self._plan.id, status, now=now)
        if written is None:  # its end was logged by an approval, which could not give the rest back
            await self.account.close(db, now=now)
        return written

    async def _journal(self, db: RequestDb, ending: _Ending | None, **more: Any) -> None:
        """With its entry, the rest of what was set aside is given back. If that cannot be, the end
        is written all the same, the result was paid for: the entry then tells the whole
        reservation, which stays counted."""
        try:
            async with db.connection.begin_nested():
                await super()._journal(db, ending, **more)
                await self.account.close(db, now=self.run.state.clock.now())
        except SpendingUnavailable:
            await super()._journal(db, ending, **more)
