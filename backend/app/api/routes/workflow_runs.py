"""The runs of my workflows (spec 018; plan « Contrat API », « Statuts d'une exécution »).

GET  /workflow-runs/{run_id}              -> where it is, and what waits for me
GET  /workflow-runs/{run_id}/sources/{n}  -> the source [n] of the text that waits, or of the result
POST /workflow-runs/{run_id}/approve      -> it goes on: Server-Sent Events, as for a launch
POST /workflow-runs/{run_id}/refuse       -> 204: it is over
POST /workflow-runs/{run_id}/stop         -> 204: no other call to the model
GET  /workflow-runs/{run_id}/exports/check -> may its result be sent to Google (spec 022)
POST /workflow-runs/{run_id}/exports       -> 201: a file created in my Google Drive (spec 022)
GET  /workflow-runs/{run_id}/file          -> does it come from a confidential base (spec 036)
POST /workflow-runs/{run_id}/file          -> its result as a Word file (spec 036)

Every route requires `workflows:use`, but those of the sending to Google (spec 022, plan P3):
`results:export` (`services/result_exports.py`), and those of the file: `results:download`. A run is
the current person's: that of anyone else, administrators included, answers 404 `not_found`, like
one that does not exist (FR-33).

An approval serves once, for what was shown (`workflow_runs.approve`). Out of time, or without the
rights it needs, it is refused AND the run ends, in one transaction (R5). Any other refusal, or a
budget that cannot be split, leaves the run waiting.

The stop of a run at work only changes its status and erases its answers: the stream, still open or
not, finds it before its next call to the model and before it shows a result, then writes the end of
the run and gives the rest of the budget back. The page then closes its stream, which cancels the
call in progress.
"""

from dataclasses import replace
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Request, Response
from sqlalchemy.ext.asyncio import AsyncEngine
from sse_starlette.sse import EventSourceResponse

from app.agents.blocks.write import AccessLost
from app.agents.rag.citations import citation_of
from app.api import workflow_streams
from app.api.dependencies import CatalogDep, ClockDep
from app.api.routes.agents import workflow_may_go_on, workflow_segment
from app.api.routes.workflows import WorkflowsUser
from app.core.authz import OrgContext, require
from app.core.errors import ApiError
from app.db.context import RequestDb, RequestDbDep, organization_transaction
from app.schemas.calendar import EventPassage, EventSourceView
from app.schemas.mail import EmailPassage, EmailSourceView
from app.schemas.result_exports import ResultExportCheck, ResultExportDone, ResultExportRequest
from app.schemas.result_files import ResultFileCheck, RunFileRequest
from app.schemas.search import CitationView
from app.schemas.workflows import ApprovalRequest, WorkflowRun
from app.services import result_exports, result_files, shown_sources, workflow_runs
from app.services.calendar_access import CalendarAccess
from app.services.mail_access import MailAccess
from app.services.personal_access import PersonalSource, SourceUnavailable, source_level_now
from app.services.spending import PrepaidAccount
from app.services.workflow_runs import Run

router = APIRouter(prefix="/workflow-runs", tags=["workflows"])

ExportUser = Annotated[OrgContext, require("results:export")]
FileUser = Annotated[OrgContext, require("results:download")]


@router.get("/{run_id}", name="get_workflow_run", response_model=WorkflowRun)
async def get_workflow_run(
    run_id: UUID,
    ctx: WorkflowsUser,
    db: RequestDbDep,
    clock: ClockDep,
    catalog: CatalogDep,
    request: Request,
) -> WorkflowRun:
    await workflow_runs.expire(db, catalog=catalog, now=clock.now())
    run = await workflow_runs.find(db, run_id)
    await db.release()  # Google may be asked
    return await workflow_streams.shown_run(request.app.state, ctx, run)


@router.get("/{run_id}/sources/{n}", name="open_workflow_source", response_model=CitationView)
async def open_workflow_source(
    run_id: UUID,
    n: Annotated[int, Path(ge=1)],
    ctx: WorkflowsUser,
    db: RequestDbDep,
    request: Request,
) -> CitationView:
    """FR-20, FR-28: the passage, read now with the rights of the moment. Out of reach, whatever the
    reason: « access removed », and nothing of it."""
    run, chunk_id = await workflow_runs.source(db, run_id, n)
    if run.source != "bases":
        raise workflow_runs.not_found()
    await db.release()
    access = workflow_streams.access_of(request.app.state, ctx, run)
    for passage in await access.passages([chunk_id]):
        engine: AsyncEngine = request.app.state.engine
        async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
            base_name = await shown_sources.base_name(tx, passage.base_id)
        citation = citation_of(n, passage).model_copy(update={"knowledge_base_name": base_name})
        return CitationView(status="available", citation=citation)
    return CitationView(status="access_removed", citation=None)


async def _cited_item(
    db: RequestDb,
    ctx: OrgContext,
    request: Request,
    run: Run,
    chunk_id: UUID,
    source: PersonalSource,
) -> object:
    """The access to the one item that this source cites, if the person may still read theirs."""
    await source_level_now(db, ctx, source)
    await db.release()
    cited = tuple(c for c in run.item_citations if c.chunk_id == chunk_id)
    return workflow_streams.access_of(request.app.state, ctx, replace(run, item_citations=cited))


@router.get(
    "/{run_id}/email-sources/{n}", name="open_workflow_email_source", response_model=EmailSourceView
)
async def open_workflow_email_source(
    run_id: UUID,
    n: Annotated[int, Path(ge=1)],
    ctx: WorkflowsUser,
    db: RequestDbDep,
    request: Request,
) -> EmailSourceView:
    run, chunk_id = await workflow_runs.source(db, run_id, n)
    if run.source != "mail":
        raise workflow_runs.not_found()
    try:
        access = await _cited_item(db, ctx, request, run, chunk_id, "mail")
        assert isinstance(access, MailAccess)
        for passage in await access.passages([chunk_id]):
            emails = await access.approval_emails([passage.document_id])
            if emails:
                email = emails[0]
                return EmailSourceView(
                    status="available",
                    source=EmailPassage(
                        sender=email.sender,
                        subject=email.subject,
                        date=email.date,
                        text=passage.text,
                    ),
                )
    except (SourceUnavailable, AccessLost):
        pass
    return EmailSourceView(status="unavailable", source=None)


@router.get(
    "/{run_id}/event-sources/{n}", name="open_workflow_event_source", response_model=EventSourceView
)
async def open_workflow_event_source(
    run_id: UUID,
    n: Annotated[int, Path(ge=1)],
    ctx: WorkflowsUser,
    db: RequestDbDep,
    request: Request,
) -> EventSourceView:
    """Spec 029 (FR-11): the event, read now. Moved, or rewritten where it was cited, it is no
    longer available: nothing else is shown in its place."""
    run, chunk_id = await workflow_runs.source(db, run_id, n)
    if run.source != "calendar":
        raise workflow_runs.not_found()
    try:
        access = await _cited_item(db, ctx, request, run, chunk_id, "calendar")
        assert isinstance(access, CalendarAccess)
        for passage in await access.passages([chunk_id]):
            for event in await access.approval_events([passage.document_id]):
                shown = event.model_dump(exclude={"event_id", "private"})
                return EventSourceView(
                    status="available", source=EventPassage(**shown, text=passage.text)
                )
    except (SourceUnavailable, AccessLost):
        pass
    return EventSourceView(status="unavailable", source=None)


@router.post("/{run_id}/approve", name="approve_workflow_run")
async def approve_workflow_run(
    run_id: UUID,
    body: ApprovalRequest,
    ctx: WorkflowsUser,
    db: RequestDbDep,
    clock: ClockDep,
    catalog: CatalogDep,
    request: Request,
) -> EventSourceResponse:
    async def may_go_on(run: Run) -> bool:
        return await workflow_may_go_on(db, request, ctx, run, catalog.require(run.model_id))

    now, waiting = clock.now(), await workflow_runs.find(db, run_id)
    try:
        approved = await workflow_runs.approve(
            db, run_id, body, may_go_on=may_go_on, catalog=catalog, now=now
        )
    except ApiError:
        raise
    except Exception as exc:
        raise workflow_streams.not_started(ctx, waiting.model_id, exc) from None
    run, rest = approved.run, approved.rest
    # The transaction is committed when this function returns, before the stream is opened.
    segment = workflow_segment(
        request,
        ctx,
        catalog.require(run.model_id),
        run,
        PrepaidAccount(rest.reservation_id, rest.amount_micros),
        started_at=now,
        start=run.usage.step_index + 1,
        held=approved.held,
    )
    return workflow_streams.stream(segment)


@router.post(
    "/{run_id}/refuse", name="refuse_workflow_run", status_code=204, response_class=Response
)
async def refuse_workflow_run(
    run_id: UUID, ctx: WorkflowsUser, db: RequestDbDep, clock: ClockDep, catalog: CatalogDep
) -> Response:
    await workflow_runs.refuse(db, run_id, catalog=catalog, now=clock.now())
    return Response(status_code=204)


@router.post("/{run_id}/stop", name="stop_workflow_run", status_code=204, response_class=Response)
async def stop_workflow_run(
    run_id: UUID, ctx: WorkflowsUser, db: RequestDbDep, clock: ClockDep, catalog: CatalogDep
) -> Response:
    await workflow_runs.stop(db, run_id, catalog=catalog, now=clock.now())
    return Response(status_code=204)


@router.get("/{run_id}/exports/check", name="check_result_export", response_model=ResultExportCheck)
async def check_result_export(
    run_id: UUID, ctx: ExportUser, db: RequestDbDep, request: Request
) -> ResultExportCheck:
    """Before the confirmation opens: no call to Google."""
    return await result_exports.check_export(
        db, run_id, ctx, result_exports.Services.of(request.app.state)
    )


@router.post(
    "/{run_id}/exports", name="export_result", status_code=201, response_model=ResultExportDone
)
async def export_result(
    run_id: UUID,
    body: ResultExportRequest,
    ctx: ExportUser,
    db: RequestDbDep,
    request: Request,
) -> ResultExportDone:
    """One file per confirmation, in the person's Google Drive (FR-2 to FR-6)."""
    services = result_exports.Services.of(request.app.state)
    return await result_exports.send(db, ctx, run_id, body, services)


@router.get("/{run_id}/file", name="check_run_file", response_model=ResultFileCheck)
async def check_run_file(run_id: UUID, ctx: FileUser, db: RequestDbDep) -> ResultFileCheck:
    return await result_files.check_run(db, ctx, run_id)


@router.post("/{run_id}/file", name="download_run_file", response_class=Response)
async def download_run_file(
    run_id: UUID, body: RunFileRequest, ctx: FileUser, db: RequestDbDep, request: Request
) -> Response:
    services = result_exports.Services.of(request.app.state)
    return await result_files.run_file(db, ctx, run_id, body, services)
