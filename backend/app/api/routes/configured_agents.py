"""Configured agents of the active organization (spec 009, plan « Contrat API »).

GET    /configured-agents             -> the agents I may run (`configured_agents:use`)
POST   /configured-agents             -> create one, private; I own it (`configured_agents:create`)
GET    /configured-agents/administration -> every agent, metadata only
                                         (`configured_agents:administer`)
GET    /configured-agents/{agent_id}  -> its configuration (`agent:manage`: its owner)
PATCH  /configured-agents/{agent_id}  -> change it, share it with the organization (`agent:manage`)
POST   /configured-agents/{agent_id}/shares            -> share it by address (`agent:manage`)
DELETE /configured-agents/{agent_id}/shares/{user_id}  -> take that share back (`agent:manage`)
DELETE /configured-agents/{agent_id}  -> delete it (`agent:delete`: its owner, or administer)
PUT    /configured-agents/{agent_id}/owner  -> designate its owner (`agent:assign_owner`)

Every route of one agent goes through `authz.require_agent`, the single gate: an agent of another
organization, or not shared with the user, answers as an agent that does not exist (FR-9). The
routes that run an agent are in `routes/agents.py`, the only caller of `decide`. The fixed path
`/administration` is declared BEFORE `/{agent_id}`, which would otherwise capture it (422).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Response

from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.core.authz import AgentContext, OrgContext, require, require_agent
from app.db.context import RequestDbDep
from app.schemas.configured_agents import (
    ConfiguredAgentAdminItem,
    ConfiguredAgentCreate,
    ConfiguredAgentDetail,
    ConfiguredAgentOwnerUpdate,
    ConfiguredAgentShare,
    ConfiguredAgentShareAdd,
    ConfiguredAgentSummary,
    ConfiguredAgentUpdate,
)
from app.services import configured_agents

router = APIRouter(prefix="/configured-agents", tags=["configured-agents"])


@router.get("", name="list_configured_agents", response_model=list[ConfiguredAgentSummary])
async def list_configured_agents(
    ctx: Annotated[OrgContext, require("configured_agents:use")], db: RequestDbDep
) -> list[ConfiguredAgentSummary]:
    return await configured_agents.list_mine(db, ctx)


@router.post(
    "", name="create_configured_agent", response_model=ConfiguredAgentDetail, status_code=201
)
async def create_configured_agent(
    body: ConfiguredAgentCreate,
    ctx: Annotated[OrgContext, require("configured_agents:create")],
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> ConfiguredAgentDetail:
    return await configured_agents.create(
        db, ctx, body, catalog=catalog, settings=settings, now=clock.now()
    )


# Declared BEFORE `/{agent_id}` (plan « Contrat API »).
@router.get(
    "/administration",
    name="list_configured_agents_for_administration",
    response_model=list[ConfiguredAgentAdminItem],
)
async def list_configured_agents_for_administration(
    ctx: Annotated[OrgContext, require("configured_agents:administer")], db: RequestDbDep
) -> list[ConfiguredAgentAdminItem]:
    return await configured_agents.admin_list(db, ctx.organization_id)


@router.get("/{agent_id}", name="get_configured_agent", response_model=ConfiguredAgentDetail)
async def get_configured_agent(
    ctx: Annotated[AgentContext, require_agent("agent:manage")], db: RequestDbDep
) -> ConfiguredAgentDetail:
    return await configured_agents.get(db, ctx.org, ctx.agent_id)


@router.patch("/{agent_id}", name="update_configured_agent", response_model=ConfiguredAgentDetail)
async def update_configured_agent(
    body: ConfiguredAgentUpdate,
    ctx: Annotated[AgentContext, require_agent("agent:manage")],
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> ConfiguredAgentDetail:
    return await configured_agents.change(
        db, ctx, body, catalog=catalog, settings=settings, now=clock.now()
    )


@router.delete(
    "/{agent_id}", name="delete_configured_agent", status_code=204, response_class=Response
)
async def delete_configured_agent(
    ctx: Annotated[AgentContext, require_agent("agent:delete")], db: RequestDbDep, clock: ClockDep
) -> Response:
    await configured_agents.delete_agent(db, ctx, now=clock.now())
    return Response(status_code=204)


@router.put(
    "/{agent_id}/owner",
    name="assign_configured_agent_owner",
    response_model=ConfiguredAgentAdminItem,
)
async def assign_configured_agent_owner(
    body: ConfiguredAgentOwnerUpdate,
    ctx: Annotated[AgentContext, require_agent("agent:assign_owner")],
    db: RequestDbDep,
    clock: ClockDep,
) -> ConfiguredAgentAdminItem:
    return await configured_agents.assign_owner(db, ctx, user_id=body.user_id, now=clock.now())


@router.post(
    "/{agent_id}/shares",
    name="share_configured_agent",
    response_model=ConfiguredAgentShare,
    status_code=201,
)
async def share_configured_agent(
    body: ConfiguredAgentShareAdd,
    ctx: Annotated[AgentContext, require_agent("agent:manage")],
    db: RequestDbDep,
    clock: ClockDep,
) -> ConfiguredAgentShare:
    return await configured_agents.share(db, ctx, email=body.email, now=clock.now())


@router.delete(
    "/{agent_id}/shares/{user_id}",
    name="unshare_configured_agent",
    status_code=204,
    response_class=Response,
)
async def unshare_configured_agent(
    user_id: UUID,
    ctx: Annotated[AgentContext, require_agent("agent:manage")],
    db: RequestDbDep,
    clock: ClockDep,
) -> Response:
    await configured_agents.unshare(db, ctx, user_id=user_id, now=clock.now())
    return Response(status_code=204)
