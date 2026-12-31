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
  visible. Each passage carries its search terms (spec 007), computed in that transaction by
  `app_search_vector` from the locked document's name, its headings and its text: the two
  searches switch together.
- **Released lease.** `release_lease` frees the job at once (token and expiry cleared, `attempts`
  kept): the next claim takes it again, at the same instant (plan step 8; a lease set to `now`
  would only be claimable strictly after `now`).
- Lock order: the document, then its job (as the API's deletion, which cascades from the document
  to the job), so a deletion and a worker never deadlock.
- **Drive documents** (spec 006). `start` tells where the content is (`DriveSource`); an indexed
  document stays so while its new version is read (FR-21). Whatever the outcome, it is written
  with the version that was read: when Drive had another one meanwhile, the job stays, for a
  new pass. `refuse` deletes a document whose content an upload would refuse; `defer` gives
  a job back without consuming its attempt.
- **Previews** (spec 028). They are replaced in the transaction that writes the passages, within
  the storage of the organization and of the person (`_store_previews`); a document in error has
  none.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import (
    ColumnElement,
    Text,
    and_,
    bindparam,
    case,
    delete,
    func,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.config import EmbeddingInputPolicy
from app.db import tables
from app.db.context import worker_transaction
from app.ingestion.chunker import ChunkDraft
from app.ingestion.drive_mirror import read_media_type
from app.ingestion.drive_schedule import retry_delay
from app.ingestion.previews import Preview
from app.ingestion.suspension import suspended
from app.schemas.documents import DocumentErrorReason, MediaType
from app.schemas.drive import DriveSkipReason
from app.schemas.previews import ILLUSTRATED
from app.services import audit, storage
from app.services.storage import OriginalStore

RenewOutcome = Literal["renewed", "document_deleted", "lease_lost"]
StartOutcome = Literal["document_deleted", "exhausted", "lease_lost"]
WriteOutcome = Literal["written", "document_deleted", "lease_lost"]
# Spec 028: why the previews of a document, written all the same, were not kept.
NoRoom = Literal["storage_full", "personal_volume_full"]
ContentWriteOutcome = WriteOutcome | NoRoom | Literal["name_changed"]
FailOutcome = Literal["failed", "document_deleted", "lease_lost"]
RefuseOutcome = Literal["refused", "changed", "document_deleted", "lease_lost"]
JobKind = Literal["content", "context", "previews"]
# Spec 011, plan « Réservation et publication »: what a context refresh may find.
ContextStartOutcome = Literal[
    "document_deleted", "lease_lost", "exhausted", "not_indexed", "reingest"
]
ContextPublishOutcome = Literal["written", "document_deleted", "lease_lost", "stale"]
# Spec 028, plan P7: a document whose previews are to make (`not_due`: not any more).
PreviewStartOutcome = Literal["document_deleted", "lease_lost", "not_due", "exhausted"]

_CLAIM = text(
    "SELECT job_id, organization_id, document_id, attempts, lease_token, kind"
    " FROM app_claim_ingestion_job(:now, :lease_seconds, :max_attempts)"
)

_documents = tables.documents
_jobs = tables.ingestion_jobs
_chunks = tables.chunks
_items = tables.drive_items
_previews = tables.document_previews


@dataclass(frozen=True)
class ClaimedJob:
    """What the claim returns: identifiers and counters only (never a name nor a content)."""

    job_id: UUID
    organization_id: UUID
    document_id: UUID
    attempts: int  # this claim included
    lease_token: UUID
    kind: JobKind = "content"


@dataclass(frozen=True)
class DriveSource:
    """The Drive file of a document (spec 006) and the version its mirror had when the job
    started: the one the job reads."""

    item_id: UUID
    mount_id: UUID
    file_id: str
    mime_type: str
    version: str | None
    # Fingerprint of the indexed export; None: the content must be read whatever it is.
    indexed_fingerprint: str | None


@dataclass(frozen=True)
class DriveContent:
    """What was read of a `DriveSource`."""

    source: DriveSource
    sha256: str
    size_bytes: int
    fingerprint: str | None = None  # of the export of a native file (FR-19)


@dataclass(frozen=True)
class NewPreviews:
    """The previews to store, and the room they may take (spec 028, FR-8)."""

    items: Sequence[Preview]
    organization_quota_bytes: int
    personal_quota_bytes: int


@dataclass(frozen=True)
class StartedDocument:
    """The document of a started job, read under its organization. `drive`: where its content
    is, when it was not uploaded. `attachment`: a file attached to a conversation (spec 017), in
    no base, read within lower limits."""

    knowledge_base_id: UUID | None
    media_type: MediaType
    name: str
    drive: DriveSource | None = None
    attachment: bool = False


@dataclass(frozen=True)
class _LockedDocument:
    knowledge_base_id: UUID | None
    conversation_id: UUID | None
    uploaded_by: UUID | None
    name: str
    media_type: MediaType
    size_bytes: int
    status: str
    indexed_at: datetime | None
    drive_item_id: UUID | None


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
        kind=row.kind,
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
    - otherwise → document `processing` (an indexed Drive document stays `indexed`, FR-21);
      returns its base, its media type and its Drive file, if any."""
    async with worker_transaction(engine, job.organization_id) as db:
        document = await _lock_document(db.connection, job)
        if document is None:
            await db.connection.execute(delete(_jobs).where(_job_filter(job)))
        elif not await _holds_lease(db.connection, job):
            return "lease_lost"
        else:
            source, media_type = await _drive_source(db.connection, job, document)
            if job.attempts > max_attempts:
                await _set_error(db.connection, job, "internal_error", now)
                await _end(db.connection, job, source, now)
                return "exhausted"
            if document.status != "indexed":
                await db.connection.execute(
                    update(_documents)
                    .where(_document_filter(job))
                    .values(status="processing", updated_at=now)
                )
            return StartedDocument(
                document.knowledge_base_id,
                media_type,
                document.name,
                source,
                attachment=document.conversation_id is not None,
            )
    # Committed: the row is gone for good; its original may have been left (file in use).
    await storage.delete_originals(store, job.organization_id, [job.document_id])
    return "document_deleted"


@dataclass(frozen=True)
class ContextPassage:
    """A stored passage whose vector a context refresh recomputes: never written back but its
    vector (its identifier, text and source marks stay those of the citations)."""

    chunk_id: UUID
    heading_path: tuple[str, ...]
    text: str


@dataclass(frozen=True)
class ContextSnapshot:
    """What a context refresh read of its document, under the job's lease (spec 011, plan step 2):
    its current name, the version of its index (`indexed_at`) and its passages, in their order.
    `drive`: its Drive file, whose access is checked before the vectors are computed."""

    name: str
    indexed_at: datetime
    passages: tuple[ContextPassage, ...]
    drive: DriveSource | None


async def start_context(
    engine: AsyncEngine,
    job: ClaimedJob,
    *,
    now: datetime,
    max_attempts: int,
    embedding_model: str,
) -> ContextSnapshot | ContextStartOutcome:
    """Spec 011, plan step 2, in one transaction under the job's organization:

    - document absent → its job is gone with it (`document_deleted`);
    - document not indexed (being read again, or in error) → the job is deleted: the content
      ingestion decides (`not_indexed`);
    - `attempts > max_attempts` → the document keeps its last index and is marked to refresh
      again, its job deleted (`exhausted`): never the destructive error of a content job;
    - a passage of another embedding model, or none → the job is deleted: a change of model is a
      full ingestion (`reingest`);
    - otherwise → the snapshot. Nothing of the document is changed."""
    async with worker_transaction(engine, job.organization_id) as db:
        connection = db.connection
        document = await _lock_document(connection, job)
        if document is None:
            await connection.execute(delete(_jobs).where(_job_filter(job)))
            return "document_deleted"
        if not await _holds_lease(connection, job):
            return "lease_lost"
        if document.status != "indexed" or document.indexed_at is None:
            await connection.execute(delete(_jobs).where(_job_filter(job)))
            return "not_indexed"
        if job.attempts > max_attempts:
            await connection.execute(
                update(_documents)
                .where(_document_filter(job))
                .values(embedding_context_stale=True, updated_at=now)
            )
            await connection.execute(delete(_jobs).where(_job_filter(job)))
            return "exhausted"
        rows = (
            await connection.execute(
                select(
                    _chunks.c.id, _chunks.c.heading_path, _chunks.c.text, _chunks.c.embedding_model
                )
                .where(_chunks.c.organization_id == job.organization_id)
                .where(_chunks.c.document_id == job.document_id)
                .order_by(_chunks.c.ordinal, _chunks.c.id)
            )
        ).all()
        if not rows or any(row.embedding_model != embedding_model for row in rows):
            await connection.execute(delete(_jobs).where(_job_filter(job)))
            return "reingest"
        source, _ = await _drive_source(connection, job, document)
        return ContextSnapshot(
            name=document.name,
            indexed_at=document.indexed_at,
            passages=tuple(
                ContextPassage(row.id, tuple(row.heading_path), row.text) for row in rows
            ),
            drive=source,
        )


async def publish_context(
    engine: AsyncEngine,
    job: ClaimedJob,
    snapshot: ContextSnapshot,
    vectors: Sequence[Sequence[float]],
    *,
    embedding_input_policy: EmbeddingInputPolicy,
    now: datetime,
) -> ContextPublishOutcome:
    """Spec 011, plan steps 3 and 4: ONE transaction, the document locked before the job. Unless
    the snapshot is out of date (`stale`: renamed, read again, its passages replaced), only
    `chunks.embedding` changes, then the document's policy and refresh flag, and the job ends.
    Identifiers, texts, source marks and search terms are kept (the citations stay valid)."""
    if len(vectors) != len(snapshot.passages):
        raise ValueError("one vector per passage")
    async with worker_transaction(engine, job.organization_id) as db:
        connection = db.connection
        document = await _lock_document(connection, job)
        if document is None:
            return "document_deleted"
        if not await _holds_lease(connection, job):
            return "lease_lost"
        if (
            document.name != snapshot.name
            or document.status != "indexed"
            or document.indexed_at != snapshot.indexed_at
        ):
            return "stale"
        current = (
            (
                await connection.execute(
                    select(_chunks.c.id)
                    .where(_chunks.c.organization_id == job.organization_id)
                    .where(_chunks.c.document_id == job.document_id)
                    .order_by(_chunks.c.ordinal, _chunks.c.id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        if list(current) != [passage.chunk_id for passage in snapshot.passages]:
            return "stale"
        await connection.execute(
            update(_chunks)
            .where(_chunks.c.organization_id == job.organization_id)
            .where(_chunks.c.document_id == job.document_id)
            .where(_chunks.c.id == bindparam("refreshed_id"))
            .values(embedding=bindparam("refreshed_embedding", type_=_chunks.c.embedding.type)),
            [
                {"refreshed_id": passage.chunk_id, "refreshed_embedding": list(vector)}
                for passage, vector in zip(snapshot.passages, vectors, strict=True)
            ],
        )
        await connection.execute(
            update(_documents)
            .where(_document_filter(job))
            .values(
                embedding_input_policy=embedding_input_policy,
                embedding_context_stale=False,
                updated_at=now,
            )
        )
        await connection.execute(delete(_jobs).where(_job_filter(job)))
        return "written"


@dataclass(frozen=True)
class PreviewSource:
    """An indexed document whose previews were never made (spec 028, plan P7)."""

    media_type: MediaType
    page_count: int
    indexed_at: datetime


async def start_previews(
    engine: AsyncEngine, job: ClaimedJob, *, now: datetime, max_attempts: int
) -> PreviewSource | PreviewStartOutcome:
    """A `previews` job, in one transaction: nothing of its document changes here. One that has no
    preview to make any more loses its job; so does one that failed too often, for good."""
    async with worker_transaction(engine, job.organization_id) as db:
        connection = db.connection
        document = await _lock_document(connection, job)
        if document is None:
            await connection.execute(delete(_jobs).where(_job_filter(job)))
            return "document_deleted"
        if not await _holds_lease(connection, job):
            return "lease_lost"
        read = (
            await connection.execute(
                select(_documents.c.page_count, _documents.c.previews_made_at).where(
                    _document_filter(job)
                )
            )
        ).one()
        if (
            document.status != "indexed"
            or document.indexed_at is None
            or document.drive_item_id is not None
            or document.media_type not in ILLUSTRATED
            or read.previews_made_at is not None
        ):
            await connection.execute(delete(_jobs).where(_job_filter(job)))
            return "not_due"
        if job.attempts > max_attempts:
            await _store_previews(connection, job, document, None, now)
            await connection.execute(delete(_jobs).where(_job_filter(job)))
            return "exhausted"
        return PreviewSource(document.media_type, read.page_count or 1, document.indexed_at)


async def write_previews(
    engine: AsyncEngine,
    job: ClaimedJob,
    source: PreviewSource,
    previews: NewPreviews | None,
    *,
    now: datetime,
) -> ContextPublishOutcome | NoRoom:
    """The previews of a `previews` job, and nothing else of its document. Read again meanwhile
    (`stale`), the document has those of its new reading: nothing is written."""
    async with worker_transaction(engine, job.organization_id) as db:
        connection = db.connection
        document = await _lock_document(connection, job)
        if document is None:
            return "document_deleted"
        if not await _holds_lease(connection, job):
            return "lease_lost"
        fresh = document.status == "indexed" and document.indexed_at == source.indexed_at
        no_room = None
        if fresh:
            no_room = await _store_previews(connection, job, document, previews, now)
        await connection.execute(delete(_jobs).where(_job_filter(job)))
        return (no_room or "written") if fresh else "stale"


async def renew_lease(
    engine: AsyncEngine, job: ClaimedJob, *, now: datetime, lease_seconds: int
) -> RenewOutcome:
    """Extend the lease to `now + lease_seconds` (step 4, every 30 s while reading and embedding).
    Zero row: the document was deleted (its job went by CASCADE), or the lease was lost; also told
    of an organization whose deletion is asked (spec 030), whose job is given back (`defer`)."""
    async with worker_transaction(engine, job.organization_id) as db:
        if await suspended(db.connection, job.organization_id):
            return "lease_lost"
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
    media_type: MediaType | None = None,
    content: DriveContent | None = None,
    embedding_input_policy: EmbeddingInputPolicy = "raw-v1",
    expected_name: str | None = None,
    previews: NewPreviews | None = None,
) -> ContentWriteOutcome:
    """Step 6, all or nothing (FR-29, AC-34): ONE transaction and one COMMIT that replace the
    document's passages, mark it `indexed` and delete its job. A document deleted meanwhile is
    left alone, and nothing is written (AC-41); so is a lease taken by another worker. Of a Drive
    document, `content` and `media_type` are what was read. `NoRoom`: all of this is written, but
    none of the `previews`."""
    async with worker_transaction(engine, job.organization_id) as db:
        connection = db.connection
        document = await _lock_document(connection, job)
        if document is None:
            return "document_deleted"
        if not await _holds_lease(connection, job):
            return "lease_lost"
        if embedding_input_policy == "context-v1" and document.name != expected_name:
            return "name_changed"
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
                # Of an attached file (spec 017): its conversation and its author instead.
                "conversation_id": document.conversation_id,
                "user_id": document.uploaded_by if document.conversation_id is not None else None,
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
                # The search terms (spec 007, P8): of the locked document's name, the headings
                # and the text, computed by the SQL function in this same transaction.
                **_terms_of(document.name, chunk),
            }
            for chunk in chunks
        ]
        await _insert_chunks(connection, rows)
        no_room = await _store_previews(connection, job, document, previews, now)
        read: dict[str, Any] = {}
        if content is not None:
            read = {
                "sha256": content.sha256,
                "size_bytes": content.size_bytes,
                "media_type": media_type or document.media_type,
            }
        await connection.execute(
            update(_documents)
            .where(_document_filter(job))
            .values(
                status="indexed",
                error_reason=None,
                page_count=page_count,
                indexed_at=now,
                updated_at=now,
                embedding_input_policy=embedding_input_policy,
                embedding_context_stale=False,
                **read,
            )
        )
        if content is None:
            await _end(connection, job, None, now)
        else:
            await _end(connection, job, content.source, now, fingerprint=content.fingerprint)
        return no_room or "written"


async def fail(
    engine: AsyncEngine,
    job: ClaimedJob,
    reason: DocumentErrorReason,
    *,
    now: datetime,
    source: DriveSource | None = None,
) -> FailOutcome:
    """Step 7: the document in error with a reason of the closed list (FR-28), its job deleted,
    in one transaction. No retry: a closed reason is the document's own. `dangerous_content` is
    also audited in that transaction (`document.rejected_dangerous`, FR-66, R14: no actor, the
    document by id, base, type and size, never its name); the caller deletes the original after
    the commit (FR-26, FR-36). A file attached to a conversation is private: the organization's
    audit log never tells of it (spec 017, FR-27). Of a Drive document, the passages of an earlier
    version are deleted too (spec 006, FR-21)."""
    async with worker_transaction(engine, job.organization_id) as db:
        document = await _lock_document(db.connection, job)
        if document is None:
            return "document_deleted"
        if not await _holds_lease(db.connection, job):
            return "lease_lost"
        await _set_error(db.connection, job, reason, now)
        await _end(db.connection, job, source, now)
        if reason == "dangerous_content" and document.conversation_id is None:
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


async def refuse(
    engine: AsyncEngine,
    job: ClaimedJob,
    source: DriveSource,
    reason: DriveSkipReason,
    *,
    now: datetime,
) -> RefuseOutcome:
    """Spec 006, precision 1: the content of a Drive file is one that an upload would refuse. In
    one transaction, its document is deleted (with its passages and this job) and the file counted
    as ignored; `drive_document.deleted` when a version of it had been indexed. `changed`: Drive has
    another version since; nothing is decided of this one, and the job stays."""
    async with worker_transaction(engine, job.organization_id) as db:
        document = await _lock_document(db.connection, job)
        if document is None:
            return "document_deleted"
        if not await _holds_lease(db.connection, job):
            return "lease_lost"
        if not await _settle(db.connection, job, source, now, indexed_version=None):
            return "changed"
        await db.connection.execute(
            update(_items).where(_item_filter(job, source)).values(skip_reason=reason)
        )
        await db.connection.execute(delete(_documents).where(_document_filter(job)))
        if document.indexed_at is not None:
            await audit.record_without_id(
                db,
                action="drive_document.deleted",
                outcome="success",
                now=now,
                target_type="drive_mount",
                target_id=str(source.mount_id),
                details={
                    "document_id": str(job.document_id),
                    "mount_id": str(source.mount_id),
                    "reason": "content_refused",
                },
            )
        return "refused"


async def unchanged(
    engine: AsyncEngine, job: ClaimedJob, source: DriveSource, *, now: datetime
) -> WriteOutcome:
    """FR-19: the new version of a native file has the content already indexed. The document and
    its passages stay as they are."""
    async with worker_transaction(engine, job.organization_id) as db:
        if await _lock_document(db.connection, job) is None:
            return "document_deleted"
        if not await _holds_lease(db.connection, job):
            return "lease_lost"
        await _end(db.connection, job, source, now, fingerprint=source.indexed_fingerprint)
        return "written"


async def defer(
    engine: AsyncEngine, job: ClaimedJob, until: datetime, *, now: datetime, failed: bool = False
) -> bool:
    """Give the job back until `until`, its attempt not counted: nothing was read of the document
    (spec 006: suspended or delayed mount, failure of Google; spec 030: suspended organization).
    False, and nothing changed, if the lease was lost. `failed`: Google failed on this very content,
    and `until` is when its mount is tried again; from its second failure in a row, it comes after
    that, so that a file that always fails does not hold the others back."""
    async with worker_transaction(engine, job.organization_id) as db:
        if await _lock_document(db.connection, job) is None:
            return False
        if not await _leased(db.connection, job):
            return False
        deferrals = (
            await db.connection.execute(select(_jobs.c.deferrals).where(_job_filter(job)))
        ).scalar_one()
        if failed:
            if deferrals:
                until += retry_delay(deferrals - 1)
            deferrals += 1
        await db.connection.execute(
            update(_jobs)
            .where(_job_filter(job))
            .values(
                available_at=until,
                deferrals=deferrals,
                attempts=func.greatest(_jobs.c.attempts - 1, 0),
                lease_token=None,
                lease_expires_at=None,
            )
        )
        await db.connection.execute(
            update(_documents)
            .where(_document_filter(job), _documents.c.status == "processing")
            .values(status="pending", updated_at=now)
        )
        return True


async def _drive_source(
    connection: AsyncConnection, job: ClaimedJob, document: _LockedDocument
) -> tuple[DriveSource | None, MediaType]:
    """The Drive file of the document and the type to read it as: its name may have changed since
    the document was created."""
    if document.drive_item_id is None:
        return None, document.media_type
    item = (
        await connection.execute(
            select(
                _items.c.mount_id,
                _items.c.file_id,
                _items.c.mime_type,
                _items.c.name,
                _items.c.remote_version,
                _items.c.content_fingerprint,
            )
            .where(_items.c.organization_id == job.organization_id)
            .where(_items.c.id == document.drive_item_id)
        )
    ).one()
    source = DriveSource(
        item_id=document.drive_item_id,
        mount_id=item.mount_id,
        file_id=item.file_id,
        mime_type=item.mime_type,
        version=item.remote_version,
        indexed_fingerprint=item.content_fingerprint if document.status == "indexed" else None,
    )
    return source, read_media_type(item.mime_type, item.name) or document.media_type


async def _end(
    connection: AsyncConnection,
    job: ClaimedJob,
    source: DriveSource | None,
    now: datetime,
    *,
    fingerprint: str | None = None,
) -> None:
    """The document is indexed (`fingerprint`: of its export) or in error: its job is deleted,
    unless its Drive file has another version than the one read."""
    if source is None or await _settle(
        connection, job, source, now, indexed_version=source.version, fingerprint=fingerprint
    ):
        await connection.execute(delete(_jobs).where(_job_filter(job)))


async def _settle(
    connection: AsyncConnection,
    job: ClaimedJob,
    source: DriveSource,
    now: datetime,
    *,
    indexed_version: str | None,
    fingerprint: str | None = None,
) -> bool:
    """Write in the mirror the version that was dealt with. False when Drive has another one
    since: the job is then free again, its attempts and its failures forgotten."""
    current = (
        await connection.execute(
            update(_items)
            .where(_item_filter(job, source))
            .values(
                indexed_version=indexed_version, content_fingerprint=fingerprint, updated_at=now
            )
            .returning(_items.c.remote_version)
        )
    ).scalar_one()
    if current == source.version:
        return True
    await connection.execute(
        update(_jobs)
        .where(_job_filter(job))
        .values(attempts=0, deferrals=0, lease_token=None, lease_expires_at=None)
    )
    return False


# The search terms of a passage (spec 007, plan P8): `app_search_vector` (migration 0008), the only
# source of the terms, evaluated by Postgres for each inserted row.
_SEARCH_VECTOR = func.app_search_vector(
    bindparam("terms_name", type_=Text),
    bindparam("terms_headings", type_=ARRAY(Text)),
    bindparam("terms_text", type_=Text),
)


def _terms_of(document_name: str, chunk: EmbeddedChunk) -> dict[str, Any]:
    """The parameters of `_SEARCH_VECTOR` for one passage."""
    return {
        "terms_name": document_name,
        "terms_headings": list(chunk.draft.heading_path),
        "terms_text": chunk.draft.text,
    }


async def _insert_chunks(connection: AsyncConnection, rows: Sequence[Mapping[str, Any]]) -> None:
    if rows:
        await connection.execute(insert(_chunks).values(search_vector=_SEARCH_VECTOR), rows)


async def insert_passages(
    connection: AsyncConnection,
    drafts: Sequence[ChunkDraft],
    *,
    document_name: str,
    organization_id: UUID,
    conversation_id: UUID,
    user_id: UUID,
    document_id: UUID,
    now: datetime,
) -> None:
    """The passages of a file read during its upload (spec 047), written by the API in the
    transaction that adds it: with their words, without a vector nor a job."""
    rows = [
        {
            "id": uuid4(),
            "organization_id": organization_id,
            "conversation_id": conversation_id,
            "user_id": user_id,
            "document_id": document_id,
            "ordinal": draft.ordinal,
            "text": draft.text,
            "heading_path": list(draft.heading_path),
            "page_start": draft.page_start,
            "page_end": draft.page_end,
            "location_kind": draft.location_kind,
            "token_count": draft.token_count,
            "created_at": now,
            "terms_name": document_name,
            "terms_headings": list(draft.heading_path),
            "terms_text": draft.text,
        }
        for draft in drafts
    ]
    await _insert_chunks(connection, rows)


async def _store_previews(
    connection: AsyncConnection,
    job: ClaimedJob,
    document: _LockedDocument,
    previews: NewPreviews | None,
    now: datetime,
) -> NoRoom | None:
    """Replace the previews of the locked document (spec 028, plan P5), or keep none of them when
    they do not fit. Either way, they were made: the backfill does not come back to it."""
    await _delete_previews(connection, job)
    items = previews.items if previews is not None else ()
    size = sum(len(item.content) for item in items)
    no_room = None
    if previews is not None and items:
        no_room = await _room_for(connection, job, document, previews, size)
    if items and no_room is None:
        await connection.execute(
            insert(_previews),
            [
                {
                    "id": uuid4(),
                    "organization_id": job.organization_id,
                    "document_id": job.document_id,
                    "page": item.page,
                    "kind": item.kind,
                    "media_type": "image/jpeg",
                    "width": item.width,
                    "height": item.height,
                    "content": item.content,
                    "created_at": now,
                }
                for item in items
            ],
        )
    await connection.execute(
        update(_documents)
        .where(_document_filter(job))
        .values(preview_bytes=0 if no_room is not None else size, previews_made_at=now)
    )
    return no_room


async def _room_for(
    connection: AsyncConnection,
    job: ClaimedJob,
    document: _LockedDocument,
    previews: NewPreviews,
    size: int,
) -> NoRoom | None:
    """FR-8: `size` more bytes, on top of the originals and of the previews of the OTHER documents
    (those of this one were just deleted). Nothing is counted for the documents of Drive."""
    d = _documents.c
    old = case((d.id == job.document_id, 0), else_=d.preview_bytes)
    used = select(func.coalesce(func.sum(d.size_bytes + old), 0)).where(
        d.organization_id == job.organization_id, d.drive_item_id.is_(None)
    )
    if (await connection.execute(used)).scalar_one() + size > previews.organization_quota_bytes:
        return "storage_full"
    if document.conversation_id is not None:
        personal = used.where(d.conversation_id.is_not(None), d.uploaded_by == document.uploaded_by)
        if (await connection.execute(personal)).scalar_one() + size > previews.personal_quota_bytes:
            return "personal_volume_full"
    return None


async def _delete_previews(connection: AsyncConnection, job: ClaimedJob) -> None:
    await connection.execute(
        delete(_previews).where(
            _previews.c.organization_id == job.organization_id,
            _previews.c.document_id == job.document_id,
        )
    )


async def _lock_document(connection: AsyncConnection, job: ClaimedJob) -> _LockedDocument | None:
    row = (
        await connection.execute(
            select(
                _documents.c.knowledge_base_id,
                _documents.c.conversation_id,
                _documents.c.uploaded_by,
                _documents.c.name,
                _documents.c.media_type,
                _documents.c.size_bytes,
                _documents.c.status,
                _documents.c.indexed_at,
                _documents.c.drive_item_id,
            )
            .where(_document_filter(job))
            .with_for_update()
        )
    ).one_or_none()
    if row is None:
        return None
    return _LockedDocument(**row._mapping)


async def _holds_lease(connection: AsyncConnection, job: ClaimedJob) -> bool:
    """Whether the work on `job` may go on: its lease is this worker's, and its organization is not
    about to be deleted (spec 030). Nothing is written otherwise."""
    return await _leased(connection, job) and not await suspended(connection, job.organization_id)


async def _leased(connection: AsyncConnection, job: ClaimedJob) -> bool:
    held = await connection.execute(
        select(_jobs.c.id)
        .where(_job_filter(job), _jobs.c.lease_token == job.lease_token)
        .with_for_update()
    )
    return held.first() is not None


async def _set_error(
    connection: AsyncConnection, job: ClaimedJob, reason: DocumentErrorReason, now: datetime
) -> None:
    """The document in error, without any passage (an earlier version of a Drive document) nor
    any preview (spec 028, FR-7)."""
    await _delete_previews(connection, job)
    await connection.execute(
        delete(_chunks).where(
            _chunks.c.organization_id == job.organization_id,
            _chunks.c.document_id == job.document_id,
        )
    )
    await connection.execute(
        update(_documents)
        .where(_document_filter(job))
        .values(status="error", error_reason=reason, preview_bytes=0, updated_at=now)
    )


def _document_filter(job: ClaimedJob) -> ColumnElement[bool]:
    return and_(
        _documents.c.organization_id == job.organization_id, _documents.c.id == job.document_id
    )


def _job_filter(job: ClaimedJob) -> ColumnElement[bool]:
    return and_(_jobs.c.organization_id == job.organization_id, _jobs.c.id == job.job_id)


def _item_filter(job: ClaimedJob, source: DriveSource) -> ColumnElement[bool]:
    return and_(_items.c.organization_id == job.organization_id, _items.c.id == source.item_id)
