"""The real local models (spec 004, T037, T038; AC-31 real, FR-24, FR-25, FR-32, FR-39; plan R3, R8,
P18, P20, R16 and P19).

Marked `models`: skipped unless `RUN_MODELS=1` (never in `check.ps1`). They read the models already
in `LOCAL_MODELS_DIR` (`data/models/`, checked by `local_models.present`); nothing is downloaded
(the network guard of the test process stays on, and the reading child has its own guard). On a
workstation like the user's (≈ 2 GiB free while a document is read), run them alone, with no Ollama
model loaded: the Docling child (≈ 1.5 GiB) is stopped before bge-m3 (≈ 2.2 GiB) is loaded.

Docling runs in the production child (`ReaderProcess` with `DOCLING_READER` and the same
arguments as the worker): offline variables, network guard, prechecks, JSON answers.
"""

import uuid
import zipfile
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path

import pytest

from app.core.clock import SystemClock
from app.core.config import Settings
from app.ingestion import local_models
from app.ingestion.embedder import (
    SentenceTransformerEmbedder,
    TokenCounter,
    expected_model_id,
    model_dir,
)
from app.ingestion.reader import ParsedDocument, ReadError, ReadLimits
from app.ingestion.reader_process import ReaderFactory, ReaderProcess
from app.ingestion.worker import DOCLING_READER
from app.schemas.documents import MediaType
from tests.conftest import settings_for_tests
from tests.fakes import files
from tests.fakes.encrypted_pdf import encrypted_pdf

pytestmark = pytest.mark.models

SEED = 7
LABEL = f"Document fictif {SEED}"
OCR_TEXT = "CTR-TEST-001"


@pytest.fixture(scope="module")
def settings() -> Settings:
    settings = settings_for_tests()
    if not local_models.present(settings):
        pytest.fail(local_models.missing_message(settings))
    return settings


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
    child has been stopped. The offline variables are set before sentence-transformers is
    imported (it is imported by the constructor)."""
    docling.stop()
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HF_HUB_OFFLINE", "1")
        patch.setenv("TRANSFORMERS_OFFLINE", "1")
        return SentenceTransformerEmbedder(model_dir(settings), expected_model_id(settings))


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
