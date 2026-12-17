"""The mirror of a mounted Drive folder: what Google says of a file, and what is written of it
(spec 006, plan « Synchronisation », steps 4 and 6; FR-19 to FR-21, FR-25, FR-29, FR-33, FR-36).

`read_entry` and `copied_shares` are pure: they turn the untrusted dictionary of Google into a
checked `Entry`. A shortcut gives none: it is neither followed, recorded nor counted (FR-33). A
file whose metadata already tell that an upload would refuse it has its reason, and no document.

`apply` writes one page of entries in the caller's transaction, which holds the mount. It is
idempotent: a file is found by its Drive identifier (`UNIQUE (mount_id, file_id)`), never by its
name (FR-29), and only what changed is written. Documents are locked before items, as everywhere
in the worker.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final, Literal
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, and_, delete, func, insert, select, update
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


# --- what is written ---


@dataclass(frozen=True)
class Scope:
    """The mount a page is written for."""

    organization_id: UUID
    knowledge_base_id: UUID
    mount_id: UUID
    generation: int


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
    reason: Literal["out_of_scope", "content_refused"],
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


async def put_root(db: RequestDb, scope: Scope, folder_id: str, name: str, now: datetime) -> None:
    """The mounted folder itself: the first one to list."""
    values = {
        "kind": "folder",
        "depth": 0,
        "name": name,
        "path": [],
        "mime_type": FOLDER_TYPE,
        "acl_emails": [],
        "acl_uncertain": False,
        "listed": False,
        "seen_generation": scope.generation,
        "updated_at": now,
    }
    await db.connection.execute(
        upsert(_items)
        .values(
            id=uuid4(),
            organization_id=scope.organization_id,
            mount_id=scope.mount_id,
            file_id=folder_id,
            **values,
        )
        .on_conflict_do_update(index_elements=[_items.c.mount_id, _items.c.file_id], set_=values)
    )


async def apply(
    db: RequestDb,
    scope: Scope,
    parent: Folder,
    entries: Sequence[Entry],
    counters: Counters,
    *,
    max_files: int,
    now: datetime,
) -> bool:
    """The entries found in `parent`, written: new ones inserted, the others brought up to date,
    all of them seen at this generation. False when a new file was left out, the mount already
    holding `max_files` files, ignored ones included (FR-30)."""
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
    page = _Page(scope, parent, counters, now)
    room = max_files - await _count_files(db, scope)
    whole = True
    for file_id, entry in found.items():
        item = known.get(file_id)
        if item is not None:
            await page.update(db, item, documents.get(item.id), entry)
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
            .where(of_mount(scope), _items.c.file_id.in_(known))
            .values(seen_generation=scope.generation)
        )
    return whole


async def _count_files(db: RequestDb, scope: Scope) -> int:
    count: int = (
        await db.connection.execute(
            select(func.count()).select_from(_items).where(of_mount(scope), _items.c.kind == "file")
        )
    ).scalar_one()
    return count


class _Page:
    """The rows of one page, gathered, then inserted together."""

    def __init__(self, scope: Scope, parent: Folder, counters: Counters, now: datetime) -> None:
        self._scope = scope
        self._parent = parent
        self._counters = counters
        self._now = now
        self._items: list[dict[str, Any]] = []
        self._documents: list[dict[str, Any]] = []
        self._jobs: list[dict[str, Any]] = []
        self._refused: list[UUID] = []

    def _place(self) -> dict[str, Any]:
        parent = self._parent
        return {
            "parent_file_id": parent.file_id,
            "depth": parent.depth + 1,
            "path": [*parent.path, parent.name],
        }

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
                **self._place(),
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
        if entry.kind == "folder":
            await self._change(db, item, {"name": entry.name, **self._place()})
            return
        if _refused_before(item, entry):
            entry = replace(entry, media_type=None, skip_reason=item.skip_reason)
        place = {"name": entry.name, **self._place()}
        shares = {
            "acl_emails": list(entry.shares.emails),
            "acl_uncertain": entry.shares.uncertain,
        }
        content = {
            "mime_type": entry.mime_type,
            "size_bytes": entry.size_bytes,
            "remote_version": entry.version,
            "skip_reason": entry.skip_reason,
        }
        self._counters.moved += _differs(item, place)
        self._counters.shares_updated += _differs(item, shares)
        if entry.skip_reason is not None:
            content |= {"indexed_version": None, "content_fingerprint": None}
        await self._change(db, item, place | shares | content)
        if entry.media_type is None:
            if document is not None:
                await self._refuse(db, document)
        elif document is None:
            self._add_document(item.id, entry)
        else:
            await self._update_document(db, item, document, entry)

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
        """A new name is written at once; a new content is read by a job, the document staying
        as it is until then (FR-21), unless there was nothing to keep."""
        values: dict[str, Any] = {}
        if entry.name != item.name:
            values = {"name": entry.name, "name_key": name_key(entry.name)}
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
            await connection.execute(
                upsert(_jobs).on_conflict_do_nothing(index_elements=[_jobs.c.document_id]),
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
