"""Documents of a knowledge base: the upload (spec 004, T027 and T028; plan « Dépôt et
contrôles », P3, P4, P5; FR-14 to FR-22, FR-26, FR-66).

One file per request (`POST /knowledge-bases/{kb_id}/documents`), in this order:

1. the gate `require_kb("kb:write")` (a Reader gets 403 and nothing of the body is read: AC-7);
2. `read_upload_headers`, before the body: `X-Upload-Batch-Size` (absent: a single file; not an
   integer from 1 to `UPLOAD_MAX_FILES` -> 422 `too_many_files`, R2), `Content-Length` (absent or
   not a number -> 411 `length_required`; above `UPLOAD_MAX_FILE_BYTES` -> 413 `file_too_large`,
   AC-25), `X-File-Name` (ASCII, percent-encoded UTF-8, then `file_checks.check_file_name` ->
   422 `invalid_file_name`), the extension (`media_type_for` -> 415 `unsupported_format`);
3. the route then RELEASES the request's connection: nothing is held (no connection, no lock on
   the session row) while the body is received, which may take minutes;
4. `receive_body`: the body, streamed to `STAGING_DIR/<random>` with its SHA-256; longer than
   its `Content-Length` -> cut at once, 413; shorter -> 411; the staging file is deleted on any
   failure (« même partiellement »);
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
   `existing_document`) (FR-21: never beyond the base); the document `pending` and its ingestion
   job inserted (FR-20), `document.uploaded` audited (id, base, type, size); the staging file
   renamed into place (`ORIGINALS_DIR/<organization>/<document>`, ids only: FR-19, FR-22) BEFORE
   the commit; if anything fails from there, the commit included, the moved original is deleted.

The answer never waits for the reading of the document (AC-20): the worker takes the job.
"""

import hashlib
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Final
from urllib.parse import unquote
from uuid import UUID, uuid4

import anyio
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.authz import KbContext, knowledge_base_not_found
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.schemas.documents import Document, MediaType
from app.schemas.errors import ExistingDocument
from app.services import audit, knowledge_bases
from app.services.file_checks import (
    FileCheckCode,
    FileCheckError,
    check_content,
    check_file_name,
    media_type_for,
    name_key,
)
from app.services.storage import OriginalStore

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


def _file_name(raw: str | None) -> str:
    """`X-File-Name`: ASCII only (`encodeURIComponent` of the name), percent-decoded as UTF-8."""
    if raw is None or not raw.isascii():
        raise FileCheckError("invalid_file_name")
    try:
        decoded = unquote(raw, encoding="utf-8", errors="strict")
    except UnicodeDecodeError:
        raise FileCheckError("invalid_file_name") from None
    return check_file_name(decoded)


def read_upload_headers(headers: Mapping[str, str], settings: Settings) -> Upload:
    """Steps 2 to 4 of the plan, in its order; raises the `ApiError` of the first failure."""
    raw_batch = headers.get(BATCH_SIZE_HEADER)
    if raw_batch is not None:
        batch = _count(raw_batch)
        if batch is None or not 1 <= batch <= settings.upload_max_files:
            raise too_many_files(settings.upload_max_files)
    raw_length = headers.get("content-length")
    size = _count(raw_length) if raw_length is not None else None
    if size is None:
        raise length_required()
    if size > settings.upload_max_file_bytes:
        raise file_too_large()
    try:
        name = _file_name(headers.get(FILE_NAME_HEADER))
        media_type = media_type_for(name)
    except FileCheckError as error:
        raise check_error(error) from None
    return Upload(name=name, media_type=media_type, size=size)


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


async def receive_body(chunks: AsyncIterator[bytes], store: OriginalStore, size: int) -> Staged:
    """Stream the body to a new staging file, hashing it; never more than `size` bytes are
    written: one byte more and the reading stops (413). Deleted on any failure."""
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
        if received != size:
            raise length_required()
    except BaseException:
        await _discard(path)
        raise
    return Staged(path=path, size=received, sha256=digest.hexdigest())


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


async def _check_room(
    db: RequestDb, ctx: KbContext, upload: Upload, staged: Staged, settings: Settings
) -> None:
    """FR-18 (quota of the organization), then FR-21 (name, then content, in this base only)."""
    d = tables.documents
    organization_id = ctx.org.organization_id
    used = select(func.coalesce(func.sum(d.c.size_bytes), 0)).where(
        d.c.organization_id == organization_id
    )
    if (await db.connection.execute(used)).scalar_one() + staged.size > (
        settings.organization_storage_quota_bytes
    ):
        raise storage_full()
    in_base = (
        select(d.c.id, d.c.name)
        .where(d.c.organization_id == organization_id)
        .where(d.c.knowledge_base_id == ctx.knowledge_base_id)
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
    """Steps 4 to 6, once the headers are read and the request's connection released."""
    staged = await receive_body(chunks, store, upload.size)
    await check_staged(staged, upload, ctx, engine=engine, settings=settings, clock=clock)
    return await create_document(
        staged, upload, ctx, engine=engine, store=store, settings=settings, clock=clock
    )
