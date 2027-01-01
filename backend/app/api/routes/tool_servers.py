"""Organization MCP administration routes (spec 024 P12), and the connection of each person to a
server with their own account (spec 056, P5).

POST   /tool-servers/{id}/authorizations -> 204 + cookie `forge_tool_auth`
GET    /tool-servers/authorize           -> 302 to the publisher
GET    /tool-servers/callback            -> 302 to the interface, `?tool_server=<result>`
DELETE /tool-servers/{id}/connection     -> 204

As for Drive, the interface first POSTs (CSRF), then opens the fixed address, which redirects. The
two addresses of the browser belong to the person: none reads `X-Organization-Id`.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse

from app.api.dependencies import SettingsDep
from app.auth.people import SessionPrincipal
from app.core.authz import OrgContext, require, require_authenticated
from app.core.config import Settings
from app.core.errors import ApiError
from app.db.context import RequestDbDep, organization_transaction
from app.registry.client import real_transport
from app.registry.discovery import Discovery
from app.registry.reading import RegistryError
from app.schemas.registry import DiscoveredServers, DiscoverySearch, RegistryServers
from app.schemas.tool_servers import (
    ToolConnectionResult,
    ToolServerAdmin,
    ToolServerChoices,
    ToolServerInput,
    ToolServersAdmin,
    ToolServerSecret,
    ToolServerUpdate,
    ToolSetting,
)
from app.services import registry
from app.services.tool_connections import AUTHORIZATION_TTL
from app.services.tool_servers import ToolServers

router = APIRouter(tags=["tool-servers"])
AdminContext = Annotated[OrgContext, require("tool_servers:manage")]


def _service(request: Request) -> ToolServers:
    service: ToolServers = request.app.state.tool_servers
    return service


ToolServersDep = Annotated[ToolServers, Depends(_service)]
Person = Annotated[SessionPrincipal, require_authenticated("tools:manage_own")]
AUTH_COOKIE = "forge_tool_auth"
AUTH_COOKIE_PATH = "/api/tool-servers"


def _to_application(settings: Settings, result: ToolConnectionResult) -> RedirectResponse:
    """Back to the interface, with a result of the closed list and nothing of the publisher."""
    base = (settings.app_base_url or "").rstrip("/")
    return RedirectResponse(f"{base}/?tool_server={result}", status_code=302)


@router.get("/tool-servers/authorize", response_class=RedirectResponse, status_code=302)
async def authorize_tool_server(
    request: Request, principal: Person, service: ToolServersDep, settings: SettingsDep
) -> RedirectResponse:
    """Send the browser that started to the page of the publisher."""
    url = await service.connections.consent(principal, request.cookies.get(AUTH_COOKIE))
    if url is None:
        return _to_application(settings, "expired")
    return RedirectResponse(url, status_code=302)


@router.get("/tool-servers/callback", response_class=RedirectResponse, status_code=302)
async def tool_server_callback(
    request: Request,
    principal: Person,
    service: ToolServersDep,
    settings: SettingsDep,
    code: str | None = None,
    state: str | None = None,
    iss: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    result = await service.connections.complete(
        principal,
        request.cookies.get(AUTH_COOKIE),
        code=code,
        state=state,
        issuer=iss,
        error=error,
    )
    response = _to_application(settings, result)
    response.delete_cookie(
        AUTH_COOKIE,
        path=AUTH_COOKIE_PATH,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return response


@router.post("/tool-servers/{server_id}/authorizations", status_code=204)
async def start_tool_server_authorization(
    server_id: UUID,
    principal: Person,
    _: Annotated[OrgContext, require("agents:use")],
    db: RequestDbDep,
    service: ToolServersDep,
    settings: SettingsDep,
) -> Response:
    token = await service.start_connection(db, principal, server_id)
    response = Response(status_code=204)
    response.set_cookie(
        AUTH_COOKIE,
        token,
        max_age=int(AUTHORIZATION_TTL.total_seconds()),
        path=AUTH_COOKIE_PATH,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return response


@router.delete("/tool-servers/{server_id}/connection", status_code=204)
async def remove_tool_server_connection(
    server_id: UUID,
    _: Annotated[OrgContext, require("agents:use")],
    db: RequestDbDep,
    service: ToolServersDep,
) -> Response:
    await service.disconnect(db, server_id)
    return Response(status_code=204)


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


@router.post("/tool-servers/discovery", response_model=DiscoveredServers)
async def discover_tool_servers(
    body: DiscoverySearch,
    ctx: AdminContext,
    db: RequestDbDep,
    service: ToolServersDep,
) -> DiscoveredServers:
    """The words go to Hugging Face, and nothing else (spec 062). A POST: they are in no address,
    so in no access log. Nothing is kept."""
    if not service.settings.mcp_discovery_enabled:
        raise ApiError(409, "discovery_disabled", "This search is not used here.")
    await db.release()  # the answer may take a while
    discovery = Discovery(
        resolver=service.resolver, transport=service.transport_factory or real_transport
    )
    try:
        found = await discovery.search(body.words)
    except RegistryError:
        raise ApiError(503, "discovery_unavailable", "The search is not available.") from None
    async with organization_transaction(service.engine, ctx.principal, ctx.organization_id) as tx:
        return await registry.found_online(tx, service.settings, found, service.clock.now())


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
