"""The ingestion queue, as the worker uses it (spec 004, FR-29, FR-33, FR-35; plan P1 and
« Worker d'ingestion », steps 1 to 8; T031).

The worker connects as `forge_worker` (RLS forced, no BYPASSRLS). It reserves a job through
`app_claim_ingestion_job` only, WITHOUT any context (the function, owned by `forge_dispatcher`,
returns identifiers and counters only); everything else runs in a transaction set on the
organization of the job (`worker_transaction`), and every statement also filters that
organization explicitly (constitution X).

Rules:

- **Lease.** A claim leases the job for `lease_seconds` from the worker's injected `now` (never the
  database's `now()`); `attempts` grows at every claim. The lease is identified by its token: a
  statement of a worker whose token is no longer the job's (lease expired and taken by another
  worker) changes nothing (`lease_lost`).
- **Deleted document.** Deleting a document deletes its job and its passages by CASCADE: a renewal
  then changes no row (`document_deleted`), and the final write finds no document to lock and
  writes nothing (AC-41).
- **All or nothing** (AC-34). `write_result` is ONE transaction: document locked `FOR UPDATE`,
  passages of any earlier attempt deleted, new passages inserted (`UNIQUE (document_id, ordinal)`
  refuses a duplicate), document `indexed`, job deleted, one COMMIT. Until it, no passage is
  visible.
- **Released lease.** `release_lease` frees the job at once (token and expiry cleared, `attempts`
  kept): the next claim takes it again, at the same instant (plan step 8; a lease set to `now`
  would only be claimable strictly after `now`).
- Lock order: the document, then its job (as the API's deletion, which cascades from the document
  to the job), so a deletion and a worker never deadlock.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, and_, delete, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.db import tables
from app.db.context import worker_transaction
from app.ingestion.chunker import ChunkDraft
from app.schemas.documents import DocumentErrorReason, MediaType
from app.services import audit, storage
from app.services.storage import OriginalStore

RenewOutcome = Literal["renewed", "document_deleted", "lease_lost"]
StartOutcome = Literal["document_deleted", "exhausted", "lease_lost"]
WriteOutcome = Literal["written", "document_deleted", "lease_lost"]
FailOutcome = Literal["failed", "document_deleted", "lease_lost"]

_CLAIM = text(
    "SELECT job_id, organization_id, document_id, attempts, lease_token"
    " FROM app_claim_ingestion_job(:now, :lease_seconds, :max_attempts)"
)

_documents = tables.documents
_jobs = tables.ingestion_jobs
_chunks = tables.chunks


@dataclass(frozen=True)
class ClaimedJob:
    """What the claim returns: identifiers and counters only (never a name nor a content)."""

    job_id: UUID
    organization_id: UUID
    document_id: UUID
    attempts: int  # this claim included
    lease_token: UUID


@dataclass(frozen=True)
class StartedDocument:
    """The document of a started job, read under its organization."""

    knowledge_base_id: UUID
    media_type: MediaType


@dataclass(frozen=True)
class _LockedDocument:
    knowledge_base_id: UUID
    media_type: MediaType
    size_bytes: int


@dataclass(frozen=True)
class EmbeddedChunk:
    """A passage of the chunker and its vector: one row of `chunks`."""

    draft: ChunkDraft
    embedding: Sequence[float]


async def claim(
    engine: AsyncEngine, *, now: datetime, lease_seconds: int, max_attempts: int
) -> ClaimedJob | None:
    """Reserve the oldest free job of any organization (no context: the claim function is the
    only cross-organization access of the worker). `None` when the queue has nothing free."""
    async with engine.begin() as connection:
        row = (
            await connection.execute(
                _CLAIM,
                {"now": now, "lease_seconds": lease_seconds, "max_attempts": max_attempts},
            )
        ).one_or_none()
    if row is None:
        return None
    return ClaimedJob(
        job_id=row.job_id,
        organization_id=row.organization_id,
        document_id=row.document_id,
        attempts=row.attempts,
        lease_token=row.lease_token,
    )


async def start(
    engine: AsyncEngine,
    job: ClaimedJob,
    *,
    now: datetime,
    max_attempts: int,
    store: OriginalStore,
) -> StartedDocument | StartOutcome:
    """Steps 1 to 3, in one transaction under the job's organization:

    - document absent (deleted since the claim) → its job is deleted (already gone by CASCADE),
      then its original, if it is still on disk (`document_deleted`);
    - `attempts > max_attempts` → document `error` / `internal_error`, job deleted (`exhausted`);
    - otherwise → document `processing`; returns its base and media type."""
    async with worker_transaction(engine, job.organization_id) as db:
        document = await _lock_document(db.connection, job)
        if document is None:
            await db.connection.execute(delete(_jobs).where(_job_filter(job)))
        elif not await _holds_lease(db.connection, job):
            return "lease_lost"
        elif job.attempts > max_attempts:
            await _set_error(db.connection, job, "internal_error", now)
            await db.connection.execute(delete(_jobs).where(_job_filter(job)))
            return "exhausted"
        else:
            await db.connection.execute(
                update(_documents)
                .where(_document_filter(job))
                .values(status="processing", updated_at=now)
            )
            return StartedDocument(
                knowledge_base_id=document.knowledge_base_id, media_type=document.media_type
            )
    # Committed: the row is gone for good; its original may have been left (file in use).
    await storage.delete_originals(store, job.organization_id, [job.document_id])
    return "document_deleted"


async def renew_lease(
    engine: AsyncEngine, job: ClaimedJob, *, now: datetime, lease_seconds: int
) -> RenewOutcome:
    """Extend the lease to `now + lease_seconds` (step 4, every 30 s while reading and embedding).
    Zero row: the document was deleted (its job went by CASCADE), or the lease was lost."""
    async with worker_transaction(engine, job.organization_id) as db:
        renewed = await db.connection.execute(
            update(_jobs)
            .where(_job_filter(job), _jobs.c.lease_token == job.lease_token)
            .values(lease_expires_at=now + timedelta(seconds=lease_seconds))
        )
        if renewed.rowcount == 1:
            return "renewed"
        exists = await db.connection.execute(select(_documents.c.id).where(_document_filter(job)))
        return "lease_lost" if exists.first() is not None else "document_deleted"


async def release_lease(engine: AsyncEngine, job: ClaimedJob) -> bool:
    """Free the job at once, its attempt counted (step 8: a failure that is not the document's
    fault). False when the lease is no longer this worker's (nothing changed)."""
    async with worker_transaction(engine, job.organization_id) as db:
        released = await db.connection.execute(
            update(_jobs)
            .where(_job_filter(job), _jobs.c.lease_token == job.lease_token)
            .values(lease_token=None, lease_expires_at=None)
        )
        return bool(released.rowcount == 1)


async def write_result(
    engine: AsyncEngine,
    job: ClaimedJob,
    chunks: Sequence[EmbeddedChunk],
    *,
    embedding_model: str,
    page_count: int | None,
    now: datetime,
) -> WriteOutcome:
    """Step 6, all or nothing (FR-29, AC-34): ONE transaction and one COMMIT that replace the
    document's passages, mark it `indexed` and delete its job. A document deleted meanwhile is
    left alone, and nothing is written (AC-41); so is a lease taken by another worker."""
    async with worker_transaction(engine, job.organization_id) as db:
        connection = db.connection
        document = await _lock_document(connection, job)
        if document is None:
            return "document_deleted"
        if not await _holds_lease(connection, job):
            return "lease_lost"
        await connection.execute(
            delete(_chunks).where(
                _chunks.c.organization_id == job.organization_id,
                _chunks.c.document_id == job.document_id,
            )
        )
        rows = [
            {
                "id": uuid4(),
                "organization_id": job.organization_id,
                # The passage is always in its document's base (the search filters on it).
                "knowledge_base_id": document.knowledge_base_id,
                "document_id": job.document_id,
                "ordinal": chunk.draft.ordinal,
                "text": chunk.draft.text,
                "heading_path": list(chunk.draft.heading_path),
                "page_start": chunk.draft.page_start,
                "page_end": chunk.draft.page_end,
                "location_kind": chunk.draft.location_kind,
                "token_count": chunk.draft.token_count,
                "embedding": list(chunk.embedding),
                "embedding_model": embedding_model,
                "created_at": now,
            }
            for chunk in chunks
        ]
        await _insert_chunks(connection, rows)
        await connection.execute(
            update(_documents)
            .where(_document_filter(job))
            .values(
                status="indexed",
                error_reason=None,
                page_count=page_count,
                indexed_at=now,
                updated_at=now,
            )
        )
        await connection.execute(delete(_jobs).where(_job_filter(job)))
        return "written"


async def fail(
    engine: AsyncEngine, job: ClaimedJob, reason: DocumentErrorReason, *, now: datetime
) -> FailOutcome:
    """Step 7: the document in error with a reason of the closed list (FR-28), its job deleted,
    in one transaction. No retry: a closed reason is the document's own. `dangerous_content` is
    also audited in that transaction (`document.rejected_dangerous`, FR-66, R14: no actor, the
    document by id, base, type and size, never its name); the caller deletes the original after
    the commit (FR-26, FR-36)."""
    async with worker_transaction(engine, job.organization_id) as db:
        document = await _lock_document(db.connection, job)
        if document is None:
            return "document_deleted"
        if not await _holds_lease(db.connection, job):
            return "lease_lost"
        await _set_error(db.connection, job, reason, now)
        await db.connection.execute(delete(_jobs).where(_job_filter(job)))
        if reason == "dangerous_content":
            await audit.record_without_id(
                db,
                action="document.rejected_dangerous",
                outcome="denied",
                now=now,
                target_type="document",
                target_id=str(job.document_id),
                details={
                    "document_id": str(job.document_id),
                    "knowledge_base_id": str(document.knowledge_base_id),
                    "media_type": document.media_type,
                    "size_bytes": document.size_bytes,
                    "reason": reason,
                },
            )
        return "failed"


async def _insert_chunks(connection: AsyncConnection, rows: Sequence[Mapping[str, Any]]) -> None:
    if rows:
        await connection.execute(insert(_chunks), rows)


async def _lock_document(connection: AsyncConnection, job: ClaimedJob) -> _LockedDocument | None:
    row = (
        await connection.execute(
            select(_documents.c.knowledge_base_id, _documents.c.media_type, _documents.c.size_bytes)
            .where(_document_filter(job))
            .with_for_update()
        )
    ).one_or_none()
    if row is None:
        return None
    return _LockedDocument(
        knowledge_base_id=row.knowledge_base_id,
        media_type=row.media_type,
        size_bytes=row.size_bytes,
    )


async def _holds_lease(connection: AsyncConnection, job: ClaimedJob) -> bool:
    held = await connection.execute(
        select(_jobs.c.id)
        .where(_job_filter(job), _jobs.c.lease_token == job.lease_token)
        .with_for_update()
    )
    return held.first() is not None


async def _set_error(
    connection: AsyncConnection, job: ClaimedJob, reason: DocumentErrorReason, now: datetime
) -> None:
    await connection.execute(
        update(_documents)
        .where(_document_filter(job))
        .values(status="error", error_reason=reason, updated_at=now)
    )


def _document_filter(job: ClaimedJob) -> ColumnElement[bool]:
    return and_(
        _documents.c.organization_id == job.organization_id, _documents.c.id == job.document_id
    )


def _job_filter(job: ClaimedJob) -> ColumnElement[bool]:
    return and_(_jobs.c.organization_id == job.organization_id, _jobs.c.id == job.job_id)
