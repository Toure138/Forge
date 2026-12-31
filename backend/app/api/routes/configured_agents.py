"""Configured agents of the active organization (spec 009, plan « Contrat API »).

GET    /configured-agents             -> the agents I may run (`configured_agents:use`)
POST   /configured-agents             -> create one, private; I own it (`configured_agents:create`)
GET    /configured-agents/administration -> every agent, metadata only
                                         (`configured_agents:administer`)
GET    /configured-agents/{agent_id}  -> its configuration (`agent:manage`: its owner)
PATCH  /configured-agents/{agent_id}  -> share it with the organization, or not (`agent:manage`)
PUT    /configured-agents/{agent_id}/draft    -> save its draft (spec 015, `agent:manage`)
DELETE /configured-agents/{agent_id}/draft    -> drop its draft (`agent:manage`)
DELETE /configured-agents/{agent_id}/draft/trial -> delete the trial of its draft (`agent:manage`)
POST   /configured-agents/{agent_id}/publish  -> its draft becomes the version of everyone
POST   /configured-agents/{agent_id}/duplicate -> a private copy, mine (`agent:manage`)
GET    /configured-agents/{agent_id}/versions -> the versions kept (`agent:manage`)
GET    /configured-agents/{agent_id}/versions/{number}  -> one, to read
DELETE /configured-agents/{agent_id}/versions/{number}  -> delete an old one
POST   /configured-agents/{agent_id}/versions/{number}/restore -> make it the draft
POST   /configured-agents/{agent_id}/shares            -> share it by address (`agent:manage`)
DELETE /configured-agents/{agent_id}/shares/{user_id}  -> take that share back (`agent:manage`)
DELETE /configured-agents/{agent_id}  -> delete it (`agent:delete`: its owner, or administer)
PUT    /configured-agents/{agent_id}/favorite  -> keep it at hand (`agent:run`), DELETE: no more
PUT    /configured-agents/{agent_id}/owner  -> designate its owner (`agent:assign_owner`)

Every route of one agent goes through `authz.require_agent`, the single gate: an agent of another
organization, or not shared with the user, answers as an agent that does not exist (FR-9). The
routes that run an agent are in `routes/agents.py`, the only caller of `decide`. The fixed path
`/administration` is declared BEFORE `/{agent_id}`, which would otherwise capture it (422).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Response

from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.core.authz import AgentContext, OrgContext, require, require_agent
from app.db.context import RequestDbDep
from app.schemas.configured_agents import (
    ConfiguredAgentAdminItem,
    ConfiguredAgentCreate,
    ConfiguredAgentDetail,
    ConfiguredAgentDraftSave,
    ConfiguredAgentDuplicate,
    ConfiguredAgentOwnerUpdate,
    ConfiguredAgentRestored,
    ConfiguredAgentShare,
    ConfiguredAgentShareAdd,
    ConfiguredAgentState,
    ConfiguredAgentSummary,
    ConfiguredAgentUpdate,
    ConfiguredAgentVersion,
    ConfiguredAgentVersionItem,
)
from app.services import agent_drafts, configured_agents

AgentManaged = Annotated[AgentContext, require_agent("agent:manage")]
AgentUsed = Annotated[AgentContext, require_agent("agent:run")]
# Above what a Postgres integer holds, no version can exist: refused before the database.
VersionNumber = Annotated[int, Path(ge=1, le=2_147_483_647)]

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
    clock: ClockDep,
) -> ConfiguredAgentDetail:
    return await configured_agents.share_with_organization(db, ctx, body, now=clock.now())


@router.put(
    "/{agent_id}/draft", name="save_configured_agent_draft", response_model=ConfiguredAgentDetail
)
async def save_configured_agent_draft(
    body: ConfiguredAgentDraftSave,
    ctx: AgentManaged,
    db: RequestDbDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> ConfiguredAgentDetail:
    return await agent_drafts.save(db, ctx, body, settings=settings, now=clock.now())


@router.delete(
    "/{agent_id}/draft",
    name="discard_configured_agent_draft",
    status_code=204,
    response_class=Response,
)
async def discard_configured_agent_draft(
    ctx: AgentManaged, db: RequestDbDep, clock: ClockDep
) -> Response:
    await agent_drafts.discard(db, ctx, now=clock.now())
    return Response(status_code=204)


@router.delete(
    "/{agent_id}/draft/trial",
    name="delete_configured_agent_trial",
    status_code=204,
    response_class=Response,
)
async def delete_configured_agent_trial(ctx: AgentManaged, db: RequestDbDep) -> Response:
    """« Recommencer l'essai » (spec 015, FR-13): deleted for good, if any."""
    await agent_drafts.delete_trial(db, ctx.org, ctx.agent_id)
    return Response(status_code=204)


@router.post(
    "/{agent_id}/publish", name="publish_configured_agent", response_model=ConfiguredAgentDetail
)
async def publish_configured_agent(
    body: ConfiguredAgentState,
    ctx: AgentManaged,
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> ConfiguredAgentDetail:
    return await agent_drafts.publish(
        db, ctx, body, catalog=catalog, settings=settings, now=clock.now()
    )


@router.post(
    "/{agent_id}/duplicate",
    name="duplicate_configured_agent",
    response_model=ConfiguredAgentDuplicate,
    status_code=201,
)
async def duplicate_configured_agent(
    ctx: AgentManaged,
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> ConfiguredAgentDuplicate:
    return await agent_drafts.duplicate(
        db, ctx, catalog=catalog, settings=settings, now=clock.now()
    )


@router.get(
    "/{agent_id}/versions",
    name="list_configured_agent_versions",
    response_model=list[ConfiguredAgentVersionItem],
)
async def list_configured_agent_versions(
    ctx: AgentManaged, db: RequestDbDep
) -> list[ConfiguredAgentVersionItem]:
    return await agent_drafts.versions(db, ctx)


@router.get(
    "/{agent_id}/versions/{number}",
    name="get_configured_agent_version",
    response_model=ConfiguredAgentVersion,
)
async def get_configured_agent_version(
    number: VersionNumber, ctx: AgentManaged, db: RequestDbDep
) -> ConfiguredAgentVersion:
    return await agent_drafts.version(db, ctx, number)


@router.delete(
    "/{agent_id}/versions/{number}",
    name="delete_configured_agent_version",
    status_code=204,
    response_class=Response,
)
async def delete_configured_agent_version(
    number: VersionNumber, ctx: AgentManaged, db: RequestDbDep, clock: ClockDep
) -> Response:
    await agent_drafts.delete_version(db, ctx, number, now=clock.now())
    return Response(status_code=204)


@router.post(
    "/{agent_id}/versions/{number}/restore",
    name="restore_configured_agent_version",
    response_model=ConfiguredAgentRestored,
)
async def restore_configured_agent_version(
    number: VersionNumber,
    body: ConfiguredAgentState,
    ctx: AgentManaged,
    db: RequestDbDep,
    clock: ClockDep,
) -> ConfiguredAgentRestored:
    return await agent_drafts.restore(db, ctx, number, body, now=clock.now())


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


# Spec 050 (FR-2): whoever may use an agent, a Guest included.
@router.put(
    "/{agent_id}/favorite", name="add_favorite_agent", status_code=204, response_class=Response
)
async def add_favorite_agent(ctx: AgentUsed, db: RequestDbDep, clock: ClockDep) -> Response:
    await configured_agents.set_favorite(db, ctx, wanted=True, now=clock.now())
    return Response(status_code=204)


@router.delete(
    "/{agent_id}/favorite", name="remove_favorite_agent", status_code=204, response_class=Response
)
async def remove_favorite_agent(ctx: AgentUsed, db: RequestDbDep, clock: ClockDep) -> Response:
    await configured_agents.set_favorite(db, ctx, wanted=False, now=clock.now())
    return Response(status_code=204)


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
