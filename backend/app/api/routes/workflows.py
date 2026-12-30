"""The workflows of the active organization (specs 018 and 020, plans « Contrat API »).

GET    /workflows                -> mine and those shared with me, by name, with my runs that wait
POST   /workflows                -> create one, private
GET    /workflows/administration -> every workflow, five facts each (`workflows:administer`)
GET    /workflows/{workflow_id}  -> the whole workflow
PUT    /workflows/{workflow_id}  -> replace it
DELETE /workflows/{workflow_id}  -> delete it, with its runs (its owner, or an administrator)
PUT    /workflows/{workflow_id}/owner    -> designate its owner (an administrator)
PUT    /workflows/{workflow_id}/sharing  -> share it with the whole organization, or no longer
POST   /workflows/{workflow_id}/shares   -> share it by address
DELETE /workflows/{workflow_id}/shares/{user_id}  -> take that share back
GET    /workflows/{workflow_id}/models -> the models the person asking may launch it with
GET    /workflows/{workflow_id}/launch?model_id=…  -> what a launch would do, and cost at most
POST   /workflows/{workflow_id}/runs   -> launch it: Server-Sent Events (`api/workflow_streams.py`)

Every route requires `workflows:use` (never a Guest), and those of one workflow go through
`require_workflow` (spec 020): what is refused to someone who may launch it is a 403. For anyone
else it answers 404 `not_found`, like one that does not exist (FR-6): administrators too, except
for what they manage. `/administration` is declared BEFORE `/{workflow_id}`, which would otherwise
capture it (422).

Whoever received a workflow launches it with THEIR bases, their Drive rights, the models permitted
and their budget; nothing of its owner's changes that, nor is told (FR-5, FR-7).

The launch checks, in this order: the permission, the workflow, its bases, the model, what the
person agreed to (`fingerprint`), their answers; then, under their lock, the permission again and
what is at work. The run is written, and the most it can cost is set aside, last. Any refusal undoes
all of it, and is logged as a `workflow.run` that was `not_launched`; it comes as a JSON error,
before any stream is opened.
"""

import hmac
from typing import Annotated, Literal, NoReturn
from uuid import UUID

from fastapi import APIRouter, Request, Response
from sse_starlette.sse import EventSourceResponse

from app.agents.blocks.limits import Limits
from app.agents.registry import AgentRegistry
from app.agents.workflow.graph import NAME as WORKFLOW_GRAPH
from app.api import workflow_streams
from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.api.events import drive_scope, model_ref, spending_refusal
from app.api.routes.agents import spending_limit_reached, workflow_model, workflow_segment
from app.api.usable_models import usable_models
from app.core.authz import KbContext, OrgContext, WorkflowContext, require, require_workflow
from app.core.clock import Clock
from app.core.errors import ApiError
from app.db.context import RequestDb, RequestDbDep
from app.schemas.audit import AuditDetailValue
from app.schemas.calendar import CalendarLaunch
from app.schemas.configured_agents import (
    ConfiguredAgentOwnerUpdate,
    ConfiguredAgentShare,
)
from app.schemas.mail import MailLaunch
from app.schemas.models import ModelId, UsableModels
from app.schemas.workflows import (
    AskStep,
    LaunchPreview,
    LaunchRequest,
    ReadableKnowledgeBase,
    SearchStep,
    WorkflowAdminItem,
    WorkflowDetail,
    WorkflowInput,
    WorkflowShareAdd,
    WorkflowSharingUpdate,
    WorkflowSource,
    WorkflowSummary,
)
from app.services import (
    calendar_connections,
    knowledge_bases,
    mail_connections,
    model_gateway,
    organizations,
    spending,
    workflow_runs,
    workflows,
)
from app.services.google_grants import GoogleGrants, status_of
from app.services.spending import MICROS_PER_DOLLAR, PrepaidAccount, SpendingRefused
from app.services.workflow_runs import NewRun, Offer, Run
from app.services.workflows import Launchable

router = APIRouter(prefix="/workflows", tags=["workflows"])

WorkflowsUser = Annotated[OrgContext, require("workflows:use")]
ManagedWorkflow = Annotated[WorkflowContext, require_workflow("workflow:manage")]
DeletedWorkflow = Annotated[WorkflowContext, require_workflow("workflow:delete")]
LaunchedWorkflow = Annotated[WorkflowContext, require_workflow("workflow:launch")]


@router.get("", name="list_workflows", response_model=list[WorkflowSummary])
async def list_workflows(
    ctx: WorkflowsUser, db: RequestDbDep, clock: ClockDep, catalog: CatalogDep
) -> list[WorkflowSummary]:
    await workflow_runs.expire(db, catalog=catalog, now=clock.now())
    return await workflows.list_mine(db, ctx)


@router.post("", name="create_workflow", response_model=WorkflowDetail, status_code=201)
async def create_workflow(
    body: WorkflowInput,
    ctx: WorkflowsUser,
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> WorkflowDetail:
    return await workflows.create(
        db, ctx, body, catalog=catalog, settings=settings, now=clock.now()
    )


# Declared BEFORE `/{workflow_id}` (plan « Contrat API »).
@router.get(
    "/administration",
    name="list_workflows_for_administration",
    response_model=list[WorkflowAdminItem],
)
async def list_workflows_for_administration(
    ctx: Annotated[OrgContext, require("workflows:administer")], db: RequestDbDep
) -> list[WorkflowAdminItem]:
    return await workflows.list_all(db, ctx.organization_id)


@router.get("/{workflow_id}", name="get_workflow", response_model=WorkflowDetail)
async def get_workflow(
    ctx: ManagedWorkflow, db: RequestDbDep, clock: ClockDep, catalog: CatalogDep
) -> WorkflowDetail:
    await workflow_runs.expire(db, catalog=catalog, now=clock.now())
    return await workflows.get(db, ctx.org, ctx.workflow_id)


@router.put("/{workflow_id}", name="update_workflow", response_model=WorkflowDetail)
async def update_workflow(
    body: WorkflowInput,
    ctx: ManagedWorkflow,
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> WorkflowDetail:
    return await workflows.change(
        db, ctx.org, ctx.workflow_id, body, catalog=catalog, settings=settings, now=clock.now()
    )


@router.delete("/{workflow_id}", name="delete_workflow", status_code=204, response_class=Response)
async def delete_workflow(
    ctx: DeletedWorkflow, db: RequestDbDep, clock: ClockDep, catalog: CatalogDep
) -> Response:
    await workflows.delete_workflow(db, ctx, catalog=catalog, now=clock.now())
    return Response(status_code=204)


@router.put("/{workflow_id}/owner", name="assign_workflow_owner", response_model=WorkflowAdminItem)
async def assign_workflow_owner(
    body: ConfiguredAgentOwnerUpdate,
    ctx: Annotated[WorkflowContext, require_workflow("workflow:assign_owner")],
    db: RequestDbDep,
    clock: ClockDep,
    catalog: CatalogDep,
) -> WorkflowAdminItem:
    return await workflows.assign_owner(
        db, ctx, user_id=body.user_id, catalog=catalog, now=clock.now()
    )


# --- sharing (spec 020, FR-1 to FR-3) ---


@router.put(
    "/{workflow_id}/sharing",
    name="set_workflow_sharing",
    status_code=204,
    response_class=Response,
)
async def set_workflow_sharing(
    body: WorkflowSharingUpdate,
    ctx: ManagedWorkflow,
    db: RequestDbDep,
    clock: ClockDep,
    catalog: CatalogDep,
) -> Response:
    shared = body.shared_with_organization
    await workflows.set_sharing(
        db,
        ctx,
        with_organization=shared,
        read_again=body.read_again,
        catalog=catalog,
        now=clock.now(),
    )
    return Response(status_code=204)


@router.post(
    "/{workflow_id}/shares",
    name="share_workflow",
    response_model=ConfiguredAgentShare,
    status_code=201,
)
async def share_workflow(
    body: WorkflowShareAdd, ctx: ManagedWorkflow, db: RequestDbDep, clock: ClockDep
) -> ConfiguredAgentShare:
    return await workflows.share(
        db, ctx, email=body.email, read_again=body.read_again, now=clock.now()
    )


@router.delete(
    "/{workflow_id}/shares/{user_id}",
    name="unshare_workflow",
    status_code=204,
    response_class=Response,
)
async def unshare_workflow(
    user_id: UUID, ctx: ManagedWorkflow, db: RequestDbDep, clock: ClockDep, catalog: CatalogDep
) -> Response:
    """Neither this nor the end of the sharing tells whether runs were ended (FR-9)."""
    await workflows.unshare(db, ctx, user_id=user_id, catalog=catalog, now=clock.now())
    return Response(status_code=204)


# --- launch (FR-9 to FR-13) ---


def no_readable_knowledge_base() -> ApiError:
    """FR-27: neither the bases, nor why."""
    return ApiError(
        409, "no_readable_knowledge_base", "You cannot read any knowledge base of this workflow."
    )


async def _readable(db: RequestDb, ctx: OrgContext, workflow: Launchable) -> list[KbContext]:
    readable = await knowledge_bases.readable_now(db, ctx, workflow.knowledge_base_ids)
    if not readable:
        raise no_readable_knowledge_base()
    return readable


async def _personal_level(
    db: RequestDb, search: SearchStep, *, lock: bool = False
) -> Literal["standard", "confidential"]:
    """What the organization allows of the source of the person that `search` looks into."""
    if search.mode == "mail":
        level = await organizations.mail_access_now(db, lock=lock)
        if level == "off":
            raise ApiError(403, "mail_disabled", "Mail access is disabled.")
    else:
        level = await organizations.calendar_access_now(db, lock=lock)
        if level == "off":
            raise ApiError(403, "calendar_disabled", "Calendar access is disabled.")
    return level


async def _personal_launch(
    db: RequestDb, request: Request, search: SearchStep, *, launching: bool
) -> MailLaunch | CalendarLaunch:
    """The setting and the authorization of the person who launches, whoever made the workflow."""
    mail = search.mode == "mail"
    level = await _personal_level(db, search, lock=launching)
    grants: GoogleGrants = request.app.state.mail if mail else request.app.state.calendar
    mine = mail_connections if mail else calendar_connections
    status = status_of(await mine.read_mine(db, lock=launching)) if grants.available else "none"
    if launching and status != "active":
        reason = "reconnect_required" if status == "reconnect_required" else "not_authorized"
        raise ApiError(
            409, f"{search.mode}_{reason}", "The authorization of the person is required."
        )
    limit = Limits.from_settings(request.app.state.settings).documents
    if mail:
        return MailLaunch(
            days=search.recent_days,
            words=search.text,
            question_indexes=search.question_indexes,
            max_emails=min(search.max_documents, limit),
            level=level,
            authorization=status,
        )
    assert search.period is not None  # a rule of the block
    return CalendarLaunch(
        period=search.period,
        words=search.text,
        question_indexes=search.question_indexes,
        max_events=min(search.max_documents, limit),
        level=level,
        authorization=status,
    )


def _source_of(search: SearchStep | None) -> WorkflowSource:
    if search is None:
        return "bases"
    return "mail" if search.mode == "mail" else "calendar"


async def _offer(
    db: RequestDb,
    ctx: OrgContext,
    request: Request,
    workflow: Launchable,
    model_id: str | None,
    *,
    launching: bool = False,
) -> Offer:
    """What the person may launch now: the bases they can read, whose levels alone restrict the
    model (FR-30), then the model."""
    personal = None
    if (search := workflow.personal_search) is not None:
        personal = await _personal_launch(db, request, search, launching=launching)
        readable = []
    else:
        readable = await _readable(db, ctx, workflow)
    decided = await workflow_model(
        db,
        request,
        requested_model_id=model_id,
        default_model_id=workflow.default_model_id,
        confidential=personal.level == "confidential"
        if personal
        else knowledge_bases.confidential_scope(readable),
    )
    limits = Limits.from_settings(request.app.state.settings)
    return workflow_runs.offer(
        workflow.revision, workflow.steps, readable, decided.entry, limits, personal=personal
    )


@router.get("/{workflow_id}/models", name="list_workflow_models", response_model=UsableModels)
async def list_workflow_models(
    launched: LaunchedWorkflow,
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    clock: ClockDep,
    request: Request,
) -> UsableModels:
    """Spec 020, R7: what the person asking may launch it with, in the scope of the bases THEY can
    read now, with a known price. Preselected: the workflow's model, else the organization's; none
    if that one is not permitted to them, and it is not named. The launch decides again."""
    workflow = await workflows.to_launch(db, launched.org, launched.workflow_id, now=clock.now())
    if (search := workflow.personal_search) is not None:
        level = await _personal_level(db, search)
        confidential = level == "confidential"
    else:
        readable = await _readable(db, launched.org, workflow)
        confidential = knowledge_bases.confidential_scope(readable)
    registry: AgentRegistry = request.app.state.registry
    spec = registry.spec(WORKFLOW_GRAPH)
    assert spec is not None  # always registered (`agents/registry.py`)
    rules = await model_gateway.read_rules(db)
    return usable_models(
        rules,
        catalog,
        settings,
        spec,
        confidential=confidential,
        default_model_id=workflow.default_model_id or rules.default_model_id,
    )


@router.get("/{workflow_id}/launch", name="preview_launch", response_model=LaunchPreview)
async def preview_launch(
    launched: LaunchedWorkflow,
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
    model_id: ModelId | None = None,
) -> LaunchPreview:
    """FR-9: nothing is searched, called, nor set aside."""
    ctx = launched.org
    workflow = await workflows.to_launch(db, ctx, launched.workflow_id, now=clock.now())
    offer = await _offer(db, ctx, request, workflow, model_id)
    await db.release()  # Google may be asked for an access token
    bases = offer.knowledge_bases
    drive = (
        None
        if offer.personal
        else await drive_scope(request.app.state, ctx, [base.knowledge_base_id for base in bases])
    )
    return LaunchPreview(
        workflow_id=workflow.id,
        name=workflow.name,
        steps=workflow_streams.shown_steps(offer.steps),
        questions=[q for step in offer.steps if isinstance(step, AskStep) for q in step.questions],
        knowledge_bases=sorted(
            (ReadableKnowledgeBase(id=b.knowledge_base_id, name=b.name) for b in bases),
            key=lambda base: base.name,
        ),
        total_knowledge_bases=len(workflow.knowledge_base_ids),
        max_documents=offer.max_documents,
        model=model_ref(offer.entry),
        max_cost_usd=offer.max_cost_micros / MICROS_PER_DOLLAR,
        reads_without_approval=offer.reads_without_approval,
        drive_notice=None if drive is None else drive.notice,
        mail=offer.personal if isinstance(offer.personal, MailLaunch) else None,
        calendar=offer.personal if isinstance(offer.personal, CalendarLaunch) else None,
        fingerprint=offer.fingerprint,
    )


@router.post("/{workflow_id}/runs", name="launch_workflow")
async def launch_workflow(
    body: LaunchRequest,
    launched: LaunchedWorkflow,
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
) -> EventSourceResponse:
    ctx, now = launched.org, clock.now()
    workflow = await workflows.to_launch(db, ctx, launched.workflow_id, now=now)
    try:
        offer = await _offer(db, ctx, request, workflow, body.model_id, launching=True)
        if not hmac.compare_digest(offer.fingerprint, body.fingerprint):
            raise workflow_runs.launch_changed()
        workflow_runs.require_answers(offer.steps, body.answers)
        new = NewRun(
            workflow_id=workflow.id,
            model_id=offer.entry.id,
            steps=offer.steps,
            answers=body.answers,
            knowledge_base_ids=[base.knowledge_base_id for base in offer.knowledge_bases],
            max_cost_micros=offer.max_cost_micros,
            source=_source_of(workflow.personal_search),
        )
        run = await workflow_runs.create(db, new, catalog=request.app.state.catalog, now=now)
        account = await _pay(db, request, run, clock)
    except ApiError as refusal:
        await _refuse(db, ctx, request, workflow, body.model_id, refusal, clock)
    except Exception as exc:
        raise workflow_streams.not_started(ctx, body.model_id, exc) from None
    # The transaction is committed when this function returns (`RequestDbDep`, scope « function »),
    # before the stream is opened; what fails until then takes the launch back.
    segment = workflow_segment(request, ctx, offer.entry, run, account, started_at=now)
    return workflow_streams.stream(segment)


async def _pay(db: RequestDb, request: Request, run: Run, clock: Clock) -> PrepaidAccount:
    """The most the run can cost, set aside as the last step of its launch (FR-11)."""
    try:
        await spending.reserve(
            db,
            run.reservation_id,
            run.max_cost_micros,
            caps=spending.Caps.from_settings(request.app.state.settings),
            now=clock.now(),
            lifetime=spending.LAUNCH_LIFETIME,
        )
    except SpendingRefused as refused:
        # A workflow needs a model of known price: none of the platform can take its place.
        told = spending_refusal(
            refused, free_model_available=False, needed_micros=run.max_cost_micros
        )
        raise spending_limit_reached(told) from None
    return PrepaidAccount(run.reservation_id, run.max_cost_micros)


async def _refuse(
    db: RequestDb,
    ctx: OrgContext,
    request: Request,
    workflow: Launchable,
    model_id: str,
    refusal: ApiError,
    clock: Clock,
) -> NoReturn:
    """A refused launch is undone, logged, then told. A permission lost meanwhile is logged like
    any other; a workflow deleted or taken back meanwhile is not, as when it never existed."""
    if refusal.code == "not_found":
        raise refusal
    if refusal.code == "permission_denied":
        await db.record_denial(
            refusal,
            action="permission.denied",
            now=clock.now(),
            target_type="organization",
            target_id=str(ctx.organization_id),
            details={"permission": "workflows:use"},
        )
    entry = request.app.state.catalog.get(model_id)
    details: dict[str, AuditDetailValue] = {
        "user_id": str(ctx.principal.user_id),
        "model_id": model_id,
        "provider": None if entry is None else entry.provider,
        "result": "not_launched",
        "reason": refusal.code,
    }
    if refusal.spending is not None:
        details["spending_limit"] = refusal.spending.limit
    await db.record_denial(
        refusal,
        action="workflow.run",
        now=clock.now(),
        target_type="workflow",
        target_id=str(workflow.id),
        details=details,
    )
