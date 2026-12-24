"""The answers to a plan of the Analyst (spec 012; ADR-0014; plan « Contrat API », « Accord »).

POST /analyses/{analysis_id}/approve  -> the analysis, as Server-Sent Events
                                         (`api/analysis_runs.py`)
POST /analyses/{analysis_id}/refuse   -> 204: nothing was read, and nothing will be
POST /analyses/{analysis_id}/stop     -> 204, even if it is over: no other call to the model

Needs `agents:use` in the active organization. The analysis is the current person's: that of anyone
else, administrators included, is 404 `conversation_not_found`, like one that does not exist
(FR-21). The approval names documents of the plan and nothing else: neither a limit, nor a model,
nor an answer given by a model or a document can take its place (FR-5). Every refusal is a JSON
error, before any stream is opened. Last of all, the approval sets the most the analysis can cost
aside, in one go (spec 013): 409 `spending_limit_reached` if a spending limit does not leave it, and
the plan still waits.

A stop only changes the status: the stream, still open or not, finds it before its next call to the
model and before it records a result, then writes the end of the analysis in the usage log. The
page then closes its stream, which cancels the call in progress.
"""

from uuid import UUID

from fastapi import APIRouter, Request, status
from sse_starlette.sse import EventSourceResponse

from app.api import analysis_runs
from app.api.analysis_runs import AnalystRun
from app.api.dependencies import CatalogDep, ClockDep
from app.api.routes.agents import AgentsUse, approved_run, pay_analysis
from app.db.context import RequestDbDep
from app.schemas.analyses import ApproveRequest
from app.services import analyses
from app.services.analyses import Analysis

router = APIRouter(prefix="/analyses", tags=["analyses"])


@router.post("/{analysis_id}/approve", name="approve_analysis")
async def approve_analysis(
    analysis_id: UUID,
    body: ApproveRequest,
    ctx: AgentsUse,
    db: RequestDbDep,
    clock: ClockDep,
    catalog: CatalogDep,
    request: Request,
) -> EventSourceResponse:
    runs: list[AnalystRun] = []

    async def still_permitted(plan: Analysis) -> None:
        runs.append(await approved_run(db, ctx, clock, request, plan))

    now = clock.now()
    plan = await analyses.approve(
        db,
        analysis_id,
        body.document_ids,
        still_permitted=still_permitted,
        catalog=catalog,
        now=now,
    )
    account = await pay_analysis(db, ctx, clock, request, runs[0], plan)
    # The transaction is committed when this function returns (`RequestDbDep`, scope « function »),
    # before the stream is opened; what fails until then takes the approval back.
    return analysis_runs.analysis(runs[0], plan, now, account)


@router.post(
    "/{analysis_id}/refuse", name="refuse_analysis", status_code=status.HTTP_204_NO_CONTENT
)
async def refuse_analysis(
    analysis_id: UUID, ctx: AgentsUse, db: RequestDbDep, clock: ClockDep, catalog: CatalogDep
) -> None:
    await analyses.refuse(db, analysis_id, catalog=catalog, now=clock.now())


@router.post("/{analysis_id}/stop", name="stop_analysis", status_code=status.HTTP_204_NO_CONTENT)
async def stop_analysis(analysis_id: UUID, ctx: AgentsUse, db: RequestDbDep) -> None:
    await analyses.stop(db, analysis_id)
