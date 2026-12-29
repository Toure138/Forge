"""The ingestion worker (spec 004, T032 and T033; plan « Worker d'ingestion »).

The worker claims one job at a time (only when the embedding service is available), marks the
document `processing`, reads it (here in its own process, `runner="inline"`, with `FakeReader`),
cuts it into passages, embeds them by batches of 8 (`FakeEmbedder`), renewing its lease every
30 s of the injected clock, then writes everything in one commit. A closed reading error puts the
document in error; any other failure gives the job back (one attempt consumed).

Fixture `kb_world`: « Contrats » (Acme: Carole owner, Eve reader). Documents are uploaded as the
API does (`world.document`, `content=`) and their originals put in `world.store`
(`world.original`); the fake reader recognizes them by the SHA-256 of that content.
"""

import asyncio
import hashlib
import logging
import os
import re
import threading
import time
import uuid
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.pool import NullPool

from app.core.aio import selector_loop_factory
from app.ingestion import jobs
from app.ingestion import worker as worker_module
from app.ingestion.chunker import chunk
from app.ingestion.embedder import EmbeddingUnavailable
from app.ingestion.reader import Block, ParsedDocument, ReadError, ReadLimits
from app.ingestion.reader_process import ReaderFactory, stack_frames
from app.ingestion.worker import sweep_orphans
from app.schemas.documents import MediaType
from tests.conftest import create_test_worker_engine
from tests.factories import KnowledgeBase, World
from tests.fakes import files, zips
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.encrypted_pdf import encrypted_pdf
from tests.fakes.reader import Answer, FakeReader, blocked, simple_document
from tests.ingestion.conftest import run_worker_until_idle, wait_until, worker_in_background

LEASE = timedelta(seconds=120)


class Script:
    """Documents of a test and what the fake reader answers for each."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.answers: dict[str, Answer] = {}

    def add(
        self,
        answer: Answer,
        *,
        name: str | None = None,
        kb: KnowledgeBase | None = None,
        seed: int | None = None,
        content: bytes | None = None,
    ) -> uuid.UUID:
        """A pending document (row, job and original) whose reading answers `answer`; by default
        a small valid PDF (`content`: another file, its type given by the extension of `name`)."""
        seed = len(self.answers) if seed is None else seed
        content = files.pdf(1000 + seed) if content is None else content
        document = self.world.document(
            kb or self.world.contrats, name or f"Document-{seed}.pdf", content=content
        )
        self.world.original(document)
        self.answers[hashlib.sha256(content).hexdigest()] = answer
        return document

    def reader(self) -> FakeReader:
        return FakeReader(self.answers)

    def factory(self, calls_file: Path | None = None) -> ReaderFactory:
        """The fake reader for a reading child (`runner="process"`). The child receives the script
        as it is when it starts: add the documents before their reading child exists."""
        return ReaderFactory(
            "tests.fakes.reader:create_scripted",
            {"script": self.answers, "calls_file": None if calls_file is None else str(calls_file)},
        )


def document_row(world: World, document: uuid.UUID) -> dict[str, Any] | None:
    rows = world.query(
        world.acme,
        "SELECT * FROM documents WHERE organization_id = %s AND id = %s",
        world.acme,
        document,
    )
    return rows[0] if rows else None


def status_of(world: World, document: uuid.UUID) -> tuple[str, str | None] | None:
    row = document_row(world, document)
    return None if row is None else (row["status"], row["error_reason"])


def job_row(world: World, document: uuid.UUID) -> dict[str, Any] | None:
    rows = world.worker_query(
        world.acme,
        "SELECT * FROM ingestion_jobs WHERE organization_id = %s AND document_id = %s",
        world.acme,
        document,
    )
    return rows[0] if rows else None


def chunk_rows(world: World, document: uuid.UUID | None = None) -> list[dict[str, Any]]:
    """Passages as the API (`forge_app`) sees them, in Acme; all of Acme's when no document."""
    if document is None:
        return world.query(world.acme, "SELECT * FROM chunks ORDER BY document_id, ordinal")
    return world.query(
        world.acme,
        "SELECT * FROM chunks WHERE organization_id = %s AND document_id = %s ORDER BY ordinal",
        world.acme,
        document,
    )


def floats(value: Any) -> list[float]:
    if isinstance(value, str):
        return [float(x) for x in value.strip("[]").split(",")]
    return [float(x) for x in value]


def paragraphs(count: int, *, words: str = "Phrase fictive numéro") -> ParsedDocument:
    """`count` pages, one paragraph each."""
    return ParsedDocument(
        blocks=tuple(
            Block(kind="paragraph", text=f"{words} {n}.", page=n) for n in range(1, count + 1)
        ),
        page_count=count,
        location_kind="page",
    )


def records(caplog: pytest.LogCaptureFixture, event: str | None = None) -> list[logging.LogRecord]:
    found = [r for r in caplog.records if r.name == "forge.ingestion"]
    if event is not None:
        found = [r for r in found if r.getMessage().split(" ", 1)[0] == event]
    return found


# --- T032 ------------------------------------------------------------------------------------


@pytest.mark.parametrize("pages", [1000, 1001], ids=["1000", "1001"])
def test_page_limit_boundary(kb_world: World, pages: int) -> None:
    """AC-25 (FR-17): the worker checks `ParsedDocument.page_count` itself, whatever the reader
    (this one ignores the limit): 1 001 pages → `too_long`, no passage; 1 000 → indexed."""
    world = kb_world
    script = Script(world)
    document = script.add(paragraphs(pages))

    assert run_worker_until_idle(world, reader=script.reader()) == 1

    if pages > 1000:
        assert status_of(world, document) == ("error", "too_long")
        assert chunk_rows(world, document) == []
    else:
        assert status_of(world, document) == ("indexed", None)
        assert document_row(world, document)["page_count"] == 1000  # type: ignore[index]
        assert chunk_rows(world, document) != []
    assert job_row(world, document) is None


def test_interrupted_write_resumes_without_duplicates(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-34 (FR-29): the write fails after part of the passages was inserted: none of them is
    ever visible to the API (`forge_app`), the job is given back; the next run indexes the
    document with exactly the expected passages, once each."""
    world = kb_world
    script = Script(world)
    parsed = paragraphs(30, words="Le délai de préavis du contrat fictif est fixé à l'article")
    document = script.add(parsed)
    expected = chunk(parsed, world.embedder.count_tokens, max_tokens=40, overlap_tokens=10)
    assert len(expected) > 4
    settings = {"chunk_max_tokens": 40, "chunk_overlap_tokens": 10}
    real_insert = jobs._insert_chunks
    seen_during: list[int] = []

    async def interrupted(connection: Any, rows: Sequence[Any]) -> None:
        await real_insert(connection, rows[: len(rows) // 2])
        seen_during.append(len(chunk_rows(world)))  # another connection, as the API
        raise RuntimeError("interrupted write")

    monkeypatch.setattr(jobs, "_insert_chunks", interrupted)
    assert run_worker_until_idle(world, reader=script.reader(), settings=settings, max_jobs=1) == 1

    assert seen_during == [0]
    assert chunk_rows(world) == []
    assert status_of(world, document) == ("processing", None)
    job = job_row(world, document)
    assert job is not None
    assert (job["attempts"], job["lease_token"], job["lease_expires_at"]) == (1, None, None)

    monkeypatch.setattr(jobs, "_insert_chunks", real_insert)
    assert run_worker_until_idle(world, reader=script.reader(), settings=settings) == 1

    rows = chunk_rows(world, document)
    assert [(r["ordinal"], r["text"]) for r in rows] == [(c.ordinal, c.text) for c in expected]
    assert status_of(world, document) == ("indexed", None)
    assert job_row(world, document) is None


def test_upload_while_worker_stopped_then_indexed(kb_world: World) -> None:
    """AC-35 (FR-30): the worker stopped, Carole's upload is accepted and the document stays
    `pending` (an hour later still); once the worker runs, it is indexed."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    content = files.pdf(77)
    response = carole.post(
        f"/api/knowledge-bases/{world.contrats.id}/documents",
        content=content,
        headers={"Content-Type": "application/octet-stream", "X-File-Name": "Contrat.pdf"},
    )
    assert response.status_code == 201, response.text
    document = uuid.UUID(response.json()["id"])

    world.clock.advance(hours=1)
    listed = carole.get(f"/api/knowledge-bases/{world.contrats.id}/documents").json()
    assert [(d["id"], d["status"]) for d in listed["items"]] == [(str(document), "pending")]
    job = job_row(world, document)
    assert job is not None and (job["attempts"], job["lease_token"]) == (0, None)

    reader = FakeReader({hashlib.sha256(content).hexdigest(): simple_document("Préavis fictif.")})
    assert run_worker_until_idle(world, reader=reader) == 1

    listed = carole.get(f"/api/knowledge-bases/{world.contrats.id}/documents").json()
    assert [(d["id"], d["status"], d["page_count"]) for d in listed["items"]] == [
        (str(document), "indexed", 1)
    ]
    assert [r["text"] for r in chunk_rows(world, document)] == ["Préavis fictif."]


def test_chunks_carry_embedding_model_and_address(kb_world: World) -> None:
    """FR-31, FR-32: every passage is the chunker's (text, headings, pages, location, order,
    tokens), with the vector of the configured embedder and its `name@version`; the document
    gets its page count and indexing instant (injected clock)."""
    world = kb_world
    script = Script(world)
    parsed = ParsedDocument(
        blocks=(
            Block(kind="heading", text="Contrat fictif", level=1, page=1),
            Block(kind="paragraph", text="Le préavis est de trois mois.", page=1),
            Block(kind="heading", text="Annexe", level=2, page=2),
            Block(kind="paragraph", text="La durée est d'un an.", page=2),
            Block(kind="table", text="", page=3, rows=(("Clé", "Valeur"), ("Durée", "1 an"))),
        ),
        page_count=3,
        location_kind="page",
    )
    document = script.add(parsed)
    embedder = FakeEmbedder(model_id="fake-embedder@7")
    world.clock.advance(minutes=3)

    assert run_worker_until_idle(world, reader=script.reader(), embedder=embedder) == 1

    expected = chunk(parsed, embedder.count_tokens, max_tokens=400, overlap_tokens=50)
    rows = chunk_rows(world, document)
    assert len(rows) == len(expected) > 0
    for row, draft in zip(rows, expected, strict=True):
        assert (row["ordinal"], row["text"]) == (draft.ordinal, draft.text)
        assert tuple(row["heading_path"]) == draft.heading_path
        assert (row["page_start"], row["page_end"]) == (draft.page_start, draft.page_end)
        assert (row["location_kind"], row["token_count"]) == (
            draft.location_kind,
            draft.token_count,
        )
        assert (row["embedding_model"], row["created_at"]) == ("fake-embedder@7", world.now)
        assert (row["organization_id"], row["knowledge_base_id"]) == (world.acme, world.contrats.id)
        vector = embedder.embed_documents([draft.text])[0]
        assert floats(row["embedding"]) == pytest.approx(vector, abs=1e-6)
    doc = document_row(world, document)
    assert doc is not None
    assert (doc["status"], doc["page_count"], doc["indexed_at"]) == ("indexed", 3, world.now)


@pytest.mark.parametrize(
    ("location_kind", "count", "expected"),
    [("none", 0, None), ("page", 3, 3), ("slide", 2, 2), ("sheet", 4, 4)],
    ids=["docx-none", "pdf-pages", "pptx-slides", "xlsx-sheets"],
)
def test_page_count_is_null_for_formats_without_pages(
    kb_world: World, location_kind: str, count: int, expected: int | None
) -> None:
    """Suite 2 after T033 (plan R3): a format without pages (DOCX, TXT, Markdown, CSV, HTML:
    `location_kind` « none ») has no page count: `null` in the list, never 0; PDF and images
    count pages, PPTX slides, XLSX sheets."""
    world = kb_world
    script = Script(world)
    page = None if location_kind == "none" else 1
    document = script.add(
        ParsedDocument(
            blocks=(Block(kind="paragraph", text="Texte fictif.", page=page),),
            page_count=count,
            location_kind=location_kind,  # type: ignore[arg-type]
        )
    )

    assert run_worker_until_idle(world, reader=script.reader()) == 1

    listed = world.client_as(world.eve, world.acme).get(
        f"/api/knowledge-bases/{world.contrats.id}/documents"
    )
    [item] = listed.json()["items"]
    assert (item["status"], item["page_count"]) == ("indexed", expected)
    assert document_row(world, document)["page_count"] == expected  # type: ignore[index]


def test_prechecks_run_before_any_reader(kb_world: World) -> None:
    """T035 (FR-26, RP11): the prechecks run before the reader, whatever the reader: a zip bomb,
    a password-protected PDF and a PDF with too many pages are judged without the reader ever
    being called (here it would have answered a document); a sound file is read."""
    world = kb_world
    script = Script(world)
    bomb = script.add(
        simple_document("Jamais lu."),
        name="Piege.docx",
        content=zips.with_extra_entries(files.docx(5), 10_001),
    )
    locked = script.add(simple_document("Jamais lu."), content=encrypted_pdf(6))
    long = script.add(simple_document("Jamais lu."), content=files.pdf(7, pages=3))
    sound = script.add(simple_document("Lu."), content=files.pdf(8, pages=2))
    reader = script.reader()

    # The limit of attached files (spec 017) can never be above the platform's.
    limits = {"read_max_pages": 2, "attachment_read_max_pages": 2}
    assert run_worker_until_idle(world, reader=reader, settings=limits) == 4

    assert status_of(world, bomb) == ("error", "dangerous_content")
    assert status_of(world, locked) == ("error", "password_protected")
    assert status_of(world, long) == ("error", "too_long")
    assert status_of(world, sound) == ("indexed", None)
    assert reader.calls == [(hashlib.sha256(files.pdf(8, pages=2)).hexdigest(), "pdf")]


def _age(path: Path, world: World, hours: float) -> None:
    """Make `path` look last written `hours` before the test clock's now."""
    stamp = (world.now - timedelta(hours=hours)).timestamp()
    os.utime(path, (stamp, stamp))


def test_orphan_sweep_removes_files_without_rows_per_org(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """T036 (plan « Balayage des orphelins »; FR-35, FR-26): for each organization's folder, under
    that organization's context, the sweep removes the originals that no document row explains
    (a deletion that could not remove a file in use) and those of documents rejected as dangerous;
    it keeps the originals of existing documents, the files of the last hour (an upload's file is
    moved before its row is committed) and any file not named by a UUID. A file of Acme's folder
    named after a Globex document is an orphan of Acme."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    store = world.store
    assert store is not None
    kept_acme = world.document(world.contrats, "Garde.pdf", content=files.pdf(51))
    kept_globex = world.document(world.ventes, "Garde.pdf", content=files.pdf(52))
    rejected = world.document(
        world.contrats, "Piege.docx", "error", "dangerous_content", content=files.docx(53)
    )
    kept = [world.original(kept_acme), world.original(kept_globex)]
    rejected_file = world.original(rejected)
    orphan_acme = store.path_for(world.acme, uuid.uuid4())
    orphan_globex = store.path_for(world.globex, uuid.uuid4())
    globex_named = store.path_for(world.acme, kept_globex)
    recent = store.path_for(world.acme, uuid.uuid4())
    for path in (orphan_acme, orphan_globex, globex_named, recent):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"orphelin fictif")
    not_ours = store.root / str(world.acme) / "notes.txt"
    not_ours.write_bytes(b"autre")
    stray_folder = store.root / "pas-une-organisation"
    stray_folder.mkdir()
    (stray_folder / str(uuid.uuid4())).write_bytes(b"autre")
    for path in [*kept, rejected_file, orphan_acme, orphan_globex, globex_named, not_ours]:
        _age(path, world, hours=2)
    _age(recent, world, hours=0.5)

    removed = asyncio.run(_sweep(world), loop_factory=selector_loop_factory)

    assert removed == 4
    for path in (orphan_acme, orphan_globex, globex_named, rejected_file):
        assert not path.exists(), path
    for path in (*kept, recent, not_ours, *stray_folder.iterdir()):
        assert path.exists(), path
    assert status_of(world, kept_acme) == ("pending", None)
    swept = {r.getMessage() for r in records(caplog, "orphan_removed")}
    assert swept == {
        f"orphan_removed organization_id={org} document_id={path.name}"
        for org, path in (
            (world.acme, orphan_acme),
            (world.globex, orphan_globex),
            (world.acme, globex_named),
            (world.acme, rejected_file),
        )
    }


async def _sweep(world: World) -> int:
    engine = create_test_worker_engine(poolclass=NullPool)
    try:
        assert world.store is not None
        return await sweep_orphans(engine, world.store, now=world.now)
    finally:
        await engine.dispose()


def test_worker_loop_sweeps_at_start_then_every_ten_minutes(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan « Balayage des orphelins »: the loop sweeps when it starts, then every 10 minutes of
    the injected clock."""
    world = kb_world
    sweeps: list[Any] = []

    async def counting(engine: Any, store: Any, *, now: Any) -> int:
        sweeps.append(now)
        return 0

    monkeypatch.setattr(worker_module, "sweep_orphans", counting)
    script = Script(world)
    with worker_in_background(world, reader=script.reader()):
        wait_until(lambda: len(sweeps) == 1)
        world.clock.advance(minutes=9)
        time.sleep(0.3)  # the loop turns many times meanwhile (fast polling)
        assert len(sweeps) == 1
        world.clock.advance(minutes=1)
        wait_until(lambda: len(sweeps) == 2)
    assert sweeps[1] - sweeps[0] == timedelta(minutes=10)


class CountingReader:
    """Wraps a reader: how many readings run at once, and an event set at the first one."""

    def __init__(self, inner: FakeReader) -> None:
        self.inner = inner
        self.running = 0
        self.most = 0
        self.first = threading.Event()
        self._lock = threading.Lock()

    def read(self, path: Path, media_type: MediaType, limits: ReadLimits) -> ParsedDocument:
        with self._lock:
            self.running += 1
            self.most = max(self.most, self.running)
        self.first.set()
        try:
            return self.inner.read(path, media_type, limits)
        finally:
            with self._lock:
                self.running -= 1


def test_one_document_at_a_time(kb_world: World) -> None:
    """Plan « Boucle »: one reading at a time (CPU without GPU): while a document is being read,
    the next job is not even claimed."""
    world = kb_world
    script = Script(world)
    release = threading.Event()
    first = script.add(blocked(release, simple_document("Premier.")))
    second = script.add(blocked(release, simple_document("Second.")))
    reader = CountingReader(script.reader())

    with worker_in_background(world, reader=reader):
        assert reader.first.wait(10)
        jobs_now = [job_row(world, d) for d in (first, second)]
        claimed = [j for j in jobs_now if j is not None and j["lease_token"] is not None]
        waiting = [j for j in jobs_now if j is not None and j["lease_token"] is None]
        assert len(claimed) == 1 and len(waiting) == 1
        assert waiting[0]["attempts"] == 0
        release.set()
        wait_until(lambda: {status_of(world, d) for d in (first, second)} == {("indexed", None)})

    assert reader.most == 1
    assert len(reader.inner.calls) == 2


def test_embedding_service_down_claims_nothing(kb_world: World) -> None:
    """Amended after T001: the embedding service down, the worker claims nothing (no attempt
    consumed, the document stays `pending`); once it is back, the document is indexed."""
    world = kb_world
    script = Script(world)
    document = script.add(simple_document("Texte fictif."))
    reader = script.reader()

    assert run_worker_until_idle(world, reader=reader, embedder=FakeEmbedder(available=False)) == 0

    job = job_row(world, document)
    assert job is not None and (job["attempts"], job["lease_token"]) == (0, None)
    assert status_of(world, document) == ("pending", None)
    assert reader.calls == []

    assert run_worker_until_idle(world, reader=reader, embedder=FakeEmbedder()) == 1
    assert status_of(world, document) == ("indexed", None)


class SlowEmbedder(FakeEmbedder):
    """Each batch takes 25 s of the test clock; records the job's lease seen at each call."""

    def __init__(self, world: World, document: uuid.UUID, seconds: float = 25) -> None:
        super().__init__()
        self.world, self.document, self.seconds = world, document, seconds
        self.batches: list[int] = []
        self.seen: list[tuple[Any, Any]] = []

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        job = job_row(self.world, self.document)
        self.seen.append((self.world.now, job["lease_expires_at"] if job else None))
        self.batches.append(len(texts))
        self.world.clock.advance(seconds=self.seconds)
        return super().embed_documents(texts)


def test_lease_renewed_during_embeddings(kb_world: World) -> None:
    """Amended after T001: embeddings by batches of 8, the lease renewed every 30 s of the
    injected clock while they run: 48 passages, 6 batches of 25 s (150 s > the 120 s lease),
    and the lease never expired."""
    world = kb_world
    script = Script(world)
    document = script.add(paragraphs(48, words="Mot"))
    embedder = SlowEmbedder(world, document)
    settings = {"chunk_max_tokens": 3, "chunk_overlap_tokens": 0}

    assert (
        run_worker_until_idle(world, reader=script.reader(), embedder=embedder, settings=settings)
        == 1
    )

    assert embedder.batches == [8] * 6
    assert all(lease is not None and lease > now for now, lease in embedder.seen)
    # The last batch starts after the first lease (claim + 120 s) would have expired.
    assert embedder.seen[-1][0] >= embedder.seen[0][0] + LEASE
    assert status_of(world, document) == ("indexed", None)
    assert len(chunk_rows(world, document)) == 48


class FailingEmbedder(FakeEmbedder):
    """Fails at its `fail_at`-th batch (the service went down), then reports itself unavailable
    until `restore()`."""

    def __init__(self, fail_at: int) -> None:
        super().__init__()
        self.fail_at = fail_at
        self.batches = 0
        self.down = False

    def available(self) -> bool:
        return not self.down

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.batches += 1
        if self.down or self.batches == self.fail_at:
            self.down = True
            raise EmbeddingUnavailable("service stopped")
        return super().embed_documents(texts)

    def restore(self) -> None:
        self.down = False


def test_embedding_failure_mid_document_releases_lease(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """Amended after T001: the service stops in the middle of a document: the lease is given back
    (one attempt consumed, at most one per outage: nothing is claimed while it is down), nothing
    is written; once it is back, the document is indexed."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    script = Script(world)
    document = script.add(paragraphs(20, words="Mot"))
    embedder = FailingEmbedder(fail_at=2)
    settings = {"chunk_max_tokens": 3, "chunk_overlap_tokens": 0}

    assert (
        run_worker_until_idle(world, reader=script.reader(), embedder=embedder, settings=settings)
        == 1
    )

    job = job_row(world, document)
    assert job is not None
    assert (job["attempts"], job["lease_token"], job["lease_expires_at"]) == (1, None, None)
    assert status_of(world, document) == ("processing", None)
    assert chunk_rows(world) == []
    [retried] = records(caplog, "retried")
    assert "error_class=EmbeddingUnavailable" in retried.getMessage()

    embedder.restore()
    assert (
        run_worker_until_idle(world, reader=script.reader(), embedder=embedder, settings=settings)
        == 1
    )
    assert status_of(world, document) == ("indexed", None)
    assert len(chunk_rows(world, document)) == 20


def test_document_without_passages_is_no_text(kb_world: World) -> None:
    """Added: a reading whose blocks hold no text gives no passage: `no_text` (FR-28), never an
    indexed document without passages."""
    world = kb_world
    script = Script(world)
    document = script.add(
        ParsedDocument(
            blocks=(Block(kind="paragraph", text="   ", page=1),),
            page_count=1,
            location_kind="page",
        )
    )

    assert run_worker_until_idle(world, reader=script.reader()) == 1

    assert status_of(world, document) == ("error", "no_text")
    assert job_row(world, document) is None


class StallingEmbedder(FakeEmbedder):
    """Never answers until `release` is set (a service that hangs)."""

    def __init__(self) -> None:
        super().__init__()
        self.release = threading.Event()
        self.called = threading.Event()

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.called.set()
        self.release.wait(30)
        return super().embed_documents(texts)


def test_embedding_batch_waits_at_most_the_lease(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """Amended after T001: a batch waits at most `INGESTION_LEASE_SECONDS` of the injected clock;
    beyond, it counts as the service being unavailable: lease given back, nothing written; the
    next attempt indexes the document."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    script = Script(world)
    document = script.add(simple_document("Texte fictif."))
    embedder = StallingEmbedder()

    with worker_in_background(world, reader=script.reader(), embedder=embedder):
        assert embedder.called.wait(10)
        world.clock.advance(seconds=121)
        wait_until(lambda: len(records(caplog, "retried")) == 1)
        assert chunk_rows(world) == []
        embedder.release.set()  # the abandoned thread ends; its result is ignored
        wait_until(lambda: status_of(world, document) == ("indexed", None))

    [retried] = records(caplog, "retried")
    assert "attempt=1 " in retried.getMessage()
    assert "error_class=EmbeddingUnavailable" in retried.getMessage()
    assert len(chunk_rows(world, document)) == 1


def test_reading_waits_at_most_the_read_timeout(kb_world: World) -> None:
    """FR-27 (inline runner; the reading child is T034's): a reading longer than
    `READ_TIMEOUT_SECONDS` of the injected clock puts the document in error, reason `timeout`,
    without retry; the lease is renewed meanwhile."""
    world = kb_world
    script = Script(world)
    release = threading.Event()
    answer = blocked(release, simple_document("Jamais lu."))
    document = script.add(answer)

    with worker_in_background(world, reader=script.reader()):
        assert answer.started.wait(10)
        for _ in range(2):  # twice 31 s: renewed twice, never expired
            world.clock.advance(seconds=31)
            wait_until(
                lambda: (
                    (job_row(world, document) or {}).get("lease_expires_at") == world.now + LEASE
                )
            )
        world.clock.advance(minutes=61)
        wait_until(lambda: status_of(world, document) == ("error", "timeout"))
        release.set()

    assert job_row(world, document) is None
    assert chunk_rows(world) == []


class BrokenAvailability(FakeEmbedder):
    """`available()` fails once (e.g. the database or the service probe broke), then works."""

    def __init__(self) -> None:
        super().__init__()
        self.failed = False

    def available(self) -> bool:
        if not self.failed:
            self.failed = True
            raise ConnectionError("probe failed")
        return True


def test_loop_survives_an_unexpected_error(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """Added: an error outside of any job (here the availability probe) is logged by class name
    and the loop goes on."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    script = Script(world)
    document = script.add(simple_document("Texte fictif."))

    with worker_in_background(world, reader=script.reader(), embedder=BrokenAvailability()):
        wait_until(lambda: status_of(world, document) == ("indexed", None))

    [error] = records(caplog, "loop_error")
    event, error_class, stack = error.getMessage().split(" ")
    assert (event, error_class) == ("loop_error", "error_class=ConnectionError")
    assert_safe_stack(stack, innermost="tests.ingestion.test_worker:BrokenAvailability.available:")
    assert error.levelno == logging.ERROR


# --- T033 ------------------------------------------------------------------------------------

DOCUMENT_FIELDS = {
    "id",
    "name",
    "media_type",
    "size_bytes",
    "status",
    "error_reason",
    "source",
    "page_count",
    "created_at",
    "indexed_at",
}


@pytest.mark.parametrize(
    "reason",
    ["password_protected", "unreadable", "no_text"],
    ids=["password", "corrupt", "blank"],
)
def test_error_reasons_are_closed_and_plain(
    kb_world: World, caplog: pytest.LogCaptureFixture, reason: str
) -> None:
    """AC-31 (FR-28, fake reader): a password-protected PDF, a corrupt one, a blank scan: the
    members read the closed reason in the list of documents, and nothing technical (no class
    name, no message); the job is gone, no retry, no passage."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    script = Script(world)
    document = script.add(ReadError(reason), name="Scan-Zorglub.pdf")  # type: ignore[arg-type]
    reader = script.reader()

    assert run_worker_until_idle(world, reader=reader) == 1

    eve = world.client_as(world.eve, world.acme)  # a Reader of the base
    listed = eve.get(f"/api/knowledge-bases/{world.contrats.id}/documents")
    assert listed.status_code == 200
    [item] = listed.json()["items"]
    assert set(item) == DOCUMENT_FIELDS
    assert (item["id"], item["status"], item["error_reason"]) == (str(document), "error", reason)
    assert "ReadError" not in listed.text and "Traceback" not in listed.text
    assert job_row(world, document) is None
    assert chunk_rows(world) == []
    assert len(reader.calls) == 1
    [failed] = records(caplog, "failed")
    assert f"reason={reason}" in failed.getMessage()
    assert f"document_id={document}" in failed.getMessage()


class Watcher:
    """Polls, from its own `forge_app` connection under Acme's context, what the API could see
    of a document while the test runs: its row, its passages, and every passage of Acme."""

    def __init__(self, world: World, document: uuid.UUID) -> None:
        self.world, self.document = world, document
        self.seen_rows = 0
        self.seen_chunks = 0
        self.samples = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._watch, daemon=True)

    def _watch(self) -> None:
        from tests.conftest import connect_test_database
        from tests.db.conftest import set_context

        with connect_test_database("TEST_DATABASE_URL") as conn:
            while not self._stop.is_set():
                set_context(conn, org=self.world.acme)
                rows = conn.execute(
                    "SELECT count(*) FROM documents WHERE id = %s", (self.document,)
                ).fetchone()
                chunks = conn.execute(
                    "SELECT count(*) FROM chunks WHERE organization_id = %s", (self.world.acme,)
                ).fetchone()
                conn.commit()
                assert rows is not None and chunks is not None
                self.seen_rows = max(self.seen_rows, rows[0])
                self.seen_chunks = max(self.seen_chunks, chunks[0])
                self.samples += 1
                self._stop.wait(0.005)

    def start(self) -> "Watcher":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(10)


@pytest.mark.parametrize("noticed", ["at_write", "at_renewal"])
def test_delete_during_processing_never_reappears(
    kb_world: World,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    noticed: str,
) -> None:
    """AC-41 (FR-35): D `processing` (fake reader blocked), Carole deletes it, then the reader is
    released and ends: nothing of D exists (row, passage, job, original), and from the deletion
    on, the API never sees D nor any passage. The worker notices either at its final write
    (`at_write`), or as soon as it renews its lease, without waiting for the reader
    (`at_renewal`; there, the original was in use at the deletion: the worker removes it)."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    assert world.store is not None
    script = Script(world)
    release = threading.Event()
    answer = blocked(release, simple_document("Passage fictif Zorglub."))
    document = script.add(answer)
    original = world.store.path_for(world.acme, document)
    carole = world.client_as(world.carole, world.acme)

    with worker_in_background(world, reader=script.reader()):
        assert answer.started.wait(10)
        assert status_of(world, document) == ("processing", None)
        if noticed == "at_renewal":  # Windows: a file being read cannot be deleted
            monkeypatch.setattr(world.store, "delete", lambda org, doc: "locked")
        deleted = carole.delete(f"/api/knowledge-bases/{world.contrats.id}/documents/{document}")
        assert deleted.status_code == 204
        monkeypatch.undo()
        watcher = Watcher(world, document).start()
        if noticed == "at_renewal":
            assert original.is_file()  # left by the deletion
            world.clock.advance(seconds=31)
            wait_until(lambda: len(records(caplog, "abandoned_deleted")) == 1)
            assert not release.is_set()  # the reader never ended
            assert not original.exists()
            release.set()
        else:
            release.set()
            wait_until(lambda: len(records(caplog, "abandoned_deleted")) == 1)
        wait_until(lambda: watcher.samples > 5)
        watcher.stop()

    assert (watcher.seen_rows, watcher.seen_chunks) == (0, 0)
    assert document_row(world, document) is None
    assert job_row(world, document) is None
    assert chunk_rows(world) == []
    assert world.worker_query(world.acme, "SELECT id FROM chunks") == []
    assert world.worker_query(world.acme, "SELECT id FROM documents") == []
    assert not original.exists()
    assert records(caplog, "indexed") == []
    listed = carole.get(f"/api/knowledge-bases/{world.contrats.id}/documents").json()
    assert listed["items"] == []


class FlakyReader:
    """Raises `error` for the first `failures` readings of each content, then delegates."""

    def __init__(self, inner: FakeReader, error: Exception, failures: int = 1) -> None:
        self.inner, self.error, self.failures = inner, error, failures
        self.attempts: dict[Path, int] = {}

    def read(self, path: Path, media_type: MediaType, limits: ReadLimits) -> ParsedDocument:
        self.attempts[path] = self.attempts.get(path, 0) + 1
        if self.attempts[path] <= self.failures:
            raise self.error
        return self.inner.read(path, media_type, limits)


def test_unexpected_exception_releases_lease_and_retries(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """Step 8 (FR-29): an unexpected exception gives the job back at once (one attempt counted,
    nothing written); the next claim retries it and indexes it. Failing at every attempt, the
    document ends in `internal_error` after `INGESTION_MAX_ATTEMPTS` readings (AC-33, inline)."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    script = Script(world)
    document = script.add(simple_document("Texte fictif."))
    reader = FlakyReader(script.reader(), RuntimeError("reader bug"))

    assert run_worker_until_idle(world, reader=reader, max_jobs=1) == 1

    job = job_row(world, document)
    assert job is not None
    assert (job["attempts"], job["lease_token"], job["lease_expires_at"]) == (1, None, None)
    assert status_of(world, document) == ("processing", None)
    assert chunk_rows(world) == []
    [retried] = records(caplog, "retried")
    assert retried.levelno == logging.WARNING
    assert retried.exc_info is None
    assert "attempt=1 " in retried.getMessage()
    *_, error_class, stack = retried.getMessage().split(" ")
    assert error_class == "error_class=RuntimeError"
    assert_safe_stack(stack, innermost="tests.ingestion.test_worker:FlakyReader.read:")

    assert run_worker_until_idle(world, reader=reader) == 1
    assert status_of(world, document) == ("indexed", None)
    assert job_row(world, document) is None

    hopeless = script.add(simple_document("Jamais indexé."))
    always = FlakyReader(script.reader(), OSError("broken"), failures=99)
    assert run_worker_until_idle(world, reader=always) == 4  # 3 readings, then the verdict
    assert status_of(world, hopeless) == ("error", "internal_error")
    assert sum(always.attempts.values()) == 3
    assert job_row(world, hopeless) is None


CLOSED_FIELDS = {
    "organization_id",
    "document_id",
    "media_type",
    "attempt",
    "reason",
    "duration_ms",
    "pages",
    "chunks",
    "connections",
    "error_class",
    "stack",
    "previews",
    "thumbnails",
    "bytes",
}
CLOSED_EVENTS = {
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
    "previews_made",
    "previews_none",
}
SAFE_FRAME = re.compile(r"^[A-Za-z_][\w.]*:[\w.<>]+:\d+$")


def assert_safe_stack(field: str, *, innermost: str) -> None:
    """Suite 3 after T033: `stack=module:function:line,…`, at most 10 frames, innermost last;
    dotted module names only (never a path), no message, no value."""
    name, _, value = field.partition("=")
    assert name == "stack"
    frames = value.split(",")
    assert 1 <= len(frames) <= 10
    assert all(SAFE_FRAME.match(frame) for frame in frames), frames
    assert frames[-1].startswith(innermost), frames
    assert "/" not in value and "\\" not in value and ".py:" not in value


def test_logs_never_contain_document_names(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """NFR Observabilité: across an indexing, a failed reading, an exception and a deletion, no
    log record (of any logger) holds a document name, a passage text nor an exception message;
    the `forge.ingestion` records hold only closed fields, and the exception by its class name."""
    caplog.set_level(logging.DEBUG)
    world = kb_world
    script = Script(world)
    indexed = script.add(simple_document("Passage secret Quetzalcoatl."), name="Zorglub-indexé.pdf")
    broken = script.add(ReadError("unreadable"), name="Zorglub-cassé.pdf")
    release = threading.Event()
    answer = blocked(release, simple_document("Passage secret Quetzalcoatl bis."))
    deleted = script.add(answer, name="Zorglub-supprimé.pdf")
    reader = FlakyReader(script.reader(), RuntimeError("Xylophage: Zorglub Quetzalcoatl"))

    with worker_in_background(world, reader=reader):
        assert answer.started.wait(20)
        carole = world.client_as(world.carole, world.acme)
        response = carole.delete(f"/api/knowledge-bases/{world.contrats.id}/documents/{deleted}")
        assert response.status_code == 204
        release.set()
        wait_until(lambda: len(records(caplog, "abandoned_deleted")) == 1)
        wait_until(lambda: status_of(world, indexed) == ("indexed", None))
        wait_until(lambda: status_of(world, broken) == ("error", "unreadable"))

    for record in caplog.records:
        text = record.getMessage() + repr(record.args) + (record.exc_text or "")
        for secret in ("Zorglub", "Quetzalcoatl", "Xylophage"):
            assert secret not in text, (record.name, text)
    ingestion = records(caplog)
    assert {r.getMessage().split(" ")[0] for r in ingestion} >= {
        "claimed",
        "retried",
        "failed",
        "indexed",
        "abandoned_deleted",
    }
    for record in ingestion:
        assert record.exc_info is None
        event, *fields = record.getMessage().split(" ")
        assert event in CLOSED_EVENTS
        assert {field.split("=", 1)[0] for field in fields} <= CLOSED_FIELDS
    retried = [r.getMessage() for r in records(caplog, "retried")]
    assert retried
    for message in retried:
        *_, error_class, stack = message.split(" ")
        assert error_class == "error_class=RuntimeError"
        assert_safe_stack(stack, innermost="tests.ingestion.test_worker:FlakyReader.read:")


def _deep(depth: int, secret: str) -> None:
    hidden = f"local value {secret}"  # a local: never in the frames
    if depth == 0:
        raise ValueError(f"message {secret} {hidden}")
    _deep(depth - 1, secret)


def test_stack_frames_are_modules_functions_and_lines_only() -> None:
    """Suite 3 after T033: the frames of an unexpected exception are its last 10 (innermost
    last), each `module:function:line` with the module relative to `sys.path` (no path, no
    message, no local nor global value)."""
    try:
        _deep(20, "Zorglub")
    except ValueError as exc:
        frames = stack_frames(exc)
    assert len(frames) == 10
    assert all(f.startswith("tests.ingestion.test_worker:_deep:") for f in frames)
    assert "Zorglub" not in repr(frames)
    assert_safe_stack("stack=" + ",".join(frames), innermost="tests.ingestion.test_worker:_deep:")
