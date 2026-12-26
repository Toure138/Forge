"""Describe a need, receive a workflow to correct (spec 021, plan « Contrat API » and P5 to P8).

GET  /workflow-proposals/options -> the models that can write a proposal, and the most it can cost
POST /workflow-proposals         -> one proposal: Server-Sent Events (`api/proposal_stream.py`)

Both require `workflows:use` (never a Guest). Neither reads a knowledge base, nor tells whether one
exists: what is refused depends on the model, the budget and the number of workflows only.

The request checks, in this order (FR-24): the permission, the model, the maximum that the person
agreed to, their number of workflows (they are told BEFORE they pay for one they could not save),
then sets this maximum aside. Any refusal is logged as a `workflow.proposed` that was `refused`, and
comes as a JSON error, before any stream is opened and any call. Nothing written by the person is
ever logged nor stored.
"""

from typing import Annotated, NoReturn
from uuid import uuid4

from fastapi import APIRouter, Request
from sse_starlette.sse import EventSourceResponse

from app.agents.proposal.agent import NAME as PROPOSAL_AGENT
from app.agents.proposal.agent import max_cost_micros
from app.agents.registry import AgentRegistry, AgentSpec
from app.api import proposal_stream
from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.api.events import model_ref, spending_refusal
from app.api.routes.agents import proposal_may_go_on, proposal_model, spending_limit_reached
from app.api.usable_models import usable_models
from app.core.authz import OrgContext, require
from app.core.clock import Clock
from app.core.errors import ApiError
from app.db.context import RequestDb, RequestDbDep, organization_transaction
from app.schemas.audit import AuditDetailValue
from app.schemas.workflow_proposals import ProposalModel, ProposalOptions, ProposalRequest
from app.services import model_gateway, spending, workflows
from app.services.spending import PrepaidAccount, SpendingRefused, to_dollars, to_micros

router = APIRouter(prefix="/workflow-proposals", tags=["workflows"])

WorkflowsUser = Annotated[OrgContext, require("workflows:use")]


def _spec(request: Request) -> AgentSpec:
    registry: AgentRegistry = request.app.state.registry
    spec = registry.spec(PROPOSAL_AGENT)
    assert spec is not None  # always registered (`agents/registry.py`)
    return spec


@router.get("/options", name="workflow_proposal_options", response_model=ProposalOptions)
async def workflow_proposal_options(
    ctx: WorkflowsUser,
    db: RequestDbDep,
    request: Request,
    catalog: CatalogDep,
    settings: SettingsDep,
) -> ProposalOptions:
    """FR-3, FR-4: the models permitted here that take tools and have a known price. The default is
    null when the organization's is not one of them: no other takes its place."""
    spec = _spec(request)
    rules = await model_gateway.read_rules(db)
    usable = usable_models(
        rules,
        catalog,
        settings,
        spec,
        confidential=False,
        default_model_id=rules.default_model_id,
    )
    entries = [catalog.require(model.id) for model in usable.models]
    return ProposalOptions(
        models=[
            ProposalModel(
                model=model_ref(entry), max_cost_usd=to_dollars(max_cost_micros(spec.capped(entry)))
            )
            for entry in entries
        ],
        default_model_id=usable.default_model_id,
    )


@router.post("", name="request_workflow_proposal")
async def request_workflow_proposal(
    body: ProposalRequest,
    ctx: WorkflowsUser,
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
) -> EventSourceResponse:
    try:
        entry = await proposal_model(db, request, model_id=body.model_id)
        most = max_cost_micros(_spec(request).capped(entry))
        if most > to_micros(body.max_cost_usd):
            raise ApiError(409, "proposal_cost_changed", "The maximum cost of a request went up.")
        await workflows.require_room(db)
        account = await _pay(db, request, most, clock)
    except ApiError as refusal:
        await _refuse(db, ctx, request, body.model_id, refusal, clock)
    except Exception as exc:
        raise proposal_stream.not_started(ctx, body.model_id, exc) from None

    async def still_permitted() -> bool:
        async with organization_transaction(
            request.app.state.engine, ctx.principal, ctx.organization_id
        ) as tx:
            return await proposal_may_go_on(tx, request, ctx, entry)

    # The transaction is committed when this function returns (`RequestDbDep`, scope « function »),
    # before the stream is opened; what fails until then takes the reservation back.
    return proposal_stream.stream(
        proposal_stream.Asked(
            state=request.app.state,
            ctx=ctx,
            entry=entry,
            need=body.need,
            most_micros=most,
            account=account,
            still_permitted=still_permitted,
            started_at=clock.now(),
        )
    )


async def _pay(db: RequestDb, request: Request, most: int, clock: Clock) -> PrepaidAccount:
    """The two calls set aside at once, last (FR-23): the second never lacks budget."""
    reservation_id = uuid4()
    try:
        await spending.reserve(
            db,
            reservation_id,
            most,
            caps=spending.Caps.from_settings(request.app.state.settings),
            now=clock.now(),
            lifetime=spending.CALL_LIFETIME,
        )
    except SpendingRefused as refused:
        # Only models of known price are offered: none of the platform can take its place.
        told = spending_refusal(refused, free_model_available=False, needed_micros=most)
        raise spending_limit_reached(told) from None
    return PrepaidAccount(reservation_id, most)


async def _refuse(
    db: RequestDb,
    ctx: OrgContext,
    request: Request,
    model_id: str,
    refusal: ApiError,
    clock: Clock,
) -> NoReturn:
    entry = request.app.state.catalog.get(model_id)
    details: dict[str, AuditDetailValue] = {
        "user_id": str(ctx.principal.user_id),
        "model_id": model_id,
        "provider": None if entry is None else entry.provider,
        "result": "refused",
        "reason": refusal.code,
        "model_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_micros": 0,
    }
    if refusal.spending is not None:
        details["spending_limit"] = refusal.spending.limit
    await db.record_denial(
        refusal,
        action="workflow.proposed",
        now=clock.now(),
        target_type="workflow",
        details=details,
    )
