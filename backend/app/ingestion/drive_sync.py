"""Synchronizing the mounted Drive folders, in the worker (spec 006, plan « Synchronisation »;
FR-17 to FR-30, FR-33, FR-36).

One mount at a time, reserved by `app_claim_drive_mount` (no context: identifiers only); all the
rest runs under the organization of the mount (RLS forced, every query filtered on it too).

Rules:

- **The holder first** (FR-17). Before anything is read with a connection, its holder must still
  use the bases of the organization and write to this one, and the connection must be usable
  and open the folder: otherwise the mount is suspended with a closed reason, its content jobs
  wait for the purge date, and nothing else is asked of Google. The same check precedes the
  reading of every content (`content_client`).
- **Never a transaction during a call to Google.** What Google says is read first, then written
  in a short transaction.
- **The walk** (P7). A reconciliation lists the whole folder, breadth first, from a start token of
  the changes journal taken before it. Each page is written in its own transaction and a folder
  is marked « listed » with its last one: after an interruption, the walk goes on from there. What
  it did not find (an older generation) is deleted at its end only, once the holder is known to
  still open the folder.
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
from sqlalchemy import ColumnElement, and_, delete, exists, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.authz import KnowledgeBaseRole, Role, kb_permissions_for, permissions_for
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.security_log import security_event
from app.db import tables
from app.db.context import RequestDb, worker_transaction
from app.drive.client import DriveClient, DriveError, is_refusal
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
from app.ingestion.drive_mirror import Counters, Entry, Folder, Scope
from app.ingestion.drive_schedule import next_sync_at
from app.schemas.drive import DriveLimit, DriveSkipReason, DriveSuspensionReason
from app.services import audit, drive_connections
from app.services.drive_mounts import FOLDER_NAME_MAX, clean_name

LEASE_RENEW_SECONDS: Final = 30
# After a failure of Google, before anything is asked again (T040: a growing delay).
RETRY_DELAY: Final = timedelta(minutes=5)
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


async def _make_jobs_available(db: RequestDb, mount: _Mount, at: datetime) -> None:
    """The content jobs of the mount wait until `at`."""
    of_mount = (
        select(_documents.c.id)
        .join(_items, _items.c.id == _documents.c.drive_item_id)
        .where(_documents.c.organization_id == mount.organization_id)
        .where(_items.c.organization_id == mount.organization_id)
        .where(_items.c.mount_id == mount.id)
    )
    await db.connection.execute(
        update(_jobs)
        .where(_jobs.c.organization_id == mount.organization_id)
        .where(_jobs.c.document_id.in_(of_mount))
        .where(_jobs.c.available_at.is_distinct_from(at))
        .values(available_at=at)
    )


def _unseen(scope: Scope) -> ColumnElement[bool]:
    return and_(drive_mirror.of_mount(scope), _items.c.seen_generation < scope.generation)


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
    async def write(self) -> AsyncIterator[RequestDb]:
        """A transaction that holds the mount, its lease found on it (`_LeaseLost` otherwise) and
        extended."""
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
            yield db
        self._renewed_at = now

    async def keep_alive(self) -> None:
        """Between two calls to Google: extend the lease when it is due."""
        if self._clock.now() - self._renewed_at >= timedelta(seconds=LEASE_RENEW_SECONDS):
            async with self.write():
                pass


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

    # --- one synchronization ---

    async def sync_one(self) -> bool:
        """Reserve and synchronize one due mount; False when there is none. A failure of Google
        deletes nothing: the mount is tried again later."""
        claimed = await self._claim()
        if claimed is None:
            return False
        if claimed.purpose == "purge":  # T042; until then, the lease is left to expire
            return True
        async with worker_transaction(self._engine, claimed.organization_id) as db:
            mount = await _read_mount(db, claimed.mount_id)
        if mount is None:
            return True
        lease = _Lease(
            self._engine,
            mount,
            claimed.lease_token,
            clock=self._clock,
            seconds=self._settings.drive_sync_lease_seconds,
        )
        log_event("sync_started", organization_id=mount.organization_id, mount_id=mount.id)
        try:
            await self._synchronize(mount, lease)
        except _LeaseLost:
            pass  # what the API or the other worker did stands
        except DriveError as error:
            if error.http_status == 401:
                self._tokens.forget(mount.holder_user_id)
            await self._try_later(mount, lease)
        return True

    async def _claim(self) -> ClaimedMount | None:
        async with self._engine.begin() as connection:
            row = (
                await connection.execute(
                    _CLAIM,
                    {
                        "now": self._clock.now(),
                        "lease_seconds": self._settings.drive_sync_lease_seconds,
                    },
                )
            ).one_or_none()
        if row is None:
            return None
        return ClaimedMount(row.mount_id, row.organization_id, row.lease_token, row.purpose)

    async def _synchronize(self, mount: _Mount, lease: _Lease) -> None:
        folder = await self._open(mount)
        if not isinstance(folder, OpenFolder):
            async with lease.write() as db:
                await self._stop(db, mount, folder)
            return
        if mount.state == "suspended" and not await self._resume(mount, lease):
            return
        counters = Counters()
        # Until the changes journal is read (T037), every synchronization walks the folder; a walk
        # that was interrupted goes on.
        if not mount.reconcile_pending or mount.page_token is None:
            mount = await self._begin_walk(mount, folder, lease)
        await self._walk(mount, folder.client, lease, counters)
        if await self._has_unseen(mount):
            # An empty list is also what Google answers about a folder the holder has just lost.
            reopened = await self._open(mount)
            if not isinstance(reopened, OpenFolder):
                async with lease.write() as db:
                    await self._stop(db, mount, reopened)
                return
        async with lease.write() as db:
            await self._delete_unseen(db, mount, counters)
            await self._finish(db, mount, counters)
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
        await audit.record_without_id(
            db,
            action="drive_mount.sync_completed",
            outcome="success",
            now=now,
            target_type="drive_mount",
            target_id=str(mount.id),
            details={
                "knowledge_base_id": str(mount.knowledge_base_id),
                **asdict(counters),
                **await _totals(db, mount.scope),
            },
        )

    # --- the walk of the whole folder ---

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
    ) -> None:
        while (folder := await self._next_folder(mount)) is not None:
            if folder.depth > self._settings.drive_max_folder_depth:
                # The nearest to the top comes first: every folder left is as deep (FR-30).
                async with lease.write() as db:
                    await self._limit(db, mount, "depth")
                    await self._keep_below(db, mount)
                return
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
                    await self._forget_folder(mount, folder, lease)
                    break
                page_token = page.next_page_token
                entries = await self._read_entries(mount, client, page.files, lease)
                async with lease.write() as db:
                    whole = await drive_mirror.apply(
                        db,
                        mount.scope,
                        folder,
                        entries,
                        counters,
                        max_files=self._settings.drive_max_files_per_mount,
                        now=self._clock.now(),
                    )
                    if not whole:
                        await self._limit(db, mount, "files")
                    if page_token is None:
                        await self._mark(db, mount, folder, listed=True)
                if page_token is None:
                    break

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
            if entry.kind == "file":
                permissions = file.get("permissions")
                if permissions is None:
                    await lease.keep_alive()
                    permissions = await _list_shares(client, entry.file_id)
                entry = replace(entry, shares=drive_mirror.copied_shares(permissions))
            entries.append(entry)
        return entries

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

    async def _mark(self, db: RequestDb, mount: _Mount, folder: Folder, **values: Any) -> None:
        await db.connection.execute(
            update(_items)
            .where(drive_mirror.of_mount(mount.scope), _items.c.file_id == folder.file_id)
            .values(**values)
        )

    async def _forget_folder(self, mount: _Mount, folder: Folder, lease: _Lease) -> None:
        """A sub-folder the holder can no longer open: no longer of the scope (FR-20)."""
        async with lease.write() as db:
            await self._mark(
                db, mount, folder, listed=True, seen_generation=mount.reconcile_generation - 1
            )

    async def _has_unseen(self, mount: _Mount) -> bool:
        async with worker_transaction(self._engine, mount.organization_id) as db:
            unseen: bool = (
                await db.connection.execute(select(exists().where(_unseen(mount.scope))))
            ).scalar_one()
        return unseen

    async def _delete_unseen(self, db: RequestDb, mount: _Mount, counters: Counters) -> None:
        """FR-20: what the walk did not find leaves the base for good, with its passages."""
        unseen = select(_items.c.id).where(_unseen(mount.scope))
        deleted = await db.connection.execute(
            delete(_documents)
            .where(_documents.c.organization_id == mount.organization_id)
            .where(_documents.c.drive_item_id.in_(unseen))
            .returning(_documents.c.id)
        )
        document_ids = list(deleted.scalars())
        await db.connection.execute(delete(_items).where(_unseen(mount.scope)))
        counters.deleted += len(document_ids)
        await drive_mirror.record_deletions(
            db, mount.scope, document_ids, "out_of_scope", now=self._clock.now()
        )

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

    async def _try_later(self, mount: _Mount, lease: _Lease) -> None:
        """Google failed: what is written stays, the rest waits."""
        try:
            async with lease.write() as db:
                await db.connection.execute(
                    update(_mounts)
                    .where(*_is_mount(mount))
                    .values(
                        delayed_until=self._clock.now() + RETRY_DELAY,
                        sync_lease_token=None,
                        sync_lease_expires_at=None,
                    )
                )
        except _LeaseLost:
            return
        log_event(
            "sync_delayed",
            level=logging.WARNING,
            organization_id=mount.organization_id,
            mount_id=mount.id,
        )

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

    async def content_client(
        self, organization_id: UUID, mount_id: UUID
    ) -> DriveClient | datetime | None:
        """The client that may read the contents of the mount now, checked before each of them
        (precision 8). Otherwise, when to look at it again: its purge date, once it is suspended
        (here, if its holder just lost their rights). None: it is gone."""
        async with worker_transaction(self._engine, organization_id) as db:
            mount = await _read_mount(db, mount_id)
        if mount is None:
            return None
        if mount.purge_at is not None:
            return mount.purge_at
        folder = await self._open(mount)
        if isinstance(folder, OpenFolder):
            return folder.client
        async with worker_transaction(self._engine, organization_id) as db:
            await db.connection.execute(
                select(_mounts.c.id).where(*_is_mount(mount)).with_for_update()
            )
            current = await _read_mount(db, mount_id)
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
