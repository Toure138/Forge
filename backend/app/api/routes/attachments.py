"""Private attachments of a conversation (spec 017, plan « Contrat API »).

POST /conversations/{conversation_id}/attachments        -> a file for an existing conversation
POST /agents/rag/attachments                             -> a file that starts one with `rag`
POST /configured-agents/{agent_id}/attachments           -> the same with a configured agent
POST (each of the three)/public                          -> a public file, by its identifiers
POST (each of the three)/data                            -> rows of a database of the organization
POST (each of the three)/drive                           -> a file of the person's own Drive
POST /conversations/{conversation_id}/attachments/{attachment_id}/refresh -> the source of one of
                                                            the last three, read again (spec 053)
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
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Annotated
from uuid import UUID

import anyio
from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import FileResponse

from app.api import attachment_targets
from app.api.dependencies import ClockDep, FileAccessDep, SettingsDep, StoreDep
from app.core.authz import AgentContext, OrgContext, require, require_agent
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.db.context import RequestDb, RequestDbDep, organization_transaction
from app.ingestion.reader import ReadError
from app.public_data.client import PublicData
from app.schemas.attachments import (
    AttachmentAdded,
    AttachmentLevel,
    AttachmentList,
    AttachmentRefreshed,
)
from app.schemas.data_sources import DataChoice, DataOrigin
from app.schemas.drive import DriveFileChoice, DriveOrigin
from app.schemas.models import ModelId
from app.schemas.origins import Origin
from app.schemas.public_data import PublicFileChoice
from app.services import (
    attachments,
    documents,
    drive_connections,
    drive_files,
    public_data,
    storage,
)
from app.services.attachments import Taken, Target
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
    request: Request,
    staged: documents.Staged,
    upload: attachments.AttachmentUpload,
    *,
    strip_annotations: bool = False,
) -> ReadNow | None:
    """What an immediate file says (spec 047), read with no connection held; None: it is indexed. A
    file that is not read leaves nothing."""
    if upload.reading == "indexed":
        return None
    reading: ImmediateReading = request.app.state.immediate_reading
    try:
        return await reading.read(
            staged.path, upload.file.media_type, strip_annotations=strip_annotations
        )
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


@dataclass(frozen=True)
class _Place:
    """Where a file that Forge takes itself goes. `old`: the file whose source is read again (spec
    053), which the new one replaces, unless nothing changed."""

    request: Request
    ctx: OrgContext
    db: RequestDb
    clock: Clock
    settings: Settings
    store: OriginalStore
    find: Callable[[RequestDb, AttachmentLevel], Awaitable[Target]]
    old: Taken | None = None

    async def open(self, level: AttachmentLevel) -> None:
        """What would refuse it, before anything is asked outside; the connection is released."""
        target = await self.find(self.db, level)
        if self.old is None:
            await attachments.check_room(self.db, target.conversation_id, 0, self.settings)
        await self.db.release()

    async def attach(
        self,
        chunks: AsyncIterator[bytes],
        name: str,
        level: AttachmentLevel,
        origin: Origin,
        *,
        before: Callable[[RequestDb], Awaitable[object]] | None = None,
        strip_annotations: bool = False,
    ) -> AttachmentAdded | None:
        """Read at once and forgotten at its end, like any file of the person. `before`: the rights
        at the source, once more, in the transaction that adds it. None: the source still says what
        `old` holds."""
        ctx, settings, store, old = self.ctx, self.settings, self.store, self.old
        upload = attachments.AttachmentUpload(
            documents.Upload(name, media_type_for(name), settings.attachment_max_file_bytes),
            level,
            "immediate",
        )
        staged = await attachments.receive_checked(chunks, upload, store, settings, exact=False)
        read = await _read_now(self.request, staged, upload, strip_annotations=strip_annotations)
        if strip_annotations:  # the file is no longer what was received
            staged = await documents.measured(staged)
        if (
            old is not None
            and (old.name, old.level) == (name, level)
            and await attachments.same_content(old, ctx, staged, store, settings)
        ):
            await anyio.to_thread.run_sync(partial(staged.path.unlink, missing_ok=True))
            return None

        async def again(tx: RequestDb) -> Target:
            if before is not None:
                await before(tx)
            target = await self.find(tx, level)
            if old is not None:
                await attachments.replacing(tx, ctx, old)
            return target

        added = await attachments.add(
            staged,
            upload,
            ctx,
            again,
            engine=self.request.app.state.engine,
            store=store,
            settings=settings,
            clock=self.clock,
            read=read,
            origin=origin,
        )
        if old is not None:
            await storage.delete_originals(store, ctx.organization_id, [old.id])
        return added


Taking = Callable[[_Place], Awaitable[tuple[AttachmentAdded | None, Origin]]]


async def _take(place: _Place, taking: Taking) -> tuple[AttachmentAdded | None, Origin]:
    begun = place.clock.now()
    try:
        added, origin = await taking(place)
    except ApiError as refused:
        attachments.log_event("attachment_refused", place.ctx, code=refused.code)
        raise
    if added is not None:
        _attached(begun, place.ctx, place.clock, added)
    return added, origin


async def _take_new(place: _Place, taking: Taking) -> AttachmentAdded:
    added, _ = await _take(place, taking)
    if added is None:
        raise RuntimeError("only a file read again may be left as it is")
    return added


def _public(choice: PublicFileChoice) -> Taking:
    """A public file (spec 051, FR-7): Forge reads its sheet itself, takes it whole, then it is a
    file like any other. Nothing comes from the interface but two identifiers."""

    async def taking(place: _Place) -> tuple[AttachmentAdded | None, Origin]:
        public_data.require_enabled(place.ctx, place.settings)
        source: PublicData = place.request.app.state.public_data
        await place.open("standard")
        with public_data.refusals():
            about, files = await source.dataset(choice.dataset_id)
            file = next((one for one in files if one.id == choice.file_id), None)
            if file is None:
                raise public_data.file_not_found()
            name = public_data.file_name(file)
            if name is None:
                raise documents.check_error(FileCheckError("unsupported_format"))
            origin = public_data.origin(about, choice, place.clock.now())
            async with source.file(file.address) as chunks:
                return await place.attach(chunks, name, "standard", origin), origin

    return taking


def _data(choice: DataChoice) -> Taking:
    """Rows of a database of the organization (spec 052, FR-11), as an Excel file. Its level is that
    of the database; its rights are read again in the transaction that adds it."""

    async def taking(place: _Place) -> tuple[AttachmentAdded | None, Origin]:
        service: DataSourceService = place.request.app.state.data_sources
        chosen = await service.usable(place.db, place.ctx, choice.source_id, choice.table_id)
        await place.open(chosen.level)
        taken = await service.take(place.ctx, chosen, choice)

        async def content() -> AsyncIterator[bytes]:
            yield taken.content

        added = await place.attach(
            content(),
            taken.file_name,
            taken.level,
            taken.origin,
            before=lambda tx: service.attaching(tx, place.ctx, taken),
        )
        return added, taken.origin

    return taking


def _drive(choice: DriveFileChoice) -> Taking:
    """A file of the person's own Drive (spec 053), read with their own token."""

    async def taking(place: _Place) -> tuple[AttachmentAdded | None, Origin]:
        ctx, drive = place.ctx, place.request.app.state.drive
        await attachment_targets.permitted(place.db, ctx, "drive:connect")
        drive.require_available()
        connection = await drive_connections.read_mine(place.db)
        await place.open(choice.level)
        taken = await drive_files.take(
            drive,
            ctx.principal,
            connection,
            choice.file_id,
            max_file_bytes=place.settings.attachment_max_file_bytes,
            now=place.clock.now(),
        )
        added = await place.attach(
            taken.chunks(),
            taken.file_name,
            choice.level,
            taken.origin,
            before=lambda tx: attachment_targets.permitted(tx, ctx, "drive:connect"),
            strip_annotations=taken.native,
        )
        return added, taken.origin

    return taking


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

    return await _take_new(_Place(request, ctx, db, clock, settings, store, find), _public(body))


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

    return await _take_new(_Place(request, ctx, db, clock, settings, store, find), _public(body))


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

    return await _take_new(_Place(request, ctx, db, clock, settings, store, find), _public(body))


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

    return await _take_new(_Place(request, ctx, db, clock, settings, store, find), _data(body))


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

    return await _take_new(_Place(request, ctx, db, clock, settings, store, find), _data(body))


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

    return await _take_new(_Place(request, ctx, db, clock, settings, store, find), _data(body))


@router.post(
    "/conversations/{conversation_id}/attachments/drive",
    name="take_drive_file",
    response_model=AttachmentAdded,
    status_code=201,
)
async def take_drive_file(
    conversation_id: UUID,
    body: DriveFileChoice,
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

    return await _take_new(_Place(request, ctx, db, clock, settings, store, find), _drive(body))


@router.post(
    "/agents/rag/attachments/drive",
    name="take_first_drive_file",
    response_model=AttachmentAdded,
    status_code=201,
)
async def take_first_drive_file(
    body: DriveFileChoice,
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

    return await _take_new(_Place(request, ctx, db, clock, settings, store, find), _drive(body))


@router.post(
    "/configured-agents/{agent_id}/attachments/drive",
    name="take_first_agent_drive_file",
    response_model=AttachmentAdded,
    status_code=201,
)
async def take_first_agent_drive_file(
    body: DriveFileChoice,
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

    return await _take_new(_Place(request, ctx, db, clock, settings, store, find), _drive(body))


@router.post(
    "/conversations/{conversation_id}/attachments/{attachment_id}/refresh",
    name="refresh_attachment",
    response_model=AttachmentRefreshed,
)
async def refresh_attachment(
    conversation_id: UUID,
    attachment_id: UUID,
    request: Request,
    ctx: MayAttach,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    files: FileAccessDep,
    model_id: RequestedModel = None,
) -> AttachmentRefreshed:
    """The source of a file that Forge took itself, read again with today's rights (spec 053, FR-9):
    the same request, never one from the interface. Whatever fails leaves the file as it is, but
    Drive's frank no, which removes it."""
    old = await attachments.taken(
        db, ctx, conversation_id, attachment_id, settings, now=clock.now()
    )

    async def find(tx: RequestDb, level: AttachmentLevel) -> Target:
        return await attachment_targets.existing(
            tx, ctx, clock, request, conversation_id, model_id, level
        )

    place = _Place(request, ctx, db, clock, settings, store, find, old)
    try:
        added, origin = await _take(place, _again(old))
    except ApiError as refused:
        if refused.code != "drive_file_not_found":
            raise
        await drive_files.remove(files, ctx, conversation_id, store, [old.id])
        raise drive_files.file_removed() from None
    if added is not None:
        return AttachmentRefreshed(changed=True, attachment=added.attachment)
    async with organization_transaction(files.engine, ctx.principal, ctx.organization_id) as tx:
        kept = await attachments.consulted(tx, ctx, old, origin, settings, now=clock.now())
    return AttachmentRefreshed(changed=False, attachment=kept)


def _again(old: Taken) -> Taking:
    origin = old.origin
    if isinstance(origin, DriveOrigin):
        return _drive(DriveFileChoice(file_id=origin.file_id, level=old.level))
    if isinstance(origin, DataOrigin):
        return _data(DataChoice(source_id=origin.source_id, **origin.request.model_dump()))
    if origin.dataset_id is None or origin.file_id is None:  # taken before this was kept
        raise attachments.not_refreshable()
    return _public(PublicFileChoice(dataset_id=origin.dataset_id, file_id=origin.file_id))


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
    files: FileAccessDep,
) -> FileResponse:
    await db.release()
    await drive_files.require_open(files, ctx, conversation_id, store)
    async with organization_transaction(files.engine, ctx.principal, ctx.organization_id) as tx:
        return await attachments.download(
            tx, ctx, conversation_id, attachment_id, store, settings, now=clock.now()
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
