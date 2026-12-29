"""The Missions (spec 033, plan P3 and P6; ADR-0026).

GET  /missions/preparation-costs     -> the most a preparation can cost, for each model usable for
                                        them in the active organization
GET  /missions/{mission_id}          -> `MissionView`, with the offer of the moment
POST /missions/{mission_id}/approve  -> the run, as Server-Sent Events (`api/mission_runs.py`)
POST /missions/{mission_id}/refuse   -> 204: nothing was read, and nothing will be
POST /missions/{mission_id}/stop     -> 204, even if it is over: no other call to the model

The preparation is a message to the agent: `POST /agents/mission/stream`.

Needs `agents:use` in the active organization; 404 `agent_not_found` when the Missions are off
(`MISSIONS_ENABLED`). A Mission is the current person's: that of anyone else, administrators
included, is 404 `conversation_not_found`, like one that does not exist. The approval names the
offer that was shown and nothing else: one that changed since then is 409 `mission_changed`, and
nothing starts. Every refusal is a JSON error, before any stream is opened. Last of all, the
approval sets the most the run can cost aside, in one go (spec 013).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sse_starlette.sse import EventSourceResponse

from app.agents.mission.cost import preparation_micros
from app.api import mission_runs
from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.api.plan_runs import PlanRun
from app.api.routes.agents import AgentsUse, approved_mission, mission_view, pay_mission
from app.core.authz import OrgContext, agent_not_found
from app.db.context import RequestDbDep
from app.schemas.missions import ApproveMission, MissionOffer, MissionView, PreparationCost
from app.services import missions, model_gateway
from app.services.missions import Mission

router = APIRouter(prefix="/missions", tags=["missions"])


def _missions_exist(ctx: AgentsUse, request: Request) -> OrgContext:
    if request.app.state.registry.spec(missions.AGENT_NAME) is None:
        raise agent_not_found()
    return ctx


MissionsUse = Annotated[OrgContext, Depends(_missions_exist)]


@router.get(
    "/preparation-costs", name="mission_preparation_costs", response_model=list[PreparationCost]
)
async def preparation_costs(
    _: MissionsUse, db: RequestDbDep, catalog: CatalogDep, settings: SettingsDep, request: Request
) -> list[PreparationCost]:
    usable = model_gateway.usable_models(
        await model_gateway.read_rules(db),
        catalog,
        settings,
        request.app.state.registry.spec(missions.AGENT_NAME).required_capabilities,
        confidential=False,
        requires_known_price=True,
    )
    return [
        PreparationCost(model_id=entry.id, max_cost_usd=preparation_micros(entry) / 1_000_000)
        for entry in usable
    ]


@router.get("/{mission_id}", name="get_mission", response_model=MissionView)
async def get_mission(
    mission_id: UUID, ctx: MissionsUse, db: RequestDbDep, clock: ClockDep, request: Request
) -> MissionView:
    return await mission_view(db, ctx, clock, request, await missions.find(db, mission_id))


@router.post("/{mission_id}/approve", name="approve_mission")
async def approve_mission(
    mission_id: UUID,
    body: ApproveMission,
    ctx: MissionsUse,
    db: RequestDbDep,
    clock: ClockDep,
    catalog: CatalogDep,
    request: Request,
) -> EventSourceResponse:
    runs: list[PlanRun] = []

    async def offer_now(mission: Mission) -> MissionOffer:
        run, offer = await approved_mission(db, ctx, clock, request, mission)
        runs.append(run)
        return offer

    now = clock.now()
    mission = await missions.approve(
        db, mission_id, body.offer, offer_now=offer_now, catalog=catalog, now=now
    )
    account = await pay_mission(db, ctx, clock, request, runs[0], mission)
    # The transaction is committed when this function returns (`RequestDbDep`, scope « function »),
    # before the stream is opened; what fails until then takes the approval back.
    return mission_runs.execution(runs[0], mission, now, account)


@router.post("/{mission_id}/refuse", name="refuse_mission", status_code=status.HTTP_204_NO_CONTENT)
async def refuse_mission(
    mission_id: UUID, ctx: MissionsUse, db: RequestDbDep, clock: ClockDep, catalog: CatalogDep
) -> None:
    await missions.refuse(db, mission_id, catalog=catalog, now=clock.now())


@router.post("/{mission_id}/stop", name="stop_mission", status_code=status.HTTP_204_NO_CONTENT)
async def stop_mission(mission_id: UUID, ctx: MissionsUse, db: RequestDbDep) -> None:
    await missions.stop(db, mission_id)
