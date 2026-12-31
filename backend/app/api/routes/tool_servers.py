"""Organization MCP administration routes (spec 024 P12)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.authz import OrgContext, require
from app.core.errors import ApiError
from app.db.context import RequestDbDep
from app.schemas.registry import RegistryServers
from app.schemas.tool_servers import (
    ToolServerAdmin,
    ToolServerChoices,
    ToolServerInput,
    ToolServersAdmin,
    ToolServerSecret,
    ToolServerUpdate,
    ToolSetting,
)
from app.services import registry
from app.services.tool_servers import ToolServers

router = APIRouter(tags=["tool-servers"])
AdminContext = Annotated[OrgContext, require("tool_servers:manage")]


def _service(request: Request) -> ToolServers:
    service: ToolServers = request.app.state.tool_servers
    return service


ToolServersDep = Annotated[ToolServers, Depends(_service)]


@router.get("/tool-servers/manage", response_model=ToolServersAdmin)
async def list_tool_servers_admin(
    _: AdminContext, db: RequestDbDep, service: ToolServersDep
) -> ToolServersAdmin:
    return await service.list_admin(db)


@router.get("/tool-servers/registry", response_model=RegistryServers)
async def search_registry(
    _: AdminContext,
    db: RequestDbDep,
    service: ToolServersDep,
    q: Annotated[str, Query(max_length=100)] = "",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
) -> RegistryServers:
    """The local copy of the official registry (spec 054): nothing leaves Forge."""
    return await registry.search(db, service.settings, q, page, service.clock.now())


@router.post("/tool-servers/registry/update", status_code=202, response_model=RegistryServers)
async def update_registry(
    _: AdminContext, db: RequestDbDep, service: ToolServersDep
) -> RegistryServers:
    if not service.settings.mcp_registry_enabled:
        raise ApiError(409, "registry_disabled", "The registry is not used here.")
    now = service.clock.now()
    await registry.ask_update(db, now)
    return await registry.search(db, service.settings, "", 1, now)


@router.post("/tool-servers", status_code=201, response_model=ToolServerAdmin)
async def create_tool_server(
    body: ToolServerInput, ctx: AdminContext, db: RequestDbDep, service: ToolServersDep
) -> ToolServerAdmin:
    return await service.create(db, ctx, body)


@router.patch("/tool-servers/{server_id}", response_model=ToolServerAdmin)
async def update_tool_server(
    server_id: UUID,
    body: ToolServerUpdate,
    ctx: AdminContext,
    db: RequestDbDep,
    service: ToolServersDep,
) -> ToolServerAdmin:
    return await service.update(db, ctx, server_id, body)


@router.delete("/tool-servers/{server_id}", status_code=204)
async def delete_tool_server(
    server_id: UUID, _: AdminContext, db: RequestDbDep, service: ToolServersDep
) -> Response:
    await service.delete(db, server_id)
    return Response(status_code=204)


@router.put("/tool-servers/{server_id}/secret", status_code=204)
async def replace_tool_server_secret(
    server_id: UUID,
    body: ToolServerSecret,
    _: AdminContext,
    db: RequestDbDep,
    service: ToolServersDep,
) -> Response:
    await service.replace_secret(db, server_id, body.secret)
    return Response(status_code=204)


@router.delete("/tool-servers/{server_id}/secret", status_code=204)
async def clear_tool_server_secret(
    server_id: UUID, _: AdminContext, db: RequestDbDep, service: ToolServersDep
) -> Response:
    await service.clear_secret(db, server_id)
    return Response(status_code=204)


@router.post("/tool-servers/{server_id}/refresh", response_model=ToolServerAdmin)
async def refresh_tool_server(
    server_id: UUID, ctx: AdminContext, db: RequestDbDep, service: ToolServersDep
) -> ToolServerAdmin:
    return await service.refresh(db, ctx, server_id)


@router.put("/tool-servers/{server_id}/tools/{tool_name}", response_model=ToolServerAdmin)
async def set_tool_server_tool(
    server_id: UUID,
    tool_name: str,
    body: ToolSetting,
    _: AdminContext,
    db: RequestDbDep,
    service: ToolServersDep,
) -> ToolServerAdmin:
    return await service.set_tool(db, server_id, tool_name, body)


@router.get("/tool-servers", response_model=ToolServerChoices)
async def list_tool_server_choices(
    _: Annotated[OrgContext, require("agents:use")], db: RequestDbDep, service: ToolServersDep
) -> ToolServerChoices:
    return await service.list_choices(db)
