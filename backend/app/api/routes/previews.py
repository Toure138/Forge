"""The previews of the documents (spec 028, plan « Contrat API »; ADR-0023).

GET /previews/{preview_id}   -> one image/jpeg, made by Forge from a page of a document

The only address of an image. Its door is the one of the citations (`configured_agents:use`, the
four roles: a former Member keeps the files that they attached), then the rights of the original are
read for this person, at each request (`preview_serving`).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Response

from app.api.dependencies import ClockDep, SettingsDep
from app.core.authz import OrgContext, require
from app.db.context import RequestDbDep
from app.services import preview_serving

router = APIRouter(prefix="/previews", tags=["previews"])


@router.get(
    "/{preview_id}",
    name="get_preview",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
)
async def get_preview(
    preview_id: UUID,
    ctx: Annotated[OrgContext, require("configured_agents:use")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
) -> Response:
    return await preview_serving.serve(
        db,
        ctx,
        preview_id,
        now=clock.now(),
        retention_days=settings.conversation_retention_days,
    )
