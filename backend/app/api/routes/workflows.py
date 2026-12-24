"""My workflows in the active organization (spec 018, plan « Contrat API »).

GET    /workflows                -> mine, by name, with their runs that wait for me
POST   /workflows                -> create one, private
GET    /workflows/{workflow_id}  -> the whole workflow
PUT    /workflows/{workflow_id}  -> replace it
DELETE /workflows/{workflow_id}  -> delete it, with its runs

Every route requires `workflows:use` (never a Guest), and only ever reaches the workflows of the
person who asks: that of anyone else, administrators included, answers 404 `not_found`, like one
that does not exist (FR-6).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Response

from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.core.authz import OrgContext, require
from app.db.context import RequestDbDep
from app.schemas.workflows import WorkflowDetail, WorkflowInput, WorkflowSummary
from app.services import workflows

router = APIRouter(prefix="/workflows", tags=["workflows"])

WorkflowsUser = Annotated[OrgContext, require("workflows:use")]


@router.get("", name="list_workflows", response_model=list[WorkflowSummary])
async def list_workflows(ctx: WorkflowsUser, db: RequestDbDep) -> list[WorkflowSummary]:
    return await workflows.list_mine(db)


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


@router.get("/{workflow_id}", name="get_workflow", response_model=WorkflowDetail)
async def get_workflow(workflow_id: UUID, ctx: WorkflowsUser, db: RequestDbDep) -> WorkflowDetail:
    return await workflows.get(db, ctx, workflow_id)


@router.put("/{workflow_id}", name="update_workflow", response_model=WorkflowDetail)
async def update_workflow(
    workflow_id: UUID,
    body: WorkflowInput,
    ctx: WorkflowsUser,
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> WorkflowDetail:
    return await workflows.change(
        db, ctx, workflow_id, body, catalog=catalog, settings=settings, now=clock.now()
    )


@router.delete("/{workflow_id}", name="delete_workflow", status_code=204, response_class=Response)
async def delete_workflow(
    workflow_id: UUID, ctx: WorkflowsUser, db: RequestDbDep, clock: ClockDep
) -> Response:
    await workflows.delete_workflow(db, workflow_id, now=clock.now())
    return Response(status_code=204)
