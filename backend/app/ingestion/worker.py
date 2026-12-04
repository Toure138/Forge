"""The ingestion worker (spec 004, FR-20, FR-23, FR-27 to FR-35, FR-38; plan « Worker
d'ingestion », P1, P2, P20; T032, T033).

One job at a time:

1. the embedding service must be available (`embedder.available()`), otherwise nothing is
   claimed: an outage consumes no attempt (amended after T001);
2. claim (`jobs.claim`, injected clock), then `jobs.start` under the job's organization: a
   deleted document is dropped, a job beyond `INGESTION_MAX_ATTEMPTS` puts its document in
   `internal_error`, otherwise the document goes `processing`;
3. reading (`runner="inline"`: the reader runs in a thread of this process; the reading child
   comes with T034), at most `READ_TIMEOUT_SECONDS` of the injected clock (`timeout`, no retry);
   a closed `ReadError` puts the document in error with its reason (FR-28); more pages than
   `READ_MAX_PAGES` → `too_long`, whatever the reader (AC-25);
4. chunking (`chunker.chunk`, the embedder's token counter); no passage → `no_text`;
5. embeddings by batches of 8, each batch waiting at most `INGESTION_LEASE_SECONDS`; the service
   failing meanwhile gives the job back (one attempt consumed);
6. all-or-nothing write (`jobs.write_result`, one commit).

While reading and embedding, the lease is renewed every 30 s of the injected clock; a renewal
that finds the document deleted abandons the job at once (AC-41): nothing is written, and the
original is removed if the deletion could not remove it (file in use). Any unexpected exception
gives the job back (`attempts` grows at every claim, up to the limit).

The platform log `forge.ingestion` has closed fields (identifiers, codes, counters, the class
name of an exception): never a document name, a path, a passage text nor an exception message
(the message of a reader's exception may hold the document's content; NFR Observabilité).

This module imports neither `torch` nor `sentence_transformers` nor Docling.
"""

import itertools
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial
from typing import Final, Literal, TypeVar
from uuid import UUID

import anyio
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import Clock
from app.core.config import Settings
from app.ingestion import jobs
from app.ingestion.chunker import ChunkDraft, chunk
from app.ingestion.embedder import Embedder, EmbeddingUnavailable
from app.ingestion.reader import DocumentReader, ParsedDocument, ReadError, ReadLimits
from app.schemas.documents import DocumentErrorReason, MediaType
from app.services import storage
from app.services.storage import OriginalStore

logger = logging.getLogger("forge.ingestion")

Runner = Literal["inline"]
IngestionEvent = Literal[
    "claimed",
    "indexed",
    "failed",
    "retried",
    "abandoned_deleted",
    "lease_lost",
    "timeout",
    "loop_error",
]

LEASE_RENEW_SECONDS: Final = 30
EMBEDDING_BATCH_SIZE: Final = 8
TICK_SECONDS: Final = 0.5  # how often a running reading or batch is checked (real time)

T = TypeVar("T")


def log_event(
    event: IngestionEvent,
    *,
    level: int = logging.INFO,
    organization_id: UUID | None = None,
    document_id: UUID | None = None,
    media_type: MediaType | None = None,
    attempt: int | None = None,
    reason: DocumentErrorReason | None = None,
    duration_ms: int | None = None,
    pages: int | None = None,
    chunks: int | None = None,
    error_class: str | None = None,
) -> None:
    """One `forge.ingestion` record: the event, then the given fields, `name=value`, in a fixed
    order. The fields are closed by this signature: no free text can reach the log."""
    fields = (
        ("organization_id", organization_id),
        ("document_id", document_id),
        ("media_type", media_type),
        ("attempt", attempt),
        ("reason", reason),
        ("duration_ms", duration_ms),
        ("pages", pages),
        ("chunks", chunks),
        ("error_class", error_class),
    )
    given = [(name, value) for name, value in fields if value is not None]
    message = " ".join([event, *(f"{name}=%s" for name, _ in given)])
    logger.log(level, message, *(value for _, value in given))


class _Abandoned(Exception):
    """The job is no longer this worker's: its document was deleted, or its lease was lost."""

    def __init__(self, outcome: Literal["document_deleted", "lease_lost"]) -> None:
        super().__init__(outcome)
        self.outcome = outcome


class _DeadlineExceeded(Exception):
    """A reading or an embedding batch took longer than allowed (injected clock)."""


class _MalformedVectors(Exception):
    """The embedder returned a wrong number of vectors, or vectors of a wrong dimension."""


class _Lease:
    """Renews the job's lease every `LEASE_RENEW_SECONDS` of the injected clock."""

    def __init__(self, worker: "Worker", job: jobs.ClaimedJob) -> None:
        self._worker = worker
        self._job = job
        self._renewed_at = worker.clock.now()

    async def keep_alive(self) -> None:
        now = self._worker.clock.now()
        if now - self._renewed_at < timedelta(seconds=LEASE_RENEW_SECONDS):
            return
        outcome = await jobs.renew_lease(
            self._worker.engine,
            self._job,
            now=now,
            lease_seconds=self._worker.settings.ingestion_lease_seconds,
        )
        if outcome != "renewed":
            raise _Abandoned(outcome)
        self._renewed_at = now


class Worker:
    def __init__(
        self,
        *,
        engine: AsyncEngine,
        store: OriginalStore,
        reader: DocumentReader,
        embedder: Embedder,
        settings: Settings,
        clock: Clock,
        runner: Runner = "inline",
        poll_seconds: float | None = None,
        tick_seconds: float = TICK_SECONDS,
    ) -> None:
        if runner != "inline":
            raise ValueError(f"unknown reader runner {runner!r}")
        self.engine = engine
        self.store = store
        self.reader = reader
        self.embedder = embedder
        self.settings = settings
        self.clock = clock
        self.runner = runner
        self.poll_seconds = (
            poll_seconds if poll_seconds is not None else settings.ingestion_poll_seconds
        )
        self.tick_seconds = tick_seconds
        self.limits = ReadLimits.from_settings(settings)

    async def run(self, *, stop: Callable[[], bool] = lambda: False) -> None:
        """Process jobs until `stop()` is true; wait `poll_seconds` when nothing was claimed. An
        error outside of a job (database or service unreachable) is logged, never fatal."""
        while not stop():
            try:
                worked = await self.process_one()
            except Exception as exc:
                log_event("loop_error", level=logging.ERROR, error_class=type(exc).__name__)
                worked = False
            if not worked:
                await anyio.sleep(self.poll_seconds)

    async def process_one(self) -> bool:
        """Claim and process one job. False when nothing was claimed (service unavailable, or no
        free job)."""
        if not await anyio.to_thread.run_sync(self.embedder.available):
            return False
        job = await jobs.claim(
            self.engine,
            now=self.clock.now(),
            lease_seconds=self.settings.ingestion_lease_seconds,
            max_attempts=self.settings.ingestion_max_attempts,
        )
        if job is None:
            return False
        await self._process(job)
        return True

    async def _process(self, job: jobs.ClaimedJob) -> None:
        begun = self.clock.now()
        _log("claimed", job)
        started = await jobs.start(
            self.engine,
            job,
            now=begun,
            max_attempts=self.settings.ingestion_max_attempts,
            store=self.store,
        )
        if started == "document_deleted":
            _log("abandoned_deleted", job)
            return
        if started == "lease_lost":
            _log("lease_lost", job, level=logging.WARNING)
            return
        if started == "exhausted":
            _log("failed", job, level=logging.WARNING, reason="internal_error")
            return
        media_type = started.media_type
        try:
            await self._index(job, media_type, begun)
        except _Abandoned as abandoned:
            await self._abandon(job, abandoned.outcome, media_type)
        except Exception as exc:
            # The document is not at fault (service down, a bug, a broken pipe): the job is
            # given back, one attempt consumed; beyond the limit, `internal_error` (step 1).
            await jobs.release_lease(self.engine, job)
            _log(
                "retried",
                job,
                level=logging.WARNING,
                media_type=media_type,
                error_class=type(exc).__name__,
            )

    async def _index(self, job: jobs.ClaimedJob, media_type: MediaType, begun: datetime) -> None:
        lease = _Lease(self, job)
        path = self.store.path_for(job.organization_id, job.document_id)
        read = partial(self.reader.read, path, media_type, self.limits)
        try:
            parsed: ParsedDocument = await self._guarded(
                lease, read, timedelta(seconds=self.settings.read_timeout_seconds)
            )
        except ReadError as error:
            await self._fail(job, media_type, error.reason)
            return
        except _DeadlineExceeded:
            await self._fail(job, media_type, "timeout")
            return
        if parsed.page_count > self.settings.read_max_pages:
            await self._fail(job, media_type, "too_long")
            return
        drafts = await anyio.to_thread.run_sync(
            partial(
                chunk,
                parsed,
                self.embedder.count_tokens,
                max_tokens=self.settings.chunk_max_tokens,
                overlap_tokens=self.settings.chunk_overlap_tokens,
            )
        )
        if not drafts:
            await self._fail(job, media_type, "no_text")
            return
        embedded = await self._embed(lease, drafts)
        outcome = await jobs.write_result(
            self.engine,
            job,
            embedded,
            embedding_model=self.embedder.model_id,
            page_count=parsed.page_count,
            now=self.clock.now(),
        )
        if outcome != "written":
            raise _Abandoned(outcome)
        _log(
            "indexed",
            job,
            media_type=media_type,
            duration_ms=_milliseconds(self.clock.now() - begun),
            pages=parsed.page_count,
            chunks=len(embedded),
        )

    async def _embed(self, lease: _Lease, drafts: list[ChunkDraft]) -> list[jobs.EmbeddedChunk]:
        embedded: list[jobs.EmbeddedChunk] = []
        wait = timedelta(seconds=self.settings.ingestion_lease_seconds)
        for batch in itertools.batched(drafts, EMBEDDING_BATCH_SIZE):
            texts = [draft.text for draft in batch]
            try:
                vectors = await self._guarded(
                    lease, partial(self.embedder.embed_documents, texts), wait
                )
            except _DeadlineExceeded:
                raise EmbeddingUnavailable() from None
            if len(vectors) != len(batch) or any(
                len(vector) != self.embedder.dimension for vector in vectors
            ):
                raise _MalformedVectors()
            embedded.extend(
                jobs.EmbeddedChunk(draft, vector)
                for draft, vector in zip(batch, vectors, strict=True)
            )
            await lease.keep_alive()
        return embedded

    async def _guarded(self, lease: _Lease, call: Callable[[], T], limit: timedelta) -> T:
        """Run the blocking `call` in a thread; every `tick_seconds`, renew the lease when due and
        check the injected clock against `limit`. A deletion or a lost lease (`_Abandoned`) or the
        limit (`_DeadlineExceeded`) stops waiting at once: the thread is left to end on its own,
        its result ignored. The call's own exception is re-raised."""
        deadline = self.clock.now() + limit
        outcome: dict[str, object] = {}
        finished = anyio.Event()
        stopped: Exception | None = None

        async def target() -> None:
            try:
                outcome["value"] = await anyio.to_thread.run_sync(call, abandon_on_cancel=True)
            except Exception as exc:
                outcome["error"] = exc
            finally:
                finished.set()

        async with anyio.create_task_group() as group:
            group.start_soon(target)
            while not finished.is_set():
                with anyio.move_on_after(self.tick_seconds):
                    await finished.wait()
                if finished.is_set():
                    break
                if self.clock.now() > deadline:
                    stopped = _DeadlineExceeded()
                else:
                    try:
                        await lease.keep_alive()
                    except _Abandoned as abandoned:
                        stopped = abandoned
                if stopped is not None:
                    group.cancel_scope.cancel()
                    break
        if stopped is not None:
            raise stopped
        if "error" in outcome:
            raise outcome["error"]  # type: ignore[misc]
        return outcome["value"]  # type: ignore[return-value]

    async def _fail(
        self, job: jobs.ClaimedJob, media_type: MediaType, reason: DocumentErrorReason
    ) -> None:
        outcome = await jobs.fail(self.engine, job, reason, now=self.clock.now())
        if outcome != "failed":
            raise _Abandoned(outcome)
        _log(
            "timeout" if reason == "timeout" else "failed",
            job,
            level=logging.WARNING,
            media_type=media_type,
            reason=reason,
        )

    async def _abandon(
        self,
        job: jobs.ClaimedJob,
        outcome: Literal["document_deleted", "lease_lost"],
        media_type: MediaType,
    ) -> None:
        if outcome == "lease_lost":
            _log("lease_lost", job, level=logging.WARNING, media_type=media_type)
            return
        # The deletion is committed; its original may have been left (file in use while read).
        await storage.delete_originals(self.store, job.organization_id, [job.document_id])
        _log("abandoned_deleted", job, media_type=media_type)


def _log(
    event: IngestionEvent,
    job: jobs.ClaimedJob,
    *,
    level: int = logging.INFO,
    media_type: MediaType | None = None,
    reason: DocumentErrorReason | None = None,
    duration_ms: int | None = None,
    pages: int | None = None,
    chunks: int | None = None,
    error_class: str | None = None,
) -> None:
    """An event of `job`: its organization, document and attempt, plus the given fields."""
    log_event(
        event,
        level=level,
        organization_id=job.organization_id,
        document_id=job.document_id,
        media_type=media_type,
        attempt=job.attempts,
        reason=reason,
        duration_ms=duration_ms,
        pages=pages,
        chunks=chunks,
        error_class=error_class,
    )


def _milliseconds(delta: timedelta) -> int:
    return int(delta.total_seconds() * 1000)
