"""Documents of a knowledge base (spec 004): the upload (T027, T028; plan « Dépôt et contrôles »,
P3, P4, P5, « Note après T028 »; FR-14 to FR-22, FR-26, FR-66), then the list, the download of
the original and the deletion (T029; « Note après T029 »; FR-28, FR-34 to FR-36, FR-60).

One file per request (`POST /knowledge-bases/{kb_id}/documents`), in this order:

1. the gate `require_kb("kb:write")` (a Reader gets 403 and nothing of the body is read: AC-7);
2. `read_upload_headers`, before the body: `X-Upload-Batch-Size` (absent: a single file; not an
   integer from 1 to `UPLOAD_MAX_FILES` -> 422 `too_many_files`, R2), `Content-Length` (absent or
   not a number -> 411 `length_required`; above `UPLOAD_MAX_FILE_BYTES` -> 413 `file_too_large`,
   AC-25), `X-File-Name` (ASCII, percent-encoded UTF-8, then `file_checks.check_file_name` ->
   422 `invalid_file_name`), the extension (`media_type_for` -> 415 `unsupported_format`). A
   name refused for a security reason (control or bidirectional control characters, R11) is
   audited `document.upload_rejected` first (`accept_upload_headers`: reason, base, announced
   type and size, never the name; FR-66); the other refusals of the headers are not audited;
3. the route then RELEASES the request's connection: nothing is held (no connection, no lock on
   the session row) while the body is received, which may take minutes;
4. `receive_body`: the body, streamed to `STAGING_DIR/<random>` with its SHA-256; longer than
   its `Content-Length` -> cut at once, 413; shorter -> 411; the staging file is deleted on any
   failure (« même partiellement »). A browser gone meanwhile (`ClientDisconnect`) is no server
   error: logged at INFO on `forge.documents` (ids only), answered 411, which no one reads;
5. the real type (`file_checks.check_content`, blocking disk reads: in a worker thread): a failure
   is 422 `file_type_mismatch` / `invalid_text_file`, the staging file deleted, and audited
   `document.upload_rejected` (reason, announced type, size; never the name: FR-66) in a short
   transaction of its own. A package whose central directory is too large is accepted unopened
   and left to the worker (`zip_directory`, FR-26, AC-30);
6. one transaction (`organization_transaction`): the right to write checked again
   (`knowledge_bases.authorize`: a person removed from the base meanwhile gets the gate's answer),
   the base locked `FOR SHARE` (a deletion of the base waits), the organization row locked
   `FOR NO KEY UPDATE` (uploads of an organization are serialized for its quota and for the
   duplicate rules, without blocking the foreign keys that point at the organization), then
   409 `storage_full` (FR-18: the sum of the organization's originals only), 409 `duplicate_name`
   (`name_key`, R10) and 409 `duplicate_content` (same SHA-256 in the base, with
   `existing_document`) (FR-21: never beyond the base, and between uploads only: a file of Drive
   is never named in a refusal, spec 006 FR-29); the document `pending` and its ingestion
   job inserted (FR-20), `document.uploaded` audited (id, base, type, size); the staging file
   renamed into place (`ORIGINALS_DIR/<organization>/<document>`, ids only: FR-19, FR-22) BEFORE
   the commit; if anything fails from there, the commit included, the moved original is deleted.

The answer never waits for the reading of the document (AC-20): the worker takes the job.

After the upload (T029), every query filters the organization, the base of the path and the id,
in addition to RLS: a document of another organization or of another base answers as one that
does not exist (404 `document_not_found`). `list_documents`: newest first, ties by id, an opaque
cursor (`encode_cursor`), the counts by status of the whole base. `find_document` then
`original_response`: always an attachment (`application/octet-stream`, `nosniff`, a sandboxing
CSP, `no-store`, the name percent-encoded), sent once the request's connection is released; an
original missing from the disk is a 404. `delete_document`: the row deleted (passages and job by
cascade) and `document.deleted` audited; the route commits, THEN deletes the original
(`storage.delete_originals`: a locked file is logged and left to the sweep of orphans).
"""

import base64
import hashlib
import logging
import unicodedata
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from pathlib import Path
from stat import S_ISREG
from typing import Any, Final, get_args
from urllib.parse import quote, unquote
from uuid import UUID, uuid4

import anyio
from fastapi.responses import FileResponse
from sqlalchemy import and_, delete, func, insert, or_, select
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.requests import ClientDisconnect

from app.core.authz import KbContext, knowledge_base_not_found
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.schemas.documents import Document, DocumentPage, DocumentStatus, MediaType
from app.schemas.errors import ExistingDocument
from app.services import audit, knowledge_bases
from app.services.file_checks import (
    FileCheckCode,
    FileCheckError,
    FileNameThreat,
    check_content,
    check_file_name,
    file_name_threat,
    media_type_for,
    name_key,
)
from app.services.storage import OriginalStore

# Ids only, never a document name: a browser gone during an upload (INFO).
logger = logging.getLogger("forge.documents")

FILE_NAME_HEADER: Final = "X-File-Name"
BATCH_SIZE_HEADER: Final = "X-Upload-Batch-Size"

_CHECK_ERRORS: Final[dict[FileCheckCode, tuple[int, str]]] = {
    "invalid_file_name": (422, "Invalid file name."),
    "unsupported_format": (415, "This file format is not supported."),
    "file_type_mismatch": (422, "The content of the file does not match its format."),
    "invalid_text_file": (422, "The file is not valid text."),
}


def check_error(error: FileCheckError) -> ApiError:
    status, message = _CHECK_ERRORS[error.code]
    return ApiError(status, error.code, message)


def too_many_files(limit: int) -> ApiError:
    return ApiError(422, "too_many_files", f"An upload holds at most {limit} files.")


def length_required() -> ApiError:
    return ApiError(411, "length_required", "Content-Length must give the exact size of the file.")


def file_too_large() -> ApiError:
    return ApiError(413, "file_too_large", "The file is larger than the platform limit.")


def storage_full() -> ApiError:
    """FR-18: nothing about the other organizations (neither their use nor the platform's)."""
    return ApiError(409, "storage_full", "The storage space of your organization is full.")


def duplicate_name() -> ApiError:
    return ApiError(
        409, "duplicate_name", "A document with this name already exists in this knowledge base."
    )


def duplicate_content(existing_id: UUID, existing_name: str) -> ApiError:
    return ApiError(
        409,
        "duplicate_content",
        "A document with the same content already exists in this knowledge base.",
        existing_document=ExistingDocument(id=existing_id, name=existing_name),
    )


# --- 2. headers, before the body ------------------------------------------------------------------


@dataclass(frozen=True)
class Upload:
    """What the headers announce: the displayed name (NFC), its media type and the exact size."""

    name: str
    media_type: MediaType
    size: int


def _count(raw: str) -> int | None:
    """A non-negative decimal integer, digits only (no sign, exponent nor blank)."""
    return int(raw) if raw.isascii() and raw.isdigit() else None


class UnsafeFileName(Exception):
    """A name refused for a security reason (`file_checks.file_name_threat`, R11): the upload is
    refused (422 `invalid_file_name`) AND audited (FR-66). Carries what the audit entry may say:
    the threat, the type announced by the extension (None if not supported) and the announced
    size; never the name."""

    def __init__(self, threat: FileNameThreat, media_type: MediaType | None, size: int) -> None:
        super().__init__(threat)
        self.threat = threat
        self.media_type = media_type
        self.size = size


def _decoded_file_name(raw: str | None) -> str:
    """`X-File-Name`: ASCII only (`encodeURIComponent` of the name), percent-decoded as UTF-8."""
    if raw is None or not raw.isascii():
        raise FileCheckError("invalid_file_name")
    try:
        return unquote(raw, encoding="utf-8", errors="strict")
    except UnicodeDecodeError:
        raise FileCheckError("invalid_file_name") from None


def _announced_media_type(name: str) -> MediaType | None:
    try:
        return media_type_for(unicodedata.normalize("NFC", name))
    except FileCheckError:
        return None


def read_upload_headers(
    headers: Mapping[str, str],
    settings: Settings,
    *,
    max_file_bytes: int | None = None,
    check_batch: bool = True,
) -> Upload:
    """Steps 2 to 4 of the plan, in its order; raises the `ApiError` of the first failure, or
    `UnsafeFileName` for a name refused for a security reason (see `accept_upload_headers`)."""
    raw_batch = headers.get(BATCH_SIZE_HEADER)
    if check_batch and raw_batch is not None:
        batch = _count(raw_batch)
        if batch is None or not 1 <= batch <= settings.upload_max_files:
            raise too_many_files(settings.upload_max_files)
    raw_length = headers.get("content-length")
    size = _count(raw_length) if raw_length is not None else None
    if size is None:
        raise length_required()
    if size > (settings.upload_max_file_bytes if max_file_bytes is None else max_file_bytes):
        raise file_too_large()
    try:
        decoded = _decoded_file_name(headers.get(FILE_NAME_HEADER))
        threat = file_name_threat(decoded)
        if threat is not None:
            raise UnsafeFileName(threat, _announced_media_type(decoded), size)
        name = check_file_name(decoded)
        media_type = media_type_for(name)
    except FileCheckError as error:
        raise check_error(error) from None
    return Upload(name=name, media_type=media_type, size=size)


async def accept_upload_headers(
    db: RequestDb, ctx: KbContext, headers: Mapping[str, str], settings: Settings, *, now: datetime
) -> Upload:
    """`read_upload_headers`, in the request's transaction (before it is released): a name refused
    for a security reason is audited `document.upload_rejected` (FR-66: « dépôt refusé pour
    raison de sécurité »; reason, base, announced type and size, never the name), then 422
    `invalid_file_name`. The other refusals of the headers are not audited."""
    try:
        return read_upload_headers(headers, settings)
    except UnsafeFileName as refusal:
        await db.record_denial(
            check_error(FileCheckError("invalid_file_name")),
            action="document.upload_rejected",
            now=now,
            target_type="knowledge_base",
            target_id=str(ctx.knowledge_base_id),
            details={
                "knowledge_base_id": str(ctx.knowledge_base_id),
                "reason": f"file_name_{refusal.threat}",
                "media_type": refusal.media_type,
                "size_bytes": refusal.size,
            },
        )


# --- 4. the body, to the staging directory --------------------------------------------------------


@dataclass(frozen=True)
class Staged:
    path: Path
    size: int
    sha256: str  # lowercase hexadecimal


async def _discard(path: Path) -> None:
    """Delete `path` if it exists, even while the request is being cancelled."""
    with anyio.CancelScope(shield=True):
        await anyio.to_thread.run_sync(partial(path.unlink, missing_ok=True))


async def receive_body(
    chunks: AsyncIterator[bytes], store: OriginalStore, size: int, *, exact: bool = True
) -> Staged:
    """Stream the body to a new staging file, hashing it; never more than `size` bytes are
    written: one byte more and the reading stops (413). Deleted on any failure. Not `exact`: `size`
    is only the most, for a file whose size nobody announced (spec 051)."""
    path = await anyio.to_thread.run_sync(store.new_staging_path)
    digest = hashlib.sha256()
    received = 0
    try:
        async with await anyio.open_file(path, "xb") as staging:
            async for chunk in chunks:
                received += len(chunk)
                if received > size:
                    raise file_too_large()
                digest.update(chunk)
                await staging.write(chunk)
        if received != size and exact:
            raise length_required()
    except BaseException:
        await _discard(path)
        raise
    return Staged(path=path, size=received, sha256=digest.hexdigest())


async def measured(staged: Staged) -> Staged:
    """`staged` once its file was written again."""

    def measure() -> Staged:
        content = staged.path.read_bytes()
        return Staged(staged.path, len(content), hashlib.sha256(content).hexdigest())

    try:
        return await anyio.to_thread.run_sync(measure)
    except BaseException:
        await _discard(staged.path)
        raise


# --- 5. the real type -----------------------------------------------------------------------------


async def check_staged(
    staged: Staged,
    upload: Upload,
    ctx: KbContext,
    *,
    engine: AsyncEngine,
    settings: Settings,
    clock: Clock,
) -> None:
    """The real type of the staging file (FR-16); a refusal deletes it and is audited."""
    check = partial(
        check_content,
        staged.path,
        upload.media_type,
        max_archive_entries=settings.read_max_archive_entries,
    )
    try:
        await anyio.to_thread.run_sync(check)
    except FileCheckError as error:
        await _discard(staged.path)
        async with organization_transaction(
            engine, ctx.org.principal, ctx.org.organization_id
        ) as db:
            await audit.record(
                db,
                action="document.upload_rejected",
                outcome="denied",
                now=clock.now(),
                target_type="knowledge_base",
                target_id=str(ctx.knowledge_base_id),
                details={
                    "knowledge_base_id": str(ctx.knowledge_base_id),
                    "reason": error.code,
                    "media_type": upload.media_type,
                    "size_bytes": staged.size,
                },
            )
        raise check_error(error) from None


# --- 6. the document and its job ------------------------------------------------------------------


async def _lock(db: RequestDb, ctx: KbContext) -> None:
    """The base `FOR SHARE`, then the organization `FOR NO KEY UPDATE` (always in this order)."""
    kb, o = tables.knowledge_bases, tables.organizations
    organization_id = ctx.org.organization_id
    base = (
        select(kb.c.id)
        .where(kb.c.organization_id == organization_id)
        .where(kb.c.id == ctx.knowledge_base_id)
        .with_for_update(read=True)
    )
    if (await db.connection.execute(base)).one_or_none() is None:
        raise knowledge_base_not_found()  # deleted meanwhile
    organization = select(o.c.id).where(o.c.id == organization_id).with_for_update(key_share=True)
    if (await db.connection.execute(organization)).one_or_none() is None:
        raise knowledge_base_not_found()


async def used_storage(db: RequestDb, organization_id: UUID) -> int:
    """FR-18: the bytes taken by the originals of `organization_id` (every status) and by their
    previews (spec 028, FR-8), filtered on it explicitly, in addition to RLS (constitution X).
    Nothing for the documents of Drive, of which no copy is kept (spec 006, FR-30)."""
    d = tables.documents
    used = select(func.coalesce(func.sum(d.c.size_bytes + d.c.preview_bytes), 0)).where(
        d.c.organization_id == organization_id,
        d.c.drive_item_id.is_(None),
        d.c.conversation_id.is_(None),
    )
    total: int = (await db.connection.execute(used)).scalar_one()
    attachment_bytes = await db.connection.scalar(select(func.app_organization_attachment_bytes()))
    return total + int(attachment_bytes or 0)


async def _check_room(
    db: RequestDb, ctx: KbContext, upload: Upload, staged: Staged, settings: Settings
) -> None:
    """FR-18 (quota of the organization), then FR-21 (name, then content, in this base only)."""
    d = tables.documents
    organization_id = ctx.org.organization_id
    used = await used_storage(db, organization_id)
    if used + staged.size > settings.organization_storage_quota_bytes:
        raise storage_full()
    in_base = (
        select(d.c.id, d.c.name)
        .where(d.c.organization_id == organization_id)
        .where(d.c.knowledge_base_id == ctx.knowledge_base_id)
        .where(d.c.drive_item_id.is_(None))
        .limit(1)
    )
    same_name = in_base.where(d.c.name_key == name_key(upload.name))
    if (await db.connection.execute(same_name)).one_or_none() is not None:
        raise duplicate_name()
    same_content = in_base.where(d.c.sha256 == staged.sha256)
    existing = (await db.connection.execute(same_content)).one_or_none()
    if existing is not None:
        raise duplicate_content(existing.id, existing.name)


async def create_document(
    staged: Staged,
    upload: Upload,
    ctx: KbContext,
    *,
    engine: AsyncEngine,
    store: OriginalStore,
    settings: Settings,
    clock: Clock,
) -> Document:
    """Step 6 of the module docstring. The staging file is consumed: moved into place, or
    deleted; the moved original is deleted again if the transaction does not commit."""
    organization_id = ctx.org.organization_id
    document_id = uuid4()
    moved: Path | None = None
    try:
        async with organization_transaction(engine, ctx.org.principal, organization_id) as db:
            now = clock.now()
            await knowledge_bases.authorize(
                db, ctx.org, ctx.knowledge_base_id, "kb:write", administer=False, now=now
            )
            await _lock(db, ctx)
            await _check_room(db, ctx, upload, staged, settings)
            await db.connection.execute(
                insert(tables.documents).values(
                    id=document_id,
                    organization_id=organization_id,
                    knowledge_base_id=ctx.knowledge_base_id,
                    name=upload.name,
                    name_key=name_key(upload.name),
                    media_type=upload.media_type,
                    size_bytes=staged.size,
                    sha256=staged.sha256,
                    status="pending",
                    error_reason=None,
                    page_count=None,
                    uploaded_by=ctx.org.principal.user_id,
                    created_at=now,
                    updated_at=now,
                    indexed_at=None,
                )
            )
            await db.connection.execute(
                insert(tables.ingestion_jobs).values(
                    id=uuid4(),
                    organization_id=organization_id,
                    document_id=document_id,
                    attempts=0,
                    lease_token=None,
                    lease_expires_at=None,
                    created_at=now,
                )
            )
            await audit.record(
                db,
                action="document.uploaded",
                outcome="success",
                now=now,
                target_type="document",
                target_id=str(document_id),
                details={
                    "document_id": str(document_id),
                    "knowledge_base_id": str(ctx.knowledge_base_id),
                    "media_type": upload.media_type,
                    "size_bytes": staged.size,
                },
            )
            moved = await anyio.to_thread.run_sync(
                store.put_from_staging, staged.path, organization_id, document_id
            )
            # COMMIT when the block ends: a failure there still deletes `moved` below.
    except BaseException:
        if moved is not None:
            await _discard(moved)
        raise
    finally:
        await _discard(staged.path)  # already moved on success: nothing to delete
    return Document(
        id=document_id,
        name=upload.name,
        media_type=upload.media_type,
        size_bytes=staged.size,
        status="pending",
        error_reason=None,
        page_count=None,
        created_at=now,
        indexed_at=None,
        source="upload",
    )


async def upload_document(
    chunks: AsyncIterator[bytes],
    upload: Upload,
    ctx: KbContext,
    *,
    engine: AsyncEngine,
    store: OriginalStore,
    settings: Settings,
    clock: Clock,
) -> Document:
    """Steps 4 to 6, once the headers are read and the request's connection released. A browser
    that goes away during the transfer is no server error: its staging file is deleted, the event
    logged at INFO (ids only), and the answer is that of a body shorter than announced (411),
    which no one reads."""
    try:
        staged = await receive_body(chunks, store, upload.size)
    except ClientDisconnect:
        logger.info(
            "upload_client_disconnected organization_id=%s knowledge_base_id=%s",
            ctx.org.organization_id,
            ctx.knowledge_base_id,
        )
        raise length_required() from None
    await check_staged(staged, upload, ctx, engine=engine, settings=settings, clock=clock)
    return await create_document(
        staged, upload, ctx, engine=engine, store=store, settings=settings, clock=clock
    )


# --- T029: the list, the original, the deletion ---------------------------------------------------


def drive_document_not_deletable() -> ApiError:
    """Spec 006, FR-15: said only to who may open the file in Drive now."""
    return ApiError(
        409,
        "drive_document_not_deletable",
        "This document comes from Drive: remove it from the folder in Drive, or unmount the"
        " folder.",
    )


def document_not_found() -> ApiError:
    """Same answer for a document that does not exist, of another organization, of another base
    than the path's, deleted, or whose original was destroyed (plan « Réponses de refus »)."""
    return ApiError(404, "document_not_found", "Document not found.")


DOCUMENT_PAGE_DEFAULT: Final = 50
DOCUMENT_PAGE_MAX: Final = 100
CURSOR_MAX_LENGTH: Final = 200
_CURSOR_SEPARATOR: Final = "|"


def encode_cursor(created_at: datetime, document_id: UUID) -> str:
    """The opaque cursor of the next page: the last document shown (`created_at`, `id`)."""
    raw = f"{created_at.isoformat()}{_CURSOR_SEPARATOR}{document_id}".encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    """(`created_at`, `id`) of a cursor given by `encode_cursor`; `ValueError` otherwise."""
    if not cursor.isascii() or not 1 <= len(cursor) <= CURSOR_MAX_LENGTH:
        raise ValueError("invalid cursor")
    padded = cursor + "=" * (-len(cursor) % 4)
    raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii")
    instant, separator, identifier = raw.partition(_CURSOR_SEPARATOR)
    if not separator:
        raise ValueError("invalid cursor")
    created_at = datetime.fromisoformat(instant)
    if created_at.utcoffset() is None:
        raise ValueError("invalid cursor")
    return created_at, UUID(identifier)


def _document(row: Any) -> Document:
    return Document(
        id=row.id,
        name=row.name,
        media_type=row.media_type,
        size_bytes=row.size_bytes,
        status=row.status,
        error_reason=row.error_reason,
        page_count=row.page_count,
        created_at=row.created_at,
        indexed_at=row.indexed_at,
        source="upload",
    )


async def list_documents(
    db: RequestDb, ctx: KbContext, *, before: str | None, limit: int
) -> DocumentPage:
    """FR-28: the uploaded documents of the base (those of Drive are listed by mount, under the
    intersection: spec 006, FR-61), newest first (ties by id: the order of the index
    `ix_documents_knowledge_base_id_created_at_id`), `limit` at most, after the cursor `before`;
    the counts by status are those of all its uploaded documents. Filtered on the organization AND
    the base, in addition to RLS (constitution X)."""
    d = tables.documents
    in_base = and_(
        d.c.organization_id == ctx.org.organization_id,
        d.c.knowledge_base_id == ctx.knowledge_base_id,
        d.c.drive_item_id.is_(None),
    )
    page = (
        select(
            d.c.id,
            d.c.name,
            d.c.media_type,
            d.c.size_bytes,
            d.c.status,
            d.c.error_reason,
            d.c.page_count,
            d.c.created_at,
            d.c.indexed_at,
        )
        .where(in_base)
        .order_by(d.c.created_at.desc(), d.c.id)
        .limit(limit + 1)
    )
    if before is not None:
        created_at, document_id = decode_cursor(before)
        page = page.where(
            or_(
                d.c.created_at < created_at,
                and_(d.c.created_at == created_at, d.c.id > document_id),
            )
        )
    rows = (await db.connection.execute(page)).all()
    items = [_document(row) for row in rows[:limit]]
    next_before = encode_cursor(items[-1].created_at, items[-1].id) if len(rows) > limit else None
    by_status = select(d.c.status, func.count()).where(in_base).group_by(d.c.status)
    counted = {row.status: row[1] for row in await db.connection.execute(by_status)}
    counts: dict[DocumentStatus, int] = {
        status: counted.get(status, 0) for status in get_args(DocumentStatus)
    }
    return DocumentPage(items=items, next_before=next_before, counts=counts)


@dataclass(frozen=True)
class StoredDocument:
    """What the download needs: the document's id and its displayed name."""

    id: UUID
    name: str


async def find_document(db: RequestDb, ctx: KbContext, document_id: UUID) -> StoredDocument | None:
    """The uploaded document `document_id` of the base of `ctx` (organization AND base filtered,
    in addition to RLS), or None: of a Drive document, no original is kept (spec 006, FR-49)."""
    d = tables.documents
    row = (
        await db.connection.execute(
            select(d.c.id, d.c.name)
            .where(d.c.organization_id == ctx.org.organization_id)
            .where(d.c.knowledge_base_id == ctx.knowledge_base_id)
            .where(d.c.id == document_id)
            .where(d.c.drive_item_id.is_(None))
        )
    ).one_or_none()
    return None if row is None else StoredDocument(id=row.id, name=row.name)


@dataclass(frozen=True)
class DriveSource:
    """The file of a Drive document and the rights copied from Drive: never shown before the
    person's own access is checked (`drive_access.FileAccess`)."""

    file_id: str
    acl_emails: tuple[str, ...] = field(repr=False)
    acl_uncertain: bool


async def find_drive_source(db: RequestDb, ctx: KbContext, document_id: UUID) -> DriveSource | None:
    """The file of the Drive document `document_id` of the base of `ctx` (organization AND base
    filtered, in addition to RLS); None for an uploaded or an unknown document."""
    d, i = tables.documents, tables.drive_items
    row = (
        await db.connection.execute(
            select(i.c.file_id, i.c.acl_emails, i.c.acl_uncertain)
            .join(d, and_(d.c.organization_id == i.c.organization_id, d.c.drive_item_id == i.c.id))
            .where(d.c.organization_id == ctx.org.organization_id)
            .where(d.c.knowledge_base_id == ctx.knowledge_base_id)
            .where(d.c.id == document_id)
        )
    ).one_or_none()
    return (
        None if row is None else DriveSource(row.file_id, tuple(row.acl_emails), row.acl_uncertain)
    )


# FR-60, AC-59 (plan « Contrat API »): an original is always a file to save, never a page of the
# application, whatever its type (an HTML or SVG original cannot run in the application's origin).
ATTACHMENT_HEADERS: Final = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox; default-src 'none'",
    "Cache-Control": "no-store",
}


def attachment_disposition(name: str) -> str:
    """`attachment` with the name in UTF-8, percent-encoded (RFC 6266 / 8187): no character of
    the name (`"`, `;`, a line break) can end the header or add a parameter; never `inline`."""
    return f"attachment; filename*=UTF-8''{quote(name, safe='')}"


async def original_response(
    store: OriginalStore, ctx: KbContext, document: StoredDocument
) -> FileResponse:
    """The original as an attachment; 404 `document_not_found` when it is not on disk (destroyed
    as dangerous content, FR-26, AC-45; or deleted meanwhile). Called once the request's
    connection is released: nothing is held while the file is sent."""
    response = await original_file(store, ctx.org.organization_id, document.id, document.name)
    if response is None:
        raise document_not_found()
    return response


async def original_file(
    store: OriginalStore, organization_id: UUID, document_id: UUID, name: str
) -> FileResponse | None:
    """The original, always an attachment that no browser opens; None when it is not on disk."""
    path = store.path_for(organization_id, document_id)
    try:
        stat_result = await anyio.to_thread.run_sync(path.stat)
    except FileNotFoundError:
        return None
    if not S_ISREG(stat_result.st_mode):
        return None
    return FileResponse(
        path,
        stat_result=stat_result,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": attachment_disposition(name),
            **ATTACHMENT_HEADERS,
        },
    )


async def delete_document(
    db: RequestDb, ctx: KbContext, document_id: UUID, *, now: datetime
) -> None:
    """FR-34, FR-35 (plan « Suppression réelle »): the row deleted (organization, base and id
    filtered), its passages and its job by cascade, `document.deleted` audited by id, base, type
    and size (never the name: FR-66). The caller commits, THEN deletes the original. A worker
    finishing its write holds the row (`FOR UPDATE`): the deletion waits for its commit."""
    d = tables.documents
    row = (
        await db.connection.execute(
            delete(d)
            .where(d.c.organization_id == ctx.org.organization_id)
            .where(d.c.knowledge_base_id == ctx.knowledge_base_id)
            .where(d.c.id == document_id)
            .where(d.c.drive_item_id.is_(None))  # FR-15: only the synchronization deletes it
            .returning(d.c.id, d.c.media_type, d.c.size_bytes)
        )
    ).one_or_none()
    if row is None:
        raise document_not_found()
    await audit.record(
        db,
        action="document.deleted",
        outcome="success",
        now=now,
        target_type="document",
        target_id=str(row.id),
        details={
            "document_id": str(row.id),
            "knowledge_base_id": str(ctx.knowledge_base_id),
            "media_type": row.media_type,
            "size_bytes": row.size_bytes,
        },
    )
