"""Synchronizing the mounted Drive folders, in the worker (spec 006, plan « Synchronisation »;
FR-17 to FR-30, FR-33, FR-36).

One mount at a time, reserved by `app_claim_drive_mount` (no context: identifiers only); all the
rest runs under the organization of the mount (RLS forced, every query filtered on it too).

Rules:

- **The holder first** (FR-17). Before anything is read with a connection, its holder must still
  use the bases of the organization and write to this one, and the connection must be usable
  and open the folder: otherwise the mount is suspended with a closed reason, its content jobs
  wait for the purge date, and nothing else is asked of Google. The same check precedes the
  reading of every content (`content_access`).
- **Never a transaction during a call to Google.** What Google says is read first, then written
  in a short transaction.
- **The walk** (P7). A reconciliation lists the whole folder, breadth first, from a start token of
  the changes journal taken before it. Each page is written in its own transaction and a folder
  is marked « listed » with its last one: after an interruption, the walk goes on from there. What
  it did not find (an older generation) is deleted at its end only, once the holder is known to
  still open the folder.
- **The journal** (FR-19). Afterwards, only the changes since the last token are read; one that
  concerns neither a file of the mirror nor a folder of the scope is dropped. Each page is
  written with its next token in one transaction, then the folders that came in are walked. What
  is in the trash is deleted at once, what left otherwise at the end, as after a walk; in both
  cases the folder is opened again before, since its own loss tells the same of all it holds. A
  token Google refuses, or a place freed under the file limit (FR-30: no change tells the files
  that were left out), asks for a new walk.
- **A failure of Google** (FR-28), during a synchronization or the reading of a content, deletes
  nothing and delays the whole mount, longer each time in a row: neither its synchronization nor
  any of its contents asks Google for anything before then. A refusal (403, 404) is not one.
- **Lease.** Every one of these transactions locks the mount and finds the lease of this
  synchronization on it, or gives up (`_LeaseLost`, nothing written): the API takes the lease
  back when it suspends a mount or when someone takes it over. It is extended as the work goes.
- A name, a path or an address never reaches a log nor the audit log (FR-56, FR-58). The entries
  of the worker have no actor.

Lock order: the mount, then documents, then their jobs and items.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, get_args
from uuid import UUID

import httpx
from sqlalchemy import ColumnElement, delete, exists, func, or_, select, text, true, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.authz import KnowledgeBaseRole, Role, kb_permissions_for, permissions_for
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.security_log import security_event
from app.db import tables
from app.db.context import RequestDb, worker_transaction
from app.drive.client import (
    FOLDER_TYPE,
    DriveClient,
    DriveError,
    PageTokenRefused,
    is_refusal,
)
from app.drive.log import log_event
from app.drive.oauth import DriveOAuth
from app.drive.tokens import (
    AccessTokens,
    ConnectionGone,
    ReconnectRequired,
    TokenCipher,
    UndecryptableToken,
)
from app.ingestion import drive_mirror
from app.ingestion.drive_mirror import (
    Counters,
    Delete,
    Entry,
    Folder,
    Leave,
    Limits,
    Put,
    Scope,
)
from app.ingestion.drive_schedule import next_sync_at, retry_delay
from app.ingestion.suspension import suspended
from app.schemas.drive import DriveLimit, DriveSkipReason, DriveSuspensionReason
from app.services import audit, drive_connections
from app.services.drive_mounts import FOLDER_NAME_MAX, clean_name

LEASE_RENEW_SECONDS: Final = 30
FOLDER_FIELDS: Final = "id,name,mimeType,trashed"

_CLAIM = text(
    "SELECT mount_id, organization_id, lease_token, purpose"
    " FROM app_claim_drive_mount(:now, :lease_seconds)"
)
_mounts = tables.drive_mounts
_items = tables.drive_items
_documents = tables.documents
_jobs = tables.ingestion_jobs


class _LeaseLost(Exception):
    """The mount is no longer this synchronization's: deleted, suspended or taken over by the
    API, or its lease expired and was taken by another worker."""


@dataclass(frozen=True)
class ClaimedMount:
    """What the claim returns: identifiers only."""

    mount_id: UUID
    organization_id: UUID
    lease_token: UUID
    purpose: Literal["sync", "purge"]


@dataclass(frozen=True)
class _Mount:
    """The mount as it was when the work on it began."""

    id: UUID
    organization_id: UUID
    knowledge_base_id: UUID
    folder_id: str
    drive_id: str | None
    holder_user_id: UUID
    state: str
    purge_at: datetime | None
    page_token: str | None
    reconcile_pending: bool
    reconcile_generation: int
    delayed_until: datetime | None
    delay_count: int

    @property
    def scope(self) -> Scope:
        return Scope(
            self.organization_id, self.knowledge_base_id, self.id, self.reconcile_generation
        )


@dataclass(frozen=True)
class _HolderConnection:
    connection_id: UUID
    refresh_token_ciphertext: bytes = field(repr=False)


@dataclass(frozen=True)
class OpenFolder:
    """The folder of a mount, opened with the token of its holder: the mount may be read."""

    client: DriveClient
    name: str


@dataclass(frozen=True)
class ContentAccess:
    """A content of the mount may be read with `client`. `after_failure`: the mount was delayed, to
    be told `recovered` once Google has given it."""

    client: DriveClient
    after_failure: bool


def _is_mount(mount: _Mount) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    return _mounts.c.organization_id == mount.organization_id, _mounts.c.id == mount.id


async def _read_mount(db: RequestDb, mount_id: UUID) -> _Mount | None:
    m = _mounts
    row = (
        await db.connection.execute(
            select(
                m.c.id,
                m.c.organization_id,
                m.c.knowledge_base_id,
                m.c.folder_id,
                m.c.drive_id,
                m.c.holder_user_id,
                m.c.state,
                m.c.purge_at,
                m.c.page_token,
                m.c.reconcile_pending,
                m.c.reconcile_generation,
                m.c.delayed_until,
                m.c.delay_count,
            )
            .where(m.c.organization_id == db.organization_id)
            .where(m.c.id == mount_id)
        )
    ).one_or_none()
    return None if row is None else _Mount(**row._mapping)


async def _read_holder(db: RequestDb, mount: _Mount) -> _HolderConnection | DriveSuspensionReason:
    """The connection of the holder, or why it must not be used (FR-17): asked of the database
    only. The worker sees the role and the connection of the holders, of nobody else."""
    o, b, c = tables.memberships, tables.knowledge_base_members, tables.drive_connections
    holder = mount.holder_user_id
    role = (
        await db.connection.execute(
            select(o.c.role)
            .where(o.c.organization_id == mount.organization_id)
            .where(o.c.user_id == holder)
        )
    ).scalar_one_or_none()
    if role is None or "knowledge_bases:use" not in permissions_for(Role(role)):
        return "holder_left_organization"
    base_role = (
        await db.connection.execute(
            select(b.c.role)
            .where(b.c.organization_id == mount.organization_id)
            .where(b.c.knowledge_base_id == mount.knowledge_base_id)
            .where(b.c.user_id == holder)
        )
    ).scalar_one_or_none()
    if base_role is None or "kb:write" not in kb_permissions_for(KnowledgeBaseRole(base_role)):
        return "holder_not_editor"
    connection = (
        await db.connection.execute(
            select(c.c.connection_id, c.c.status, c.c.refresh_token_ciphertext).where(
                c.c.user_id == holder
            )
        )
    ).one_or_none()
    if connection is None or connection.status != "connected":
        return "holder_connection_unusable"
    return _HolderConnection(connection.connection_id, bytes(connection.refresh_token_ciphertext))


async def _make_jobs_available(
    db: RequestDb, mount: _Mount, at: datetime, *, at_least: bool = False
) -> None:
    """The content jobs of the mount wait until `at` (`at_least`: those that wait longer still
    do)."""
    of_mount = (
        select(_documents.c.id)
        .join(_items, _items.c.id == _documents.c.drive_item_id)
        .where(_documents.c.organization_id == mount.organization_id)
        .where(_items.c.organization_id == mount.organization_id)
        .where(_items.c.mount_id == mount.id)
    )
    available_at = _jobs.c.available_at
    others = or_(available_at.is_(None), available_at < at)
    await db.connection.execute(
        update(_jobs)
        .where(_jobs.c.organization_id == mount.organization_id)
        .where(_jobs.c.document_id.in_(of_mount))
        .where(others if at_least else available_at.is_distinct_from(at))
        .values(available_at=at)
    )


async def _totals(db: RequestDb, scope: Scope) -> dict[str, int]:
    """The files of the mount in error, and those ignored, by reason (FR-24, FR-56)."""
    in_error = await db.connection.execute(
        select(func.count())
        .select_from(_documents)
        .join(_items, _items.c.id == _documents.c.drive_item_id)
        .where(_documents.c.organization_id == scope.organization_id)
        .where(drive_mirror.of_mount(scope), _documents.c.status == "error")
    )
    ignored = await db.connection.execute(
        select(_items.c.skip_reason, func.count())
        .where(drive_mirror.of_mount(scope), _items.c.skip_reason.is_not(None))
        .group_by(_items.c.skip_reason)
    )
    return (
        {"in_error": in_error.scalar_one()}
        | {f"ignored_{reason}": 0 for reason in get_args(DriveSkipReason)}
        | {f"ignored_{reason}": files for reason, files in ignored}
    )


async def _list_shares(client: DriveClient, file_id: str) -> Any:
    """The shares of a file, or None when Google refuses to list them to the holder."""
    try:
        return await client.list_permissions(file_id)
    except DriveError as error:
        if is_refusal(error):
            return None
        raise


class _Lease:
    """The lease of one synchronization. `write` is the only way it writes."""

    def __init__(
        self, engine: AsyncEngine, mount: _Mount, token: UUID, *, clock: Clock, seconds: int
    ) -> None:
        self._engine = engine
        self._mount = mount
        self._token = token
        self._clock = clock
        self._duration = timedelta(seconds=seconds)
        self._renewed_at = clock.now()

    @asynccontextmanager
    async def write(self, *, while_suspended: bool = False) -> AsyncIterator[RequestDb]:
        """A transaction that holds the mount, its lease found on it (`_LeaseLost` otherwise) and
        extended. An organization whose deletion is asked is not synchronized any more (spec 030):
        a purge alone goes on, `while_suspended`."""
        async with worker_transaction(self._engine, self._mount.organization_id) as db:
            now = self._clock.now()
            held = await db.connection.execute(
                update(_mounts)
                .where(*_is_mount(self._mount))
                .where(_mounts.c.sync_lease_token == self._token)
                .values(sync_lease_expires_at=now + self._duration)
            )
            if held.rowcount != 1:
                raise _LeaseLost()
            if not while_suspended and await suspended(db.connection, self._mount.organization_id):
                raise _LeaseLost()
            yield db
        self._renewed_at = now

    async def keep_alive(self) -> None:
        """Between two calls to Google: extend the lease when it is due."""
        if self._clock.now() - self._renewed_at >= timedelta(seconds=LEASE_RENEW_SECONDS):
            async with self.write():
                pass


async def claim_mount(engine: AsyncEngine, settings: Settings, clock: Clock) -> ClaimedMount | None:
    """The mount due the longest, its lease taken: identifiers only, no context."""
    async with engine.begin() as connection:
        row = (
            await connection.execute(
                _CLAIM, {"now": clock.now(), "lease_seconds": settings.drive_sync_lease_seconds}
            )
        ).one_or_none()
    if row is None:
        return None
    return ClaimedMount(row.mount_id, row.organization_id, row.lease_token, row.purpose)


async def _lease_of(
    engine: AsyncEngine, claimed: ClaimedMount, settings: Settings, clock: Clock
) -> tuple[_Mount, _Lease] | None:
    async with worker_transaction(engine, claimed.organization_id) as db:
        mount = await _read_mount(db, claimed.mount_id)
    if mount is None:
        return None
    lease = _Lease(
        engine, mount, claimed.lease_token, clock=clock, seconds=settings.drive_sync_lease_seconds
    )
    return mount, lease


async def _purge(mount: _Mount, lease: _Lease, clock: Clock) -> None:
    """Step 9 (FR-17): suspended for too long, the mount leaves the base for good with its
    documents, their passages and their jobs. Whether it still has to is read again in the
    transaction that deletes, which holds the mount: a takeover comes before or after it. Google
    is asked nothing."""
    now = clock.now()
    async with lease.write(while_suspended=True) as db:
        current = await _read_mount(db, mount.id)
        due = current is not None and current.purge_at is not None and current.purge_at <= now
        if current is None or current.state != "suspended" or not due:
            await _release(db, mount)
            return
        await drive_mirror.lock_documents(db, mount.scope)
        counters = Counters()
        await drive_mirror.remove(db, mount.scope, true(), "purged", counters, now=now)
        await db.connection.execute(delete(_mounts).where(*_is_mount(mount)))
        await audit.record_without_id(
            db,
            action="drive_mount.purged",
            outcome="success",
            now=now,
            target_type="drive_mount",
            target_id=str(mount.id),
            details={
                "knowledge_base_id": str(mount.knowledge_base_id),
                "document_count": counters.deleted,
            },
        )
    log_event("mount_purged", organization_id=mount.organization_id, mount_id=mount.id)


async def _release(db: RequestDb, mount: _Mount) -> None:
    await db.connection.execute(
        update(_mounts)
        .where(*_is_mount(mount))
        .values(sync_lease_token=None, sync_lease_expires_at=None)
    )


async def purge_due(engine: AsyncEngine, settings: Settings, clock: Clock) -> int:
    """Without Drive on this installation (FR-6), the purges still happen (FR-17): they ask Google
    nothing. The mounts due are claimed one after the other; those to purge are purged, the others
    are given back at the end, untouched (they wait for Drive). Returns how many were purged."""
    purged = 0
    to_give_back: list[tuple[_Mount, _Lease]] = []
    try:
        while (claimed := await claim_mount(engine, settings, clock)) is not None:
            leased = await _lease_of(engine, claimed, settings, clock)
            if leased is None:
                continue
            if claimed.purpose != "purge":
                to_give_back.append(leased)
                continue
            try:
                await _purge(*leased, clock)
            except _LeaseLost:
                continue
            purged += 1
    finally:
        for mount, lease in to_give_back:
            try:
                async with lease.write() as db:
                    await _release(db, mount)
            except _LeaseLost:
                pass
    return purged


class DriveSync:
    """The worker's side of Drive, when it is available (`Settings.drive_available`). `http` is
    an `httpx.AsyncClient` on `GoogleOnlyTransport`; the access tokens of the holders are kept in
    this process's memory only."""

    def __init__(
        self, engine: AsyncEngine, settings: Settings, http: httpx.AsyncClient, clock: Clock
    ) -> None:
        cipher = TokenCipher.from_settings(settings)
        if cipher is None:
            raise ValueError("Drive is not available")
        self._cipher = cipher
        self._engine = engine
        self._settings = settings
        self._http = http
        self._clock = clock
        self._tokens = AccessTokens(DriveOAuth(settings, http, clock), clock)
        self._limits = Limits(settings.drive_max_files_per_mount, settings.drive_max_folder_depth)

    # --- one synchronization ---

    async def sync_one(self) -> bool:
        """Reserve and synchronize one due mount, or purge it (FR-17); False when there is none. A
        failure of Google deletes nothing: the mount is tried again later."""
        claimed = await self._claim()
        if claimed is None:
            return False
        leased = await _lease_of(self._engine, claimed, self._settings, self._clock)
        if leased is None:
            return True
        mount, lease = leased
        counters = Counters()
        try:
            if claimed.purpose == "purge":
                await _purge(mount, lease, self._clock)
            else:
                log_event("sync_started", organization_id=mount.organization_id, mount_id=mount.id)
                await self._synchronize(mount, lease, counters)
        except _LeaseLost:
            pass  # what the API or the other worker did stands
        except DriveError as error:
            if error.http_status == 401:
                self._tokens.forget(mount.holder_user_id)
            await self._try_later(mount, lease, counters)
        return True

    async def _claim(self) -> ClaimedMount | None:
        return await claim_mount(self._engine, self._settings, self._clock)

    async def _synchronize(self, mount: _Mount, lease: _Lease, counters: Counters) -> None:
        folder = await self._open(mount)
        if not isinstance(folder, OpenFolder):
            async with lease.write() as db:
                await self._stop(db, mount, folder)
            return
        if mount.state == "suspended" and not await self._resume(mount, lease):
            return
        if mount.page_token is None:
            mount = await self._begin_walk(mount, folder, lease)
        elif not mount.reconcile_pending:
            try:
                lost = await self._follow(mount, folder, lease, counters)
            except PageTokenRefused:
                mount = await self._begin_walk(mount, folder, lease)
            else:
                if lost is not None:
                    async with lease.write() as db:
                        await self._stop(db, mount, lost)
                    return
        # The whole folder, or what a walk that was interrupted left, or the folders that came in.
        whole = False
        while not whole:
            too_deep = await self._walk(mount, folder.client, lease, counters)
            if await self._has_unseen(mount):
                # An empty list is also what Google answers about a folder the holder has just lost.
                reopened = await self._open(mount)
                if not isinstance(reopened, OpenFolder):
                    async with lease.write() as db:
                        await self._stop(db, mount, reopened)
                    return
            async with lease.write() as db:
                await drive_mirror.remove(
                    db,
                    mount.scope,
                    _items.c.seen_generation < mount.reconcile_generation,
                    "out_of_scope",
                    counters,
                    now=self._clock.now(),
                )
                whole = await self._settle_limit(db, mount, too_deep=too_deep)
                if whole:
                    await self._finish(db, mount, counters)
            if not whole:
                mount = await self._begin_walk(mount, folder, lease)
        log_event("sync_completed", organization_id=mount.organization_id, mount_id=mount.id)

    async def _finish(self, db: RequestDb, mount: _Mount, counters: Counters) -> None:
        now = self._clock.now()
        await db.connection.execute(
            update(_mounts)
            .where(*_is_mount(mount))
            .values(last_success_at=now, reconcile_pending=False, **self._released(mount, now))
        )
        # The holder has the rights and Google answers: nothing holds the contents back any more
        # (the API, which takes a mount over, cannot touch the jobs set aside before).
        await _make_jobs_available(db, mount, now)
        await self._record_sync(db, mount, "drive_mount.sync_completed", counters)

    async def _record_sync(
        self,
        db: RequestDb,
        mount: _Mount,
        action: Literal["drive_mount.sync_completed", "drive_mount.sync_delayed"],
        counters: Counters,
    ) -> None:
        """FR-56: what the synchronization did, and where the mount is, in numbers only."""
        await audit.record_without_id(
            db,
            action=action,
            outcome="success" if action == "drive_mount.sync_completed" else "error",
            now=self._clock.now(),
            target_type="drive_mount",
            target_id=str(mount.id),
            details={
                "knowledge_base_id": str(mount.knowledge_base_id),
                **asdict(counters),
                **await _totals(db, mount.scope),
            },
        )

    async def _settle_limit(self, db: RequestDb, mount: _Mount, *, too_deep: bool) -> bool:
        """What the limits hold back now (FR-30). False when there is room again for files that were
        left out: only a walk finds them."""
        reached = (
            await db.connection.execute(select(_mounts.c.limit_reached).where(*_is_mount(mount)))
        ).scalar_one()
        if reached == "files":
            return await drive_mirror.count_files(db, mount.scope) >= self._limits.files
        if reached == "depth" and not too_deep:
            await db.connection.execute(
                update(_mounts).where(*_is_mount(mount)).values(limit_reached=None)
            )
        return True

    # --- the changes since the last synchronization ---

    async def _follow(
        self, mount: _Mount, folder: OpenFolder, lease: _Lease, counters: Counters
    ) -> DriveSuspensionReason | None:
        """Read the journal up to now (steps 3 and 4). The reason to suspend the mount when the
        folder itself turns out to be lost: what the journal then tells is not written."""
        async with lease.write() as db:
            await drive_mirror.rename_root(
                db,
                mount.scope,
                mount.folder_id,
                folder.name,
                limits=self._limits,
                now=self._clock.now(),
            )
            await db.connection.execute(
                update(_mounts)
                .where(*_is_mount(mount))
                .where(_mounts.c.folder_name != folder.name)
                .values(folder_name=folder.name)
            )
        page_token = mount.page_token
        while page_token is not None:
            await lease.keep_alive()
            page = await folder.client.list_changes(page_token, drive_id=mount.drive_id)
            puts, left, trashed = await self._read_changes(
                mount, folder.client, page.changes, lease
            )
            if trashed:
                reopened = await self._open(mount)
                if not isinstance(reopened, OpenFolder):
                    return reopened
            async with lease.write() as db:
                if puts or left or trashed:
                    await self._write_changes(db, mount, puts, left, trashed, counters)
                await db.connection.execute(
                    update(_mounts)
                    .where(*_is_mount(mount))
                    .values(page_token=page.next_page_token or page.new_start_page_token)
                )
            page_token = page.next_page_token
        return None

    async def _read_changes(
        self, mount: _Mount, client: DriveClient, changes: list[dict[str, Any]], lease: _Lease
    ) -> tuple[list[Put], list[str], list[str]]:
        """What the changes of a page ask for: the files and folders to record, with their shares,
        those that left, those in the trash. The mounted folder itself is seen by `_open`."""
        changes = [c for c in changes if c["fileId"] != mount.folder_id]
        files = [c["file"] for c in changes if isinstance(c.get("file"), dict)]
        ids = {c["fileId"] for c in changes}
        parents = {
            parent
            for file in files
            if isinstance(file.get("parents"), list)
            for parent in file["parents"]
            if isinstance(parent, str)
        }
        async with worker_transaction(self._engine, mount.organization_id) as db:
            rows = (
                await db.connection.execute(
                    select(_items.c.file_id, _items.c.kind)
                    .where(drive_mirror.of_mount(mount.scope))
                    .where(_items.c.file_id.in_(ids | parents))
                )
            ).all()
        known = {row.file_id for row in rows}
        # A folder of this page may be the new parent of another file of this page.
        folders = {row.file_id for row in rows if row.kind == "folder"} | {
            change["fileId"]
            for change in changes
            if isinstance(change.get("file"), dict)
            and change["file"].get("mimeType") == FOLDER_TYPE
        }
        puts, left, trashed = [], [], []
        for change in changes:
            action = drive_mirror.action_for(
                change,
                known=change["fileId"] in known,
                folders=folders,
                max_file_bytes=self._settings.upload_max_file_bytes,
            )
            if isinstance(action, Put):
                entry = await self._with_shares(client, action.entry, change["file"], lease)
                puts.append(replace(action, entry=entry))
            elif isinstance(action, Leave):
                left.append(action.file_id)
            elif isinstance(action, Delete):
                trashed.append(action.file_id)
        return puts, left, trashed

    async def _write_changes(
        self,
        db: RequestDb,
        mount: _Mount,
        puts: list[Put],
        left: list[str],
        trashed: list[str],
        counters: Counters,
    ) -> None:
        scope = mount.scope
        await drive_mirror.lock_documents(db, scope)
        # The folders first, each once the one it is in has its place.
        homeless = [put for put in puts if put.entry.kind == "folder"]
        placed = True
        while placed:
            placed = False
            for put in list(homeless):
                parent = await self._parent_of(db, scope, put)
                if parent is not None and not await drive_mirror.is_below(
                    db, scope, parent.file_id, put.entry.file_id
                ):
                    await self._apply(db, mount, parent, [put.entry], counters)
                    homeless.remove(put)
                    placed = True
        # Then the files, folder by folder. What is in no folder of the scope has left it.
        by_parent: dict[Folder, list[Entry]] = {}
        for put in puts:
            if put.entry.kind == "file":
                parent = await self._parent_of(db, scope, put)
                if parent is None:
                    homeless.append(put)
                else:
                    by_parent.setdefault(parent, []).append(put.entry)
        for parent, entries in by_parent.items():
            await self._apply(db, mount, parent, entries, counters)
        await drive_mirror.leave(db, scope, left + [put.entry.file_id for put in homeless])
        await drive_mirror.remove_below(db, scope, trashed, counters, now=self._clock.now())

    async def _parent_of(self, db: RequestDb, scope: Scope, put: Put) -> Folder | None:
        folders = await drive_mirror.folders_in_scope(db, scope, put.parents)
        return next((folders[parent] for parent in put.parents if parent in folders), None)

    async def _apply(
        self, db: RequestDb, mount: _Mount, parent: Folder, entries: list[Entry], counters: Counters
    ) -> None:
        whole = await drive_mirror.apply(
            db, mount.scope, parent, entries, counters, limits=self._limits, now=self._clock.now()
        )
        if not whole:
            await self._limit(db, mount, "files")

    # --- the walk of the folders that are not listed yet ---

    async def _begin_walk(self, mount: _Mount, folder: OpenFolder, lease: _Lease) -> _Mount:
        """A new generation. The journal's token is asked first: what changes during the walk is
        read afterwards (P7)."""
        page_token = await folder.client.start_page_token(drive_id=mount.drive_id)
        generation = mount.reconcile_generation + 1
        begun = replace(
            mount, page_token=page_token, reconcile_pending=True, reconcile_generation=generation
        )
        async with lease.write() as db:
            await db.connection.execute(
                update(_mounts)
                .where(*_is_mount(mount))
                .values(
                    folder_name=folder.name,
                    page_token=page_token,
                    reconcile_pending=True,
                    reconcile_generation=generation,
                    limit_reached=None,
                )
            )
            await db.connection.execute(
                update(_items)
                .where(drive_mirror.of_mount(begun.scope), _items.c.listed)
                .values(listed=False)
            )
            await drive_mirror.put_root(
                db, begun.scope, mount.folder_id, folder.name, self._clock.now()
            )
        return begun

    async def _walk(
        self, mount: _Mount, client: DriveClient, lease: _Lease, counters: Counters
    ) -> bool:
        """Whether folders too deep are left (FR-30)."""
        while (folder := await self._next_folder(mount)) is not None:
            if folder.depth > self._limits.depth:
                # The nearest to the top comes first: every folder left is as deep (FR-30).
                async with lease.write() as db:
                    await self._limit(db, mount, "depth")
                    await self._keep_below(db, mount)
                return True
            page_token: str | None = None
            while True:
                await lease.keep_alive()
                try:
                    page = await client.list_children(
                        folder.file_id, page_token=page_token, drive_id=mount.drive_id
                    )
                except DriveError as error:
                    if folder.depth == 0 or not is_refusal(error):
                        raise
                    async with lease.write() as db:  # no longer of the scope (FR-20)
                        await drive_mirror.leave(db, mount.scope, [folder.file_id])
                    break
                page_token = page.next_page_token
                entries = await self._read_entries(mount, client, page.files, lease)
                async with lease.write() as db:
                    await self._apply(db, mount, folder, entries, counters)
                    if page_token is None:
                        await self._mark_listed(db, mount, folder)
                if page_token is None:
                    break
        return False

    async def _next_folder(self, mount: _Mount) -> Folder | None:
        """The folder to list: seen by this walk, not listed yet, the nearest to the top."""
        async with worker_transaction(self._engine, mount.organization_id) as db:
            row = (
                await db.connection.execute(
                    select(_items.c.file_id, _items.c.name, _items.c.depth, _items.c.path)
                    .where(drive_mirror.of_mount(mount.scope))
                    .where(_items.c.kind == "folder", _items.c.listed.is_(False))
                    .where(_items.c.seen_generation == mount.reconcile_generation)
                    .order_by(_items.c.depth, _items.c.id)
                    .limit(1)
                )
            ).one_or_none()
        return None if row is None else Folder(row.file_id, row.name, row.depth, tuple(row.path))

    async def _read_entries(
        self, mount: _Mount, client: DriveClient, files: list[dict[str, Any]], lease: _Lease
    ) -> list[Entry]:
        """The entries of a page, with the shares of each file: those of the page, else asked for
        (a shared drive never gives them with the file)."""
        entries = []
        for file in files:
            entry = drive_mirror.read_entry(
                file, max_file_bytes=self._settings.upload_max_file_bytes
            )
            if entry is None or entry.file_id == mount.folder_id:
                continue
            entries.append(await self._with_shares(client, entry, file, lease))
        return entries

    async def _with_shares(
        self, client: DriveClient, entry: Entry, file: dict[str, Any], lease: _Lease
    ) -> Entry:
        if entry.kind == "folder":
            return entry
        permissions = file.get("permissions")
        if permissions is None:
            await lease.keep_alive()
            permissions = await _list_shares(client, entry.file_id)
        return replace(entry, shares=drive_mirror.copied_shares(permissions))

    async def _limit(self, db: RequestDb, mount: _Mount, limit: DriveLimit) -> None:
        """The mount is not whole any more (FR-30). One reason is shown, the number of files
        first."""
        shown = limit if limit == "files" else func.coalesce(_mounts.c.limit_reached, limit)
        await db.connection.execute(
            update(_mounts).where(*_is_mount(mount)).values(limit_reached=shown)
        )

    async def _keep_below(self, db: RequestDb, mount: _Mount) -> None:
        """What was recorded below the folders now too deep to be listed (a folder moved, a limit
        lowered) counts as seen: a limit deletes nothing (FR-30)."""
        below = (
            select(_items.c.file_id)
            .where(drive_mirror.of_mount(mount.scope), _items.c.listed.is_(False))
            .where(_items.c.seen_generation == mount.reconcile_generation)
            .where(_items.c.kind == "folder")
            .cte("below", recursive=True)
        )
        child = _items.alias()
        below = below.union(
            select(child.c.file_id)
            .join(below, child.c.parent_file_id == below.c.file_id)
            .where(child.c.organization_id == mount.organization_id)
            .where(child.c.mount_id == mount.id)
            .where(child.c.seen_generation < mount.reconcile_generation)
        )
        await db.connection.execute(
            update(_items)
            .where(drive_mirror.of_mount(mount.scope))
            .where(_items.c.file_id.in_(select(below.c.file_id)))
            .values(seen_generation=mount.reconcile_generation)
        )

    async def _mark_listed(self, db: RequestDb, mount: _Mount, folder: Folder) -> None:
        await db.connection.execute(
            update(_items)
            .where(drive_mirror.of_mount(mount.scope), _items.c.file_id == folder.file_id)
            .values(listed=True)
        )

    async def _has_unseen(self, mount: _Mount) -> bool:
        async with worker_transaction(self._engine, mount.organization_id) as db:
            unseen: bool = (
                await db.connection.execute(
                    select(
                        exists()
                        .where(drive_mirror.of_mount(mount.scope))
                        .where(_items.c.seen_generation < mount.reconcile_generation)
                    )
                )
            ).scalar_one()
        return unseen

    def _released(self, mount: _Mount, now: datetime) -> dict[str, Any]:
        """What ends a synchronization, whatever its outcome: the next one is tomorrow's."""
        return {
            "sync_requested_at": None,
            "delayed_until": None,
            "delay_count": 0,
            "next_sync_at": next_sync_at(
                now,
                mount.id,
                hour=self._settings.drive_sync_hour,
                timezone=self._settings.drive_sync_timezone,
                spread_minutes=self._settings.drive_sync_spread_minutes,
            ),
            "sync_lease_token": None,
            "sync_lease_expires_at": None,
        }

    # --- a failure of Google ---

    async def _try_later(self, mount: _Mount, lease: _Lease, counters: Counters) -> None:
        """Google failed during a synchronization: what is written stays, the rest waits."""
        try:
            async with lease.write() as db:
                current = await _read_mount(db, mount.id)
                if current is not None:
                    await self._delay(db, current, counters)
                await db.connection.execute(
                    update(_mounts)
                    .where(*_is_mount(mount))
                    .values(sync_lease_token=None, sync_lease_expires_at=None)
                )
        except _LeaseLost:
            pass

    async def delay(self, organization_id: UUID, mount_id: UUID) -> datetime:
        """Google failed on a content of the mount. Returns when to ask for it again."""
        async with worker_transaction(self._engine, organization_id) as db:
            mount = await self._lock(db, organization_id, mount_id)
            if mount is None:
                return self._clock.now()  # its document is gone too: the job ends by itself
            if mount.purge_at is not None:
                return mount.purge_at
            return await self._delay(db, mount, Counters())

    async def recovered(self, organization_id: UUID, mount_id: UUID) -> None:
        """Google gave a content of a mount whose delay is over: the next failure is the first of
        a row."""
        async with worker_transaction(self._engine, organization_id) as db:
            await db.connection.execute(
                update(_mounts)
                .where(_mounts.c.organization_id == organization_id, _mounts.c.id == mount_id)
                .where(_mounts.c.delayed_until <= self._clock.now())
                .values(delayed_until=None, delay_count=0)
            )

    async def _delay(self, db: RequestDb, mount: _Mount, counters: Counters) -> datetime:
        """Step 8, on the locked mount: it and its content jobs wait. One already delayed (by
        another content, meanwhile) keeps its date: one failure counts once."""
        now = self._clock.now()
        if mount.delayed_until is not None and mount.delayed_until > now:
            return mount.delayed_until
        until = now + retry_delay(mount.delay_count)
        await db.connection.execute(
            update(_mounts)
            .where(*_is_mount(mount))
            .values(delayed_until=until, delay_count=mount.delay_count + 1)
        )
        await _make_jobs_available(db, mount, until, at_least=True)
        await self._record_sync(db, mount, "drive_mount.sync_delayed", counters)
        log_event(
            "sync_delayed",
            level=logging.WARNING,
            organization_id=mount.organization_id,
            mount_id=mount.id,
        )
        return until

    async def _lock(self, db: RequestDb, organization_id: UUID, mount_id: UUID) -> _Mount | None:
        """The mount as it is now, held until the end of the transaction."""
        await db.connection.execute(
            select(_mounts.c.id)
            .where(_mounts.c.organization_id == organization_id, _mounts.c.id == mount_id)
            .with_for_update()
        )
        return await _read_mount(db, mount_id)

    # --- the holder ---

    async def _open(self, mount: _Mount) -> OpenFolder | DriveSuspensionReason:
        """Step 1 of a synchronization: the folder opened with the holder's token, or why the
        holder cannot synchronize it. `DriveError`: Google did not answer."""
        async with worker_transaction(self._engine, mount.organization_id) as db:
            connection = await _read_holder(db, mount)
        if not isinstance(connection, _HolderConnection):
            return connection
        renewed = False
        while True:
            token = await self._access_token(mount, connection)
            if token is None:
                return "holder_connection_unusable"
            client = DriveClient(
                self._http,
                token,
                timeout=self._settings.drive_request_timeout_seconds,
                organization_id=mount.organization_id,
                user_id=mount.holder_user_id,
                mount_id=mount.id,
            )
            try:
                folder = await drive_connections.open_folder(
                    client, mount.folder_id, fields=FOLDER_FIELDS
                )
            except ApiError:  # `drive_folder_not_found`, the only one it raises
                return "holder_lost_folder_access"
            except DriveError as error:
                if error.http_status != 401 or renewed:
                    raise
                # A token still in memory, withdrawn at Google: renewed once, which tells.
                self._tokens.forget(mount.holder_user_id)
                renewed = True
            else:
                name = folder.get("name")
                if not isinstance(name, str):
                    raise DriveError("files.get", "unexpected", 200)
                return OpenFolder(client, clean_name(name, max_length=FOLDER_NAME_MAX))

    async def content_access(
        self, organization_id: UUID, mount_id: UUID
    ) -> ContentAccess | datetime | None:
        """What may read the contents of the mount now, checked before each of them (precision
        8). Otherwise, when to look at it again: the end of its delay, without asking Google for
        anything, or its purge date, once it is suspended (here, if its holder just lost their
        rights). None: it is gone."""
        async with worker_transaction(self._engine, organization_id) as db:
            mount = await _read_mount(db, mount_id)
        if mount is None:
            return None
        if mount.purge_at is not None:
            return mount.purge_at
        if mount.delayed_until is not None and mount.delayed_until > self._clock.now():
            return mount.delayed_until
        folder = await self._open(mount)
        if isinstance(folder, OpenFolder):
            return ContentAccess(folder.client, after_failure=mount.delay_count > 0)
        async with worker_transaction(self._engine, organization_id) as db:
            current = await self._lock(db, organization_id, mount_id)
            if current is None:
                return None
            if current.purge_at is not None:
                return current.purge_at
            if current.holder_user_id != mount.holder_user_id:  # taken over meanwhile
                return self._clock.now()
            return await self._stop(db, current, folder)

    def forget_token(self, client: DriveClient) -> None:
        """Google refused the token of `client` (401): the next call asks for another one."""
        if client.user_id is not None:
            self._tokens.forget(client.user_id)

    async def _access_token(self, mount: _Mount, connection: _HolderConnection) -> str | None:
        """An access token of the holder, or None once their connection is « to be renewed »
        (FR-8, AC-8)."""
        holder = mount.holder_user_id
        try:
            refresh_token = self._cipher.decrypt(holder, connection.refresh_token_ciphertext)
            return await self._tokens.get(holder, connection.connection_id, refresh_token)
        except ConnectionGone:
            return None
        except (UndecryptableToken, ReconnectRequired) as error:
            log_event(
                "connection_unusable",
                level=logging.WARNING,
                organization_id=mount.organization_id,
                user_id=holder,
                mount_id=mount.id,
                category="invalid_grant" if isinstance(error, ReconnectRequired) else None,
            )
        c = tables.drive_connections
        async with worker_transaction(self._engine, mount.organization_id) as db:
            changed = await db.connection.execute(
                update(c)
                .where(c.c.user_id == holder)
                .where(c.c.connection_id == connection.connection_id)
                .where(c.c.status == "connected")
                .values(status="reconnect_required", updated_at=self._clock.now())
            )
        if changed.rowcount == 1:
            security_event("drive_reconnect_required", user_id=holder)
        return None

    async def _stop(self, db: RequestDb, mount: _Mount, reason: DriveSuspensionReason) -> datetime:
        """Suspend the locked mount, whose content jobs then wait for the purge date, returned.
        One already suspended keeps its reason and its dates (FR-17)."""
        now = self._clock.now()
        purge_at = mount.purge_at
        values: dict[str, Any] = {}
        if purge_at is None:
            purge_at = now + timedelta(days=self._settings.drive_suspended_retention_days)
            values = {
                "state": "suspended",
                "suspension_reason": reason,
                "suspended_at": now,
                "purge_at": purge_at,
            }
        await db.connection.execute(
            update(_mounts).where(*_is_mount(mount)).values(**values, **self._released(mount, now))
        )
        await _make_jobs_available(db, mount, purge_at)
        if not values:
            return purge_at
        await audit.record_without_id(
            db,
            action="drive_mount.suspended",
            outcome="success",
            now=now,
            target_type="drive_mount",
            target_id=str(mount.id),
            details={
                "knowledge_base_id": str(mount.knowledge_base_id),
                "holder_id": str(mount.holder_user_id),
                "reason": reason,
            },
        )
        log_event("mount_suspended", organization_id=mount.organization_id, mount_id=mount.id)
        return purge_at

    async def _resume(self, mount: _Mount, lease: _Lease) -> bool:
        """The cause of the suspension is gone: active again, its content jobs may be taken. The
        holder's rights are read again in this transaction: an API that removes them meanwhile
        does not touch the lease of a mount already suspended."""
        async with lease.write() as db:
            holder = await _read_holder(db, mount)
            if not isinstance(holder, _HolderConnection):
                await self._stop(db, mount, holder)
                return False
            now = self._clock.now()
            await db.connection.execute(
                update(_mounts)
                .where(*_is_mount(mount))
                .values(state="active", suspension_reason=None, suspended_at=None, purge_at=None)
            )
            await _make_jobs_available(db, mount, now)
            await audit.record_without_id(
                db,
                action="drive_mount.resumed",
                outcome="success",
                now=now,
                target_type="drive_mount",
                target_id=str(mount.id),
                details={
                    "knowledge_base_id": str(mount.knowledge_base_id),
                    "holder_id": str(mount.holder_user_id),
                },
            )
        log_event("mount_resumed", organization_id=mount.organization_id, mount_id=mount.id)
        return True
