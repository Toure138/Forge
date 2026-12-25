"""The Drive folders mounted on a knowledge base (spec 006, plan « Branchements »; FR-10 to FR-14,
FR-24, FR-30).

Mounting, in two steps that never overlap:
1. `read_folder_to_mount` reads Drive with the token of the person who mounts, and only theirs:
   the folder (unknown, not accessible, in the trash, not a folder: one answer, FR-11), whether it
   is a root, and its ancestors. No database connection is held meanwhile.
2. `create` writes the mount in a short transaction of its own, which locks the base and checks
   again everything that may have changed while Google answered: the permission (`kb:write`), the
   connection, the overlap with the other mounts of the base (FR-13) and their number (FR-30).

The connection row is locked too (`FOR SHARE`), so that a disconnection happens entirely before
the mount (refused) or entirely after it (the disconnection then suspends it): never a mount
left active without a connection. Lock order: the base, then the connection or the mounts.

Every query filters the organization and the base, in addition to RLS (constitution X). A name
comes from Drive: untrusted data, cleaned before it is stored, never in a log nor an audit entry
(FR-56, FR-58).

Reading (FR-24): the status is computed, never stored. Unmounting (FR-14) deletes the row, and
with it, by cascade, its files, their documents, passages and jobs: nothing is asked of Google.

Taking over a suspended mount (FR-17) follows the two steps of mounting: the folder is opened with
the token of the person who takes over, then the mount changes hands in a transaction that checks
everything again. The new holder's changes journal is not the previous one's: the mount is
reconciled.
"""

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final, get_args
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import (
    ColumnElement,
    and_,
    any_,
    delete,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.authz import KbContext
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.drive.client import MY_DRIVE_ROOT, DriveClient, DriveError, is_drive_id, is_refusal
from app.ingestion.drive_schedule import next_sync_at
from app.schemas.drive import (
    DriveFile,
    DriveFilePage,
    DriveMount,
    DriveMountList,
    DriveMountsSummary,
    DriveMountStatus,
    DriveSyncRequestStatus,
)
from app.services import audit, drive_access, drive_connections, knowledge_bases, search

MOUNT_FOLDER_FIELDS: Final = "id,name,mimeType,trashed,driveId,parents"
ANCESTOR_FIELDS: Final = "id,parents"
FOLDER_NAME_MAX: Final = 255  # CHECK constraint of `drive_mounts.folder_name`


def drive_root_not_allowed() -> ApiError:
    """FR-33: the root of « My Drive » or of a shared drive."""
    return ApiError(422, "drive_root_not_allowed", "The root of a drive cannot be mounted.")


def drive_mount_overlap() -> ApiError:
    """FR-13: already mounted on this base, inside a folder that is, or around one."""
    return ApiError(
        409, "drive_mount_overlap", "This folder overlaps a folder already mounted on this base."
    )


def drive_mount_limit() -> ApiError:
    return ApiError(409, "drive_mount_limit", "This base cannot have more mounted folders.")


def drive_mount_not_found() -> ApiError:
    """Unknown, of another base, or of another organization: one answer (FR-37)."""
    return ApiError(404, "drive_mount_not_found", "Mounted folder not found.")


def drive_mount_suspended(reason: str) -> ApiError:
    return ApiError(409, "drive_mount_suspended", "This folder is suspended.", reason=reason)


def drive_mount_not_suspended() -> ApiError:
    return ApiError(409, "drive_mount_not_suspended", "This folder is not suspended.")


def drive_sync_too_soon(left: timedelta) -> ApiError:
    """FR-26. The seconds are rounded up: waiting them is always enough."""
    return ApiError(
        429,
        "drive_sync_too_soon",
        "A synchronization was requested a moment ago.",
        retry_after_seconds=-(-left // timedelta(seconds=1)),
    )


# --- what Drive says of the folder ---


@dataclass(frozen=True)
class FolderToMount:
    """A folder the person can open now: its shared drive, if any, and the ancestors they can
    see, nearest first."""

    folder_id: str
    name: str
    drive_id: str | None
    ancestor_ids: tuple[str, ...]


def clean_name(name: str, *, max_length: int) -> str:
    """A name of Drive as PostgreSQL accepts it: no NUL character nor lone surrogate, cut at
    `max_length` characters."""
    return name.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")[:max_length]


def _parent(file: dict[str, Any]) -> str | None:
    parents = file.get("parents")
    if isinstance(parents, list) and parents and is_drive_id(parents[0]):
        parent: str = parents[0]
        return parent
    return None


async def _ancestors(drive: DriveClient, folder: dict[str, Any], *, max_depth: int) -> list[str]:
    """The ancestors of `folder`, nearest first: at most `max_depth + 1` (a mount never follows a
    folder deeper than `max_depth`), up to the first one the person cannot open, included. A
    failure of Google is an error: an overlap is never assumed absent."""
    chain: list[str] = []
    current = folder
    for _ in range(max_depth + 1):
        parent = _parent(current)
        if parent is None or parent in chain:
            break
        chain.append(parent)
        try:
            current = await drive.get_file(parent, fields=ANCESTOR_FIELDS)
        except DriveError as error:
            if is_refusal(error):
                break
            raise
    return chain


async def read_folder_to_mount(
    drive: DriveClient, folder_id: str, *, max_depth: int
) -> FolderToMount:
    """The folder `folder_id` as Drive shows it to the person of `drive` (FR-10): otherwise
    `drive_folder_not_found` (FR-11), or `drive_root_not_allowed` (FR-33)."""
    folder = await drive_connections.open_folder(drive, folder_id, fields=MOUNT_FOLDER_FIELDS)
    name, drive_id = folder.get("name"), folder.get("driveId")
    if not isinstance(name, str) or not (drive_id is None or is_drive_id(drive_id)):
        raise DriveError("files.get", "unexpected", 200)
    root_id = drive_id  # the root of a shared drive has the identifier of the drive (U10)
    if root_id is None:
        root_id = (await drive.get_file(MY_DRIVE_ROOT, fields="id")).get("id")
        if not is_drive_id(root_id):
            raise DriveError("files.get", "unexpected", 200)
    if root_id == folder_id:
        raise drive_root_not_allowed()
    ancestors = await _ancestors(drive, folder, max_depth=max_depth)
    return FolderToMount(
        folder_id, clean_name(name, max_length=FOLDER_NAME_MAX), drive_id, tuple(ancestors)
    )


# --- mounting ---


def _in_base(ctx: KbContext) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    m = tables.drive_mounts
    return (
        m.c.organization_id == ctx.org.organization_id,
        m.c.knowledge_base_id == ctx.knowledge_base_id,
    )


async def _check_write_again(db: RequestDb, ctx: KbContext, *, now: datetime) -> None:
    """Under the lock of the base (a change of role or a removal takes it `FOR SHARE`: it is
    either visible here or waits), the permission and the connection are read again, after Google
    answered. A base deleted meanwhile answers as the gate does."""
    kb = tables.knowledge_bases
    await db.connection.execute(
        select(kb.c.id)
        .where(kb.c.organization_id == ctx.org.organization_id)
        .where(kb.c.id == ctx.knowledge_base_id)
        .with_for_update()
    )
    await knowledge_bases.authorize(
        db, ctx.org, ctx.knowledge_base_id, "kb:write", administer=False, now=now
    )
    drive_connections.check_usable(await drive_connections.read_mine(db, lock=True))


async def _overlaps(db: RequestDb, ctx: KbContext, folder: FolderToMount) -> bool:
    """FR-13: the folder or one of its ancestors is mounted on the base, or followed by one of its
    mounts (`drive_items`, for what the person cannot see above the folder); or the folder is
    an ancestor of a mounted one."""
    m, i = tables.drive_mounts, tables.drive_items
    place = (folder.folder_id, *folder.ancestor_ids)
    followed = exists().where(
        i.c.organization_id == m.c.organization_id,
        i.c.mount_id == m.c.id,
        i.c.kind == "folder",
        i.c.file_id.in_(place),
    )
    statement = (
        select(m.c.id)
        .where(*_in_base(ctx))
        .where(
            or_(
                m.c.folder_id.in_(place),
                literal(folder.folder_id) == any_(m.c.ancestor_ids),
                followed,
            )
        )
        .limit(1)
    )
    return (await db.connection.execute(statement)).one_or_none() is not None


async def create(
    folder: FolderToMount,
    ctx: KbContext,
    *,
    engine: AsyncEngine,
    settings: Settings,
    clock: Clock,
) -> DriveMount:
    """Step 2 of the module docstring: the mount, held by the current user, its first
    synchronization requested and the next one scheduled; `drive_mount.created`."""
    organization_id, user_id = ctx.org.organization_id, ctx.org.principal.user_id
    async with organization_transaction(engine, ctx.org.principal, organization_id) as db:
        now = clock.now()
        await _check_write_again(db, ctx, now=now)
        if await _overlaps(db, ctx, folder):
            raise drive_mount_overlap()
        m = tables.drive_mounts
        mounted = select(func.count()).select_from(m).where(*_in_base(ctx))
        if (
            await db.connection.execute(mounted)
        ).scalar_one() >= settings.drive_max_mounts_per_base:
            raise drive_mount_limit()
        mount_id = uuid4()
        await db.connection.execute(
            insert(m).values(
                id=mount_id,
                organization_id=organization_id,
                knowledge_base_id=ctx.knowledge_base_id,
                folder_id=folder.folder_id,
                drive_id=folder.drive_id,
                folder_name=folder.name,
                ancestor_ids=list(folder.ancestor_ids),
                holder_user_id=user_id,
                created_by=user_id,
                created_at=now,
                state="active",
                reconcile_pending=True,
                reconcile_generation=0,
                next_sync_at=next_sync_at(
                    now,
                    mount_id,
                    hour=settings.drive_sync_hour,
                    timezone=settings.drive_sync_timezone,
                    spread_minutes=settings.drive_sync_spread_minutes,
                ),
                sync_requested_at=now,
                delay_count=0,
            )
        )
        await audit.record(
            db,
            action="drive_mount.created",
            outcome="success",
            now=now,
            target_type="drive_mount",
            target_id=str(mount_id),
            details={
                "knowledge_base_id": str(ctx.knowledge_base_id),
                "folder_id": folder.folder_id,
                "holder_id": str(user_id),
            },
        )
        (created,) = await _read(db, ctx, settings, now=now, mount_id=mount_id)
        return created


# --- reading ---


@dataclass
class _Files:
    """The files of a mount, by state (FR-24). `replacing`: indexed, but Drive has another version,
    which is still to be read."""

    indexed: int = 0
    pending: int = 0
    error: int = 0
    replacing: int = 0
    ignored: dict[str, int] = field(default_factory=dict)


async def _files(
    db: RequestDb, organization_id: UUID, *of_mounts: ColumnElement[bool]
) -> dict[UUID, _Files]:
    """The counters of each mount of the organization that has files, among `of_mounts`."""
    m, i, d = tables.drive_mounts, tables.drive_items, tables.documents
    replacing = and_(
        d.c.status == "indexed", i.c.remote_version.is_distinct_from(i.c.indexed_version)
    ).label("replacing")
    statement = (
        select(i.c.mount_id, d.c.status, i.c.skip_reason, replacing, func.count().label("files"))
        .join(m, and_(m.c.organization_id == i.c.organization_id, m.c.id == i.c.mount_id))
        .outerjoin(d, and_(d.c.organization_id == i.c.organization_id, d.c.drive_item_id == i.c.id))
        .where(i.c.organization_id == organization_id, m.c.organization_id == organization_id)
        .where(*of_mounts)
        .where(i.c.kind == "file")
        .group_by(i.c.mount_id, d.c.status, i.c.skip_reason, replacing)
    )
    counted: defaultdict[UUID, _Files] = defaultdict(_Files)
    for row in (await db.connection.execute(statement)).all():
        files = counted[row.mount_id]
        if row.status == "indexed":
            files.indexed += row.files
            files.replacing += row.files if row.replacing else 0
        elif row.status == "error":
            files.error += row.files
        elif row.status is not None:
            files.pending += row.files
        elif row.skip_reason is not None:
            files.ignored[row.skip_reason] = files.ignored.get(row.skip_reason, 0) + row.files
    return counted


def _status(row: Any, files: _Files, *, now: datetime) -> DriveMountStatus:
    """Plan « Statut », in this order: a delay shows before what it holds back (FR-28, AC-26). The
    content still to be read is told from the documents and the versions of their files: the
    API cannot read the jobs (`forge_app` only adds some)."""
    if row.state == "suspended":
        return "suspended"
    if _leased(row, now=now):
        return "syncing"
    if row.delayed_until is not None and row.delayed_until > now:
        return "delayed"
    if row.sync_requested_at is not None or files.pending or files.replacing:
        return "syncing"
    return "up_to_date"


def _mount(row: Any, files: _Files, settings: Settings, *, now: datetime) -> DriveMount:
    status = _status(row, files, now=now)
    suspended = status == "suspended"
    zone = ZoneInfo(settings.drive_sync_timezone)
    return DriveMount.model_validate(
        {
            "id": row.id,
            "folder_name": row.folder_name,
            "holder": {"user_id": row.holder_user_id, "name": row.holder_name},
            "status": status,
            "suspension_reason": row.suspension_reason,
            "purge_on": row.purge_at.astimezone(zone).date() if suspended else None,
            "last_success_at": row.last_success_at,
            "retry_at": row.delayed_until if status == "delayed" else None,
            "limit_reached": row.limit_reached,
            "counts": {
                "indexed": files.indexed,
                "pending": files.pending,
                "error": files.error,
                "ignored": files.ignored,
            },
            "created_at": row.created_at,
        }
    )


async def _read(
    db: RequestDb,
    ctx: KbContext,
    settings: Settings,
    *,
    now: datetime,
    mount_id: UUID | None = None,
) -> Sequence[DriveMount]:
    """The mounts of the base (or the one of `mount_id`), oldest first, with the name of their
    holder (`users` is global: read through the mounts only)."""
    m, u = tables.drive_mounts, tables.users
    statement = (
        select(m, u.c.name.label("holder_name"))
        .join(u, u.c.id == m.c.holder_user_id)
        .where(*_in_base(ctx))
        .order_by(m.c.created_at, m.c.id)
    )
    if mount_id is not None:
        statement = statement.where(m.c.id == mount_id)
    rows = (await db.connection.execute(statement)).all()
    files = await _files(db, ctx.org.organization_id, *_in_base(ctx)) if rows else {}
    return [_mount(row, files.get(row.id, _Files()), settings, now=now) for row in rows]


async def list_mounts(
    db: RequestDb, ctx: KbContext, settings: Settings, *, now: datetime
) -> DriveMountList:
    """FR-24: the mounts of the base, for any of its members."""
    mounts = await _read(db, ctx, settings, now=now)
    return DriveMountList(mounts=list(mounts), max_mounts=settings.drive_max_mounts_per_base)


async def summaries(
    db: RequestDb, organization_id: UUID, *, now: datetime, knowledge_base_id: UUID | None = None
) -> defaultdict[UUID, DriveMountsSummary]:
    """FR-16: the mounts of every base of the organization (or of one), by base, for its
    administrators: how many, and in which state. No name is read."""
    m = tables.drive_mounts
    of_mounts = [m.c.organization_id == organization_id]
    if knowledge_base_id is not None:
        of_mounts.append(m.c.knowledge_base_id == knowledge_base_id)
    statement = select(
        m.c.id,
        m.c.knowledge_base_id,
        m.c.state,
        m.c.sync_lease_expires_at,
        m.c.delayed_until,
        m.c.sync_requested_at,
    ).where(*of_mounts)
    rows = (await db.connection.execute(statement)).all()
    files = await _files(db, organization_id, *of_mounts) if rows else {}
    statuses: defaultdict[UUID, Counter[DriveMountStatus]] = defaultdict(Counter)
    for row in rows:
        statuses[row.knowledge_base_id][_status(row, files.get(row.id, _Files()), now=now)] += 1
    summaries: defaultdict[UUID, DriveMountsSummary] = defaultdict(lambda: _summary(Counter()))
    summaries.update({kb_id: _summary(counted) for kb_id, counted in statuses.items()})
    return summaries


def _summary(counted: Counter[DriveMountStatus]) -> DriveMountsSummary:
    return DriveMountsSummary(
        count=counted.total(),
        statuses={status: counted[status] for status in get_args(DriveMountStatus)},
    )


# --- the files of a mount ---

DRIVE_FILE_PAGE: Final = 20  # P14: a page never needs more checks than a question (FR-41)


async def require_mount(db: RequestDb, ctx: KbContext, mount_id: UUID) -> None:
    """`drive_mount_not_found` unless the mount is one of the base."""
    statement = select(tables.drive_mounts.c.id).where(*_in_base(ctx))
    statement = statement.where(tables.drive_mounts.c.id == mount_id)
    if (await db.connection.execute(statement)).one_or_none() is None:
        raise drive_mount_not_found()


async def _file_rows(
    db: RequestDb,
    ctx: KbContext,
    mount_id: UUID,
    drive: search.DriveReader,
    *,
    offset: int,
    limit: int,
) -> Sequence[Any]:
    """The files of the mount, by path then name, that the rights copied from Drive do not rule
    out for the reader: with their document, or the reason why they are ignored."""
    m, i, d = tables.drive_mounts, tables.drive_items, tables.documents
    statement = (
        select(
            i.c.id,
            i.c.file_id,
            i.c.name,
            i.c.path,
            i.c.skip_reason,
            d.c.id.label("document_id"),
            d.c.status,
            d.c.error_reason,
        )
        .join(m, and_(m.c.organization_id == i.c.organization_id, m.c.id == i.c.mount_id))
        .outerjoin(d, and_(d.c.organization_id == i.c.organization_id, d.c.drive_item_id == i.c.id))
        .where(i.c.organization_id == ctx.org.organization_id, *_in_base(ctx))
        .where(i.c.mount_id == mount_id)
        .where(i.c.kind == "file")
        .where(or_(d.c.id.is_not(None), i.c.skip_reason.is_not(None)))
        .where(search.names_reader(drive))
        .order_by(i.c.path, i.c.name, i.c.id)
        .offset(offset)
        .limit(limit)
    )
    return (await db.connection.execute(statement)).all()


async def list_files(
    ctx: KbContext, mount_id: UUID, access: drive_access.FileAccess, *, offset: int, limit: int
) -> DriveFilePage:
    """FR-61: the files of a mount of the base (`require_mount`) that the current user may open in
    Drive now, ignored or in error included. A page is read under the filter of the copied rights,
    then each of its files is checked live; `next_offset` advances by the files read. Without a
    usable connection: nothing, and why. The caller holds no connection."""
    principal, organization_id = ctx.org.principal, ctx.org.organization_id
    reader = await access.reader(
        principal, organization_id, permitted="drive:connect" in ctx.org.permissions
    )
    if not isinstance(reader, drive_access.Reader):
        return DriveFilePage(
            files=[], next_offset=None, drive_notice=drive_access.notice_of(reader)
        )
    limit = min(limit, access.max_checks)
    async with organization_transaction(access.engine, principal, organization_id) as db:
        rows = await _file_rows(db, ctx, mount_id, reader.drive, offset=offset, limit=limit + 1)
    page = rows[:limit]
    readable = await access.readable(reader, [row.file_id for row in page], told=True)
    if (lost := drive_access.notice_of(reader)) is not None:  # withdrawn at Google (T077)
        return DriveFilePage(files=[], next_offset=None, drive_notice=lost)
    files = [
        DriveFile(
            item_id=row.id,
            document_id=row.document_id,
            name=row.name,
            path=list(row.path),
            status="ignored" if row.document_id is None else row.status,
            error_reason=row.error_reason,
            skip_reason=row.skip_reason if row.document_id is None else None,
        )
        for row in page
        if row.file_id in readable
    ]
    return DriveFilePage(
        files=files,
        next_offset=offset + limit if len(rows) > limit else None,
        drive_notice=None,
    )


# --- unmounting ---


async def _lock_mount(db: RequestDb, ctx: KbContext, mount_id: UUID) -> Any:
    """The mount `mount_id` of the base, locked: a synchronization, a suspension or another
    request waits; `drive_mount_not_found` otherwise."""
    m = tables.drive_mounts
    statement = select(m).where(*_in_base(ctx)).where(m.c.id == mount_id).with_for_update()
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise drive_mount_not_found()
    return row


def _leased(row: Any, *, now: datetime) -> bool:
    return row.sync_lease_expires_at is not None and row.sync_lease_expires_at > now


async def unmount(db: RequestDb, ctx: KbContext, mount_id: UUID, *, now: datetime) -> None:
    """FR-14: delete the mount and everything it brought to the base. The documents are deleted
    first, to name each of them, by its identifier, in the audit log (FR-56):
    `drive_mount.deleted`, then one `drive_document.deleted` per document."""
    await _lock_mount(db, ctx, mount_id)
    m, i, d = tables.drive_mounts, tables.drive_items, tables.documents
    organization_id = ctx.org.organization_id
    of_mount = select(i.c.id).where(
        i.c.organization_id == organization_id, i.c.mount_id == mount_id
    )
    documents = (
        await db.connection.execute(
            delete(d)
            .where(d.c.organization_id == organization_id)
            .where(d.c.knowledge_base_id == ctx.knowledge_base_id)
            .where(d.c.drive_item_id.in_(of_mount))
            .returning(d.c.id)
        )
    ).scalars()
    deleted = sorted(str(document_id) for document_id in documents)
    await db.connection.execute(delete(m).where(*_in_base(ctx)).where(m.c.id == mount_id))
    await audit.record(
        db,
        action="drive_mount.deleted",
        outcome="success",
        now=now,
        target_type="drive_mount",
        target_id=str(mount_id),
        details={
            "knowledge_base_id": str(ctx.knowledge_base_id),
            "document_count": len(deleted),
        },
    )
    await audit.record_each(
        db,
        action="drive_document.deleted",
        outcome="success",
        now=now,
        target_type="drive_mount",
        target_id=str(mount_id),
        details=[
            {"document_id": document_id, "mount_id": str(mount_id), "reason": "unmounted"}
            for document_id in deleted
        ],
    )


# --- « synchronize now » ---


async def request_sync(
    db: RequestDb, ctx: KbContext, mount_id: UUID, settings: Settings, *, now: datetime
) -> DriveSyncRequestStatus:
    """FR-26, in this order: 409 `drive_mount_suspended` (with its reason); `already_pending`,
    and nothing is created, when a synchronization is requested, due or under way; 429
    `drive_sync_too_soon` less than `DRIVE_MANUAL_SYNC_MIN_INTERVAL_SECONDS` after the last
    manual request; otherwise the worker is asked for one (`drive_mount.sync_requested`)."""
    row = await _lock_mount(db, ctx, mount_id)
    if row.state == "suspended":
        raise drive_mount_suspended(row.suspension_reason)
    if row.sync_requested_at is not None or row.next_sync_at <= now or _leased(row, now=now):
        return "already_pending"
    if row.last_manual_request_at is not None:
        interval = timedelta(seconds=settings.drive_manual_sync_min_interval_seconds)
        left = row.last_manual_request_at + interval - now
        if left > timedelta(0):
            raise drive_sync_too_soon(left)
    m = tables.drive_mounts
    await db.connection.execute(
        update(m)
        .where(*_in_base(ctx))
        .where(m.c.id == mount_id)
        .values(sync_requested_at=now, last_manual_request_at=now)
    )
    await audit.record(
        db,
        action="drive_mount.sync_requested",
        outcome="success",
        now=now,
        target_type="drive_mount",
        target_id=str(mount_id),
        details={"knowledge_base_id": str(ctx.knowledge_base_id)},
    )
    return "requested"


# --- taking over a suspended mount ---


async def suspended_folder(db: RequestDb, ctx: KbContext, mount_id: UUID) -> str:
    """The folder of the suspended mount `mount_id`; 404 `drive_mount_not_found`, 409
    `drive_mount_not_suspended`."""
    m = tables.drive_mounts
    statement = select(m.c.folder_id, m.c.state).where(*_in_base(ctx)).where(m.c.id == mount_id)
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise drive_mount_not_found()
    if row.state != "suspended":
        raise drive_mount_not_suspended()
    folder_id: str = row.folder_id
    return folder_id


async def take_over(
    ctx: KbContext, mount_id: UUID, *, engine: AsyncEngine, settings: Settings, clock: Clock
) -> DriveMount:
    """The current user, who has just opened the folder with their own Drive, becomes the holder
    of the suspended mount: active again, to be reconciled with their token at once; whatever
    the previous holder's synchronization left (journal, delay, lease) is dropped.
    `drive_mount.taken_over` names both holders by identifiers."""
    organization_id, user_id = ctx.org.organization_id, ctx.org.principal.user_id
    async with organization_transaction(engine, ctx.org.principal, organization_id) as db:
        now = clock.now()
        await _check_write_again(db, ctx, now=now)
        row = await _lock_mount(db, ctx, mount_id)
        if row.state != "suspended":
            raise drive_mount_not_suspended()
        m = tables.drive_mounts
        await db.connection.execute(
            update(m)
            .where(*_in_base(ctx))
            .where(m.c.id == mount_id)
            .values(
                holder_user_id=user_id,
                state="active",
                suspension_reason=None,
                suspended_at=None,
                purge_at=None,
                page_token=None,
                reconcile_pending=True,
                sync_requested_at=now,
                delayed_until=None,
                delay_count=0,
                sync_lease_token=None,
                sync_lease_expires_at=None,
            )
        )
        await audit.record(
            db,
            action="drive_mount.taken_over",
            outcome="success",
            now=now,
            target_type="drive_mount",
            target_id=str(mount_id),
            details={
                "knowledge_base_id": str(ctx.knowledge_base_id),
                "previous_holder_id": str(row.holder_user_id),
                "holder_id": str(user_id),
            },
        )
        (taken,) = await _read(db, ctx, settings, now=now, mount_id=mount_id)
        return taken
