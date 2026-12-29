"""Private attachments of an existing conversation."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Request

from app.api.dependencies import CatalogDep, ClockDep, SettingsDep, StoreDep
from app.core.authz import OrgContext, require
from app.db.context import RequestDbDep
from app.schemas.attachments import AttachmentAdded
from app.services import attachments

router = APIRouter(prefix="/conversations", tags=["attachments"])


@router.post("/{conversation_id}/attachments", response_model=AttachmentAdded, status_code=201)
async def upload_attachment(
    conversation_id: UUID,
    request: Request,
    ctx: Annotated[OrgContext, require("attachments:add")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    catalog: CatalogDep,
) -> AttachmentAdded:
    upload = attachments.read_headers(request.headers, settings)
    registry = request.app.state.registry
    await attachments.existing_model(
        db,
        ctx,
        conversation_id,
        upload.level,
        settings,
        catalog,
        registry,
        clock.now(),
    )
    await attachments.check_room(db, conversation_id, upload.file.size, settings)
    await db.release()
    staged = await attachments.receive_checked(request.stream(), upload, store, settings)
    return await attachments.add_existing(
        staged,
        upload,
        ctx,
        conversation_id,
        engine=request.app.state.engine,
        store=store,
        settings=settings,
        clock=clock,
        catalog=catalog,
        registry=registry,
    )
