"""What is shown beside a discussion (spec 064): one reading of what Forge does, will do and waits
for. Each part is read by its own service, for the current person in the active organization."""

from datetime import datetime

from app.core.authz import OrgContext
from app.db.context import RequestDb
from app.schemas.activity import Activity, RunWaiting
from app.services import missions, regular_tasks, workflow_runs, workflows


async def read(
    db: RequestDb, ctx: OrgContext, *, has_missions: bool, now: datetime, retention_days: int
) -> Activity:
    """`has_missions`: whether the Missions exist here."""
    found = Activity()
    if has_missions:
        found = await missions.mine(db, ctx, now=now, retention_days=retention_days)
        found.regular = await regular_tasks.mine(db, ctx, now=now, retention_days=retention_days)
    if "workflows:use" in ctx.permissions:
        found.runs = await _runs(db, ctx, now)
    return found


async def _runs(db: RequestDb, ctx: OrgContext, now: datetime) -> list[RunWaiting]:
    """Of the workflows that the person may still launch: elsewhere, a run could not be opened."""
    if not await workflow_runs.waiting(db):
        return []
    runs = [
        RunWaiting(
            run_id=run.run_id, workflow_id=workflow.id, name=workflow.name, deadline=run.deadline
        )
        for workflow in await workflows.list_mine(db, ctx)
        for run in workflow.waiting_runs
        if run.deadline > now
    ]
    return sorted(runs, key=lambda run: run.deadline)
