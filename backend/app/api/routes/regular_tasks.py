"""The regular tasks (spec 063, `schemas/regular_tasks.py`): a Mission done again at fixed dates.

GET    /regular-tasks                   -> those of the current person, the next one first
GET    /regular-tasks/offer?mission_id= -> what doing this Mission again would agree to
POST   /regular-tasks                   -> 201: the same plan, from now on; nothing runs yet
PATCH  /regular-tasks/{task_id}         -> 204: another rhythm, a pause, or its end
DELETE /regular-tasks/{task_id}         -> 204: its results and a Mission at work stay

Needs `agents:use`; 404 `agent_not_found` when the Missions are off. A task is the current
person's: that of anyone else, administrators included, is 404 `regular_task_not_found`. A plan
that waits for its approval is made regular by this approval (`POST /missions/{id}/approve`); here,
one that is at work or over. 409 `mission_not_regular` when its plan needs more than Forge itself,
or a base that is out of reach; `mission_changed` when what was shown has changed since.
"""

from uuid import UUID

from fastapi import APIRouter, Request, status

from app.api.dependencies import ClockDep, SettingsDep
from app.api.plan_runs import PlanRun
from app.api.routes.agents import approved_mission, make_regular
from app.api.routes.missions import MissionsUse
from app.core.authz import OrgContext
from app.core.clock import Clock
from app.db.context import RequestDb, RequestDbDep
from app.regular.schedule import read_or_weekly
from app.schemas.missions import MissionOffer
from app.schemas.regular_tasks import (
    RegularOffer,
    RegularTaskChange,
    RegularTaskCreate,
    RegularTaskView,
)
from app.services import knowledge_bases, missions, regular_tasks
from app.services.missions import Mission

router = APIRouter(prefix="/regular-tasks", tags=["regular tasks"])


@router.get("", name="list_regular_tasks", response_model=list[RegularTaskView])
async def list_regular_tasks(
    ctx: MissionsUse, db: RequestDbDep, clock: ClockDep, settings: SettingsDep
) -> list[RegularTaskView]:
    return await regular_tasks.mine(
        db, ctx, now=clock.now(), retention_days=settings.conversation_retention_days
    )


async def _again(
    db: RequestDb, ctx: OrgContext, clock: Clock, request: Request, mission_id: UUID
) -> tuple[Mission, PlanRun, MissionOffer, str]:
    """What the approval of this Mission would start now, and the digest that the page shows."""
    mission = await missions.find(db, mission_id)
    if mission.status not in ("running", "completed") or not missions.can_be_regular(mission):
        raise regular_tasks.mission_not_regular()
    if mission.regular_task_id is not None or await regular_tasks.comes_from(db, mission.id):
        raise regular_tasks.already_regular()
    run, offer = await approved_mission(db, ctx, clock, request, mission)
    readable = await knowledge_bases.readable_now(db, ctx, missions.bases_of(mission.plan))
    agreed = regular_tasks.agreement(regular_tasks.terms_of(readable, run.models), offer)
    return mission, run, offer, agreed


# Declared BEFORE `/{task_id}`.
@router.get("/offer", name="offer_regular_task", response_model=RegularOffer)
async def offer_regular_task(
    mission_id: UUID, ctx: MissionsUse, db: RequestDbDep, clock: ClockDep, request: Request
) -> RegularOffer:
    mission, _, offer, agreed = await _again(db, ctx, clock, request, mission_id)
    return RegularOffer(
        terms=agreed,
        rhythm=read_or_weekly(mission.full_request),
        knowledge_bases=[base.name for base in offer.knowledge_bases],
        models=offer.models,
        max_cost_usd=offer.max_cost_usd,
    )


@router.post(
    "",
    name="create_regular_task",
    response_model=list[RegularTaskView],
    status_code=status.HTTP_201_CREATED,
)
async def create_regular_task(
    body: RegularTaskCreate,
    ctx: MissionsUse,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    request: Request,
) -> list[RegularTaskView]:
    """All those of the person, this one included."""
    mission, run, offer, agreed = await _again(db, ctx, clock, request, body.mission_id)
    if agreed != body.terms:
        raise missions.mission_changed()
    now = clock.now()
    await make_regular(db, ctx, mission, run, offer, body.schedule, now=now)
    return await regular_tasks.mine(
        db, ctx, now=now, retention_days=settings.conversation_retention_days
    )


@router.patch("/{task_id}", name="change_regular_task", status_code=status.HTTP_204_NO_CONTENT)
async def change_regular_task(
    task_id: UUID, body: RegularTaskChange, ctx: MissionsUse, db: RequestDbDep, clock: ClockDep
) -> None:
    await regular_tasks.change(db, task_id, body, now=clock.now())


@router.delete("/{task_id}", name="delete_regular_task", status_code=status.HTTP_204_NO_CONTENT)
async def delete_regular_task(
    task_id: UUID, ctx: MissionsUse, db: RequestDbDep, clock: ClockDep
) -> None:
    await regular_tasks.delete_one(db, task_id, now=clock.now())
