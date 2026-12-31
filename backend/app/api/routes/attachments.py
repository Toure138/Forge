"""Private attachments of a conversation (spec 017, plan « Contrat API »).

POST /conversations/{conversation_id}/attachments        -> a file for an existing conversation
POST /agents/rag/attachments                             -> a file that starts one with `rag`
POST /configured-agents/{agent_id}/attachments           -> the same with a configured agent
POST (each of the three)/public                          -> a public file, by its identifiers
POST (each of the three)/data                            -> rows of a database of the organization
GET  /conversations/{conversation_id}/attachments        -> its files and the person's volume
GET  /conversations/{conversation_id}/attachments/{attachment_id}/original -> the file, a download
DELETE /conversations/{conversation_id}/attachments/{attachment_id}        -> deleted for good

The last three need `conversations:manage_own`, like the conversation itself: its author keeps
their files once a Guest (FR-26).

One file per request, its raw body, like an upload to a base (spec 004). Each upload needs
`attachments:add` (never a Guest), then the agent. The order: permission -> headers -> conversation,
agent, bases and model -> room -> the connection released, the body received and checked -> ONE
transaction that checks it all again and adds the file (`attachments.add`). A refused file leaves
nothing, no conversation either, and is never written to a log.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime
from functools import partial
from typing import Annotated
from uuid import UUID

import anyio
from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import FileResponse

from app.api import attachment_targets
from app.api.dependencies import ClockDep, SettingsDep, StoreDep
from app.core.authz import AgentContext, OrgContext, require, require_agent
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.db.context import RequestDb, RequestDbDep
from app.ingestion.reader import ReadError
from app.public_data.client import PublicData
from app.schemas.attachments import AttachmentAdded, AttachmentLevel, AttachmentList
from app.schemas.data_sources import DataChoice
from app.schemas.models import ModelId
from app.schemas.public_data import PublicFileChoice
from app.services import attachments, documents, public_data
from app.services.attachments import Target
from app.services.data_sources import DataSourceService
from app.services.file_checks import FileCheckError, media_type_for
from app.services.immediate_reading import ImmediateReading, ReadNow
from app.services.storage import OriginalStore

router = APIRouter(tags=["attachments"])

MayAttach = Annotated[OrgContext, require("attachments:add")]
Mine = Annotated[OrgContext, require("conversations:manage_own")]
RequestedModel = Annotated[ModelId | None, Query()]


async def _receive(
    request: Request,
    ctx: OrgContext,
    db: RequestDb,
    clock: Clock,
    settings: Settings,
    store: OriginalStore,
    find: Callable[[RequestDb, AttachmentLevel], Awaitable[Target]],
) -> AttachmentAdded:
    begun = clock.now()
    try:
        upload = attachments.read_headers(request.headers, settings)
        target = await find(db, upload.level)
        await attachments.check_room(db, target.conversation_id, upload.file.size, settings)
        await db.release()  # nothing is held while the body arrives

        async def again(tx: RequestDb) -> Target:
            return await find(tx, upload.level)

        staged = await attachments.receive_checked(request.stream(), upload, store, settings)
        read = await _read_now(request, staged, upload)
        added = await attachments.add(
            staged,
            upload,
            ctx,
            again,
            engine=request.app.state.engine,
            store=store,
            settings=settings,
            clock=clock,
            read=read,
        )
    except ApiError as refused:
        attachments.log_event("attachment_refused", ctx, code=refused.code)
        raise
    return _attached(begun, ctx, clock, added)


async def _read_now(
    request: Request, staged: documents.Staged, upload: attachments.AttachmentUpload
) -> ReadNow | None:
    """What an immediate file says (spec 047), read with no connection held; None: it is indexed. A
    file that is not read leaves nothing."""
    if upload.reading == "indexed":
        return None
    reading: ImmediateReading = request.app.state.immediate_reading
    try:
        return await reading.read(staged.path, upload.file.media_type)
    except BaseException as error:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(partial(staged.path.unlink, missing_ok=True))
        if isinstance(error, ReadError):
            raise attachments.not_read(error) from None
        raise


@router.post(
    "/conversations/{conversation_id}/attachments",
    name="upload_attachment",
    response_model=AttachmentAdded,
    status_code=201,
)
async def upload_attachment(
    conversation_id: UUID,
    request: Request,
    ctx: MayAttach,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    model_id: RequestedModel = None,
) -> AttachmentAdded:
    async def find(tx: RequestDb, level: AttachmentLevel) -> Target:
        return await attachment_targets.existing(
            tx, ctx, clock, request, conversation_id, model_id, level
        )

    return await _receive(request, ctx, db, clock, settings, store, find)


@router.post(
    "/agents/rag/attachments",
    name="upload_first_attachment",
    response_model=AttachmentAdded,
    status_code=201,
)
async def upload_first_attachment(
    request: Request,
    ctx: MayAttach,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    knowledge_base_ids: Annotated[list[UUID] | None, Query()] = None,
    model_id: RequestedModel = None,
    forge: Annotated[bool, Query()] = False,
) -> AttachmentAdded:
    async def find(tx: RequestDb, level: AttachmentLevel) -> Target:
        return await attachment_targets.new_rag(
            tx, ctx, clock, request, knowledge_base_ids or [], model_id, level, forge=forge
        )

    return await _receive(request, ctx, db, clock, settings, store, find)


@router.post(
    "/configured-agents/{agent_id}/attachments",
    name="upload_first_agent_attachment",
    response_model=AttachmentAdded,
    status_code=201,
)
async def upload_first_agent_attachment(
    request: Request,
    ctx: MayAttach,
    agent: Annotated[AgentContext, require_agent("agent:run")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    model_id: RequestedModel = None,
) -> AttachmentAdded:
    async def find(tx: RequestDb, level: AttachmentLevel) -> Target:
        return await attachment_targets.new_configured(
            tx, ctx, clock, request, agent.agent_id, model_id, level
        )

    return await _receive(request, ctx, db, clock, settings, store, find)


def _attached(
    begun: datetime, ctx: OrgContext, clock: Clock, added: AttachmentAdded
) -> AttachmentAdded:
    attachments.log_event(
        "attachment_added",
        ctx,
        document_id=added.attachment.id,
        media_type=added.attachment.media_type,
        size_bytes=added.attachment.size_bytes,
        duration_ms=round((clock.now() - begun).total_seconds() * 1000),
    )
    return added


async def _take_public(
    choice: PublicFileChoice,
    request: Request,
    ctx: OrgContext,
    db: RequestDb,
    clock: Clock,
    settings: Settings,
    store: OriginalStore,
    find: Callable[[RequestDb, AttachmentLevel], Awaitable[Target]],
) -> AttachmentAdded:
    """A public file (spec 051, FR-7): Forge reads its sheet itself, takes it whole, then it is a
    file like any other, read at once and forgotten at its end. Nothing comes from the interface
    but two identifiers."""
    public_data.require_enabled(ctx, settings)
    source: PublicData = request.app.state.public_data
    begun = clock.now()
    try:
        target = await find(db, "standard")
        await attachments.check_room(db, target.conversation_id, 0, settings)
        await db.release()  # nothing is held while the service answers
        with public_data.refusals():
            about, files = await source.dataset(choice.dataset_id)
            file = next((one for one in files if one.id == choice.file_id), None)
            if file is None:
                raise public_data.file_not_found()
            name = public_data.file_name(file)
            if name is None:
                raise documents.check_error(FileCheckError("unsupported_format"))
            upload = attachments.AttachmentUpload(
                documents.Upload(name, media_type_for(name), settings.attachment_max_file_bytes),
                "standard",
                "immediate",
            )
            async with source.file(file.address) as chunks:
                staged = await attachments.receive_checked(
                    chunks, upload, store, settings, exact=False
                )
        read = await _read_now(request, staged, upload)

        async def again(tx: RequestDb) -> Target:
            return await find(tx, "standard")

        added = await attachments.add(
            staged,
            upload,
            ctx,
            again,
            engine=request.app.state.engine,
            store=store,
            settings=settings,
            clock=clock,
            read=read,
            origin=public_data.origin(about, clock.now()),
        )
    except ApiError as refused:
        attachments.log_event("attachment_refused", ctx, code=refused.code)
        raise
    return _attached(begun, ctx, clock, added)


async def _take_data(
    choice: DataChoice,
    request: Request,
    ctx: OrgContext,
    db: RequestDb,
    clock: Clock,
    settings: Settings,
    store: OriginalStore,
    find: Callable[[RequestDb, AttachmentLevel], Awaitable[Target]],
) -> AttachmentAdded:
    """Rows of a database of the organization (spec 052, FR-11), as an Excel file read at once and
    forgotten at its end. Its level is that of the database; its rights are read again in the
    transaction that adds it."""
    service: DataSourceService = request.app.state.data_sources
    begun = clock.now()
    try:
        chosen = await service.usable(db, ctx, choice.source_id, choice.table_id)
        target = await find(db, chosen.level)
        await attachments.check_room(db, target.conversation_id, 0, settings)
        await db.release()  # nothing is held while the database answers
        taken = await service.take(ctx, chosen, choice)
        upload = attachments.AttachmentUpload(
            documents.Upload(
                taken.file_name, media_type_for(taken.file_name), settings.attachment_max_file_bytes
            ),
            taken.level,
            "immediate",
        )

        async def content() -> AsyncIterator[bytes]:
            yield taken.content

        staged = await attachments.receive_checked(content(), upload, store, settings, exact=False)
        read = await _read_now(request, staged, upload)

        async def again(tx: RequestDb) -> Target:
            await service.attaching(tx, ctx, taken)
            return await find(tx, taken.level)

        added = await attachments.add(
            staged,
            upload,
            ctx,
            again,
            engine=request.app.state.engine,
            store=store,
            settings=settings,
            clock=clock,
            read=read,
            origin=taken.origin,
        )
    except ApiError as refused:
        attachments.log_event("attachment_refused", ctx, code=refused.code)
        raise
    return _attached(begun, ctx, clock, added)


@router.post(
    "/conversations/{conversation_id}/attachments/public",
    name="take_public_file",
    response_model=AttachmentAdded,
    status_code=201,
)
async def take_public_file(
    conversation_id: UUID,
    body: PublicFileChoice,
    request: Request,
    ctx: MayAttach,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    model_id: RequestedModel = None,
) -> AttachmentAdded:
    async def find(tx: RequestDb, level: AttachmentLevel) -> Target:
        return await attachment_targets.existing(
            tx, ctx, clock, request, conversation_id, model_id, level
        )

    return await _take_public(body, request, ctx, db, clock, settings, store, find)


@router.post(
    "/agents/rag/attachments/public",
    name="take_first_public_file",
    response_model=AttachmentAdded,
    status_code=201,
)
async def take_first_public_file(
    body: PublicFileChoice,
    request: Request,
    ctx: MayAttach,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    knowledge_base_ids: Annotated[list[UUID] | None, Query()] = None,
    model_id: RequestedModel = None,
    forge: Annotated[bool, Query()] = False,
) -> AttachmentAdded:
    async def find(tx: RequestDb, level: AttachmentLevel) -> Target:
        return await attachment_targets.new_rag(
            tx, ctx, clock, request, knowledge_base_ids or [], model_id, level, forge=forge
        )

    return await _take_public(body, request, ctx, db, clock, settings, store, find)


@router.post(
    "/configured-agents/{agent_id}/attachments/public",
    name="take_first_agent_public_file",
    response_model=AttachmentAdded,
    status_code=201,
)
async def take_first_agent_public_file(
    body: PublicFileChoice,
    request: Request,
    ctx: MayAttach,
    agent: Annotated[AgentContext, require_agent("agent:run")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    model_id: RequestedModel = None,
) -> AttachmentAdded:
    async def find(tx: RequestDb, level: AttachmentLevel) -> Target:
        return await attachment_targets.new_configured(
            tx, ctx, clock, request, agent.agent_id, model_id, level
        )

    return await _take_public(body, request, ctx, db, clock, settings, store, find)


@router.post(
    "/conversations/{conversation_id}/attachments/data",
    name="take_data",
    response_model=AttachmentAdded,
    status_code=201,
)
async def take_data(
    conversation_id: UUID,
    body: DataChoice,
    request: Request,
    ctx: MayAttach,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    model_id: RequestedModel = None,
) -> AttachmentAdded:
    async def find(tx: RequestDb, level: AttachmentLevel) -> Target:
        return await attachment_targets.existing(
            tx, ctx, clock, request, conversation_id, model_id, level
        )

    return await _take_data(body, request, ctx, db, clock, settings, store, find)


@router.post(
    "/agents/rag/attachments/data",
    name="take_first_data",
    response_model=AttachmentAdded,
    status_code=201,
)
async def take_first_data(
    body: DataChoice,
    request: Request,
    ctx: MayAttach,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    knowledge_base_ids: Annotated[list[UUID] | None, Query()] = None,
    model_id: RequestedModel = None,
    forge: Annotated[bool, Query()] = False,
) -> AttachmentAdded:
    async def find(tx: RequestDb, level: AttachmentLevel) -> Target:
        return await attachment_targets.new_rag(
            tx, ctx, clock, request, knowledge_base_ids or [], model_id, level, forge=forge
        )

    return await _take_data(body, request, ctx, db, clock, settings, store, find)


@router.post(
    "/configured-agents/{agent_id}/attachments/data",
    name="take_first_agent_data",
    response_model=AttachmentAdded,
    status_code=201,
)
async def take_first_agent_data(
    body: DataChoice,
    request: Request,
    ctx: MayAttach,
    agent: Annotated[AgentContext, require_agent("agent:run")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    model_id: RequestedModel = None,
) -> AttachmentAdded:
    async def find(tx: RequestDb, level: AttachmentLevel) -> Target:
        return await attachment_targets.new_configured(
            tx, ctx, clock, request, agent.agent_id, model_id, level
        )

    return await _take_data(body, request, ctx, db, clock, settings, store, find)


@router.get(
    "/conversations/{conversation_id}/attachments",
    name="list_attachments",
    response_model=AttachmentList,
)
async def list_attachments(
    conversation_id: UUID, ctx: Mine, db: RequestDbDep, clock: ClockDep, settings: SettingsDep
) -> AttachmentList:
    return await attachments.list_attachments(db, ctx, conversation_id, settings, now=clock.now())


@router.get(
    "/conversations/{conversation_id}/attachments/{attachment_id}/original",
    name="download_attachment",
    response_class=FileResponse,
)
async def download_attachment(
    conversation_id: UUID,
    attachment_id: UUID,
    ctx: Mine,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
) -> FileResponse:
    return await attachments.download(
        db, ctx, conversation_id, attachment_id, store, settings, now=clock.now()
    )


@router.delete(
    "/conversations/{conversation_id}/attachments/{attachment_id}",
    name="delete_attachment",
    status_code=204,
)
async def delete_attachment(
    conversation_id: UUID,
    attachment_id: UUID,
    ctx: Mine,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
) -> Response:
    await attachments.remove(
        db, ctx, conversation_id, attachment_id, store, settings, now=clock.now()
    )
    return Response(status_code=204)
