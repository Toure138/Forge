"""Applications (spec 051, plan P2 and P4): what the person may use here, and its real state."""

from typing import Annotated

from fastapi import APIRouter, Request

from app.api.dependencies import DriveDep, SettingsDep
from app.api.routes.data_sources import DataSourcesDep
from app.api.routes.tool_servers import ToolServersDep
from app.core.authz import OrgContext, require
from app.db.context import RequestDbDep
from app.schemas.applications import Applications
from app.services import applications
from app.services.applications import Installation

router = APIRouter(tags=["applications"])


@router.get("/applications", name="list_applications", response_model=Applications)
async def list_applications(
    request: Request,
    ctx: Annotated[OrgContext, require("agents:use")],
    db: RequestDbDep,
    settings: SettingsDep,
    drive: DriveDep,
    servers: ToolServersDep,
    databases: DataSourcesDep,
) -> Applications:
    has_web = request.app.state.web_engine is not None
    return await applications.of_person(
        db, ctx, Installation(settings, drive.available, has_web), servers, databases
    )
