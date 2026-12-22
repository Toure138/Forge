"""The ingestion queue as the worker uses it (spec 004, T031; plan P1, « Worker d'ingestion »,
steps 1 to 8): claim, lease renewal and release, start, all-or-nothing write, failure.

Every function of `app.ingestion.jobs` runs as `forge_worker` (RLS, no BYPASSRLS): the claim
through `app_claim_ingestion_job`, without any context; everything else in a transaction set on
the organization of the job (`worker_transaction`), without any user. Dates come from the injected
clock: the instants used here are far from the database's `now()` (2031).

Fixture `kb_world` (`tests/factories.py`): documents are uploaded as the API does (row `pending`
and its job, as `forge_app`); `world.worker_query` reads as `forge_worker`, `world.query` as
`forge_app`.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import NullPool

from app.ingestion import jobs
from app.ingestion.chunker import ChunkDraft
from tests.conftest import create_test_worker_engine
from tests.db.conftest import insert_chunk, set_context
from tests.factories import KnowledgeBase, World
from tests.fakes.embedder import FakeEmbedder

T0 = datetime(2031, 1, 1, 12, 0, tzinfo=UTC)  # far from the database clock
LEASE_SECONDS = 120  # INGESTION_LEASE_SECONDS
MAX_ATTEMPTS = 3  # INGESTION_MAX_ATTEMPTS
MODEL = "fake-embedder@1"


@pytest.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    """The worker's engine (`forge_worker`); no pool: nothing outlives the test's loop."""
    worker_engine = create_test_worker_engine(poolclass=NullPool)
    try:
        yield worker_engine
    finally:
        await worker_engine.dispose()


async def claim(engine: AsyncEngine, now: datetime = T0) -> jobs.ClaimedJob:
    job = await jobs.claim(engine, now=now, lease_seconds=LEASE_SECONDS, max_attempts=MAX_ATTEMPTS)
    assert job is not None
    return job


async def claim_and_start(world: World, engine: AsyncEngine) -> jobs.ClaimedJob:
    job = await claim(engine)
    started = await jobs.start(engine, job, now=T0, max_attempts=MAX_ATTEMPTS, store=_store(world))
    assert isinstance(started, jobs.StartedDocument)
    return job


def _store(world: World) -> Any:
    assert world.store is not None
    return world.store


def job_row(world: World, org: uuid.UUID, document: uuid.UUID) -> dict[str, Any] | None:
    rows = world.worker_query(
        org,
        "SELECT * FROM ingestion_jobs WHERE organization_id = %s AND document_id = %s",
        org,
        document,
    )
    return rows[0] if rows else None


def document_row(world: World, org: uuid.UUID, document: uuid.UUID) -> dict[str, Any] | None:
    rows = world.query(
        org, "SELECT * FROM documents WHERE organization_id = %s AND id = %s", org, document
    )
    return rows[0] if rows else None


def chunk_rows(world: World, org: uuid.UUID, document: uuid.UUID) -> list[dict[str, Any]]:
    """The passages of `document`, as the API (`forge_app`) sees them."""
    return world.query(
        org,
        "SELECT * FROM chunks WHERE organization_id = %s AND document_id = %s ORDER BY ordinal",
        org,
        document,
    )


def delete_document(world: World, kb: KnowledgeBase, document: uuid.UUID) -> None:
    """The API's deletion (`forge_app`): the job and the passages go by CASCADE."""
    world.execute(
        kb.organization_id,
        "DELETE FROM documents WHERE organization_id = %s AND id = %s",
        kb.organization_id,
        document,
    )


def drafts(*texts: str) -> list[ChunkDraft]:
    return [
        ChunkDraft(
            ordinal=ordinal,
            text=text,
            heading_path=("Titre", f"Section {ordinal}"),
            page_start=ordinal + 1,
            page_end=ordinal + 2,
            location_kind="page",
            token_count=len(text.split()),
        )
        for ordinal, text in enumerate(texts)
    ]


def embedded(chunks: list[ChunkDraft]) -> list[jobs.EmbeddedChunk]:
    vectors = FakeEmbedder().embed_documents([c.text for c in chunks])
    return [jobs.EmbeddedChunk(c, v) for c, v in zip(chunks, vectors, strict=True)]


async def test_claim_passes_injected_now(kb_world: World, engine: AsyncEngine) -> None:
    """P1: the claim dates the lease from the worker's clock (`p_now`), never from the database's
    `now()`; it returns identifiers and counters only; a job under lease is not claimed again
    before its lease expires (strictly)."""
    world = kb_world
    document = world.document(world.contrats, "Contrat.pdf")

    job = await claim(engine, T0)

    assert (job.organization_id, job.document_id, job.attempts) == (world.acme, document, 1)
    row = job_row(world, world.acme, document)
    assert row is not None
    assert (row["id"], row["lease_token"]) == (job.job_id, job.lease_token)
    assert row["lease_expires_at"] == T0 + timedelta(seconds=LEASE_SECONDS)
    for now in (T0, T0 + timedelta(seconds=LEASE_SECONDS)):
        none = await jobs.claim(
            engine, now=now, lease_seconds=LEASE_SECONDS, max_attempts=MAX_ATTEMPTS
        )
        assert none is None
    again = await claim(engine, T0 + timedelta(seconds=LEASE_SECONDS, microseconds=1))
    assert (again.job_id, again.attempts) == (job.job_id, 2)
    assert again.lease_token != job.lease_token


async def test_renew_lease_reports_deleted_document(kb_world: World, engine: AsyncEngine) -> None:
    """Step 4: renewing extends the lease from the injected `now`; once the document is deleted
    (its job goes by CASCADE), zero row: `document_deleted`. A renewal with a token that is no
    longer the job's is `lease_lost` (another worker took the job)."""
    world = kb_world
    document = world.document(world.contrats, "Contrat.pdf")
    job = await claim_and_start(world, engine)
    later = T0 + timedelta(seconds=30)

    renewed = await jobs.renew_lease(engine, job, now=later, lease_seconds=LEASE_SECONDS)

    assert renewed == "renewed"
    row = job_row(world, world.acme, document)
    assert row is not None
    assert row["lease_expires_at"] == later + timedelta(seconds=LEASE_SECONDS)
    stale = jobs.ClaimedJob(
        job.job_id, job.organization_id, job.document_id, job.attempts, uuid.uuid4()
    )
    assert await jobs.renew_lease(engine, stale, now=later, lease_seconds=60) == "lease_lost"
    assert job_row(world, world.acme, document) == row  # unchanged

    delete_document(world, world.contrats, document)

    outcome = await jobs.renew_lease(engine, job, now=later, lease_seconds=LEASE_SECONDS)
    assert outcome == "document_deleted"
    assert job_row(world, world.acme, document) is None


async def test_write_result_is_single_commit_and_replaces_previous_chunks(
    kb_world: World, engine: AsyncEngine
) -> None:
    """AC-34 (FR-29), step 6: one transaction, one commit, that deletes the passages of an
    earlier attempt, inserts the new ones, marks the document `indexed` (`page_count`,
    `indexed_at`) and deletes its job. `UNIQUE (document_id, ordinal)` refuses a duplicate: the
    whole write is then rolled back."""
    world = kb_world
    document = world.document(world.contrats, "Contrat.pdf")
    job = await claim_and_start(world, engine)
    # Passages left by an earlier attempt (cannot happen with this write, kept as a guard).
    conn = world.worker_connection()
    stale = embedded(drafts("Ancien passage un.", "Ancien passage deux.", "Ancien trois."))
    for chunk in stale:
        set_context(conn, org=world.acme)
        insert_chunk(conn, _chunk_row(world.contrats, document, chunk))
    conn.commit()
    assert len(chunk_rows(world, world.acme, document)) == 3

    # A duplicate ordinal is refused by the database, and nothing of the write remains.
    duplicate = embedded(drafts("Premier.", "Second."))
    duplicate[1] = jobs.EmbeddedChunk(
        ChunkDraft(**{**duplicate[1].draft.__dict__, "ordinal": 0}), duplicate[1].embedding
    )
    with pytest.raises(IntegrityError, match="uq_chunks_document_id_ordinal"):
        await jobs.write_result(engine, job, duplicate, embedding_model=MODEL, page_count=2, now=T0)
    assert [c["text"] for c in chunk_rows(world, world.acme, document)] == [
        c.draft.text for c in stale
    ]
    assert document_row(world, world.acme, document)["status"] == "processing"  # type: ignore[index]

    transactions: list[str] = []
    event.listen(engine.sync_engine, "begin", lambda conn: transactions.append("begin"))
    event.listen(engine.sync_engine, "commit", lambda conn: transactions.append("commit"))
    event.listen(engine.sync_engine, "rollback", lambda conn: transactions.append("rollback"))
    written = embedded(drafts("Le préavis est de trois mois.", "La durée est d'un an."))
    later = T0 + timedelta(minutes=5)

    outcome = await jobs.write_result(
        engine, job, written, embedding_model=MODEL, page_count=2, now=later
    )

    assert outcome == "written"
    assert transactions == ["begin", "commit"]
    rows = chunk_rows(world, world.acme, document)
    assert [(r["ordinal"], r["text"]) for r in rows] == [
        (0, written[0].draft.text),
        (1, written[1].draft.text),
    ]
    for row, chunk in zip(rows, written, strict=True):
        assert row["knowledge_base_id"] == world.contrats.id
        assert row["heading_path"] == list(chunk.draft.heading_path)
        assert (row["page_start"], row["page_end"]) == (
            chunk.draft.page_start,
            chunk.draft.page_end,
        )
        assert (row["location_kind"], row["token_count"]) == ("page", chunk.draft.token_count)
        assert (row["embedding_model"], row["created_at"]) == (MODEL, later)
        assert [round(x, 6) for x in _floats(row["embedding"])] == [
            round(x, 6) for x in chunk.embedding
        ]
    doc = document_row(world, world.acme, document)
    assert doc is not None
    assert (doc["status"], doc["error_reason"], doc["page_count"]) == ("indexed", None, 2)
    assert (doc["indexed_at"], doc["updated_at"]) == (later, later)
    assert job_row(world, world.acme, document) is None
    constraint = world.worker_query(
        world.acme,
        "SELECT pg_get_constraintdef(oid) AS definition FROM pg_constraint"
        " WHERE conname = 'uq_chunks_document_id_ordinal'",
    )
    assert constraint == [{"definition": "UNIQUE (document_id, ordinal)"}]


async def test_write_result_abandons_when_document_deleted(
    kb_world: World, engine: AsyncEngine
) -> None:
    """AC-41 (FR-35), step 6: the document deleted during the processing: the write finds no row
    to lock and writes nothing; nothing of the document reappears."""
    world = kb_world
    document = world.document(world.contrats, "Contrat.pdf")
    job = await claim_and_start(world, engine)
    delete_document(world, world.contrats, document)

    outcome = await jobs.write_result(
        engine, job, embedded(drafts("Texte.")), embedding_model=MODEL, page_count=1, now=T0
    )

    assert outcome == "document_deleted"
    assert document_row(world, world.acme, document) is None
    assert chunk_rows(world, world.acme, document) == []
    assert world.worker_query(world.acme, "SELECT id FROM chunks") == []
    assert job_row(world, world.acme, document) is None


async def test_write_result_abandons_when_lease_lost(kb_world: World, engine: AsyncEngine) -> None:
    """Added: a worker whose lease expired and was taken by another worker writes nothing (the
    other one owns the job now)."""
    world = kb_world
    document = world.document(world.contrats, "Contrat.pdf")
    job = await claim_and_start(world, engine)
    taken = await claim(engine, T0 + timedelta(seconds=LEASE_SECONDS + 1))
    assert taken.job_id == job.job_id

    outcome = await jobs.write_result(
        engine, job, embedded(drafts("Texte.")), embedding_model=MODEL, page_count=1, now=T0
    )

    assert outcome == "lease_lost"
    assert chunk_rows(world, world.acme, document) == []
    doc = document_row(world, world.acme, document)
    assert doc is not None and doc["status"] == "processing"
    row = job_row(world, world.acme, document)
    assert row is not None and row["lease_token"] == taken.lease_token


async def test_attempts_over_max_marks_internal_error_and_drops_job(
    kb_world: World, engine: AsyncEngine
) -> None:
    """Step 1 (AC-33, FR-29): a job claimed beyond `INGESTION_MAX_ATTEMPTS` puts its document in
    error, reason `internal_error`, and is deleted; the original stays (downloadable, AC-45)."""
    world = kb_world
    document = world.document(world.contrats, "Contrat.pdf")
    original = world.original(document)
    world.worker_execute(
        world.acme,
        "UPDATE ingestion_jobs SET attempts = %s WHERE organization_id = %s AND document_id = %s",
        MAX_ATTEMPTS,
        world.acme,
        document,
    )
    job = await claim(engine)
    assert job.attempts == MAX_ATTEMPTS + 1

    outcome = await jobs.start(engine, job, now=T0, max_attempts=MAX_ATTEMPTS, store=_store(world))

    assert outcome == "exhausted"
    doc = document_row(world, world.acme, document)
    assert doc is not None
    assert (doc["status"], doc["error_reason"], doc["updated_at"]) == (
        "error",
        "internal_error",
        T0,
    )
    assert job_row(world, world.acme, document) is None
    assert original.is_file()


async def test_start_marks_processing(kb_world: World, engine: AsyncEngine) -> None:
    """Added (step 3): the last allowed attempt still starts: the document goes `processing`;
    `start` returns its base and media type, read under the job's organization."""
    world = kb_world
    document = world.document(world.contrats, "Annexe.docx")
    world.worker_execute(
        world.acme,
        "UPDATE ingestion_jobs SET attempts = %s WHERE organization_id = %s AND document_id = %s",
        MAX_ATTEMPTS - 1,
        world.acme,
        document,
    )
    job = await claim(engine)

    started = await jobs.start(engine, job, now=T0, max_attempts=MAX_ATTEMPTS, store=_store(world))

    assert started == jobs.StartedDocument(
        knowledge_base_id=world.contrats.id, media_type="docx", name="Annexe.docx"
    )
    doc = document_row(world, world.acme, document)
    assert doc is not None
    assert (doc["status"], doc["updated_at"]) == ("processing", T0)


async def test_absent_document_drops_job_and_original(kb_world: World, engine: AsyncEngine) -> None:
    """Step 2: the document deleted after the claim (its original left on disk, e.g. locked at
    the deletion): `start` reports it, keeps no job, and removes the original."""
    world = kb_world
    document = world.document(world.contrats, "Contrat.pdf")
    original = world.original(document)
    job = await claim(engine)
    delete_document(world, world.contrats, document)
    assert original.is_file()

    outcome = await jobs.start(engine, job, now=T0, max_attempts=MAX_ATTEMPTS, store=_store(world))

    assert outcome == "document_deleted"
    assert job_row(world, world.acme, document) is None
    assert not original.exists()


async def test_release_lease_makes_job_claimable_now(kb_world: World, engine: AsyncEngine) -> None:
    """Step 8: a released lease makes the job free at once (no wait for the 120 s), its attempt
    counted; the next claim, at the same instant, takes it with a new token, and the old token
    no longer renews anything."""
    world = kb_world
    document = world.document(world.contrats, "Contrat.pdf")
    job = await claim_and_start(world, engine)

    assert await jobs.release_lease(engine, job) is True

    row = job_row(world, world.acme, document)
    assert row is not None
    assert (row["attempts"], row["lease_token"], row["lease_expires_at"]) == (1, None, None)
    assert await jobs.release_lease(engine, job) is False  # already released
    again = await claim(engine, T0)
    assert (again.job_id, again.attempts) == (job.job_id, 2)
    assert again.lease_token != job.lease_token
    assert await jobs.renew_lease(engine, job, now=T0, lease_seconds=60) == "lease_lost"


async def test_deferred_job_consumes_no_attempt(kb_world: World, engine: AsyncEngine) -> None:
    """FR-28 (spec 006): a job given back for later waits until its date, its attempt not counted.
    After a failure of Google, its own failures count too: from the second one, it comes back
    after the others of its mount, later each time."""
    world = kb_world
    document = world.document(world.contrats, "Contrat.pdf")
    until = T0 + timedelta(minutes=5)

    await jobs.defer(engine, await claim_and_start(world, engine), until, now=T0)

    row = job_row(world, world.acme, document)
    assert row is not None
    assert (row["attempts"], row["deferrals"], row["available_at"]) == (0, 0, until)
    assert (row["lease_token"], row["lease_expires_at"]) == (None, None)
    doc = document_row(world, world.acme, document)
    assert doc is not None and doc["status"] == "pending"
    with pytest.raises(AssertionError):
        await claim(engine, until - timedelta(seconds=1))

    for failures, minutes in ((1, 0), (2, 5), (3, 10)):
        job = await claim(engine, until)
        assert job.attempts == 1
        await jobs.defer(engine, job, until, now=until, failed=True)
        row = job_row(world, world.acme, document)
        assert row is not None
        expected = until + timedelta(minutes=minutes)
        assert (row["attempts"], row["deferrals"]) == (0, failures)
        assert row["available_at"] == expected
        until = expected

    job = await claim(engine, until)
    await jobs.defer(engine, replace(job, lease_token=uuid.uuid4()), until, now=until)
    row = job_row(world, world.acme, document)
    assert row is not None and row["lease_token"] == job.lease_token  # not its lease: unchanged


async def test_fail_sets_closed_reason_and_drops_job(kb_world: World, engine: AsyncEngine) -> None:
    """Added (step 7): a closed reason puts the document in error and deletes its job, in one
    transaction; on a deleted document, nothing is written."""
    world = kb_world
    document = world.document(world.contrats, "Contrat.pdf")
    job = await claim_and_start(world, engine)
    later = T0 + timedelta(seconds=5)

    assert await jobs.fail(engine, job, "password_protected", now=later) == "failed"

    doc = document_row(world, world.acme, document)
    assert doc is not None
    assert (doc["status"], doc["error_reason"], doc["updated_at"]) == (
        "error",
        "password_protected",
        later,
    )
    assert job_row(world, world.acme, document) is None

    other = world.document(world.contrats, "Autre.pdf")
    job = await claim_and_start(world, engine)
    assert job.document_id == other
    delete_document(world, world.contrats, other)
    assert await jobs.fail(engine, job, "unreadable", now=later) == "document_deleted"
    assert document_row(world, world.acme, other) is None


async def test_job_of_another_organization_is_worked_under_its_own(
    kb_world: World, engine: AsyncEngine
) -> None:
    """Added (FR-33): a job of Globex is started and written under Globex's context: its passages
    land in Globex's base, and Acme sees none of them."""
    world = kb_world
    document = world.document(world.ventes, "Ventes.pdf")
    job = await claim_and_start(world, engine)
    assert job.organization_id == world.globex

    outcome = await jobs.write_result(
        engine,
        job,
        embedded(drafts("Texte de Globex.")),
        embedding_model=MODEL,
        page_count=1,
        now=T0,
    )

    assert outcome == "written"
    rows = chunk_rows(world, world.globex, document)
    assert [(r["organization_id"], r["knowledge_base_id"]) for r in rows] == [
        (world.globex, world.ventes.id)
    ]
    assert world.query(world.acme, "SELECT id FROM chunks") == []


def _chunk_row(kb: KnowledgeBase, document: uuid.UUID, chunk: jobs.EmbeddedChunk) -> dict[str, Any]:
    draft = chunk.draft
    return {
        "id": uuid.uuid4(),
        "organization_id": kb.organization_id,
        "knowledge_base_id": kb.id,
        "document_id": document,
        "ordinal": draft.ordinal,
        "text": draft.text,
        "heading_path": list(draft.heading_path),
        "page_start": draft.page_start,
        "page_end": draft.page_end,
        "location_kind": draft.location_kind,
        "token_count": draft.token_count,
        "embedding": "[" + ",".join(repr(float(x)) for x in chunk.embedding) + "]",
        "embedding_model": "fake-embedder@0",
        "created_at": T0,
    }


def _floats(value: Any) -> list[float]:
    """A pgvector value read by psycopg without the pgvector adapter: its text form."""
    if isinstance(value, str):
        return [float(x) for x in value.strip("[]").split(",")]
    return [float(x) for x in value]
