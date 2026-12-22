"""Drive folders mounted on a knowledge base (spec 006, plan « Contrat API »; FR-10 to FR-14,
FR-24).

GET    /knowledge-bases/{kb_id}/drive-mounts -> `DriveMountList` (`kb:read`)
POST   /knowledge-bases/{kb_id}/drive-mounts -> 201 `DriveMount` (`kb:write`); 409
                  `drive_not_connected`, `drive_reconnect_required`, `drive_mount_overlap`,
                  `drive_mount_limit`; 404 `drive_folder_not_found`; 422 `drive_root_not_allowed`;
                  503 `drive_unavailable`, `drive_unreachable`
DELETE /knowledge-bases/{kb_id}/drive-mounts/{mount_id} -> 204 (`kb:write`); 404
                  `drive_mount_not_found`
POST   /knowledge-bases/{kb_id}/drive-mounts/{mount_id}/sync -> 202 `DriveSyncRequest`
                  (`kb:write`); 409 `drive_mount_suspended` (`reason`), 429 `drive_sync_too_soon`
                  (`retry_after_seconds`), 404 `drive_mount_not_found`
POST   /knowledge-bases/{kb_id}/drive-mounts/{mount_id}/takeover -> `DriveMount` (`kb:write`); 409
                  `drive_mount_not_suspended`, `drive_not_connected`, `drive_reconnect_required`;
                  404 `drive_mount_not_found`, `drive_folder_not_found`; 503 as for mounting
GET    /knowledge-bases/{kb_id}/drive-mounts/{mount_id}/files -> `DriveFilePage`, the files that I
                  may open in Drive now (`kb:read`); 404 `drive_mount_not_found`

« administer » never opens these routes: managing a base gives neither the right to mount a
folder nor the right to read (FR-16). To mount and to take over, Drive is read with the token of
the person who asks, after the request's transaction is committed and released; the service then
writes in a transaction of its own, which checks everything again.
"""

from typing import Annotated, Final
from uuid import UUID

from fastapi import APIRouter, Query, Request

from app.api.dependencies import ClockDep, DriveDep, FileAccessDep, SettingsDep
from app.core.authz import KbContext, require_kb
from app.db.context import RequestDbDep
from app.schemas.drive import (
    DriveFilePage,
    DriveMount,
    DriveMountList,
    DriveMountRequest,
    DriveSyncRequest,
)
from app.services import drive_connections, drive_mounts

router = APIRouter(prefix="/knowledge-bases", tags=["drive"])

MAX_OFFSET: Final = 1_000_000  # beyond any mount, within a PostgreSQL integer


@router.get("/{kb_id}/drive-mounts", name="list_drive_mounts", response_model=DriveMountList)
async def list_drive_mounts(
    ctx: Annotated[KbContext, require_kb("kb:read")],
    db: RequestDbDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> DriveMountList:
    return await drive_mounts.list_mounts(db, ctx, settings, now=clock.now())


@router.post(
    "/{kb_id}/drive-mounts",
    name="create_drive_mount",
    response_model=DriveMount,
    status_code=201,
)
async def create_drive_mount(
    request: Request,
    body: DriveMountRequest,
    ctx: Annotated[KbContext, require_kb("kb:write")],
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> DriveMount:
    drive.require_available()
    connection = await drive_connections.read_mine(db)
    await db.release()
    folder = await drive.answer(
        ctx.org.principal,
        connection,
        lambda client: drive_mounts.read_folder_to_mount(
            client, body.folder_id, max_depth=settings.drive_max_folder_depth
        ),
    )
    return await drive_mounts.create(
        folder, ctx, engine=request.app.state.engine, settings=settings, clock=clock
    )


@router.delete("/{kb_id}/drive-mounts/{mount_id}", name="delete_drive_mount", status_code=204)
async def delete_drive_mount(
    mount_id: UUID,
    ctx: Annotated[KbContext, require_kb("kb:write")],
    db: RequestDbDep,
    clock: ClockDep,
) -> None:
    """FR-14: its documents are deleted for good; nothing changes in Drive."""
    await drive_mounts.unmount(db, ctx, mount_id, now=clock.now())


@router.post(
    "/{kb_id}/drive-mounts/{mount_id}/sync",
    name="sync_drive_mount",
    response_model=DriveSyncRequest,
    status_code=202,
)
async def sync_drive_mount(
    mount_id: UUID,
    ctx: Annotated[KbContext, require_kb("kb:write")],
    db: RequestDbDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> DriveSyncRequest:
    """FR-26: the worker synchronizes; nothing is asked of Google here."""
    status = await drive_mounts.request_sync(db, ctx, mount_id, settings, now=clock.now())
    return DriveSyncRequest(status=status)


@router.post(
    "/{kb_id}/drive-mounts/{mount_id}/takeover",
    name="take_over_drive_mount",
    response_model=DriveMount,
)
async def take_over_drive_mount(
    request: Request,
    mount_id: UUID,
    ctx: Annotated[KbContext, require_kb("kb:write")],
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> DriveMount:
    """FR-17: I become the holder of a suspended mount whose folder I can open."""
    drive.require_available()
    folder_id = await drive_mounts.suspended_folder(db, ctx, mount_id)
    connection = await drive_connections.read_mine(db)
    await db.release()
    await drive.answer(
        ctx.org.principal,
        connection,
        lambda client: drive_connections.open_folder(client, folder_id),
    )
    return await drive_mounts.take_over(
        ctx, mount_id, engine=request.app.state.engine, settings=settings, clock=clock
    )


@router.get(
    "/{kb_id}/drive-mounts/{mount_id}/files",
    name="list_drive_files",
    response_model=DriveFilePage,
)
async def list_drive_files(
    mount_id: UUID,
    ctx: Annotated[KbContext, require_kb("kb:read")],
    db: RequestDbDep,
    files: FileAccessDep,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
    limit: Annotated[
        int, Query(ge=1, le=drive_mounts.DRIVE_FILE_PAGE)
    ] = drive_mounts.DRIVE_FILE_PAGE,
) -> DriveFilePage:
    """FR-61: nothing is said of the files I cannot open."""
    await drive_mounts.require_mount(db, ctx, mount_id)
    await db.release()
    return await drive_mounts.list_files(ctx, mount_id, files, offset=offset, limit=limit)
