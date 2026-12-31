"""The ingestion worker (spec 004, FR-20, FR-23, FR-27 to FR-35, FR-38; plan « Worker
d'ingestion », P1, P2, P20; T032 to T036, T038b).

One job at a time:

1. the embedding service must be available (`embedder.available()`), otherwise nothing is
   claimed: an outage consumes no attempt (amended after T001);
2. claim (`jobs.claim`, injected clock), then `jobs.start` under the job's organization: a
   deleted document is dropped, a job beyond `INGESTION_MAX_ATTEMPTS` puts its document in
   `internal_error`, otherwise the document goes `processing`;
3. reading, after the prechecks (`archive_limits.precheck`: bombs, passwords, pages; FR-26),
   either in the reading child (`runner="process"`, `reader_process.ReaderProcess`: `spawn`,
   network guard, started on demand, killed and replaced after an incident, recycled, stopped
   when idle; T034) or in a thread of this process (`runner="inline"`, tests only); at most
   `READ_TIMEOUT_SECONDS` of the injected clock (`timeout`, no retry, child killed); a closed
   `ReadError` puts the document in error with its reason (FR-28); more pages than
   `READ_MAX_PAGES` → `too_long`, whatever the reader (AC-25);
4. chunking (`chunker.chunk`, the embedder's token counter); no passage → `no_text`;
5. embeddings by batches of 8, each batch waiting at most `INGESTION_LEASE_SECONDS`; the service
   failing meanwhile gives the job back (one attempt consumed);
6. all-or-nothing write (`jobs.write_result`, one commit).

While reading and embedding, the lease is renewed every 30 s of the injected clock; a renewal
that finds the document deleted abandons the job at once (AC-41): nothing is written, and the
original is removed if the deletion could not remove it (file in use). Any unexpected exception
gives the job back (`attempts` grows at every claim, up to the limit); a crashed child is
`reader_crashed`.

Spec 006: the content of a Drive document is not stored; it is fetched first, with the token of
the holder of its mount (`drive_sync.content_access`, `drive_fetch`), read from the staging area
like an original, and its copy removed whatever happens. When no content waits, the worker
synchronizes one due mount (`drive_sync`). Drive and its network are never in the reading child.

Spec 007 (plan P9): when there is neither content nor folder to synchronize, the worker gives
their search terms to one batch of the passages written before migration 0008
(`search_backfill`): no original read, no vector computed (the embedding service may be stopped),
no call to Google. Once every organization is done, it remembers it until its next start: no
passage without terms can appear again (`ck_chunks_search_vector`).

Spec 028 (plan P5): once a PDF or an image is read, unless it comes from Drive, the reading child
makes its previews, in a directory of the staging area removed whatever happens. They never fail
the document: too long, a crash or an answer refused, and it is indexed without any.

Spec 018 (FR-18, FR-19): BESIDE this loop, a task ends the runs of workflows whose approval is
overdue (`workflow_expiry`), and the batches of emails that nobody follows any more
(`email_expiry`, spec 041) and the rules that are over (spec 045), when the worker starts, then
every five minutes of the injected clock:
a long reading does not delay it. An error is logged and stops neither the task nor the worker. A
run that cannot be ended is passed over until the next pass, and holds no other back. The worker
stops once the transaction in progress is over.

The platform log `forge.ingestion` has closed fields (identifiers, codes, counters, the class
name of an exception and its stack frames as `module:function:line`): never a document name, a
path, a passage text, an exception message nor a variable's value (the message of a reader's
exception may hold the document's content; NFR Observabilité).

Started by `python -m app.ingestion.worker` (`main`): the local models must be present
(`local_models.present`), otherwise an explicit message and exit code 1 (FR-30, AC-35); no model is
loaded at startup (the reading child starts with the first document). The embedder of production
is `EmbeddingClient` (the embedding service, P20; T038b), counting tokens with bge-m3's local
tokenizer. The loop runs on the selector
loop (psycopg async under Windows), as `forge_worker` (`DATABASE_WORKER_URL`). It sweeps the
orphaned originals when it starts, then every `SWEEP_EVERY` of the injected clock.

This module imports neither `torch` nor `sentence_transformers` nor Docling.
"""

import asyncio
import itertools
import logging
import math
import os
import sys
from collections.abc import Awaitable, Callable, Coroutine, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any, Final, Literal, TypeVar
from uuid import UUID

import anyio
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.aio import ensure_selector_event_loop, selector_loop_factory
from app.core.clock import Clock, SystemClock
from app.core.config import Settings, get_settings
from app.core.llm import PLATFORM_CATALOG, Catalog
from app.core.security_log import hide_request_addresses
from app.db import tables
from app.db.context import worker_transaction
from app.db.engine import create_engine
from app.drive.client import DriveError, is_refusal
from app.drive.log import log_event as log_drive_event
from app.drive.transport import GoogleOnlyTransport
from app.ingestion import (
    conversation_expiry,
    drive_fetch,
    email_expiry,
    jobs,
    local_models,
    organization_erasure,
    previews,
    search_backfill,
    support_end,
    workflow_expiry,
)
from app.ingestion.chunker import ChunkDraft, chunk
from app.ingestion.drive_schedule import retry_delay
from app.ingestion.drive_sync import ContentAccess, DriveSync, purge_due
from app.ingestion.embedder import Embedder, EmbeddingUnavailable, TokenCounter, model_dir
from app.ingestion.embedding_input import prepare_embedding_input
from app.ingestion.embedding_service import EmbeddingClient
from app.ingestion.previews import Preview, PreviewLimits, PreviewManifest, PreviewSkip
from app.ingestion.reader import DocumentReader, ParsedDocument, ReadError, ReadLimits
from app.ingestion.reader_process import (
    ReaderCrashed,
    ReaderFactory,
    ReaderFailed,
    ReaderProcess,
    checked_read,
    stack_frames,
)
from app.registry.client import Registry
from app.registry.reading import RegistryError, RegistryProblem
from app.registry.sync import run_if_due
from app.schemas.documents import DocumentErrorReason, MediaType
from app.schemas.previews import ILLUSTRATED
from app.services import storage
from app.services.storage import OriginalStore

logger = logging.getLogger("forge.ingestion")

Runner = Literal["inline", "process"]
IngestionEvent = Literal[
    "claimed",
    "indexed",
    "failed",
    "retried",
    "reader_crashed",
    "network_blocked",
    "abandoned_deleted",
    "lease_lost",
    "timeout",
    "loop_error",
    "orphan_removed",
    # Spec 006: a Drive file whose content is refused (the file is ignored), is the one already
    # indexed, or cannot be read for now.
    "content_refused",
    "unchanged",
    "put_off",
    # Spec 007: a batch of the backfill of the search terms, and the end of an organization's.
    "search_terms_batch",
    "search_terms_done",
    # Spec 011: a document renamed while its vectors were computed (computed again), and the
    # outcomes of a context refresh (closed reasons, identifiers and counters only).
    "embedding_name_changed",
    "context_refreshed",
    "context_stale",
    "context_retried",
    "context_exhausted",
    "context_not_indexed",
    "attachment_expired",  # spec 047
    "agent_guide_expired",  # spec 049
    "context_reingest",
    # Spec 018: a run of a workflow whose approval was overdue, and a pass that failed.
    "workflow_run_expired",
    "workflow_expiry_error",
    "email_batch_expired",
    "email_rule_expired",
    "email_expiry_error",
    "registry_copied",
    "registry_copy_error",
    "conversation_expired",
    "conversation_expiry_error",
    # Spec 030: an organization erased for good, one whose files are in use, and a failure.
    "organization_erased",
    "organization_erasure_locked",
    "organization_erasure_error",
    "support_end_error",  # spec 031
    # Spec 028: the previews of a document, or why it has none.
    "previews_made",
    "previews_none",
]
# Why a document has no preview at all.
NoPreviews = Literal[
    "time_limit",
    "reader_crashed",
    "invalid_output",
    "failed",
    "storage_full",
    "personal_volume_full",
    "original_missing",
]

LEASE_RENEW_SECONDS: Final = 30
EMBEDDING_BATCH_SIZE: Final = 8
TICK_SECONDS: Final = 0.5  # how often a running reading or batch is checked (real time)
# Beyond the time the child gives itself to make the previews, it is killed.
PREVIEW_KILL_GRACE: Final = timedelta(seconds=30)
SWEEP_EVERY: Final = timedelta(minutes=10)
REGISTRY_EVERY_SECONDS: Final = 15.0  # to see that an update was asked
# A file of the originals' folder younger than this is never swept: an upload moves its original
# into place BEFORE its row is committed (`services/documents.py`).
ORPHAN_MIN_AGE: Final = timedelta(hours=1)
# The reader of production (T037): imported by the reading child only.
DOCLING_READER: Final = "app.ingestion.docling_reader:create"

T = TypeVar("T")


def log_event(
    event: IngestionEvent,
    *,
    level: int = logging.INFO,
    organization_id: UUID | None = None,
    document_id: UUID | None = None,
    media_type: MediaType | None = None,
    attempt: int | None = None,
    reason: DocumentErrorReason | NoPreviews | None = None,
    duration_ms: int | None = None,
    pages: int | None = None,
    previews: int | None = None,
    thumbnails: int | None = None,
    preview_bytes: int | None = None,
    skipped: Mapping[PreviewSkip, int] | None = None,
    chunks: int | None = None,
    remaining: int | None = None,
    context_omitted: int | None = None,
    connections: int | None = None,
    conversations: int | None = None,
    files: int | None = None,
    guides: int | None = None,
    servers: int | None = None,
    problem: RegistryProblem | None = None,
    retention_days: int | None = None,
    sqlstate: str | None = None,
    error_class: str | None = None,
    stack: Sequence[str] | None = None,
) -> None:
    """One `forge.ingestion` record: the event, then the given fields, `name=value`, in a fixed
    order. The fields are closed by this signature: no free text can reach the log. `stack` is
    a list of `module:function:line` (`reader_process.stack_frames`), written comma-separated;
    `skipped`, the pages without a preview by closed reason."""
    fields = (
        ("organization_id", organization_id),
        ("document_id", document_id),
        ("media_type", media_type),
        ("attempt", attempt),
        ("reason", reason),
        ("duration_ms", duration_ms),
        ("pages", pages),
        ("previews", previews),
        ("thumbnails", thumbnails),
        ("bytes", preview_bytes),
        *((f"skipped_{name}", count) for name, count in sorted((skipped or {}).items())),
        ("chunks", chunks),
        ("remaining", remaining),
        ("context_omitted", context_omitted),
        ("connections", connections),
        ("conversations", conversations),
        ("files", files),
        ("guides", guides),
        ("servers", servers),
        ("problem", problem),
        ("retention_days", retention_days),
        ("sqlstate", sqlstate),
        ("error_class", error_class),
        ("stack", ",".join(stack) if stack else None),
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


class _PutOff(Exception):
    """The content of a Drive document cannot be fetched before `until`. `failed`: Google was
    asked for it, and failed."""

    def __init__(self, until: datetime, *, failed: bool = False) -> None:
        super().__init__()
        self.until = until
        self.failed = failed


class _MalformedVectors(Exception):
    """The embedder returned a wrong number of vectors, or vectors of a wrong dimension."""


@dataclass(frozen=True)
class _Limits:
    """What one document may cost: the limits of the reader, and the time it may take."""

    read: ReadLimits
    timeout: timedelta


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
        reader: DocumentReader | ReaderFactory,
        embedder: Embedder,
        settings: Settings,
        clock: Clock,
        runner: Runner = "process",
        poll_seconds: float | None = None,
        tick_seconds: float = TICK_SECONDS,
        drive_transport: httpx.AsyncBaseTransport | None = None,
        catalog: Catalog = PLATFORM_CATALOG,
        registry: Registry | None = None,
    ) -> None:
        """`runner="process"` reads in a child built from `reader`, a `ReaderFactory`;
        `runner="inline"` (tests) calls `reader`, a `DocumentReader`, in a thread.
        `drive_transport` (tests): what sends the requests to Google instead of the network.
        `catalog`: names the provider of a run in the journal; no model is called here.
        `registry` (spec 054): without it, the official MCP registry is never called."""
        self.registry = registry
        self.reader_process: ReaderProcess | None = None
        if runner == "process":
            if not isinstance(reader, ReaderFactory):
                raise TypeError("the process runner needs a ReaderFactory")
            self.reader_process = ReaderProcess(
                reader,
                clock=clock,
                recycle_after=settings.reader_recycle_after,
                idle_seconds=settings.reader_idle_seconds,
                poll_seconds=tick_seconds,
            )
            # (path, media type, limits), and `strip_annotations` for an export of Drive.
            self._read: Callable[..., ParsedDocument] = self.reader_process.read
            self._make: Callable[..., PreviewManifest] = self.reader_process.previews
        elif runner == "inline":
            if isinstance(reader, ReaderFactory):
                raise TypeError("the inline runner needs a DocumentReader")
            self._read = partial(checked_read, reader)
            self._make = previews.make
        else:
            raise ValueError(f"unknown reader runner {runner!r}")
        self.engine = engine
        self.store = store
        self.reader = reader
        self.embedder = embedder
        self.settings = settings
        self.clock = clock
        self.catalog = catalog
        self.runner = runner
        self.poll_seconds = (
            poll_seconds if poll_seconds is not None else settings.ingestion_poll_seconds
        )
        self.tick_seconds = tick_seconds
        self.limits = _Limits(
            ReadLimits.from_settings(settings), timedelta(seconds=settings.read_timeout_seconds)
        )
        # Spec 017, FR-10: a file attached to a conversation, whose author is waiting for it.
        self.attachment_limits = _Limits(
            replace(self.limits.read, max_pages=settings.attachment_read_max_pages),
            timedelta(seconds=settings.attachment_read_timeout_seconds),
        )
        self.preview_limits = PreviewLimits(
            page_max_side=settings.preview_page_max_side,
            thumbnail_max_side=settings.preview_thumbnail_max_side,
            max_bytes=settings.preview_max_bytes,
            document_max_bytes=settings.preview_document_max_bytes,
            max_source_pixels=settings.preview_max_source_pixels,
            timeout_seconds=settings.preview_timeout_seconds,
        )
        # Spec 006: the only part of the worker that talks to Google, and to Google only.
        self._drive_http = httpx.AsyncClient(
            transport=GoogleOnlyTransport(drive_transport),
            timeout=httpx.Timeout(settings.drive_request_timeout_seconds),
        )
        self.drive = (
            DriveSync(engine, settings, self._drive_http, clock)
            if settings.drive_available()
            else None
        )
        self._drive_unavailable_logged = False
        self._purged_at: datetime | None = None
        # Spec 007: every organization's search terms backfilled (until the next start).
        self._search_terms_done = False

    async def run(self, *, stop: Callable[[], bool] = lambda: False) -> None:
        """Process jobs until `stop()` is true; beside, end the overdue runs of workflows, forget
        the old conversations and erase the organizations whose date is reached."""
        stopping = asyncio.Event()
        beside = asyncio.create_task(self._expire_workflow_runs(stopping))
        history = asyncio.create_task(self._expire_conversations(stopping))
        erasing = asyncio.create_task(self._erase_organizations(stopping))
        copying = asyncio.create_task(self._copy_registry(stopping))
        try:
            await self._process_jobs(stop)
        finally:
            stopping.set()
            await asyncio.gather(beside, history, erasing, copying)

    async def _copy_registry(self, stopping: asyncio.Event) -> None:
        """Spec 054: an update that was asked, or that of the day. Stopped with the worker: the
        copy is written at once, or not at all."""
        while self.registry is not None and not stopping.is_set():
            pass_ = asyncio.create_task(run_if_due(self.engine, self.registry, self.clock))
            stop = asyncio.create_task(stopping.wait())
            await asyncio.wait((pass_, stop), return_when=asyncio.FIRST_COMPLETED)
            stop.cancel()
            if not pass_.done():
                pass_.cancel()
            try:
                read = await pass_
                if read is not None:
                    log_event("registry_copied", servers=read)
            except asyncio.CancelledError:
                if not stopping.is_set():
                    raise
            except RegistryError as error:
                log_event("registry_copy_error", level=logging.WARNING, problem=error.problem)
            except Exception as exc:
                log_event(
                    "registry_copy_error",
                    level=logging.ERROR,
                    error_class=type(exc).__name__,
                    stack=stack_frames(exc),
                )
            with suppress(TimeoutError):
                await asyncio.wait_for(stopping.wait(), REGISTRY_EVERY_SECONDS)

    async def _expire_conversations(self, stopping: asyncio.Event) -> None:
        passed_at: datetime | None = None
        while not stopping.is_set():
            now = self.clock.now()
            if passed_at is None or now - passed_at >= conversation_expiry.EXPIRY_EVERY:
                passed_at = now
                try:
                    while not stopping.is_set():
                        deleted = await conversation_expiry.expire_batch(
                            self.engine,
                            now=now,
                            retention_days=self.settings.conversation_retention_days,
                        )
                        if deleted:
                            log_event(
                                "conversation_expired",
                                conversations=deleted,
                                retention_days=self.settings.conversation_retention_days,
                            )
                        if deleted < conversation_expiry.BATCH_SIZE:
                            break
                    while not stopping.is_set():
                        files = await conversation_expiry.expire_files(self.engine)
                        if files:
                            log_event("attachment_expired", files=files)
                        if files < conversation_expiry.BATCH_SIZE:
                            break
                    guides = await conversation_expiry.expire_guides(self.engine)
                    if guides:
                        log_event("agent_guide_expired", guides=guides)
                except Exception as exc:
                    log_event(
                        "conversation_expiry_error",
                        level=logging.ERROR,
                        error_class=type(exc).__name__,
                        stack=stack_frames(exc),
                    )
            with suppress(TimeoutError):
                await asyncio.wait_for(stopping.wait(), self.poll_seconds)

    async def _erase_organizations(self, stopping: asyncio.Event) -> None:
        """One pass at the start, then every `ERASURE_EVERY` (injected clock), until `stopping`."""
        passed_at: datetime | None = None
        while not stopping.is_set():
            now = self.clock.now()
            if passed_at is None or now - passed_at >= organization_erasure.ERASURE_EVERY:
                passed_at = now
                try:
                    await self.erasure_pass(stopping.is_set)
                except Exception as exc:
                    log_event(
                        "organization_erasure_error",
                        level=logging.ERROR,
                        error_class=type(exc).__name__,
                        stack=stack_frames(exc),
                    )
                await self._end_support()
            with suppress(TimeoutError):
                await asyncio.wait_for(stopping.wait(), self.poll_seconds)

    async def _end_support(self) -> None:
        """Beside each erasure pass: the support accesses that are over (spec 031)."""
        try:
            await support_end.end_support_accesses(
                self.engine, now=self.clock.now(), operators=self.settings.support_operators
            )
        except Exception as exc:
            log_event(
                "support_end_error",
                level=logging.ERROR,
                error_class=type(exc).__name__,
                stack=stack_frames(exc),
            )

    async def erasure_pass(self, stop: Callable[[], bool] = lambda: False) -> None:
        """Erase every organization whose date is reached (spec 030), batch by batch. One that
        fails, or whose files are in use, is passed over until the next pass."""
        now = self.clock.now()
        await organization_erasure.purge_traces(self.engine, now=now)
        passed_over: list[UUID] = []
        while not stop():
            step = await organization_erasure.next_step(
                self.engine, self.store, now=now, skip=passed_over
            )
            if step is None:
                return
            organization_id = step.organization_id
            if step.outcome == "erased":
                log_event("organization_erased", organization_id=organization_id)
            elif step.outcome == "locked":
                passed_over.append(organization_id)
                log_event(
                    "organization_erasure_locked",
                    level=logging.WARNING,
                    organization_id=organization_id,
                )
            elif step.outcome == "failed":
                passed_over.append(organization_id)
                log_event(
                    "organization_erasure_error",
                    level=logging.ERROR,
                    organization_id=organization_id,
                    sqlstate=step.sqlstate,
                )

    async def _expire_workflow_runs(self, stopping: asyncio.Event) -> None:
        """One pass at the start, then every `EXPIRY_EVERY` (injected clock), until `stopping`; the
        batches of emails after the runs (spec 041)."""
        passed_at: datetime | None = None
        while not stopping.is_set():
            now = self.clock.now()
            if passed_at is None or now - passed_at >= workflow_expiry.EXPIRY_EVERY:
                passed_at = now
                await self._expiry_pass(stopping, self._end_a_run, "workflow")
                await self._expiry_pass(stopping, self._end_a_batch, "email")
                await self._expiry_pass(stopping, self._end_a_rule, "rule")
            with suppress(TimeoutError):
                await asyncio.wait_for(stopping.wait(), self.poll_seconds)

    async def _end_a_run(self, skip: int) -> UUID | None:
        return await workflow_expiry.expire_one(
            self.engine, catalog=self.catalog, now=self.clock.now(), skip=skip
        )

    async def _end_a_batch(self, skip: int) -> UUID | None:
        return await email_expiry.expire_one(self.engine, now=self.clock.now(), skip=skip)

    async def _end_a_rule(self, skip: int) -> UUID | None:
        return await email_expiry.expire_rule(self.engine, now=self.clock.now(), skip=skip)

    async def _expiry_pass(
        self,
        stopping: asyncio.Event,
        expire: Callable[[int], Awaitable[UUID | None]],
        what: Literal["workflow", "email", "rule"],
    ) -> None:
        """End every overdue run, batch or rule. One that fails is logged and passed over:
        nothing is tried twice in a pass. It ends after `MAX_FAILURES`, or as soon as an error is
        not about one of them."""
        failures = 0
        while failures < workflow_expiry.MAX_FAILURES and not stopping.is_set():
            try:
                ended = await expire(failures)
            except Exception as exc:
                log_event(
                    "workflow_expiry_error" if what == "workflow" else "email_expiry_error",
                    level=logging.ERROR,
                    error_class=type(exc).__name__,
                    stack=stack_frames(exc),
                )
                if workflow_expiry.concerns_everyone(exc):
                    return
                failures += 1
                continue
            if ended is None:
                return
            log_event(
                _EXPIRED[what],
                organization_id=ended,
            )

    async def _process_jobs(self, stop: Callable[[], bool]) -> None:
        """Process jobs until `stop()` is true; wait `poll_seconds` when nothing was claimed. The
        orphaned originals are swept first, then every `SWEEP_EVERY` (injected clock). An error
        outside of a job (database or service unreachable) is logged, never fatal."""
        swept_at: datetime | None = None
        while not stop():
            try:
                now = self.clock.now()
                if swept_at is None or now - swept_at >= SWEEP_EVERY:
                    swept_at = now
                    await sweep_orphans(self.engine, self.store, now=now)
                    await anyio.to_thread.run_sync(
                        partial(drive_fetch.sweep_staging, self.store.staging, now=now)
                    )
                worked = await self.process_one()
            except Exception as exc:
                log_event(
                    "loop_error",
                    level=logging.ERROR,
                    error_class=type(exc).__name__,
                    stack=stack_frames(exc),
                )
                worked = False
            if not worked:
                await anyio.sleep(self.poll_seconds)

    async def process_one(self) -> bool:
        """Claim and process one job or, when none could be claimed (service unavailable, or no
        free job), synchronize one Drive folder, or else backfill one batch of search terms: the
        contents waiting come first. Without a job, the reading child is stopped if it has been
        idle long enough. False: nothing to do."""
        job = None
        if await anyio.to_thread.run_sync(self.embedder.available):
            job = await jobs.claim(
                self.engine,
                now=self.clock.now(),
                lease_seconds=self.settings.ingestion_lease_seconds,
                max_attempts=self.settings.ingestion_max_attempts,
            )
        if job is None:
            if self.reader_process is not None:
                await anyio.to_thread.run_sync(self.reader_process.stop_if_idle, self.clock.now())
            return await self.sync_one() or await self.backfill_one()
        await self._process(job)
        return True

    async def sync_one(self) -> bool:
        """Synchronize one due Drive folder (`drive_sync`). False when there is none. When Drive is
        not available on this installation (FR-6), which is logged once, nothing is synchronized,
        but the mounts suspended for too long are still purged (FR-17), every `SWEEP_EVERY`: a
        purge asks Google nothing."""
        if self.drive is not None:
            return await self.drive.sync_one()
        if not self._drive_unavailable_logged:
            self._drive_unavailable_logged = True
            log_drive_event(
                "drive_unavailable", configuration=self.settings.drive_configuration_issue()
            )
        now = self.clock.now()
        if self._purged_at is not None and now - self._purged_at < SWEEP_EVERY:
            return False
        self._purged_at = now
        return await purge_due(self.engine, self.settings, self.clock) > 0

    async def backfill_one(self) -> bool:
        """Give their search terms to one batch of passages of the first organization whose
        backfill is not done (spec 007, plan P9). False when there is none, which is remembered
        until the next start, or when the batch found nothing free (another worker holds it)."""
        if self._search_terms_done:
            return False
        running = [
            state
            for state in await search_backfill.status(self.engine)
            if state.completed_at is None
        ]
        if not running:
            self._search_terms_done = True
            return False
        organization_id = running[0].organization_id
        begun = self.clock.now()
        batch = await search_backfill.run_batch(
            self.engine,
            organization_id,
            batch_size=self.settings.search_backfill_batch_size,
            clock=self.clock,
        )
        log_event(
            "search_terms_batch",
            organization_id=organization_id,
            chunks=batch.backfilled,
            remaining=batch.remaining,
            duration_ms=_milliseconds(self.clock.now() - begun),
        )
        if batch.remaining == 0:
            log_event("search_terms_done", organization_id=organization_id)
            return True
        return batch.backfilled > 0

    async def aclose(self) -> None:
        """Stop the reading child, if any, and close the connections to Google (the worker
        stops)."""
        await self._drive_http.aclose()
        if self.reader_process is not None:
            await anyio.to_thread.run_sync(self.reader_process.close)

    async def _process(self, job: jobs.ClaimedJob) -> None:
        begun = self.clock.now()
        _log("claimed", job)
        if job.kind == "context":
            await self._refresh_context(job, begun)
            return
        if job.kind == "previews":
            await self._backfill_previews(job, begun)
            return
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
            await self._abandon(job, "lease_lost", None)
            return
        if started == "exhausted":
            _log("failed", job, level=logging.WARNING, reason="internal_error")
            return
        media_type = started.media_type
        try:
            if started.drive is None:
                original = self.store.path_for(job.organization_id, job.document_id)
                await self._index(
                    job,
                    _Lease(self, job),
                    media_type,
                    begun,
                    original,
                    document_name=started.name,
                    limits=self.attachment_limits if started.attachment else self.limits,
                )
            else:
                await self._index_from_drive(
                    job, media_type, begun, started.drive, document_name=started.name
                )
        except _PutOff as later:
            await jobs.defer(
                self.engine, job, later.until, now=self.clock.now(), failed=later.failed
            )
            _log("put_off", job, media_type=media_type)
        except _Abandoned as abandoned:
            await self._abandon(job, abandoned.outcome, media_type)
        except ReaderCrashed:
            # The child died (a crash, a broken pipe, a malformed answer): already replaced.
            await jobs.release_lease(self.engine, job)
            _log("reader_crashed", job, level=logging.WARNING, media_type=media_type)
        except Exception as exc:
            # The document is not proven at fault (service down, a bug, the reader's exception):
            # the job is given back, one attempt consumed; beyond the limit, `internal_error`.
            await jobs.release_lease(self.engine, job)
            _log(
                "retried",
                job,
                level=logging.WARNING,
                media_type=media_type,
                error_class=exc.error_class
                if isinstance(exc, ReaderFailed)
                else type(exc).__name__,
                stack=exc.frames if isinstance(exc, ReaderFailed) else stack_frames(exc),
            )

    async def _index_from_drive(
        self,
        job: jobs.ClaimedJob,
        media_type: MediaType,
        begun: datetime,
        source: jobs.DriveSource,
        *,
        document_name: str,
    ) -> None:
        """Fetch the content of a Drive document, then index it like an original. Its copy never
        outlives this call (FR-49). Nothing is fetched unless the mount is active and its holder
        may still write to the base (FR-17); a failure of Google consumes no attempt and delays the
        whole mount (FR-28): nothing else of it is asked for before then."""
        if self.drive is None:
            raise _PutOff(begun + retry_delay(0))
        lease = _Lease(self, job)
        path = drive_fetch.staging_path(
            self.store.staging, job.organization_id, job.document_id, media_type
        )
        access = None
        try:
            access = await self.drive.content_access(job.organization_id, source.mount_id)
            if access is None:
                raise _Abandoned("document_deleted")
            if isinstance(access, datetime):
                raise _PutOff(access)
            content = await self._while_leased(
                lease,
                drive_fetch.fetch(
                    access.client,
                    source,
                    path,
                    media_type,
                    max_bytes=self.settings.upload_max_file_bytes,
                    max_archive_entries=self.settings.read_max_archive_entries,
                ),
            )
            if access.after_failure:
                await self.drive.recovered(job.organization_id, source.mount_id)
            if content.fingerprint is not None and (
                content.fingerprint == source.indexed_fingerprint
            ):
                outcome = await jobs.unchanged(self.engine, job, source, now=self.clock.now())
                if outcome != "written":
                    raise _Abandoned(outcome)
                _log("unchanged", job, media_type=media_type)
                return
            await self._index(
                job,
                lease,
                media_type,
                begun,
                path,
                content,
                document_name=document_name,
                limits=self.limits,
            )
        except ReadError as error:  # an export whose directory cannot be trusted
            await self._fail(job, media_type, error.reason, source)
        except drive_fetch.ContentRefused as refused:
            refusal = await jobs.refuse(
                self.engine, job, source, refused.reason, now=self.clock.now()
            )
            if refusal in ("document_deleted", "lease_lost"):
                raise _Abandoned(refusal) from None
            _log("content_refused", job, media_type=media_type)
        except DriveError as error:
            if is_refusal(error):  # this file, not Google: retried, then in error
                raise
            if error.http_status == 401 and isinstance(access, ContentAccess):
                self.drive.forget_token(access.client)
            until = await self.drive.delay(job.organization_id, source.mount_id)
            raise _PutOff(until, failed=True) from None
        finally:
            await anyio.to_thread.run_sync(drive_fetch.discard, path)

    async def _while_leased(self, lease: _Lease, work: Coroutine[Any, Any, T]) -> T:
        """Await `work`, renewing the lease meanwhile. A deletion or a lost lease (`_Abandoned`)
        cancels it."""
        task = asyncio.ensure_future(work)
        try:
            while not (await asyncio.wait({task}, timeout=self.tick_seconds))[0]:
                await lease.keep_alive()
            return task.result()
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def _index(
        self,
        job: jobs.ClaimedJob,
        lease: _Lease,
        media_type: MediaType,
        begun: datetime,
        path: Path,
        content: jobs.DriveContent | None = None,
        *,
        document_name: str,
        limits: _Limits,
    ) -> None:
        source = None if content is None else content.source
        exported = content is not None and content.fingerprint is not None
        read = partial(self._read, strip_annotations=True) if exported else self._read
        try:
            parsed = await self._read_document(job, lease, media_type, path, read, limits)
        except ReadError as error:
            await self._fail(job, media_type, error.reason, source)
            return
        except _DeadlineExceeded:
            await self._fail(job, media_type, "timeout", source)
            return
        if parsed.page_count > limits.read.max_pages:
            await self._fail(job, media_type, "too_long", source)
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
            await self._fail(job, media_type, "no_text", source)
            return
        made = None
        if content is None and media_type in ILLUSTRATED:
            made = await self._make_previews(job, lease, media_type, path, parsed.page_count)
        embedded, omitted = await self._embed(lease, drafts, document_name)
        outcome = await jobs.write_result(
            self.engine,
            job,
            embedded,
            embedding_model=self.embedder.model_id,
            page_count=_page_count(parsed),
            now=self.clock.now(),
            media_type=media_type,
            content=content,
            embedding_input_policy=self.settings.embedding_input_policy,
            expected_name=document_name,
            previews=made,
        )
        if outcome == "name_changed":
            now = self.clock.now()
            await jobs.defer(self.engine, job, now, now=now)
            _log("embedding_name_changed", job, media_type=media_type)
            return
        if outcome == "storage_full" or outcome == "personal_volume_full":
            _log("previews_none", job, media_type=media_type, reason=outcome)
        elif outcome != "written":
            raise _Abandoned(outcome)
        _log(
            "indexed",
            job,
            media_type=media_type,
            duration_ms=_milliseconds(self.clock.now() - begun),
            pages=_page_count(parsed),
            chunks=len(embedded),
            context_omitted=omitted or None,
        )

    async def _read_document(
        self,
        job: jobs.ClaimedJob,
        lease: _Lease,
        media_type: MediaType,
        path: Path,
        read: Callable[..., ParsedDocument],
        limits: _Limits,
    ) -> ParsedDocument:
        """Read the original, or the staged copy, at `path` (prechecks first)."""
        return await self._in_reader(
            job, lease, media_type, partial(read, path, media_type, limits.read), limits.timeout
        )

    async def _make_previews(
        self,
        job: jobs.ClaimedJob,
        lease: _Lease,
        media_type: MediaType,
        path: Path,
        page_count: int,
    ) -> jobs.NewPreviews:
        """Spec 028, FR-7: the previews of the document at `path`, or none: whatever happens to
        them, the document is indexed. Only a deletion or a lost lease goes through."""
        begun = self.clock.now()
        limits = self.preview_limits
        items: list[Preview] = []
        reason: NoPreviews | None = None
        error_class = None
        try:
            with self.store.previews_dir() as out_dir:
                manifest = await self._in_reader(
                    job,
                    lease,
                    media_type,
                    partial(
                        self._make, path, media_type, limits, out_dir, page_count=max(page_count, 1)
                    ),
                    timedelta(seconds=limits.timeout_seconds) + PREVIEW_KILL_GRACE,
                )
                items = await anyio.to_thread.run_sync(previews.collect, out_dir, manifest, limits)
        except _Abandoned:
            raise
        except _DeadlineExceeded:
            reason = "time_limit"
        except ReaderCrashed:
            reason = "reader_crashed"
        except previews.InvalidPreviews:
            reason = "invalid_output"
        except Exception as exc:
            reason = "failed"
            error_class = exc.error_class if isinstance(exc, ReaderFailed) else type(exc).__name__
        duration_ms = _milliseconds(self.clock.now() - begun)
        if reason is not None:
            log_event(
                "previews_none",
                level=logging.WARNING,
                organization_id=job.organization_id,
                document_id=job.document_id,
                media_type=media_type,
                reason=reason,
                duration_ms=duration_ms,
                error_class=error_class,
            )
        else:
            log_event(
                "previews_made",
                organization_id=job.organization_id,
                document_id=job.document_id,
                media_type=media_type,
                duration_ms=duration_ms,
                pages=page_count,
                previews=sum(item.kind == "page" for item in items),
                thumbnails=sum(item.kind == "thumbnail" for item in items),
                preview_bytes=sum(len(item.content) for item in items),
                skipped=manifest.skipped,
            )
        return jobs.NewPreviews(
            items,
            organization_quota_bytes=self.settings.organization_storage_quota_bytes,
            personal_quota_bytes=self.settings.attachment_personal_quota_bytes,
        )

    async def _in_reader(
        self,
        job: jobs.ClaimedJob,
        lease: _Lease,
        media_type: MediaType,
        call: Callable[[], T],
        limit: timedelta,
    ) -> T:
        """A request to the reading child, watched by `_guarded`. A time limit or a lost job kills
        the child: it is replaced at the next reading. Connections refused by the child's guard are
        logged by count."""
        blocked_before = self.reader_process.blocked_connections if self.reader_process else 0
        try:
            return await self._guarded(lease, call, limit)
        except (_DeadlineExceeded, _Abandoned):
            if self.reader_process is not None:
                await anyio.to_thread.run_sync(self.reader_process.kill)
            raise
        finally:
            if self.reader_process is not None:
                blocked = self.reader_process.blocked_connections - blocked_before
                if blocked > 0:
                    _log(
                        "network_blocked",
                        job,
                        level=logging.WARNING,
                        media_type=media_type,
                        connections=blocked,
                    )

    async def _embed(
        self, lease: _Lease, drafts: Sequence[ChunkDraft], document_name: str
    ) -> tuple[list[jobs.EmbeddedChunk], int]:
        vectors, omitted = await self._vectors(
            lease, [(draft.heading_path, draft.text) for draft in drafts], document_name
        )
        embedded = [
            jobs.EmbeddedChunk(draft, vector) for draft, vector in zip(drafts, vectors, strict=True)
        ]
        return embedded, omitted

    async def _vectors(
        self,
        lease: _Lease,
        passages: Sequence[tuple[Sequence[str], str]],
        document_name: str,
    ) -> tuple[list[Sequence[float]], int]:
        """The vectors of `passages` (headings, text), by batches, each input prepared by the
        worker's policy (spec 011), and how many lost their context to the limits. A wrong count,
        dimension or a value that is not a finite number raises `_MalformedVectors`."""
        computed: list[Sequence[float]] = []
        omitted = 0
        wait = timedelta(seconds=self.settings.ingestion_lease_seconds)
        count_input_tokens = partial(self.embedder.count_tokens, add_special_tokens=True)
        for batch in itertools.batched(passages, EMBEDDING_BATCH_SIZE):
            inputs = [
                prepare_embedding_input(
                    self.settings.embedding_input_policy,
                    document_name,
                    headings,
                    text,
                    count_input_tokens,
                )
                for headings, text in batch
            ]
            omitted += sum(item.context_omitted for item in inputs)
            try:
                vectors = await self._guarded(
                    lease,
                    partial(self.embedder.embed_documents, [item.text for item in inputs]),
                    wait,
                )
            except _DeadlineExceeded:
                raise EmbeddingUnavailable() from None
            if len(vectors) != len(batch) or any(
                len(vector) != self.embedder.dimension
                or not all(math.isfinite(value) for value in vector)
                for vector in vectors
            ):
                raise _MalformedVectors()
            computed.extend(vectors)
            await lease.keep_alive()
        return computed, omitted

    async def _check_drive_holder(
        self, job: jobs.ClaimedJob, source: jobs.DriveSource, begun: datetime
    ) -> None:
        """Spec 011, T011: a Drive document is refreshed only while its mount is active and its
        holder may still open the folder, checked as before reading a content (spec 006,
        precision 8): a delay or a suspension puts the job off, a mount gone abandons it. A
        failure of Google delays the whole mount and consumes no attempt, as for a content."""
        if self.drive is None:
            raise _PutOff(begun + retry_delay(0))
        try:
            access = await self.drive.content_access(job.organization_id, source.mount_id)
        except DriveError as error:
            if is_refusal(error):
                raise
            until = await self.drive.delay(job.organization_id, source.mount_id)
            raise _PutOff(until, failed=True) from None
        if access is None:
            raise _Abandoned("document_deleted")
        if isinstance(access, datetime):
            raise _PutOff(access)
        if access.after_failure:
            await self.drive.recovered(job.organization_id, source.mount_id)

    async def _refresh_context(self, job: jobs.ClaimedJob, begun: datetime) -> None:
        """Spec 011, plan « Réservation et publication »: recompute the vectors of an indexed
        document from its stored passages, out of any transaction, then publish them under the
        lease. On any failure, the last index stays as it is (never the error of a content job):
        the job is given back, one attempt counted, and beyond the limit the document is marked
        to refresh again."""
        snapshot = await jobs.start_context(
            self.engine,
            job,
            now=begun,
            max_attempts=self.settings.ingestion_max_attempts,
            embedding_model=self.embedder.model_id,
        )
        if snapshot == "document_deleted":
            await self._abandon(job, snapshot, None)
            return
        if snapshot == "lease_lost":
            await self._abandon(job, "lease_lost", None)
            return
        if isinstance(snapshot, str):
            level = logging.WARNING if snapshot == "exhausted" else logging.INFO
            _log(_CONTEXT_EVENTS[snapshot], job, level=level)
            return
        lease = _Lease(self, job)
        try:
            if snapshot.drive is not None:
                await self._check_drive_holder(job, snapshot.drive, begun)
            vectors, omitted = await self._vectors(
                lease,
                [(passage.heading_path, passage.text) for passage in snapshot.passages],
                snapshot.name,
            )
            outcome = await jobs.publish_context(
                self.engine,
                job,
                snapshot,
                vectors,
                embedding_input_policy=self.settings.embedding_input_policy,
                now=self.clock.now(),
            )
        except _PutOff as later:
            await jobs.defer(
                self.engine, job, later.until, now=self.clock.now(), failed=later.failed
            )
            _log("put_off", job)
            return
        except _Abandoned as abandoned:
            await self._abandon(job, abandoned.outcome, None)
            return
        except Exception as exc:
            await jobs.release_lease(self.engine, job)
            _log("context_retried", job, level=logging.WARNING, error_class=type(exc).__name__)
            return
        if outcome == "stale":
            now = self.clock.now()
            await jobs.defer(self.engine, job, now, now=now)
            _log("context_stale", job)
            return
        if outcome != "written":
            await self._abandon(job, outcome, None)
            return
        _log(
            "context_refreshed",
            job,
            duration_ms=_milliseconds(self.clock.now() - begun),
            chunks=len(vectors),
            context_omitted=omitted or None,
        )

    async def _backfill_previews(self, job: jobs.ClaimedJob, begun: datetime) -> None:
        """Spec 028, plan P7: the previews of a document indexed before they existed, from its
        original. Neither its passages, nor its vectors, nor its status change; an original that is
        lost or destroyed gives none, and is not asked for again."""
        source = await jobs.start_previews(
            self.engine, job, now=begun, max_attempts=self.settings.ingestion_max_attempts
        )
        if source == "document_deleted" or source == "lease_lost":
            await self._abandon(job, source, None)
            return
        if source == "not_due":
            _log("unchanged", job)
            return
        if source == "exhausted":
            _log("previews_none", job, level=logging.WARNING, reason="failed")
            return
        media_type, made = source.media_type, None
        try:
            if self.store.exists(job.organization_id, job.document_id):
                path = self.store.path_for(job.organization_id, job.document_id)
                made = await self._make_previews(
                    job, _Lease(self, job), media_type, path, source.page_count
                )
            else:
                _log("previews_none", job, media_type=media_type, reason="original_missing")
            outcome = await jobs.write_previews(
                self.engine, job, source, made, now=self.clock.now()
            )
        except _Abandoned as abandoned:
            await self._abandon(job, abandoned.outcome, media_type)
            return
        except Exception as exc:
            await jobs.release_lease(self.engine, job)
            _log(
                "retried",
                job,
                level=logging.WARNING,
                media_type=media_type,
                error_class=type(exc).__name__,
                stack=stack_frames(exc),
            )
            return
        if outcome == "storage_full" or outcome == "personal_volume_full":
            _log("previews_none", job, media_type=media_type, reason=outcome)
        elif outcome == "document_deleted" or outcome == "lease_lost":
            await self._abandon(job, outcome, media_type)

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
        self,
        job: jobs.ClaimedJob,
        media_type: MediaType,
        reason: DocumentErrorReason,
        source: jobs.DriveSource | None,
    ) -> None:
        outcome = await jobs.fail(self.engine, job, reason, now=self.clock.now(), source=source)
        if outcome != "failed":
            raise _Abandoned(outcome)
        if reason == "dangerous_content":
            # Committed: the original of a rejected document is destroyed (FR-26, FR-36); a file
            # still in use is logged and removed by the sweep of orphans.
            await storage.delete_originals(self.store, job.organization_id, [job.document_id])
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
        media_type: MediaType | None,
    ) -> None:
        if outcome == "lease_lost":
            # Still ours if the organization was suspended (spec 030): given back, as it was.
            now = self.clock.now()
            if await jobs.defer(self.engine, job, now, now=now):
                _log("put_off", job, media_type=media_type)
            else:
                _log("lease_lost", job, level=logging.WARNING, media_type=media_type)
            return
        # The deletion is committed; its original may have been left (file in use while read).
        await storage.delete_originals(self.store, job.organization_id, [job.document_id])
        _log("abandoned_deleted", job, media_type=media_type)


_EXPIRED: Final[dict[str, IngestionEvent]] = {
    "workflow": "workflow_run_expired",
    "email": "email_batch_expired",
    "rule": "email_rule_expired",
}
_CONTEXT_EVENTS: Final[dict[str, IngestionEvent]] = {
    "exhausted": "context_exhausted",
    "not_indexed": "context_not_indexed",
    "reingest": "context_reingest",
}


def _log(
    event: IngestionEvent,
    job: jobs.ClaimedJob,
    *,
    level: int = logging.INFO,
    media_type: MediaType | None = None,
    reason: DocumentErrorReason | NoPreviews | None = None,
    duration_ms: int | None = None,
    pages: int | None = None,
    chunks: int | None = None,
    context_omitted: int | None = None,
    connections: int | None = None,
    error_class: str | None = None,
    stack: Sequence[str] | None = None,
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
        context_omitted=context_omitted,
        connections=connections,
        error_class=error_class,
        stack=stack,
    )


async def sweep_orphans(engine: AsyncEngine, store: OriginalStore, *, now: datetime) -> int:
    """Remove the originals that no document explains (plan « Balayage des orphelins »): for each
    organization's folder, under that organization's context, a file named by a UUID with no row
    in `documents`, or whose document was rejected as dangerous (FR-26), and older than
    `ORPHAN_MIN_AGE` (on `now`, the injected clock). Folders and files not named by a UUID are
    left alone; a file still in use is logged by `forge.storage` and left for the next sweep.
    Returns how many files were removed."""
    removed = 0
    threshold = (now - ORPHAN_MIN_AGE).timestamp()
    for organization_id, files in await anyio.to_thread.run_sync(_original_files, store, threshold):
        d = tables.documents
        async with worker_transaction(engine, organization_id) as db:
            rows = await db.connection.execute(
                select(d.c.id).where(
                    d.c.organization_id == organization_id,
                    d.c.id.in_(files),
                    d.c.error_reason.is_distinct_from("dangerous_content"),
                )
            )
            explained = {row.id for row in rows}
        orphans = [document_id for document_id in files if document_id not in explained]
        outcomes = await storage.delete_originals(store, organization_id, orphans)
        for document_id, outcome in outcomes.items():
            if outcome == "deleted":
                removed += 1
                log_event(
                    "orphan_removed", organization_id=organization_id, document_id=document_id
                )
    return removed


def _original_files(store: OriginalStore, threshold: float) -> list[tuple[UUID, list[UUID]]]:
    """The originals older than `threshold` (a timestamp), by organization: UUID names only."""
    found = []
    for folder in _scan(store.root):
        organization_id = _uuid(folder.name)
        if organization_id is None or not folder.is_dir(follow_symlinks=False):
            continue
        files = []
        for entry in _scan(Path(folder.path)):
            document_id = _uuid(entry.name)
            if document_id is None or not entry.is_file(follow_symlinks=False):
                continue
            try:
                if entry.stat(follow_symlinks=False).st_mtime < threshold:
                    files.append(document_id)
            except FileNotFoundError:
                continue
        if files:
            found.append((organization_id, files))
    return found


def _scan(folder: Path) -> list[os.DirEntry[str]]:
    try:
        return list(os.scandir(folder))
    except (FileNotFoundError, NotADirectoryError):
        return []


def _uuid(name: str) -> UUID | None:
    try:
        value = UUID(name)
    except ValueError:
        return None
    return value if str(value) == name else None  # the canonical form only


async def serve(
    settings: Settings,
    *,
    embedder: Embedder,
    clock: Clock | None = None,
    stop: Callable[[], bool] = lambda: False,
) -> int:
    """The worker of production, until `stop()`: `forge_worker` engine, originals, reading child
    with the Docling reader, `embedder` (the client of the embedding service, built by `main`).
    Exit code 1, with a message, when something it needs is missing."""
    ensure_selector_event_loop()
    url = settings.database_worker_url
    if not url:
        print(
            "DATABASE_WORKER_URL n'est pas défini : ajoutez-le au .env de la racine "
            "(voir .env.example).",
            file=sys.stderr,
        )
        return 1
    engine = create_engine(settings.model_copy(update={"database_url": url}))
    worker = Worker(
        engine=engine,
        store=OriginalStore.from_settings(settings),
        reader=ReaderFactory(
            DOCLING_READER, {"artifacts_path": str(Path(settings.local_models_dir) / "docling")}
        ),
        embedder=embedder,
        settings=settings,
        clock=clock if clock is not None else SystemClock(),
        runner="process",
        registry=Registry() if settings.mcp_registry_enabled else None,
    )
    try:
        await worker.run(stop=stop)
    finally:
        await worker.aclose()
        await engine.dispose()
    return 0


def main(settings: Settings | None = None) -> int:
    """`python -m app.ingestion.worker`. The local models are checked first (FR-30, AC-35): absent,
    the command that installs them and its size, then exit code 1. The embedder is the client of
    the embedding service (P20), which counts tokens with bge-m3's local tokenizer (unreadable:
    exit code 1). Without `EMBEDDING_SERVICE_KEY`, a warning, then the worker waits for the service
    (hardening after T038b). No model is loaded here."""
    settings = settings if settings is not None else get_settings()
    if not local_models.present(settings):
        print(local_models.missing_message(settings), file=sys.stderr)
        return 1
    try:
        embedder = EmbeddingClient(settings, TokenCounter(model_dir(settings)))
    except EmbeddingUnavailable as error:  # its message is for the operator (French, no content)
        print(str(error), file=sys.stderr)
        return 1
    if settings.embedding_service_key is None:
        # The plan's « Robustesse »: the worker waits for the service (nothing claimed); say why.
        print(
            "Attention : EMBEDDING_SERVICE_KEY n'est pas défini. Le worker démarre mais n'indexera "
            "rien tant que le service d'embeddings restera injoignable : ajoutez au .env de la "
            "racine la même clé que celle du service, puis relancez le worker.",
            file=sys.stderr,
        )
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    hide_request_addresses()
    try:
        return asyncio.run(serve(settings, embedder=embedder), loop_factory=selector_loop_factory)
    except KeyboardInterrupt:
        return 0


def _page_count(parsed: ParsedDocument) -> int | None:
    """Pages, slides or sheets; None for a format without pages (plan R3: DOCX, TXT, Markdown,
    CSV, HTML), never 0."""
    return None if parsed.location_kind == "none" else parsed.page_count


def _milliseconds(delta: timedelta) -> int:
    return int(delta.total_seconds() * 1000)


if __name__ == "__main__":  # `spawn` re-imports the main module in the reading child
    sys.exit(main())
