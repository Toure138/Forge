"""The runs of the Analyst as SSE streams (spec 012; plan « Flux d'une analyse », « Événements
SSE », « Journal d'usage »; FR-3, FR-6, FR-9, FR-14, FR-18, FR-22, FR-24; ADR-0014). What they
share with the Missions is in `plan_runs.py`: how they are paid, how they end, what is logged.

`preparation` is opened by `POST /agents/analyst/stream`: `metadata`, `notice` if any, the steps,
then `plan`, or `final` when there is no document to read, and `done`. `analysis` is opened by
`POST /analyses/{id}/approve`: `metadata`, `notice` if any, the steps, `final`, `done`.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sse_starlette.sse import EventSourceResponse

from app.agents.analyst.context import Analyzed, Analyzing, Preparing, Proposal
from app.agents.blocks.limits import AnalysisStopped, ApprovedRun, Limits, Meter
from app.api.events import model_ref, sse
from app.api.plan_runs import (
    COMMON_MESSAGES,
    ApprovedStream,
    Codes,
    PlanRun,
    PreparationStream,
    Unfinished,
    response,
)
from app.core.config import Settings
from app.db.context import RequestDb
from app.schemas.analyses import (
    AnalysisFinal,
    AnalysisLimit,
    AnalysisPlan,
    DocumentReading,
    DocumentReadingResult,
)
from app.services import analyses, galleries, shown_sources
from app.services.analyses import Analysis
from app.services.answer_blocks import blocks_of
from app.services.model_gateway import AnalysisRunUsage
from app.services.spending import PrepaidAccount, RunAccount

CODES: Final = Codes("analysis_stopped", "analysis_access_lost", "analysis_model_not_allowed")
MESSAGES: Final[dict[str, str]] = COMMON_MESSAGES | {
    "analysis_access_lost": "You can no longer read the documents of this analysis.",
    "analysis_model_not_allowed": "The model may no longer be used for these knowledge bases.",
    "analysis_stopped": "The analysis was stopped.",
}


def preparation(
    run: PlanRun,
    request: str,
    history: Sequence[tuple[str, str | None]],
    account: RunAccount,
) -> EventSourceResponse:
    """The stream that ends with a plan to approve, or without any document. `account` holds the
    opening of the first call: the stream closes it."""
    return response(_Preparation(run, request, history, account))


def analysis(
    run: PlanRun, plan: Analysis, approved_at: datetime, account: PrepaidAccount
) -> EventSourceResponse:
    """The stream of an analysis that is `running`: from here on, it ends with this response.
    `account` holds what its approval set aside (`left_to_pay`)."""
    return response(_Analysis(run, plan, approved_at, account))


def _approved_limits(plan: Analysis, settings: Settings) -> Limits:
    """The maximum shown to the person is the one that is kept, unless the operator lowered theirs
    since."""
    limits = Limits.from_settings(settings)
    return replace(limits, cost_micros=min(plan.max_cost_micros, limits.cost_micros))


def left_to_pay(plan: Analysis, settings: Settings) -> int:
    """The most the analysis of `plan` can cost, in millionths of a dollar: what its meter allows,
    less what the preparation spent, already counted."""
    return max(0, _approved_limits(plan, settings).cost_micros - plan.spent_micros)


class _Preparation(PreparationStream):
    agent_name = analyses.AGENT_NAME
    outputs = ("proposal",)
    codes, messages = CODES, MESSAGES

    def __init__(
        self,
        run: PlanRun,
        request: str,
        history: Sequence[tuple[str, str | None]],
        account: RunAccount,
    ) -> None:
        super().__init__(run, account)
        self._access = self._open_access()
        self._request, self._history = request, history

    def _context(self) -> Preparing:
        return Preparing(self._access, self.meter, self._request, self._history)

    async def _record(self, db: RequestDb, output: dict[str, Any]) -> dict[str, str]:
        proposal: Proposal = output["proposal"]
        plan, state = proposal.plan, self.run.state
        by = analyses.PreparedBy(self.run.entry.id, self.run.automatic)
        await self._journal(db, None)
        if not plan.documents:
            message_id = await analyses.record_empty(
                db,
                self.run.conversation_id,
                plan,
                answer="",
                outcome="no_documents",
                by=by,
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
            db,
            self.run.conversation_id,
            plan,
            by=by,
            catalog=state.catalog,
            now=state.clock.now(),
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


class _Analysis(ApprovedStream):
    agent_name = analyses.AGENT_NAME
    stage = "analysis"
    outputs = ("result",)
    codes, messages = CODES, MESSAGES

    def __init__(
        self, run: PlanRun, plan: Analysis, approved_at: datetime, account: PrepaidAccount
    ) -> None:
        state = run.state
        meter = Meter(
            run.entry,
            _approved_limits(plan, state.settings),
            still_permitted=run.still_permitted,
            run=ApprovedRun(approved_at, self._still_running),
            clock=state.clock,
            spent_micros=plan.spent_micros,
            searches_used=plan.searches_used,
            account=account,
        )
        super().__init__(run, meter)
        self.account = account
        self._access = self._open_access()
        self._plan = plan
        self._reached += plan.limits
        self._read: list[UUID] = []  # what the model was given, even if a right was lost since

    async def _keep_row(self, db: RequestDb, now: datetime) -> bool:
        return await analyses.keep_running(db, self._plan.id, now=now)

    async def _close_row(
        self, db: RequestDb, status: Unfinished, now: datetime
    ) -> Unfinished | None:
        return await analyses.close(db, self._plan.id, status, now=now)

    def _context(self) -> Analyzing:
        return Analyzing(self._access, self.meter, self._plan, self._note_reading)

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
            truncated=result.truncated,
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
