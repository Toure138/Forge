"""The mirror of a mounted Drive folder: what Google says of a file, and what is written of it
(spec 006, plan « Synchronisation », steps 4 and 6; FR-19 to FR-21, FR-25, FR-29, FR-33, FR-36).

`read_entry`, `copied_shares`, `action_for` and `effects` are pure: they turn the untrusted
dictionary of Google into a checked `Entry`, and into what must be done of it. A shortcut gives
nothing: it is neither followed, recorded nor counted (FR-33). A file whose metadata already tell
that an upload would refuse it has its reason, and no document.

`apply` writes the entries found in one folder, in the caller's transaction, which holds the
mount. It is idempotent: a file is found by its Drive identifier (`UNIQUE (mount_id, file_id)`),
never by its name (FR-29), and only what changed is written. Documents are locked before items,
as everywhere in the worker.

`seen_generation` tells who is still in the folder: the mount's generation, or an older one for
what a walk did not find, and for what the journal said to have left (`leave`). The latter is
deleted at the end of the synchronization only: the journal may tell the new place of a file
before the new folder it is in.
"""

from collections.abc import Container, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final, Literal
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, and_, case, delete, exists, func, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as upsert

from app.auth.users import normalize_email
from app.db import tables
from app.db.context import RequestDb
from app.drive.client import DOCX_EXPORT, FOLDER_TYPE, PPTX_EXPORT, XLSX_EXPORT, is_drive_id
from app.schemas.documents import MediaType
from app.schemas.drive import DriveSkipReason
from app.services import audit
from app.services.drive_mounts import clean_name
from app.services.file_checks import FileCheckError, media_type_for, name_key

NATIVE_PREFIX: Final = "application/vnd.google-apps."
SHORTCUT_TYPE: Final = "application/vnd.google-apps.shortcut"
# The native files the platform reads: their media type once exported, and the export (FR-32).
NATIVE_EXPORTS: Final[dict[str, tuple[MediaType, str]]] = {
    "application/vnd.google-apps.document": ("docx", DOCX_EXPORT),
    "application/vnd.google-apps.presentation": ("pptx", PPTX_EXPORT),
    "application/vnd.google-apps.spreadsheet": ("xlsx", XLSX_EXPORT),
}
NAME_MAX: Final = 255  # CHECK constraint of `documents.name`
VERSION_MAX: Final = 200
# The SHA-256 of a document whose content was not read yet.
UNKNOWN_SHA256: Final = "0" * 64

_items = tables.drive_items
_documents = tables.documents
_jobs = tables.ingestion_jobs
_chunks = tables.chunks


# --- what Google says (pure) ---


@dataclass(frozen=True)
class Shares:
    """The copied rights of a file (FR-36): the accounts its shares name, and whether they may
    give it to someone else too (group, domain, link, or a list that cannot be read whole)."""

    emails: tuple[str, ...] = ()
    uncertain: bool = False


@dataclass(frozen=True)
class Entry:
    """A file or a folder of the scope, checked. `media_type` is None for a folder and for an
    ignored file (`skip_reason`)."""

    file_id: str
    kind: Literal["file", "folder"]
    name: str
    mime_type: str
    size_bytes: int | None = None
    version: str | None = None
    media_type: MediaType | None = None
    skip_reason: DriveSkipReason | None = None
    shares: Shares = Shares()


def copied_shares(permissions: Any) -> Shares:
    """The rights copied from the `permissions` of a file; None: the holder cannot see them."""
    if not isinstance(permissions, list):
        return Shares(uncertain=True)
    emails = set()
    uncertain = False
    for permission in permissions:
        email = permission.get("emailAddress") if isinstance(permission, dict) else None
        if (
            isinstance(email, str)
            and permission.get("type") == "user"
            and (address := normalize_email(email))
            and "\x00" not in address
        ):
            emails.add(address)
        else:
            uncertain = True
    return Shares(tuple(sorted(emails)), uncertain)


def read_media_type(mime_type: str, name: str) -> MediaType | None:
    """The type a file is read as: that of its export for a native one, else told by its
    extension as for an upload; None when it is not read."""
    if mime_type.startswith(NATIVE_PREFIX):
        native = NATIVE_EXPORTS.get(mime_type)
        return None if native is None else native[0]
    try:
        return media_type_for(name)
    except FileCheckError:
        return None


def _size(value: Any) -> int | None:
    """`size` is a decimal string of Drive; absent from a native file."""
    if not isinstance(value, str) or not value.isascii() or not value.isdigit():
        return None
    return min(int(value[:19]), 2**63 - 1)


def _version(file: dict[str, Any], *, native: bool) -> str | None:
    """P9: the content of an ordinary file has a checksum, which neither a new name nor a new
    share changes; a native file only has a date."""
    value = None if native else file.get("md5Checksum")
    value = value or file.get("modifiedTime")
    return clean_name(value, max_length=VERSION_MAX) if isinstance(value, str) else None


def read_entry(file: dict[str, Any], *, max_file_bytes: int) -> Entry | None:
    """The entry of `file`, without its shares; None when it is not recorded (a shortcut, the
    trash, something that is not a file of Drive)."""
    file_id, name, mime_type = file.get("id"), file.get("name"), file.get("mimeType")
    if not is_drive_id(file_id) or not isinstance(name, str) or not isinstance(mime_type, str):
        return None
    if mime_type == SHORTCUT_TYPE or "shortcutDetails" in file or file.get("trashed") is not False:
        return None
    assert isinstance(file_id, str)
    cleaned = clean_name(name, max_length=NAME_MAX) or file_id
    stored_type = clean_name(mime_type, max_length=NAME_MAX)
    if mime_type == FOLDER_TYPE:
        return Entry(file_id, "folder", cleaned, stored_type)
    size = _size(file.get("size"))
    media_type = read_media_type(mime_type, name)
    skip_reason: DriveSkipReason | None = None
    if media_type is None:
        skip_reason = "unsupported_format"
    elif size is not None and size > max_file_bytes:
        media_type, skip_reason = None, "file_too_large"
    return Entry(
        file_id,
        "file",
        cleaned,
        stored_type,
        size_bytes=size,
        version=_version(file, native=mime_type.startswith(NATIVE_PREFIX)),
        media_type=media_type,
        skip_reason=skip_reason,
    )


# --- what a change asks for (pure) ---


@dataclass(frozen=True)
class Put:
    """The file or folder is in one of these folders of the scope: to be recorded as it is now
    (its shares still to be read)."""

    entry: Entry
    parents: tuple[str, ...]


@dataclass(frozen=True)
class Leave:
    """The file is no longer found in the scope. The journal does not tell why: a file deleted
    for good and one the holder can no longer open are the same `removed`."""

    file_id: str


@dataclass(frozen=True)
class Delete:
    """The file was put in the trash of Drive."""

    file_id: str


def action_for(
    change: dict[str, Any], *, known: bool, folders: Container[str], max_file_bytes: int
) -> Put | Leave | Delete | None:
    """Step 4 of the plan, for one change of the journal. `known`: the file is in the mirror;
    `folders`: the folders of the scope. None: the change does not concern the mount, or does not
    say anything usable (a doubt never deletes)."""
    file_id = change["fileId"]
    if change.get("removed") is True:
        return Leave(file_id) if known else None
    file = change.get("file")
    if not isinstance(file, dict) or file.get("id") != file_id:
        return None
    if file.get("trashed") is True:
        return Delete(file_id) if known else None
    entry = read_entry(file, max_file_bytes=max_file_bytes)
    if entry is None:
        return None
    parents = file.get("parents")
    inside = tuple(p for p in parents if p in folders) if isinstance(parents, list) else ()
    if not inside:
        return Leave(file_id) if known else None
    return Put(entry, inside)


Effect = Literal["add", "place", "shares", "content"]


def effects(item: Any, entry: Entry, parent: "Folder") -> set[Effect]:
    """What `entry`, found in `parent`, changes to its row `item` (None: a new file). Only
    « content » makes a file be read (FR-19)."""
    if item is None:
        return {"add"}
    found: set[Effect] = set()
    if _differs(item, {"name": entry.name, **_place(parent)}):
        found.add("place")
    if entry.kind == "folder":
        return found
    if _differs(item, _shares(entry)):
        found.add("shares")
    if entry.version != item.remote_version:
        found.add("content")
    return found


def _place(parent: "Folder") -> dict[str, Any]:
    return {
        "parent_file_id": parent.file_id,
        "depth": parent.depth + 1,
        "path": [*parent.path, parent.name],
    }


def _shares(entry: Entry) -> dict[str, Any]:
    return {"acl_emails": list(entry.shares.emails), "acl_uncertain": entry.shares.uncertain}


# --- what is written ---


DeletionReason = Literal["removed_in_drive", "out_of_scope", "content_refused", "purged"]


@dataclass(frozen=True)
class Scope:
    """The mount a page is written for."""

    organization_id: UUID
    knowledge_base_id: UUID
    mount_id: UUID
    generation: int


@dataclass(frozen=True)
class Limits:
    """FR-30: the files of a mount, ignored ones included, and the depth of its folders."""

    files: int
    depth: int


@dataclass(frozen=True)
class Folder:
    """A folder of the mirror. `path`: the names of the folders above it."""

    file_id: str
    name: str
    depth: int
    path: tuple[str, ...]


@dataclass
class Counters:
    """What one synchronization did, for the audit log (FR-56)."""

    added: int = 0
    modified: int = 0
    moved: int = 0
    shares_updated: int = 0
    deleted: int = 0


def of_mount(scope: Scope) -> ColumnElement[bool]:
    return and_(
        _items.c.organization_id == scope.organization_id, _items.c.mount_id == scope.mount_id
    )


async def record_deletions(
    db: RequestDb,
    scope: Scope,
    document_ids: Sequence[UUID],
    reason: DeletionReason,
    *,
    now: datetime,
) -> None:
    """One `drive_document.deleted` per document, by its identifier (FR-56)."""
    await audit.record_each(
        db,
        action="drive_document.deleted",
        outcome="success",
        now=now,
        target_type="drive_mount",
        target_id=str(scope.mount_id),
        details=[
            {"document_id": document_id, "mount_id": str(scope.mount_id), "reason": reason}
            for document_id in sorted(map(str, document_ids))
        ],
    )


async def lock_documents(db: RequestDb, scope: Scope) -> None:
    """Every document of the mount, before any of its items: what follows may touch them in any
    order, next to a worker that indexes one of them."""
    await db.connection.execute(
        select(_documents.c.id)
        .join(_items, _items.c.id == _documents.c.drive_item_id)
        .where(_documents.c.organization_id == scope.organization_id, of_mount(scope))
        .order_by(_documents.c.id)
        .with_for_update(of=_documents)
    )


async def folders_in_scope(
    db: RequestDb, scope: Scope, file_ids: Sequence[str]
) -> dict[str, Folder]:
    rows = await db.connection.execute(
        select(_items.c.file_id, _items.c.name, _items.c.depth, _items.c.path)
        .where(of_mount(scope), _items.c.file_id.in_(file_ids))
        .where(_items.c.kind == "folder", _items.c.seen_generation == scope.generation)
    )
    return {row.file_id: Folder(row.file_id, row.name, row.depth, tuple(row.path)) for row in rows}


def _subtree(scope: Scope, file_ids: Sequence[str]) -> Any:
    """The identifiers of these items and of all that is recorded below them."""
    below = (
        select(_items.c.file_id)
        .where(of_mount(scope), _items.c.file_id.in_(file_ids))
        .cte("below", recursive=True)
    )
    child = _items.alias()
    return below.union(
        select(child.c.file_id)
        .join(below, child.c.parent_file_id == below.c.file_id)
        .where(child.c.organization_id == scope.organization_id)
        .where(child.c.mount_id == scope.mount_id)
    )


async def is_below(db: RequestDb, scope: Scope, file_id: str, top: str) -> bool:
    """Whether `file_id` is recorded in `top`, or is `top`."""
    below = _subtree(scope, [top])
    found: bool = (
        await db.connection.execute(select(exists().where(below.c.file_id == file_id)))
    ).scalar_one()
    return found


async def leave(db: RequestDb, scope: Scope, file_ids: Sequence[str]) -> None:
    """These items and all that is below them are no longer found in the scope. They are taken
    out of their folder too: it may come back without them."""
    if not file_ids:
        return
    below = _subtree(scope, file_ids)
    await db.connection.execute(
        update(_items)
        .where(of_mount(scope), _items.c.file_id.in_(select(below.c.file_id)))
        .values(seen_generation=scope.generation - 1)
    )
    await db.connection.execute(
        update(_items)
        .where(of_mount(scope), _items.c.file_id.in_(file_ids))
        .values(parent_file_id=None)
    )


async def remove_below(
    db: RequestDb, scope: Scope, file_ids: Sequence[str], counters: Counters, *, now: datetime
) -> None:
    """These items, put in the trash, and all that is below them."""
    if file_ids:
        rows = await db.connection.execute(select(_subtree(scope, file_ids).c.file_id))
        which = _items.c.file_id.in_(list(rows.scalars()))
        await remove(db, scope, which, "removed_in_drive", counters, now=now)


async def remove(
    db: RequestDb,
    scope: Scope,
    which: ColumnElement[bool],
    reason: DeletionReason,
    counters: Counters,
    *,
    now: datetime,
) -> None:
    """FR-20: these items of the mount leave the base for good, with their documents and their
    passages."""
    ids = select(_items.c.id).where(of_mount(scope), which)
    deleted = await db.connection.execute(
        delete(_documents)
        .where(_documents.c.organization_id == scope.organization_id)
        .where(_documents.c.drive_item_id.in_(ids))
        .returning(_documents.c.id)
    )
    document_ids = list(deleted.scalars())
    await db.connection.execute(delete(_items).where(of_mount(scope), which))
    counters.deleted += len(document_ids)
    await record_deletions(db, scope, document_ids, reason, now=now)


async def rename_root(
    db: RequestDb, scope: Scope, folder_id: str, name: str, *, limits: Limits, now: datetime
) -> None:
    """The mounted folder has another name: so has the path of everything in it."""
    changed = await db.connection.execute(
        update(_items)
        .where(of_mount(scope), _items.c.file_id == folder_id, _items.c.name != name)
        .values(name=name, updated_at=now)
    )
    if changed.rowcount:
        await _carry(db, scope, folder_id, limits, now)


async def _carry(
    db: RequestDb, scope: Scope, folder_id: str, limits: Limits, now: datetime
) -> None:
    """The folder has another name or place: the path and the depth of what is below it follow.
    A folder now too deep is no longer listed (FR-30), what it holds stays."""
    i, child = _items, _items.alias()
    below = (
        select(i.c.file_id, i.c.name, i.c.depth, i.c.path)
        .where(of_mount(scope), i.c.file_id == folder_id)
        .cte("below", recursive=True)
    )
    below = below.union_all(
        select(
            child.c.file_id,
            child.c.name,
            below.c.depth + 1,
            func.array_append(below.c.path, below.c.name),
        )
        .join(below, child.c.parent_file_id == below.c.file_id)
        .where(child.c.organization_id == scope.organization_id)
        .where(child.c.mount_id == scope.mount_id)
    )
    too_deep = and_(i.c.listed, below.c.depth > limits.depth)
    await db.connection.execute(
        update(i)
        .where(of_mount(scope), i.c.file_id == below.c.file_id)
        .where(or_(i.c.depth != below.c.depth, i.c.path != below.c.path, too_deep))
        .values(
            depth=below.c.depth,
            path=below.c.path,
            listed=and_(i.c.listed, below.c.depth <= limits.depth),
            updated_at=now,
        )
    )


async def put_root(db: RequestDb, scope: Scope, folder_id: str, name: str, now: datetime) -> None:
    """The mounted folder itself: the first one to list."""
    seen = {"name": name, "listed": False, "seen_generation": scope.generation}
    await db.connection.execute(
        upsert(_items)
        .values(
            id=uuid4(),
            organization_id=scope.organization_id,
            mount_id=scope.mount_id,
            file_id=folder_id,
            kind="folder",
            depth=0,
            path=[],
            mime_type=FOLDER_TYPE,
            acl_emails=[],
            acl_uncertain=False,
            updated_at=now,
            **seen,
        )
        .on_conflict_do_update(
            index_elements=[_items.c.mount_id, _items.c.file_id],
            set_=seen
            | {"updated_at": case((_items.c.name != name, now), else_=_items.c.updated_at)},
        )
    )


async def apply(
    db: RequestDb,
    scope: Scope,
    parent: Folder,
    entries: Sequence[Entry],
    counters: Counters,
    *,
    limits: Limits,
    now: datetime,
) -> bool:
    """The entries found in `parent`, written: new ones inserted, the others brought up to date,
    all of them seen at this generation. False when a new file was left out, the mount already
    holding as many files as it may (FR-30); nothing new is added in a folder too deep to be
    listed."""
    found = {entry.file_id: entry for entry in entries}
    if not found:
        return True
    connection = db.connection
    documents = {
        row.drive_item_id: row
        for row in await connection.execute(
            select(
                _documents.c.id,
                _documents.c.drive_item_id,
                _documents.c.status,
                _documents.c.indexed_at,
            )
            .join(_items, _items.c.id == _documents.c.drive_item_id)
            .where(_documents.c.organization_id == scope.organization_id)
            .where(of_mount(scope), _items.c.file_id.in_(found))
            .with_for_update(of=_documents)
        )
    }
    known = {
        row.file_id: row
        for row in await connection.execute(
            select(_items).where(of_mount(scope), _items.c.file_id.in_(found))
        )
    }
    page = _Page(scope, parent, counters, limits, now)
    room = limits.files - await count_files(db, scope)
    whole = True
    for file_id, entry in found.items():
        item = known.get(file_id)
        if item is not None:
            await page.update(db, item, documents.get(item.id), entry)
        elif parent.depth > limits.depth:
            continue
        elif entry.kind == "folder":
            page.add(entry)
        elif room > 0:
            page.add(entry)
            room -= 1
        else:
            whole = False
    await page.write(db)
    if known:
        await connection.execute(
            update(_items)
            .where(of_mount(scope), _items.c.file_id.in_(known.keys() - page.misplaced))
            .where(_items.c.seen_generation != scope.generation)
            .values(seen_generation=scope.generation)
        )
    return whole


async def count_files(db: RequestDb, scope: Scope) -> int:
    count: int = (
        await db.connection.execute(
            select(func.count()).select_from(_items).where(of_mount(scope), _items.c.kind == "file")
        )
    ).scalar_one()
    return count


class _Page:
    """The rows of one page, gathered, then inserted together."""

    def __init__(
        self, scope: Scope, parent: Folder, counters: Counters, limits: Limits, now: datetime
    ) -> None:
        self._scope = scope
        self._parent = parent
        self._counters = counters
        self._limits = limits
        # Folders recorded above the one they were found in, which moved since it was recorded:
        # left as they are, the journal will tell.
        self.misplaced: set[str] = set()
        self._now = now
        self._items: list[dict[str, Any]] = []
        self._documents: list[dict[str, Any]] = []
        self._jobs: list[dict[str, Any]] = []
        self._refused: list[UUID] = []

    def add(self, entry: Entry) -> None:
        item_id = uuid4()
        self._items.append(
            {
                "id": item_id,
                "organization_id": self._scope.organization_id,
                "mount_id": self._scope.mount_id,
                "file_id": entry.file_id,
                "kind": entry.kind,
                "name": entry.name,
                "mime_type": entry.mime_type,
                "size_bytes": entry.size_bytes,
                "remote_version": entry.version,
                "acl_emails": list(entry.shares.emails),
                "acl_uncertain": entry.shares.uncertain,
                "skip_reason": entry.skip_reason,
                "listed": False,
                "seen_generation": self._scope.generation,
                "updated_at": self._now,
                **_place(self._parent),
            }
        )
        self._add_document(item_id, entry)

    def _add_document(self, item_id: UUID, entry: Entry) -> None:
        """The document of an accepted file, its content still to be read."""
        if entry.media_type is None:
            return
        document_id = uuid4()
        self._documents.append(
            {
                "id": document_id,
                "organization_id": self._scope.organization_id,
                "knowledge_base_id": self._scope.knowledge_base_id,
                "name": entry.name,
                "name_key": name_key(entry.name),
                "media_type": entry.media_type,
                "size_bytes": entry.size_bytes or 0,
                "sha256": UNKNOWN_SHA256,
                "status": "pending",
                "created_at": self._now,
                "updated_at": self._now,
                "drive_item_id": item_id,
            }
        )
        self._add_job(document_id)
        self._counters.added += 1

    def _add_job(self, document_id: UUID) -> None:
        self._jobs.append(
            {
                "id": uuid4(),
                "organization_id": self._scope.organization_id,
                "document_id": document_id,
                "attempts": 0,
                "created_at": self._now,
            }
        )

    async def update(self, db: RequestDb, item: Any, document: Any, entry: Entry) -> None:
        changes = effects(item, entry, self._parent)
        place = {"name": entry.name, **_place(self._parent)}
        if entry.kind == "folder":
            await self._update_folder(db, item, place, moved="place" in changes)
            return
        if _refused_before(item, entry):
            entry = replace(entry, media_type=None, skip_reason=item.skip_reason)
        content = {
            "mime_type": entry.mime_type,
            "size_bytes": entry.size_bytes,
            "remote_version": entry.version,
            "skip_reason": entry.skip_reason,
        }
        self._counters.moved += "place" in changes
        self._counters.shares_updated += "shares" in changes
        if entry.skip_reason is not None:
            content |= {"indexed_version": None, "content_fingerprint": None}
        await self._change(db, item, place | _shares(entry) | content)
        if entry.media_type is None:
            if document is not None:
                await self._refuse(db, document)
        elif document is None:
            self._add_document(item.id, entry)
        else:
            await self._update_document(db, item, document, entry)

    async def _update_folder(
        self, db: RequestDb, item: Any, place: dict[str, Any], *, moved: bool
    ) -> None:
        if item.parent_file_id != self._parent.file_id and await is_below(
            db, self._scope, self._parent.file_id, item.file_id
        ):
            self.misplaced.add(item.file_id)
            return
        if item.seen_generation != self._scope.generation and item.listed:
            # It had left, with all it holds, and is back: listed again, so is what it holds.
            place |= {"listed": False}
        await self._change(db, item, place)
        if moved:
            self._counters.moved += 1
            await _carry(db, self._scope, item.file_id, self._limits, self._now)

    async def _change(self, db: RequestDb, item: Any, values: dict[str, Any]) -> None:
        if _differs(item, values):
            await db.connection.execute(
                update(_items)
                .where(of_mount(self._scope), _items.c.id == item.id)
                .values(**values, updated_at=self._now)
            )

    async def _refuse(self, db: RequestDb, document: Any) -> None:
        """Precision 1: an accepted file that is no longer keeps nothing of its content."""
        await db.connection.execute(delete(_documents).where(self._is(document)))
        self._counters.deleted += 1
        if document.indexed_at is not None:
            self._refused.append(document.id)

    async def _update_document(self, db: RequestDb, item: Any, document: Any, entry: Entry) -> None:
        """A new name is written at once, with the search terms of the document's passages
        (spec 007, P8: the name is searched; nothing is read again, no vector computed); a new
        content is read by a job, the document staying as it is until then (FR-21), unless there
        was nothing to keep."""
        values: dict[str, Any] = {}
        renamed = entry.name != item.name
        if renamed:
            values = {
                "name": entry.name,
                "name_key": name_key(entry.name),
                # Spec 011, T011: vectors computed with the document's context now carry an old
                # name; marked to refresh (the operator's command queues it), never unmarked here.
                "embedding_context_stale": or_(
                    _documents.c.embedding_context_stale,
                    _documents.c.embedding_input_policy == "context-v1",
                ),
            }
        if entry.version != item.indexed_version:
            self._add_job(document.id)
            if entry.version != item.remote_version:
                self._counters.modified += 1
            if document.status == "error":
                values |= {"status": "pending", "error_reason": None}
        if values:
            await db.connection.execute(
                update(_documents).where(self._is(document)).values(**values, updated_at=self._now)
            )
        if renamed:  # the document, then its passages (the lock order of the worker's write)
            await db.connection.execute(
                update(_chunks)
                .where(
                    _chunks.c.organization_id == self._scope.organization_id,
                    _chunks.c.document_id == document.id,
                )
                .values(
                    search_vector=func.app_search_vector(
                        entry.name, _chunks.c.heading_path, _chunks.c.text
                    )
                )
            )

    def _is(self, document: Any) -> ColumnElement[bool]:
        return and_(
            _documents.c.organization_id == self._scope.organization_id,
            _documents.c.id == document.id,
        )

    async def write(self, db: RequestDb) -> None:
        connection = db.connection
        if self._items:
            await connection.execute(insert(_items), self._items)
        if self._documents:
            await connection.execute(insert(_documents), self._documents)
        if self._jobs:  # one per document: one already waiting will read the latest version
            # Spec 011, T012: a context refresh of the document becomes a content job, its lease
            # taken back in this transaction (the refresh then publishes nothing); a content job
            # already waiting stays as it is.
            statement = upsert(_jobs)
            await connection.execute(
                statement.on_conflict_do_update(
                    index_elements=[_jobs.c.document_id],
                    set_={
                        "kind": "content",
                        "attempts": 0,
                        "deferrals": 0,
                        "available_at": None,
                        "lease_token": None,
                        "lease_expires_at": None,
                    },
                    where=_jobs.c.kind == "context",
                ),
                self._jobs,
            )
        await record_deletions(db, self._scope, self._refused, "content_refused", now=self._now)


def _differs(item: Any, values: dict[str, Any]) -> bool:
    return any(getattr(item, key) != value for key, value in values.items())


def _refused_before(item: Any, entry: Entry) -> bool:
    """Whether the same content was already refused once read: it is not asked for again. A
    refusal its metadata would no longer give (a new name, a higher limit) does not hold."""
    return (
        entry.skip_reason is None
        and item.skip_reason is not None
        and item.remote_version == entry.version
        and read_media_type(item.mime_type, item.name) == entry.media_type
        and not (item.skip_reason == "file_too_large" and entry.size_bytes is not None)
    )
