"""The methods (spec 039, plan P4; `schemas/methods.py`): a Mission that worked, to launch again.

GET  /methods/draft?mission_id=…    -> what the Mission would give, without what Forge recognized as
                                       private, and the most the help below can cost
POST /methods/variables             -> the help: one call to the model of the Mission, which
                                       proposes variables; nothing is kept
POST /methods                       -> create the method, private
GET  /methods/{workflow_id}         -> the whole method (its owner)
PUT  /methods/{workflow_id}         -> its texts, its questions and its bases (its owner)
GET  /methods/{workflow_id}/launch  -> what stands before a launch: its questions, what is missing
POST /methods/{workflow_id}/launch  -> the answers: a new conversation whose plan waits for the
                                       approval of `/missions`. No model is called

A method is a workflow for everything else: it is listed, shared, given to someone and deleted by
`/workflows`, whose routes about ONE workflow (its steps, its launch) answer 404 for a method, as
these do for a workflow. The same gate stands before both (`require_workflow`).

Needs `workflows:use` (never a Guest) and `agents:use`; 404 `agent_not_found` when the Missions are
off. The Mission is the current person's, over, complete, and still in their history: 404
`conversation_not_found` otherwise, or 409 `mission_not_reusable`.

A launch takes the rights, the bases, the models and the budget of the person who launches. It is
refused, before anything is created, without all the bases of its plan (409 `method_bases_missing`,
that names none), without one of its capabilities (409 `method_capability_unavailable`), or with a
model that may not be used.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.agents.method import variables as helper
from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.api.events import model_ref, run_account, spending_refusal
from app.api.routes.agents import (
    AGENT_ERROR_MESSAGE,
    MODEL_UNAVAILABLE_MESSAGE,
    RunAgent,
    agent_spec,
    method_model,
    model_chooser,
    model_refused,
    report_failure,
    spending_limit_reached,
)
from app.api.routes.missions import MissionsUse
from app.api.usable_models import usable_models
from app.core.authz import (
    OrgContext,
    WorkflowContext,
    permission_denied,
    permissions_now,
    require,
    require_workflow,
)
from app.core.clock import Clock
from app.core.errors import ApiError
from app.core.llm import ModelEntry
from app.db.context import RequestDb, RequestDbDep, organization_transaction
from app.schemas.audit import AuditDetailValue
from app.schemas.methods import (
    DraftVariable,
    MethodCreate,
    MethodDetail,
    MethodDraft,
    MethodLaunch,
    MethodLaunched,
    MethodLaunchRequest,
    MethodQuestion,
    MethodTexts,
    ProposedVariables,
    VariablesCost,
    VariablesRequest,
    texts_of,
    texts_of_calls,
)
from app.schemas.missions import MissionBase
from app.services import (
    knowledge_bases,
    methods,
    mission_services,
    missions,
    model_gateway,
    web_settings,
)
from app.services.document_access import DocumentAccess
from app.services.method_plans import steps_of
from app.services.methods import Draft
from app.services.missions import FinishedMission
from app.services.model_gateway import ModelRefusal, RunResult
from app.services.spending import MICROS_PER_DOLLAR, SpendingRefused

router = APIRouter(prefix="/methods", tags=["methods"])


def _methods_exist(
    ctx: Annotated[OrgContext, require("workflows:use")], _: MissionsUse
) -> OrgContext:
    return ctx


MethodsUse = Annotated[OrgContext, Depends(_methods_exist)]


def _managed(
    ctx: Annotated[WorkflowContext, require_workflow("workflow:manage")], _: MissionsUse
) -> WorkflowContext:
    return ctx


ManagedMethod = Annotated[WorkflowContext, Depends(_managed)]


def _launched(
    ctx: Annotated[WorkflowContext, require_workflow("workflow:launch")], _: MissionsUse
) -> WorkflowContext:
    return ctx


LaunchedMethod = Annotated[WorkflowContext, Depends(_launched)]


# --- from a Mission ---


async def _source(
    db: RequestDb, ctx: OrgContext, clock: Clock, request: Request, mission_id: UUID
) -> tuple[FinishedMission, ModelEntry | ModelRefusal]:
    """The Mission, and its model for the help: it may not be asked any more."""
    settings = request.app.state.settings
    source = await missions.finished(
        db,
        ctx,
        mission_id,
        now=clock.now(),
        retention_days=settings.conversation_retention_days,
    )
    decided = await model_chooser(request)(
        db,
        helper.NAME,
        source.mission.model_id,
        confidential=await methods.from_confidential(db, source),
    )
    if isinstance(decided, ModelEntry):
        decided = agent_spec(request, helper.NAME).capped(decided)
    return source, decided


async def _draft(ctx: OrgContext, request: Request, source: FinishedMission) -> Draft:
    """The connection of the request was given back: Google may be asked."""
    state = request.app.state
    return await methods.draft_of(
        source,
        DocumentAccess(
            state.engine,
            ctx.principal,
            ctx.organization_id,
            source.knowledge_base_ids,
            drive=state.drive,
            embedder=state.embedder,
            settings=state.settings,
            clock=state.clock,
            store=state.store,
        ),
    )


def _shown_to_the_help(draft: Draft) -> list[str]:
    return [*texts_of(draft.plan), *texts_of_calls(draft.plan)]


# Declared BEFORE `/{workflow_id}`, which would otherwise capture it.
@router.get("/draft", name="draft_method", response_model=MethodDraft)
async def draft_method(
    mission_id: UUID, ctx: MethodsUse, db: RequestDbDep, clock: ClockDep, request: Request
) -> MethodDraft:
    source, helping = await _source(db, ctx, clock, request, mission_id)
    names = await methods.names_of(db, ctx, source.mission.executed or source.mission.plan)
    names |= await methods.names_of(db, ctx, source.mission.plan)
    await db.release()
    draft = await _draft(ctx, request, source)
    return MethodDraft(
        **methods.whole(draft.plan, names),
        variables=[
            DraftVariable(name=name, question="", kind="addresses") for name in draft.addresses
        ],
        removed=draft.removed,
        help=None
        if isinstance(helping, ModelRefusal)
        else VariablesCost(
            model=model_ref(helping),
            max_cost_usd=helper.most_micros(helping, _shown_to_the_help(draft)) / MICROS_PER_DOLLAR,
        ),
    )


@router.post("/variables", name="propose_variables", response_model=ProposedVariables)
async def propose_variables(
    body: VariablesRequest, ctx: MethodsUse, db: RequestDbDep, clock: ClockDep, request: Request
) -> ProposedVariables:
    """One call, journaled as a step « method » of the Missions: a number and closed words."""
    source, entry = await _source(db, ctx, clock, request, body.mission_id)
    if isinstance(entry, ModelRefusal):
        refusal = model_refused(entry)
        await db.record_denial(
            refusal,
            action="agent.run",
            now=clock.now(),
            target_type="agent",
            target_id=missions.AGENT_NAME,
            details={"model_id": entry.model_id, "stage": "method", "reason": refusal.code},
        )
    await db.release()
    draft = await _draft(ctx, request, source)
    state, account = request.app.state, run_account(request.app.state, ctx)
    result: RunResult = "interrupted"  # unless told otherwise, the client went away
    category = None
    more: dict[str, AuditDetailValue] = {}
    try:
        found = await state.registry.get(helper.NAME, entry, account).propose(
            _shown_to_the_help(draft)
        )
        result = "completed"
        return ProposedVariables(variables=found)
    except SpendingRefused as refused:
        result = "stopped"
        more = model_gateway.spending_stop_details(refused.limit)
        raise spending_limit_reached(
            spending_refusal(refused, free_model_available=False)
        ) from None
    except Exception as exc:
        category = report_failure(ctx, RunAgent(helper.NAME), "invoke", entry, exc)
        result = "agent_error" if category is None else "provider_error"
        if category is None:
            raise ApiError(500, "agent_error", AGENT_ERROR_MESSAGE) from None
        raise ApiError(503, "model_unavailable", MODEL_UNAVAILABLE_MESSAGE) from None
    finally:
        details = model_gateway.run_details(entry, "invoke", result, category)
        async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
            await model_gateway.journal_run(
                tx,
                agent=missions.AGENT_NAME,
                result=result,
                details=details | {"stage": "method", "cost_micros": account.spent_micros} | more,
                now=clock.now(),
            )


@router.post("", name="create_method", response_model=MethodDetail, status_code=201)
async def create_method(
    body: MethodCreate, ctx: MethodsUse, db: RequestDbDep, clock: ClockDep, request: Request
) -> MethodDetail:
    source, _ = await _source(db, ctx, clock, request, body.mission_id)
    await db.release()
    draft = await _draft(ctx, request, source)
    async with organization_transaction(
        request.app.state.engine, ctx.principal, ctx.organization_id
    ) as tx:
        # Google may have taken a while.
        if "workflows:use" not in await permissions_now(
            tx, ctx.organization_id, ctx.principal.user_id
        ):
            raise permission_denied()
        return await methods.create(tx, ctx, source, draft, body, now=clock.now())


# --- one method ---


@router.get("/{workflow_id}", name="get_method", response_model=MethodDetail)
async def get_method(ctx: ManagedMethod, db: RequestDbDep) -> MethodDetail:
    return await methods.get(db, ctx.org, ctx.workflow_id)


@router.put("/{workflow_id}", name="update_method", response_model=MethodDetail)
async def update_method(
    body: MethodTexts, ctx: ManagedMethod, db: RequestDbDep, clock: ClockDep
) -> MethodDetail:
    return await methods.change(db, ctx.org, ctx.workflow_id, body, now=clock.now())


async def _web_is_open(db: RequestDb, ctx: OrgContext, request: Request) -> bool:
    if request.app.state.web_engine is None:
        return False
    return (await web_settings.rules_now(db, ctx.principal.user_id)).allowed


@router.get("/{workflow_id}/launch", name="preview_method_launch", response_model=MethodLaunch)
async def preview_method_launch(
    ctx: LaunchedMethod,
    db: RequestDbDep,
    clock: ClockDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    request: Request,
) -> MethodLaunch:
    """For whoever may launch it: neither an instruction, nor the name of a base out of reach."""
    launched = await methods.to_launch(db, ctx.org, ctx.workflow_id, now=clock.now())
    web = await _web_is_open(db, ctx.org, request)
    services = await mission_services.now(db, ctx.org, request.app.state, launched.method.plan)
    rules = await model_gateway.read_rules(db)
    return MethodLaunch(
        id=launched.id,
        name=launched.name,
        description=launched.description,
        steps=steps_of(launched.method.plan),
        questions=[
            MethodQuestion(text=one.question, kind=one.kind) for one in launched.method.variables
        ],
        knowledge_bases=[
            MissionBase(id=base.knowledge_base_id, name=base.name) for base in launched.readable
        ],
        total_knowledge_bases=launched.total,
        missing_capabilities=methods.missing_capabilities(
            ctx.org, launched.method, web=web, services=services
        ),
        models=usable_models(
            rules,
            catalog,
            settings,
            agent_spec(request, missions.AGENT_NAME),
            confidential=knowledge_bases.confidential_scope(launched.readable)
            or services.confidential,
            default_model_id=rules.default_model_id,
        ),
    )


@router.post(
    "/{workflow_id}/launch", name="launch_method", response_model=MethodLaunched, status_code=201
)
async def launch_method(
    body: MethodLaunchRequest,
    ctx: LaunchedMethod,
    db: RequestDbDep,
    clock: ClockDep,
    catalog: CatalogDep,
    request: Request,
) -> MethodLaunched:
    now = clock.now()
    launched = await methods.to_launch(db, ctx.org, ctx.workflow_id, now=now, lock=True)
    web = await _web_is_open(db, ctx.org, request)
    services = await mission_services.now(db, ctx.org, request.app.state, launched.method.plan)
    if methods.missing_capabilities(ctx.org, launched.method, web=web, services=services):
        raise methods.method_capability_unavailable()
    if not launched.has_its_bases:
        raise methods.method_bases_missing()
    entry = await method_model(
        db,
        clock,
        request,
        requested_model_id=body.model_id,
        confidential=knowledge_bases.confidential_scope(launched.readable) or services.confidential,
    )
    return await methods.launch(db, launched, body.answers, entry.id, catalog=catalog, now=now)
