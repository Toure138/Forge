"""What Forge does, will do and waits for (spec 064, `schemas/activity.py`).

GET /activity -> `Activity`, of the current person in the active organization

Needs `agents:use`. Read again and again by the page: nothing is written, nor logged. Without the
Missions, or without `workflows:use`, their part is empty.
"""

from fastapi import APIRouter, Request

from app.api.dependencies import ClockDep, SettingsDep
from app.api.following import RunsAtWork
from app.api.routes.agents import AgentsUse
from app.db.context import RequestDbDep
from app.schemas.activity import Activity
from app.services import activity, missions

router = APIRouter(prefix="/activity", tags=["activity"])


@router.get("", name="my_activity", response_model=Activity)
async def my_activity(
    ctx: AgentsUse, db: RequestDbDep, clock: ClockDep, settings: SettingsDep, request: Request
) -> Activity:
    found = await activity.read(
        db,
        ctx,
        has_missions=request.app.state.registry.spec(missions.AGENT_NAME) is not None,
        now=clock.now(),
        retention_days=settings.conversation_retention_days,
    )
    if found.running is not None and found.running.asks:
        at_work: RunsAtWork = request.app.state.runs_at_work
        run = at_work.get(found.running.mission_id)
        found.running.asks = run is not None and not run.is_followed
    return found
