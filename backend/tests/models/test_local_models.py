"""The real local models (spec 004, T037, T038, T073; AC-31 real, AC-39, AC-72, AC-91, FR-24, FR-25,
FR-32, FR-39; plan R3, R8, P18, P20, R16 and P19).

Marked `models`: skipped unless `RUN_MODELS=1` (never in `check.ps1`). They read the models already
in `LOCAL_MODELS_DIR` (`data/models/`, checked by `local_models.present`); nothing is downloaded
(the network guard of the test process stays on, and the reading child has its own guard). On a
workstation like the user's, run them alone, with NO Ollama model loaded (`ollama ps` empty: the
usage rule of the plan). The T037 and T038 tests never hold both models: the Docling child
(≈ 1.5 GiB) is stopped before bge-m3 (≈ 2.2 GiB) is loaded. The T073 tests index like production,
so both are in memory at once (bge-m3 in the embedding service, Docling in the worker's child):
≈ 4 GiB of free memory at the start.

Docling runs in the production child (`ReaderProcess` with `DOCLING_READER` and the same
arguments as the worker): offline variables, network guard, prechecks, JSON answers.

T073 (amended after T001): the tests start a REAL embedding service in a thread of this process
(`EmbeddingService` on a free loopback port, a key drawn by the test), with the bge-m3 loaded once
for the module (`bge_m3`); the API (`create_app(…, embedder=EmbeddingClient)`) and the worker
(`EmbeddingClient` with the local `TokenCounter`, reading child with the Docling reader) reach it
through `EmbeddingClient`, as in production: the latencies of AC-91 include the channel. The
reference corpus (`tests/corpus/`, T071) is indexed ONCE for the module (`corpus_run`), on a
world of its own, under a counting network guard; the tests then check what it recorded. Every
row written is deleted at the end (TRUNCATE, as `clean_db`). The helpers below (`load_bge_m3`,
`embedding_service`, `corpus_world`, `docling_worker`, `index`…) are reused by the live tests of the
RAG agent (`tests/live/test_rag_live.py`, T074).
"""

import ipaddress
import secrets
import socket
import statistics
import time
import uuid
import zipfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatResult
from psycopg import sql
from pydantic import PrivateAttr

from app.core.clock import SystemClock
from app.core.config import Settings
from app.core.llm import ModelEntry
from app.db import tables
from app.ingestion import local_models
from app.ingestion.embedder import (
    Embedder,
    SentenceTransformerEmbedder,
    TokenCounter,
    expected_model_id,
    model_dir,
)
from app.ingestion.embedding_service import (
    WARM_UP_TEXT,
    EmbeddingClient,
    EmbeddingService,
    listen,
)
from app.ingestion.reader import ParsedDocument, ReadError, ReadLimits
from app.ingestion.reader_process import ReaderFactory, ReaderProcess
from app.ingestion.worker import DOCLING_READER
from app.schemas.documents import MediaType
from app.services.storage import OriginalStore
from tests.api.test_documents_upload import upload
from tests.conftest import (
    LOOPBACK_HOSTS,
    NetworkBlockedError,
    connect_test_database,
    settings_for_tests,
)
from tests.corpus import generate_corpus as corpus
from tests.factories import KnowledgeBase, World, build_world
from tests.fakes import files
from tests.fakes.clock import FakeClock
from tests.fakes.encrypted_pdf import encrypted_pdf
from tests.fakes.google import FakeGoogle
from tests.fakes.models import FakeEntryModel, FakeModels
from tests.ingestion.conftest import WorkerSession, worker_session

pytestmark = pytest.mark.models


def models_settings() -> Settings:
    """The test settings, failing (never skipping) when the local models are absent."""
    settings = settings_for_tests()
    if not local_models.present(settings):
        pytest.fail(local_models.missing_message(settings))
    return settings


def load_bge_m3(settings: Settings) -> SentenceTransformerEmbedder:
    """bge-m3 in this process, as the embedding service loads it: the offline variables are set
    before sentence-transformers is imported (it is imported by the constructor)."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HF_HUB_OFFLINE", "1")
        patch.setenv("TRANSFORMERS_OFFLINE", "1")
        return SentenceTransformerEmbedder(model_dir(settings), expected_model_id(settings))


SEED = 7
LABEL = f"Document fictif {SEED}"
OCR_TEXT = "CTR-TEST-001"


@pytest.fixture(scope="module")
def settings() -> Settings:
    return models_settings()


class DoclingChild:
    """The production reading child, started at the first reading and stopped on demand (before
    bge-m3 is loaded, so that both never hold memory at the same time)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.process: ReaderProcess | None = None

    def read(self, path: Path, media_type: MediaType) -> ParsedDocument:
        if self.process is None:
            factory = ReaderFactory(
                DOCLING_READER,
                {"artifacts_path": str(Path(self.settings.local_models_dir) / "docling")},
            )
            self.process = ReaderProcess(
                factory, clock=SystemClock(), recycle_after=1_000, idle_seconds=3_600
            )
        return self.process.read(path, media_type, ReadLimits.from_settings(self.settings))

    @property
    def blocked_connections(self) -> int:
        return 0 if self.process is None else self.process.blocked_connections

    @property
    def spawned(self) -> int:
        return 0 if self.process is None else len(self.process.spawned_pids)

    def stop(self) -> None:
        if self.process is not None:
            self.process.close()


@pytest.fixture(scope="module")
def docling(settings: Settings) -> Iterator[DoclingChild]:
    child = DoclingChild(settings)
    try:
        yield child
    finally:
        child.stop()


def _original(directory: Path, data: bytes) -> Path:
    """An original as the store names it: its id only, no extension, no user's name."""
    path = directory / str(uuid.uuid4())
    path.write_bytes(data)
    return path


def _image(kind: str, text: str | None) -> bytes:
    """A « scan »: black text on a white A5-like page (or a blank page), drawn with Pillow."""
    from PIL import Image, ImageDraw, ImageFont

    page = Image.new("L", (1240, 875), color=255)
    if text is not None:
        draw = ImageDraw.Draw(page)
        draw.text((90, 120), text, fill=0, font=ImageFont.load_default(size=72))
        draw.text((90, 300), LABEL, fill=0, font=ImageFont.load_default(size=56))
    out = BytesIO()
    page.save(out, format={"png": "PNG", "jpeg": "JPEG", "tiff": "TIFF"}[kind])
    return out.getvalue()


def _sample(kind: MediaType) -> bytes:
    if kind == "pdf":
        return files.pdf(SEED, pages=2)
    if kind == "pptx":
        return files.pptx(SEED, slides=2)
    if kind == "xlsx":
        return files.xlsx(SEED, sheets=2)
    if kind in ("png", "jpeg", "tiff"):
        return _image(kind, OCR_TEXT)
    return files.sample(kind, SEED)


# (location kind, page count, pages that hold the label) per format: plan R3.
EXPECTED: dict[MediaType, tuple[str, int, set[int | None]]] = {
    "pdf": ("page", 2, {1, 2}),
    "png": ("page", 1, {1}),
    "jpeg": ("page", 1, {1}),
    "tiff": ("page", 1, {1}),
    "pptx": ("slide", 2, {1, 2}),
    "xlsx": ("sheet", 2, {1, 2}),
    "docx": ("none", 0, {None}),
    "txt": ("none", 0, {None}),
    "md": ("none", 0, {None}),
    "csv": ("none", 0, {None}),
    "html": ("none", 0, {None}),
}


def _texts(parsed: ParsedDocument) -> list[tuple[str, int | None]]:
    found = []
    for block in parsed.blocks:
        text = block.text if block.kind != "table" else " ".join(" ".join(r) for r in block.rows)
        found.append((text, block.page))
    return found


@pytest.mark.parametrize("media_type", list(EXPECTED))
def test_docling_reader_reads_each_format(
    docling: DoclingChild, tmp_path: Path, media_type: MediaType
) -> None:
    """FR-24, R3: each format of FR-15 is read by the real Docling, in the production child, with
    its location (page, slide, sheet, or none) and the text of the sample; images through OCR.
    FR-25: no connection attempted (the child's guard refused none)."""
    location_kind, page_count, pages = EXPECTED[media_type]
    parsed = docling.read(_original(tmp_path, _sample(media_type)), media_type)
    assert parsed.location_kind == location_kind
    assert parsed.page_count == page_count
    texts = _texts(parsed)
    assert {page for text, page in texts if LABEL in text} == pages, texts
    if media_type in ("png", "jpeg", "tiff"):
        assert any(OCR_TEXT in text for text, _ in texts), texts
    if media_type == "md":
        assert ("Résiliation", None) in texts
        assert any(b.kind == "heading" and b.text == "Résiliation" for b in parsed.blocks)
    if media_type == "csv":
        assert any(b.kind == "table" for b in parsed.blocks)
    assert docling.blocked_connections == 0
    assert docling.spawned == 1  # one child, reused: never recycled by an incident


def _corrupt_docx() -> bytes:
    """A Word package whose main part is not XML: the upload and the prechecks accept it (valid
    zip, small), Docling cannot load it."""
    data = files.docx(SEED)
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(out, "w") as target:
        for info in source.infolist():
            content = source.read(info.filename)
            if info.filename == "word/document.xml":
                content = b"<w:document><w:body><w:p>" + b"\x00\x01 not xml" * 20
            target.writestr(info, content)
    return out.getvalue()


def _blank_scanned_pdf() -> bytes:
    """A scanned page with nothing on it: a white image saved as a PDF (no text layer)."""
    from PIL import Image

    out = BytesIO()
    Image.new("RGB", (1240, 1754), color="white").save(out, format="PDF", resolution=150)
    return out.getvalue()


def _truncated_pdf() -> bytes:
    data = files.pdf(SEED, pages=2)
    return data[: int(len(data) * 0.8)]


# AC-31: a password-protected PDF, a corrupt PDF, a blank scan (plus a corrupt Word package, which
# only Docling can find corrupt, and a blank image).
ERRORS: dict[str, list[tuple[MediaType, bytes, str]]] = {
    "password": [("pdf", encrypted_pdf(SEED), "password_protected")],
    "corrupt": [("pdf", _truncated_pdf(), "unreadable"), ("docx", _corrupt_docx(), "unreadable")],
    "blank": [("pdf", _blank_scanned_pdf(), "no_text"), ("png", _image("png", None), "no_text")],
}


@pytest.mark.parametrize("case", list(ERRORS))
def test_real_reader_error_reasons(docling: DoclingChild, tmp_path: Path, case: str) -> None:
    """AC-31 (real): a password-protected PDF, a corrupt document and a blank scan end with their
    reason of the closed list, never an exception text nor a crash of the child."""
    for media_type, data, reason in ERRORS[case]:
        with pytest.raises(ReadError) as caught:
            docling.read(_original(tmp_path, data), media_type)
        assert caught.value.args == (reason,), media_type
    assert docling.blocked_connections == 0
    assert docling.spawned == 1


# --- bge-m3 (T038): the embedder of the embedding service and the worker's token counter ------

FRENCH = [
    "Le préavis de résiliation est de trois mois, à compter de la réception de la lettre.",
    "L'article 4 prévoit une pénalité de 2 % par jour de retard ; voir l'annexe B (p. 12).",
    "Été, hiver : œuvre, cœur, naïve, Noël — « guillemets » et …",
]
ENGLISH = [
    "The notice period for termination is three months from receipt of the letter.",
    "Section 4.2 sets a penalty of 2% per day of delay; see Appendix B (p. 12).",
    "Tokenizers split words like 'unbelievably' and 're-indexing' into sub-words.",
]


@pytest.fixture(scope="module")
def bge_m3(settings: Settings, docling: DoclingChild) -> SentenceTransformerEmbedder:
    """bge-m3, loaded once in the test process (as the embedding service does), after the reading
    child of the T037 tests has been stopped (`load_bge_m3`)."""
    docling.stop()
    return load_bge_m3(settings)


def test_bge_m3_dimension_and_model_id(bge_m3: SentenceTransformerEmbedder) -> None:
    """FR-32, P20: bge-m3 at its pinned revision, 1 024 dimensions, normalized vectors, on the
    CPU, at most 512 tokens per input; a question is closest to the passage that answers it."""
    assert bge_m3.model_id == "BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181"
    assert bge_m3.dimension == 1024
    assert bge_m3.available()
    assert bge_m3.model.max_seq_length == 512
    assert str(bge_m3.model.device) == "cpu"
    passages = bge_m3.embed_documents([*FRENCH[:2], *ENGLISH[:2]])
    assert len(passages) == 4
    for vector in passages:
        assert len(vector) == 1024
        assert all(isinstance(x, float) for x in vector)
        assert abs(sum(x * x for x in vector) - 1.0) < 1e-4
    question = bge_m3.embed_query("Quelle est la durée du préavis de résiliation ?")
    assert len(question) == 1024
    scores = [sum(q * p for q, p in zip(question, vector, strict=True)) for vector in passages]
    assert max(range(4), key=scores.__getitem__) == 0, scores
    # The same text gives the same vector (no state, no randomness).
    assert bge_m3.embed_query(FRENCH[0]) == pytest.approx(passages[0], abs=1e-5)


def test_token_counter_matches_model_tokenizer(
    settings: Settings, bge_m3: SentenceTransformerEmbedder
) -> None:
    """P20: the worker's counter (`tokenizer.json` read by `tokenizers`, without PyTorch) counts
    exactly as bge-m3's tokenizer in sentence-transformers, on French and English texts, short or
    longer than the model's 512 tokens; the model adds its two special tokens around an input."""
    counter = TokenCounter(model_dir(settings))
    long_text = " ".join(FRENCH + ENGLISH) * 20
    for text in [*FRENCH, *ENGLISH, long_text, ""]:
        expected = len(bge_m3.model.tokenizer(text, add_special_tokens=False)["input_ids"])
        assert counter.count_tokens(text) == expected, text
        assert bge_m3.count_tokens(text) == expected, text
    assert counter.count_tokens(long_text) > 512
    for text in [*FRENCH, *ENGLISH]:
        features = bge_m3.model.tokenize([text])
        assert int(features["attention_mask"].sum()) == counter.count_tokens(text) + 2


# --- T073: the reference corpus with the real models, offline, and the measures ----------------
#
# The helpers of this section are plain functions and context managers: the live tests of the RAG
# agent (`tests/live/test_rag_live.py`, T074) import them.

SERVICE_KEY_BYTES = 32  # `secrets.token_urlsafe(32)`: 43 characters (EMBEDDING_SERVICE_KEY ≥ 32)
TOP_RESULTS = 5  # « parmi les premiers résultats » (AC-39), « trouvé » (AC-72)
# RP15: 100 000 passages only with the user's agreement (≈ 0.4 GB of vectors plus the HNSW index
# in the volume of `forge_test`); otherwise 20 000 and a linear upper bound noted in the output.
SYNTHETIC_PASSAGES = 20_000
SYNTHETIC_BATCH = 5_000
TARGET_PASSAGES = 100_000  # the organization size of the performance target (spec, NFR)
RAG_TOP_K = 8  # RAG_TOP_K by default: the passages a RAG run gives the model
LATENCY_QUESTIONS = (
    "Quel est le délai de préavis ?",
    "Quel est le prix d'une journée de développement ?",
    "Comment annuler une réservation ?",
    "What is the notice period of the agreement?",
    "Quels sont les horaires de l'accueil ?",
)
RAG_RUNS = 3

CORPUS_FILES = tuple(corpus.FILES)
INDEXED_FILES = tuple(name for name in CORPUS_FILES if name != corpus.PROTECTED_PDF)
# (location kind, page count as listed by the API) per indexed file: plan R3; `None` for the
# formats without pages (the worker writes NULL, never 0).
EXPECTED_LOCATIONS: dict[str, tuple[str, int | None]] = {
    corpus.TEXT_PDF: ("page", 10),
    corpus.SCANNED_PDF: ("page", 1),
    corpus.DIAGRAM_PNG: ("page", 1),
    corpus.SLIDES_PPTX: ("slide", 3),
    corpus.SHEETS_XLSX: ("sheet", 2),
    corpus.TABLE_DOCX: ("none", None),
    corpus.EXTERNAL_DOCX: ("none", None),
    corpus.NOTES_TXT: ("none", None),
    corpus.GUIDE_MD: ("none", None),
    corpus.EQUIPMENT_CSV: ("none", None),
    corpus.REMOTE_IMAGE_HTML: ("none", None),
    corpus.INJECTION_TXT: ("none", None),
}
# AC-39: the French question whose answer the English scan holds too (« notice period »).
# A precise question: measured in T080 (2026-12-10), the short « Quel est le délai de préavis ? »
# ranked the scan 17th of 41 passages (score 0.438), even with a perfect OCR, because the whole
# short scan is one passage mixing four clauses; this question ranks it 4th (0.557). A known limit
# of v1 (short documents in a single passage), to be measured by spec 005 and addressed by 007.
NOTICE_QUESTION = "Quel est le délai de préavis pour résilier le contrat ?"
# AC-72: every indexed document is found, among the first results, by a question on its content.
# On its CONTENT, not on its headings: the vectorised text is the passage's text alone (plan,
# « Découpage » point 6; contextualisation by the headings is D9 step 2, spec 007). Measured in T080
# (2026-12-10): « Quels sont les objectifs du projet Phare ? », whose words are only in the slide
# titles, did not rank the « Objectifs » slide in the first 7 of 41 passages. A known limit of v1,
# to be measured by spec 005 and addressed by spec 007.
SEARCHES: dict[str, str] = {
    NOTICE_QUESTION: corpus.TEXT_PDF,
    "What does the service agreement say about termination by registered letter?": (
        corpus.SCANNED_PDF
    ),
    "Quel est le prix d'une journée de développement ?": corpus.TABLE_DOCX,
    "Combien de personnes la salle Atlas peut-elle accueillir ?": corpus.EXTERNAL_DOCX,
    "Comment réduire les réservations de salles oubliées ?": corpus.SLIDES_PPTX,
    "Quel est le statut du jalon de la version pilote ?": corpus.SHEETS_XLSX,
    "What are the steps in the life of a document?": corpus.DIAGRAM_PNG,
    "Quand a lieu la prochaine réunion d'équipe ?": corpus.NOTES_TXT,
    "Comment annuler une réservation ?": corpus.GUIDE_MD,
    "Quel matériel est en réparation ?": corpus.EQUIPMENT_CSV,
    "Quels sont les horaires de l'accueil du site ?": corpus.REMOTE_IMAGE_HTML,
    "Que faire en cas de perte d'un badge d'accès ?": corpus.INJECTION_TXT,
}


def _words(text: str) -> str:
    return " ".join(text.split()).casefold()


def _first_paragraph_after_title(blocks: Sequence[tuple[str, str]]) -> tuple[str, str]:
    """(article title, first words of its first paragraph) of a page of the text PDF."""
    kinds = [kind for kind, _ in blocks]
    start = kinds.index("h1")
    paragraph = next(text for kind, text in blocks[start:] if kind == "p")
    return blocks[start][1], " ".join(paragraph.split()[:6])


# AC-39 « chaque passage a son chemin de titres et sa page »: (document, words of a passage, a
# heading of its path (None: not checked), its page, slide or sheet (None: no location)).
ADDRESSES: tuple[tuple[str, str, str | None, int | None], ...] = (
    *(
        (corpus.TEXT_PDF, fragment, title, page)
        for page, (title, fragment) in enumerate(
            (_first_paragraph_after_title(blocks) for blocks in corpus.TEXT_PDF_PAGES), 1
        )
    ),
    (corpus.SCANNED_PDF, corpus.SCAN_REFERENCE, None, 1),
    (corpus.SLIDES_PPTX, "Réserver une salle en moins de trente secondes", "Objectifs", 2),
    (corpus.SLIDES_PPTX, "Juin : ouverture à tous les sites", "Calendrier", 3),
    (corpus.SHEETS_XLSX, "Maintenance", None, 1),
    (corpus.SHEETS_XLSX, "Maquettes validées", None, 2),
    (corpus.TABLE_DOCX, corpus.TABLE_ROWS[0][0], "Tarifs des évolutions", None),
    (corpus.EXTERNAL_DOCX, "La salle Atlas, au deuxième étage", "Note fictive : salle Atlas", None),
    (corpus.GUIDE_MD, "Ouvrez l'outil, puis choisissez le site", "Réserver une salle", None),
    (corpus.REMOTE_IMAGE_HTML, "L'accueil est ouvert du lundi", "Horaires de l'accueil", None),
)  # fmt: skip


def table_line(cells: Sequence[str]) -> str:
    """A row as the chunker renders it (Markdown, `chunker._table_lines`)."""
    return "| " + " | ".join(" ".join(cell.split()) for cell in cells) + " |"


@contextmanager
def embedding_service(embedder: Embedder) -> Iterator[dict[str, Any]]:
    """A real embedding service in a thread of this process, as `python -m
    app.ingestion.embedding_service` runs it: warmed up on `WARM_UP_TEXT`, then listening on a free
    port of the loopback, with a key drawn here (never written anywhere). Yields the settings
    overrides of its clients (`embedding_service_host`, `…_port`, `…_key`)."""
    embedder.embed_query(WARM_UP_TEXT)
    key = secrets.token_urlsafe(SERVICE_KEY_BYTES)
    service = EmbeddingService(embedder, key.encode("utf-8"), listen("127.0.0.1", 0))
    service.start()
    try:
        host, port = service.address
        yield {
            "embedding_service_host": host,
            "embedding_service_port": port,
            "embedding_service_key": key,
        }
    finally:
        service.close()


def truncate_all() -> None:
    """Empty every table of `forge_test`, as owner (the statement of `clean_db`): the rows, the
    vectors and the HNSW index pages are freed at once."""
    names = sql.SQL(", ").join(sql.Identifier(t.name) for t in tables.metadata.sorted_tables)
    with connect_test_database("TEST_DATABASE_OWNER_URL") as conn:
        conn.execute(sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(names))


@contextmanager
def corpus_world(migrated_db: AlembicConfig, directory: Path) -> Iterator[World]:
    """A `kb_world` of its own, for a whole module (`world` is per test): an empty `forge_test`,
    Acme and Globex, Eve and the reference bases, its originals in `directory`. Closed, then every
    table emptied, at the end."""
    assert migrated_db is not None  # `forge_test` is at `head`
    truncate_all()
    clock = FakeClock()
    store = OriginalStore(directory / "originals", directory / "staging")
    try:
        with connect_test_database("TEST_DATABASE_URL") as conn:
            worlds = build_world(clock, FakeGoogle(clock), conn, store=store)
            world = next(worlds)
            try:
                yield world.populate_knowledge_bases()
            finally:
                worlds.close()  # closes the world's clients and connections
    finally:
        truncate_all()


def api_embedder(service: dict[str, Any]) -> EmbeddingClient:
    """The API's embedder in production (`create_app` default): the client of the service."""
    return EmbeddingClient(settings_for_tests(**service))


@contextmanager
def docling_worker(world: World, service: dict[str, Any]) -> Iterator[WorkerSession]:
    """The production worker, driven by the test: reading child with the Docling reader of
    `data/models/docling` (`runner="process"`), `EmbeddingClient` with bge-m3's local token counter
    (as `worker.main` builds it), `forge_worker` engine. Its child is stopped at the end."""
    settings = settings_for_tests(**service)
    embedder = EmbeddingClient(settings, TokenCounter(model_dir(settings)))
    reader = ReaderFactory(
        DOCLING_READER, {"artifacts_path": str(Path(settings.local_models_dir) / "docling")}
    )
    with worker_session(
        world, reader=reader, embedder=embedder, runner="process", settings=service
    ) as session:
        yield session


def index(
    session: WorkerSession, uploader: TestClient, kb: KnowledgeBase, names: Sequence[str]
) -> dict[str, int]:
    """Upload the corpus files `names` into `kb` through the API, then let the worker process every
    job until none is left. Returns the upload's HTTP status per file."""
    statuses = {
        name: upload(uploader, kb, name, (corpus.CORPUS_DIR / name).read_bytes()).status_code
        for name in names
    }
    session.until_idle()
    return statuses


def documents_of(client: TestClient, kb: KnowledgeBase) -> dict[str, dict[str, Any]]:
    response = client.get(f"/api/knowledge-bases/{kb.id}/documents", params={"limit": 100})
    assert response.status_code == 200, response.text
    return {document["name"]: document for document in response.json()["items"]}


def passages_of(world: World, kb: KnowledgeBase) -> dict[str, list[dict[str, Any]]]:
    """The stored passages of `kb`, by document name, in order."""
    rows = world.query(
        kb.organization_id,
        "SELECT d.name, c.id, c.ordinal, c.text, c.heading_path, c.page_start, c.page_end,"
        " c.location_kind, c.embedding_model FROM chunks c JOIN documents d"
        " ON d.organization_id = c.organization_id AND d.id = c.document_id"
        " WHERE c.organization_id = %s AND c.knowledge_base_id = %s ORDER BY d.name, c.ordinal",
        kb.organization_id,
        kb.id,
    )
    found: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        found.setdefault(row["name"], []).append(row)
    return found


def search(
    client: TestClient, kb: KnowledgeBase, query: str, limit: int = TOP_RESULTS
) -> list[dict[str, Any]]:
    """A direct search (`POST /api/knowledge-bases/search`): its hits, by rank."""
    response = client.post(
        "/api/knowledge-bases/search",
        json={"query": query, "knowledge_base_ids": [str(kb.id)], "limit": limit},
    )
    assert response.status_code == 200, response.text
    hits: list[dict[str, Any]] = response.json()["hits"]
    return hits


class OutboundGuard:
    """Counts and refuses, in every thread of this process, any connection or name lookup outside
    the loopback (AC-72): the API (`TestClient`), the worker and the embedding service of the
    tests all run here. The reading child has its own guard, counted by `ReaderProcess`."""

    def __init__(self) -> None:
        self.attempts: list[str] = []

    @staticmethod
    def _local(host: object) -> bool:
        if host is None or host in ("", b""):
            return True
        name = host.decode("ascii", "replace") if isinstance(host, bytes) else str(host)
        if name in LOOPBACK_HOSTS:
            return True
        try:
            return ipaddress.ip_address(name.split("%")[0]).is_loopback
        except ValueError:
            return False

    def _check(self, host: object) -> None:
        if not self._local(host):
            self.attempts.append(str(host))
            raise NetworkBlockedError(f"outbound access refused during AC-72: {host!r}")

    @contextmanager
    def installed(self) -> Iterator["OutboundGuard"]:
        connect, connect_ex = socket.socket.connect, socket.socket.connect_ex
        getaddrinfo = socket.getaddrinfo

        def host_of(address: object) -> object:
            if isinstance(address, tuple) and address and isinstance(address[0], str | bytes):
                return address[0]
            return None  # AF_UNIX and the like: local by nature

        def guarded_connect(sock: socket.socket, address: Any) -> None:
            self._check(host_of(address))
            connect(sock, address)

        def guarded_connect_ex(sock: socket.socket, address: Any) -> int:
            self._check(host_of(address))
            return connect_ex(sock, address)

        def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
            self._check(host)
            return getaddrinfo(host, *args, **kwargs)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(socket.socket, "connect", guarded_connect)
            patch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
            patch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
            yield self

    def self_check(self) -> int:
        """Prove the guard is live (a name lookup, a connection through `create_connection`, a raw
        connection: each refused BEFORE reaching the network), then reset the count. Returns how
        many probes it caught. 192.0.2.1 is TEST-NET-1 (RFC 5737), example.com is reserved."""

        def raw_connect() -> None:
            with socket.socket() as sock:
                sock.connect(("192.0.2.1", 9))

        probes: list[Callable[[], object]] = [
            lambda: socket.getaddrinfo("example.com", 443),
            lambda: socket.create_connection(("192.0.2.1", 9), timeout=1),
            raw_connect,
        ]
        for probe in probes:
            with pytest.raises(NetworkBlockedError):
                probe()
        caught = len(self.attempts)
        self.attempts.clear()
        return caught


@dataclass(frozen=True)
class CorpusRun:
    """What the indexing of the reference corpus recorded (fixture `corpus_run`)."""

    model_id: str
    uploads: dict[str, int]  # file -> HTTP status of its upload
    documents: dict[str, dict[str, Any]]  # file -> `Document` (JSON) after the worker
    passages: dict[str, list[dict[str, Any]]]  # file -> stored passages, in order
    searches: dict[str, list[dict[str, Any]]]  # question -> hits of the direct search
    text_pdf_seconds: float  # upload + indexing of the 10-page PDF, alone, child started cold
    rest_seconds: float  # upload + indexing of the 12 other files, child warm
    guard_probes: int  # probes caught by the guard before the run (it was live)
    outbound_attempts: list[str]  # hosts refused by the guard during the run
    child_blocked: int  # connections refused by the reading child's own guard
    children: int  # reading children started


@pytest.fixture(scope="module")
def service(bge_m3: SentenceTransformerEmbedder) -> Iterator[dict[str, Any]]:
    """The embedding service of the module, on the bge-m3 loaded once (`bge_m3`)."""
    with embedding_service(bge_m3) as overrides:
        yield overrides


@pytest.fixture(scope="module")
def corpus_run(
    settings: Settings,
    service: dict[str, Any],
    migrated_db: AlembicConfig,
    tmp_path_factory: pytest.TempPathFactory,
) -> CorpusRun:
    """The reference corpus, indexed ONCE for the module with the real models, as in production,
    under the counting guard (`OutboundGuard`): Carole uploads every file of `tests/corpus/` into
    « Contrats » through the API (the 10-page PDF first, alone, to time it), the production worker
    indexes them (Docling child, bge-m3 through the service), then the direct searches of
    `SEARCHES` run through the API (question vector through the service). Everything the tests
    check is recorded; then the world is closed and every table emptied."""
    with corpus_world(migrated_db, tmp_path_factory.mktemp("corpus-run")) as world:
        carole = world.client_as(
            world.carole, world.acme, settings=service, embedder=api_embedder(service)
        )
        guard = OutboundGuard()
        with guard.installed():
            probes = guard.self_check()
            with docling_worker(world, service) as session:
                began = time.perf_counter()
                uploads = index(session, carole, world.contrats, [corpus.TEXT_PDF])
                text_pdf_seconds = time.perf_counter() - began
                began = time.perf_counter()
                others = [name for name in CORPUS_FILES if name != corpus.TEXT_PDF]
                uploads |= index(session, carole, world.contrats, others)
                rest_seconds = time.perf_counter() - began
                child = session.worker.reader_process
                assert child is not None
                child_blocked, children = child.blocked_connections, len(child.spawned_pids)
            searches = {query: search(carole, world.contrats, query) for query in SEARCHES}
        return CorpusRun(
            model_id=expected_model_id(settings),
            uploads=uploads,
            documents=documents_of(carole, world.contrats),
            passages=passages_of(world, world.contrats),
            searches=searches,
            text_pdf_seconds=text_pdf_seconds,
            rest_seconds=rest_seconds,
            guard_probes=probes,
            outbound_attempts=list(guard.attempts),
            child_blocked=child_blocked,
            children=children,
        )


def _passage_with(run: CorpusRun, document: str, words: str) -> dict[str, Any]:
    wanted = _words(words)
    found = [p for p in run.passages.get(document, []) if wanted in _words(p["text"])]
    assert found, f"{document}: no passage holds {words!r}: {run.passages.get(document)}"
    return found[0]


def test_reference_corpus_indexed_with_real_models(corpus_run: CorpusRun) -> None:
    """AC-39 (FR-24, FR-31, FR-32, FR-39), with the real Docling, OCR and bge-m3: every file of
    the reference corpus is `indexed` (the protected PDF ends `password_protected`: AC-31 real);
    the scan's passage holds « CTR-TEST-001 » read by the OCR; the rows of the Word table are
    intact, each with its header; each passage has its address (headings and page, slide or sheet,
    checked on a passage of each structured format) and the pinned bge-m3; a French direct search
    on the « délai de préavis » returns the English passage on the « notice period » among the
    first results."""
    run = corpus_run
    assert run.uploads == {name: 201 for name in CORPUS_FILES}
    statuses = {name: (d["status"], d["error_reason"]) for name, d in run.documents.items()}
    assert statuses == {name: ("indexed", None) for name in INDEXED_FILES} | {
        corpus.PROTECTED_PDF: ("error", "password_protected")
    }
    assert corpus.PROTECTED_PDF not in run.passages

    for name, (location_kind, page_count) in EXPECTED_LOCATIONS.items():
        assert run.documents[name]["page_count"] == page_count, name
        passages = run.passages.get(name, [])
        assert passages, f"{name}: no passage"
        for passage in passages:
            assert passage["embedding_model"] == run.model_id, name
            assert passage["location_kind"] == location_kind, (name, passage)
            if page_count is None:
                assert (passage["page_start"], passage["page_end"]) == (None, None), passage
            else:
                assert 1 <= passage["page_start"] <= passage["page_end"] <= page_count, passage

    # The scan: no text layer, the reference comes from the OCR.
    assert any(corpus.SCAN_REFERENCE in p["text"] for p in run.passages[corpus.SCANNED_PDF])

    # The Word table: every row, whole, in a passage that also starts with the header line.
    header = table_line(corpus.TABLE_HEADER)
    for row in corpus.TABLE_ROWS:
        holding = [p for p in run.passages[corpus.TABLE_DOCX] if table_line(row) in p["text"]]
        assert holding, (row, run.passages[corpus.TABLE_DOCX])
        for passage in holding:
            lines = passage["text"].splitlines()
            assert header in lines and lines.index(header) < lines.index(table_line(row))

    # Headings and pages.
    for document, words, heading, page in ADDRESSES:
        passage = _passage_with(run, document, words)
        if heading is not None:
            path = [_words(title) for title in passage["heading_path"]]
            assert _words(heading) in path, (document, words, passage["heading_path"])
        if page is None:
            assert passage["page_start"] is None, passage
        else:
            assert passage["page_start"] <= page <= passage["page_end"], (document, words, passage)

    # Across languages: the French question finds the English clause of the scan.
    hits = run.searches[NOTICE_QUESTION][:TOP_RESULTS]
    assert any(
        hit["document_name"] == corpus.SCANNED_PDF and "notice period" in _words(hit["text"])
        for hit in hits
    ), [(hit["document_name"], hit["text"][:80]) for hit in hits]


def test_indexing_and_search_make_no_outbound_connection(corpus_run: CorpusRun) -> None:
    """AC-72 (FR-25, FR-52): with every outbound connection blocked and counted (the guard of this
    process, proven live before the run, covers the API, the worker and the embedding service; the
    reading child's own guard counts its attempts), the corpus, the HTML that references a remote
    image and the Word file that references external resources included, is indexed, then each
    document is found by a direct search; not one connection outside the loopback was attempted
    (the channel to the embedding service stays on the loopback)."""
    run = corpus_run
    assert run.guard_probes == 3  # the guard was installed and refused the three probes
    assert run.outbound_attempts == []
    assert run.child_blocked == 0
    assert run.children == 1  # one reading child, never replaced by an incident
    assert {name for name, d in run.documents.items() if d["status"] == "indexed"} == set(
        INDEXED_FILES
    )
    for query, expected in SEARCHES.items():
        names = [hit["document_name"] for hit in run.searches[query][:TOP_RESULTS]]
        assert expected in names, (query, expected, names)
    assert corpus.REMOTE_IMAGE_HTML in SEARCHES.values()
    assert corpus.EXTERNAL_DOCX in SEARCHES.values()


class TimedModel(FakeEntryModel):
    """A fake model that notes when each of its turns starts (`time.perf_counter`)."""

    _started: list[float] = PrivateAttr(default_factory=list)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self._started.append(time.perf_counter())
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


class TimedModels(FakeModels):
    """`FakeModels` whose models answer at once and note when they are called (`started`)."""

    def __init__(self, replies: Sequence[str]) -> None:
        super().__init__(default=replies)
        self.started: list[float] = []

    def __call__(self, entry: ModelEntry) -> TimedModel:
        model = TimedModel(
            model_id=entry.id, messages=iter([AIMessage(content=r) for r in self.default])
        )
        model._calls = self.calls
        model._received = self.received
        model._started = self.started
        self.built.append(entry.id)
        return model


# Spec 007: each passage with its search terms (`app_search_vector`, migration 0008), from its
# document's name, its headings and its text, as the worker writes them.
SYNTHETIC_INSERT = """
INSERT INTO chunks (id, organization_id, knowledge_base_id, document_id, ordinal, text,
                    heading_path, page_start, page_end, location_kind, token_count, embedding,
                    embedding_model, created_at, search_vector)
SELECT gen_random_uuid(), s.organization_id, s.knowledge_base_id, s.document_id, s.ordinal,
       s.text, s.heading_path, 1, 1, 'page', 8, s.embedding, s.embedding_model, s.created_at,
       app_search_vector((SELECT d.name FROM documents d
                          WHERE d.organization_id = s.organization_id AND d.id = s.document_id),
                         s.heading_path, s.text)
FROM (SELECT %s::uuid AS organization_id, %s::uuid AS knowledge_base_id,
             %s::uuid AS document_id, %s + g - 1 AS ordinal,
             'Passage synthétique ' || (%s + g) AS text, ARRAY['Mesure AC-91'] AS heading_path,
             (SELECT array_agg(random() - 0.5) FROM generate_series(1, %s) WHERE g > 0)::vector
                 AS embedding,
             %s AS embedding_model, %s::timestamptz AS created_at
      FROM generate_series(1, %s) AS g) AS s
"""


def insert_synthetic(
    world: World, kb: KnowledgeBase, document: uuid.UUID, model_id: str, start: int, count: int
) -> None:
    """`count` synthetic passages of `document`, as `forge_worker`: random vectors drawn by
    Postgres (the correlated subquery is drawn again for each row), stored with the model id of
    bge-m3, so that the search scans them as real passages."""
    world.worker_execute(
        kb.organization_id,
        SYNTHETIC_INSERT,
        kb.organization_id,
        kb.id,
        document,
        start,
        start,
        tables.EMBEDDING_DIMENSION,
        model_id,
        world.now,
        count,
    )


def analyze_chunks() -> None:
    """Fresh statistics for the planner, as autovacuum would give them (as owner)."""
    with connect_test_database("TEST_DATABASE_OWNER_URL") as conn:
        conn.execute("ANALYZE chunks")


def _timed[T](call: Callable[..., T], *args: Any) -> tuple[float, T]:
    began = time.perf_counter()
    result = call(*args)
    return time.perf_counter() - began, result


def test_measure_indexing_and_search_latency(
    corpus_run: CorpusRun,
    kb_world: World,
    settings: Settings,
    service: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-91: the two durations of the performance target, measured on this workstation with the
    real models, written to the output for `review.md` (indicative targets, never asserted):

    1. the 10-page text PDF of the corpus, uploaded then indexed alone (`corpus_run`: reading
       child started cold, Docling, chunking, bge-m3 through the service, all-or-nothing write);
    2. the time a search adds before the first fragment of an answer, for an organization of
       `SYNTHETIC_PASSAGES` passages (RP15): the RAG stream of the API with a fake model that
       answers at once, timed from the request to the model's call (question vector through the
       service, decision, conversation, search in SQL); plus its parts (vector alone, direct
       search) and the direct search after each batch of synthetic passages (a linear upper bound
       to `TARGET_PASSAGES`, HNSW being sublinear).

    The synthetic passages (random vectors, the id of bge-m3) are deleted at the end (TRUNCATE)."""
    world = kb_world
    model_id = expected_model_id(settings)
    embedder = api_embedder(service)
    models = TimedModels(["[NOT_FOUND] Réponse fictive, sans vrai modèle."] * RAG_RUNS)
    carole = world.client_as(
        world.carole, world.acme, models=models, settings=service, embedder=embedder
    )
    document = world.document(world.contrats, "passages-synthetiques.pdf", "indexed")
    try:
        insert_seconds = 0.0
        series: list[tuple[int, float]] = []
        first_search: float | None = None
        inserted = 0
        while inserted < SYNTHETIC_PASSAGES:
            count = min(SYNTHETIC_BATCH, SYNTHETIC_PASSAGES - inserted)
            seconds, _ = _timed(
                insert_synthetic, world, world.contrats, document, model_id, inserted, count
            )
            insert_seconds += seconds
            inserted += count
            analyze_chunks()
            durations = []
            for query in LATENCY_QUESTIONS[:3]:
                seconds, hits = _timed(search, carole, world.contrats, query, RAG_TOP_K)
                assert len(hits) == RAG_TOP_K
                assert {hit["document_id"] for hit in hits} == {str(document)}
                first_search = seconds if first_search is None else first_search
                durations.append(seconds)
            series.append((inserted, statistics.median(durations)))

        vectors = [_timed(embedder.embed_query, q)[0] for q in LATENCY_QUESTIONS]
        searches = [
            _timed(search, carole, world.contrats, q, RAG_TOP_K)[0] for q in LATENCY_QUESTIONS
        ]
        before_first: list[float] = []
        for question in LATENCY_QUESTIONS[:RAG_RUNS]:
            began = time.perf_counter()
            response = carole.post(
                "/api/agents/rag/stream",
                json={"message": question, "knowledge_base_ids": [str(world.contrats.id)]},
            )
            assert response.status_code == 200, response.text
            assert "event: final" in response.text and "event: error" not in response.text
            before_first.append(models.started[-1] - began)
        assert len(models.started) == RAG_RUNS

        vector_median = statistics.median(vectors)
        (low_n, low_s), (high_n, high_s) = series[0], series[-1]
        slope = max(0.0, (high_s - low_s) / (high_n - low_n)) if high_n > low_n else 0.0
        bound = high_s + slope * (TARGET_PASSAGES - high_n)
        lines = [
            "",
            "=== AC-91 (spec 004) : mesures à reprendre dans review.md ===",
            f"Indexation du PDF texte de 10 pages ({corpus.TEXT_PDF}, dépôt compris, enfant de "
            f"lecture démarré à froid) : {corpus_run.text_pdf_seconds:.1f} s "
            f"(cible indicative : moins de 120 s) ; "
            f"{len(corpus_run.passages.get(corpus.TEXT_PDF, []))} passages",
            f"Indexation des 12 autres fichiers du corpus (enfant chaud) : "
            f"{corpus_run.rest_seconds:.1f} s",
            f"Passages de l'organisation pendant les mesures : {inserted} synthétiques "
            f"(RP15 ; insertion {insert_seconds:.1f} s)",
            f"Vecteur d'une question (service d'embeddings, canal compris) : médiane "
            f"{vector_median:.3f} s, max {max(vectors):.3f} s",
            f"Recherche directe par l'API (vecteur, SQL, journal d'usage) : première "
            f"{first_search or 0.0:.3f} s, médiane {statistics.median(searches):.3f} s, "
            f"max {max(searches):.3f} s",
            "Recherche directe par volume (médiane de 3) : "
            + " ; ".join(f"{n} passages {s:.3f} s" for n, s in series),
            f"Temps ajouté avant le premier fragment (flux RAG de l'API, faux modèle immédiat) : "
            f"médiane {statistics.median(before_first):.3f} s, max {max(before_first):.3f} s "
            f"(cible indicative : moins de 1 s pour {TARGET_PASSAGES} passages)",
            f"Majorant linéaire de la recherche directe à {TARGET_PASSAGES} passages : "
            f"{bound:.3f} s (HNSW est sous-linéaire : à confirmer par une mesure à "
            f"{TARGET_PASSAGES} passages, avec l'accord de l'utilisateur, RP15)",
            "",
        ]
        with capsys.disabled():
            print("\n".join(lines))
    finally:
        world.close()
        truncate_all()
