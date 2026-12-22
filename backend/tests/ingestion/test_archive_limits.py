"""Archive and page limits before reading (spec 004, T018; FR-17, FR-26, AC-30 and AC-31 (unit
side), plan P6 and « Lecteur Docling et contrat commun »).

`precheck(path, media_type, limits)` runs in the reading child before Docling: OOXML packages are
measured from their central directory only (entries, declared uncompressed size, slides, sheets),
PDFs are opened by pdfium (password, corruption, pages). Nothing dangerous is versioned: every
trapped file is forged here, in `tmp_path` (headers that lie, 10 001 empty entries), and nothing is
ever decompressed (the spies prove it).
"""

import io
import subprocess
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from app.ingestion.archive_limits import precheck
from app.ingestion.reader import ReadError, ReadLimits
from app.schemas.documents import MediaType
from tests.factories import World
from tests.fakes import files, zips
from tests.fakes.encrypted_pdf import encrypted_pdf
from tests.fakes.reader import read_calls, simple_document
from tests.ingestion.conftest import run_worker_until_idle
from tests.ingestion.test_worker import Script, chunk_rows, job_row, status_of

DEFAULT = ReadLimits(max_pages=1_000, max_uncompressed_bytes=1 << 30, max_archive_entries=10_000)
TWO_GIB = 1 << 31
MAIN_PART = {"docx": "word/document.xml", "pptx": "ppt/presentation.xml", "xlsx": "xl/workbook.xml"}


def _write(tmp_path: Path, data: bytes, name: str) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _reason(path: Path, media_type: MediaType, limits: ReadLimits = DEFAULT) -> str | None:
    try:
        precheck(path, media_type, limits)
    except ReadError as error:
        return error.reason
    return None


_lying_size = zips.with_lying_size
_with_extra_entries = zips.with_extra_entries


def _entries(data: bytes) -> int:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return len(archive.infolist())


def _declared(data: bytes) -> int:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return sum(info.file_size for info in archive.infolist())


@pytest.fixture
def no_decompression(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Spies: any entry opened, read, extracted or tested fails the test. Files must be written
    before this fixture is requested (writing a package opens its entries)."""
    calls: list[str] = []

    def spy(name: str) -> Callable[..., object]:
        def refuse(self: zipfile.ZipFile, *args: object, **kwargs: object) -> object:
            calls.append(name)
            raise AssertionError(f"ZipFile.{name} decompresses an entry")

        return refuse

    for method in ("open", "read", "extract", "extractall", "testzip"):
        monkeypatch.setattr(zipfile.ZipFile, method, spy(method))
    return calls


# --- Zip bombs (FR-26, AC-30) ---------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["docx", "pptx", "xlsx"])
def test_declared_uncompressed_size_over_limit_is_dangerous(tmp_path: Path, kind: str) -> None:
    sample = files.sample(kind, 1)
    bomb = _lying_size(sample, MAIN_PART[kind], TWO_GIB)  # a few KiB that claim 2 GiB
    assert len(bomb) < 16 * 1024
    assert _reason(_write(tmp_path, bomb, f"bomb.{kind}"), kind) == "dangerous_content"  # type: ignore[arg-type]
    # honest sizes too: the sum of the declared sizes is what is bounded
    small = ReadLimits(DEFAULT.max_pages, _declared(sample) - 1, DEFAULT.max_archive_entries)
    assert _reason(_write(tmp_path, sample, f"ok.{kind}"), kind, small) == "dangerous_content"  # type: ignore[arg-type]


def test_entry_count_over_limit_is_dangerous(tmp_path: Path) -> None:
    package = _with_extra_entries(files.docx(2), 10_001 - _entries(files.docx(2)))
    assert _entries(package) == 10_001
    assert _reason(_write(tmp_path, package, "many.docx"), "docx") == "dangerous_content"


def test_nested_archive_never_opened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An embedded package (a chart's workbook in a DOCX is legitimate) is one entry of the outer
    archive: counted by its declared size, never opened, whatever it claims inside (depth 1)."""
    inner_bomb = _lying_size(files.xlsx(3), "xl/workbook.xml", TWO_GIB)
    package = _with_extra_entries(
        files.docx(3), 0, inner={"word/embeddings/Microsoft_Excel_Worksheet.xlsx": inner_bomb}
    )
    path = _write(tmp_path, package, "nested.docx")
    opened: list[object] = []
    original_init = zipfile.ZipFile.__init__

    def record(self: zipfile.ZipFile, file: object, *args: object, **kwargs: object) -> None:
        opened.append(file)
        original_init(self, file, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(zipfile.ZipFile, "__init__", record)
    for method in ("open", "read", "extract", "extractall", "testzip"):
        monkeypatch.setattr(zipfile.ZipFile, method, _refuse)
    assert _reason(path, "docx") is None
    assert [Path(str(f)) for f in opened] == [path], "only the outer package is opened"


def _refuse(self: zipfile.ZipFile, *args: object, **kwargs: object) -> object:
    raise AssertionError("an entry was decompressed")


def test_nothing_is_decompressed(tmp_path: Path, request: pytest.FixtureRequest) -> None:
    cases: list[tuple[Path, MediaType, str | None]] = [
        (files.write_sample(tmp_path, "docx", 4), "docx", None),
        (files.write_sample(tmp_path, "pptx", 4), "pptx", None),
        (files.write_sample(tmp_path, "xlsx", 4), "xlsx", None),
        (
            _write(tmp_path, _lying_size(files.docx(4), "word/document.xml", TWO_GIB), "b.docx"),
            "docx",
            "dangerous_content",
        ),
        (_write(tmp_path, files.pptx(4, slides=5), "long.pptx"), "pptx", "too_long"),
        (_write(tmp_path, files.xlsx(4, sheets=5), "long.xlsx"), "xlsx", "too_long"),
    ]
    calls: list[str] = request.getfixturevalue("no_decompression")
    few_pages = ReadLimits(4, DEFAULT.max_uncompressed_bytes, DEFAULT.max_archive_entries)
    for path, media_type, expected in cases:
        assert _reason(path, media_type, few_pages) == expected
    assert calls == []


def test_dangerous_content_is_found_before_too_long(tmp_path: Path) -> None:
    package = _lying_size(files.pptx(5, slides=6), "ppt/presentation.xml", TWO_GIB)
    few_pages = ReadLimits(2, DEFAULT.max_uncompressed_bytes, DEFAULT.max_archive_entries)
    assert _reason(_write(tmp_path, package, "both.pptx"), "pptx", few_pages) == "dangerous_content"


def test_corrupt_package_is_unreadable(tmp_path: Path) -> None:
    truncated = files.docx(6)[:-30]  # the end of central directory record is cut
    assert _reason(_write(tmp_path, truncated, "cut.docx"), "docx") == "unreadable"
    not_a_zip = files.pdf(6)
    assert _reason(_write(tmp_path, not_a_zip, "pdf.xlsx"), "xlsx") == "unreadable"


# Packages whose end records announce a central directory too large to be opened (correction
# after T018): `zipfile` would build it whole in memory. (data, max_archive_entries)
OVERSIZED_DIRECTORIES = [
    pytest.param(zips.forged(1, 0xFFFF_FFFE), 10_000, id="huge_size"),
    pytest.param(zips.forged(10_001, 46), 10_000, id="too_many_entries"),
    pytest.param(zips.forged_zip64(1 << 40, 1 << 50), 10_000, id="zip64"),
    pytest.param(zips.with_long_names(files.docx(9), 20, 1_000), 30, id="honest_long_names"),
]


@pytest.mark.parametrize("kind", ["docx", "pptx", "xlsx"])
@pytest.mark.parametrize(("data", "max_entries"), OVERSIZED_DIRECTORIES)
def test_oversized_central_directory_is_dangerous_without_opening(
    tmp_path: Path, kind: str, data: bytes, max_entries: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-26: a directory announced too large (by its entries, or by its size: at most 512 bytes
    per allowed entry) is `dangerous_content`, read from the end records only: the package is
    never opened, so the directory is never allocated (a forged one does not even exist)."""
    path = _write(tmp_path, data, f"directory.{kind}")

    def refuse(self: zipfile.ZipFile, *args: object, **kwargs: object) -> None:
        raise AssertionError("ZipFile opened: it would build the whole central directory")

    monkeypatch.setattr(zipfile.ZipFile, "__init__", refuse)
    limits = ReadLimits(DEFAULT.max_pages, DEFAULT.max_uncompressed_bytes, max_entries)
    assert _reason(path, kind, limits) == "dangerous_content"  # type: ignore[arg-type]


def test_zip64_placeholders_are_read_normally(tmp_path: Path) -> None:
    """An honest package with ZIP64 end records (placeholders in the classic one) is measured by
    its real figures, then read as usual: its pages count."""
    package = zips.with_zip64_placeholders(_paged("pptx", 4))
    path = _write(tmp_path, package, "zip64.pptx")
    assert _reason(path, "pptx") is None
    assert _reason(path, "pptx", THREE_PAGES) == "too_long"


# --- Pages (FR-17, AC-25 before reading) ----------------------------------------------------------

THREE_PAGES = ReadLimits(max_pages=3, max_uncompressed_bytes=1 << 30, max_archive_entries=10_000)


def _paged(kind: str, count: int) -> bytes:
    if kind == "pdf":
        return files.pdf(7, pages=count)
    if kind == "pptx":
        return files.pptx(7, slides=count)
    return files.xlsx(7, sheets=count)


@pytest.mark.parametrize("kind", ["pdf", "pptx", "xlsx"])
def test_page_count_over_limit_is_too_long(tmp_path: Path, kind: str) -> None:
    path = _write(tmp_path, _paged(kind, 4), f"four.{kind}")
    assert _reason(path, kind, THREE_PAGES) == "too_long"  # type: ignore[arg-type]


@pytest.mark.parametrize("kind", ["pdf", "pptx", "xlsx"])
def test_limits_at_exact_bounds_pass(tmp_path: Path, kind: str) -> None:
    assert _reason(_write(tmp_path, _paged(kind, 3), f"three.{kind}"), kind, THREE_PAGES) is None  # type: ignore[arg-type]
    if kind == "pdf":
        return
    package = _paged(kind, 1)
    entries, declared = _entries(package), _declared(package)
    path = _write(tmp_path, package, f"one.{kind}")
    exact = ReadLimits(1, declared, entries)
    assert _reason(path, kind, exact) is None  # type: ignore[arg-type]
    assert _reason(path, kind, ReadLimits(1, declared - 1, entries)) == "dangerous_content"  # type: ignore[arg-type]
    assert _reason(path, kind, ReadLimits(1, declared, entries - 1)) == "dangerous_content"  # type: ignore[arg-type]


def test_entry_count_at_the_default_limit_passes(tmp_path: Path) -> None:
    package = _with_extra_entries(files.docx(8), 10_000 - _entries(files.docx(8)))
    assert _entries(package) == 10_000
    assert _reason(_write(tmp_path, package, "limit.docx"), "docx") is None


# --- PDF (FR-28, AC-31) ---------------------------------------------------------------------------


def test_password_pdf_is_password_protected(tmp_path: Path) -> None:
    path = _write(tmp_path, encrypted_pdf(9), "protected.pdf")
    with pytest.raises(ReadError) as error:
        precheck(path, "pdf", DEFAULT)
    assert error.value.reason == "password_protected"
    # nothing of the library leaves: no chained exception, no message but the reason
    assert error.value.args == ("password_protected",)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__


def test_owner_password_only_is_readable(tmp_path: Path) -> None:
    """Permissions without a password to open: anyone can read it, so it is not « protected »."""
    assert _reason(_write(tmp_path, encrypted_pdf(9, user_password=""), "perm.pdf"), "pdf") is None


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"%PDF-1.4\n" + bytes(range(256)) * 4, id="garbage_after_header"),
        pytest.param(files.pdf(10, pages=3)[:300], id="truncated"),
        pytest.param(files.png(10), id="not_a_pdf"),
        pytest.param(b"", id="empty"),
    ],
)
def test_corrupt_pdf_is_unreadable(tmp_path: Path, data: bytes) -> None:
    path = _write(tmp_path, data, "corrupt.pdf")
    with pytest.raises(ReadError) as error:
        precheck(path, "pdf", DEFAULT)
    assert error.value.reason == "unreadable"
    assert error.value.__cause__ is None


# --- Other formats, file handles, imports ---------------------------------------------------------


@pytest.mark.parametrize("kind", ["png", "jpeg", "tiff", "txt", "md", "csv", "html"])
def test_formats_without_container_or_pages_pass(tmp_path: Path, kind: str) -> None:
    path = files.write_sample(tmp_path, kind, 11)
    assert _reason(path, kind) is None  # type: ignore[arg-type]  # sample kinds are media types


def test_docx_has_no_page_limit_before_reading(tmp_path: Path) -> None:
    """DOCX has no pages (plan R3): only its archive is measured before reading."""
    no_page = ReadLimits(1, DEFAULT.max_uncompressed_bytes, DEFAULT.max_archive_entries)
    assert _reason(files.write_sample(tmp_path, "docx", 12), "docx", no_page) is None


@pytest.mark.parametrize(
    ("data", "media_type"),
    [
        pytest.param(files.pdf(13, pages=2), "pdf", id="pdf_ok"),
        pytest.param(files.pdf(13, pages=5), "pdf", id="pdf_too_long"),
        pytest.param(encrypted_pdf(13), "pdf", id="pdf_protected"),
        pytest.param(b"%PDF-1.4\nbroken", "pdf", id="pdf_corrupt"),
        pytest.param(files.docx(13), "docx", id="docx_ok"),
        pytest.param(
            _lying_size(files.docx(13), "word/document.xml", TWO_GIB), "docx", id="docx_bomb"
        ),
        pytest.param(files.pptx(13, slides=5), "pptx", id="pptx_too_long"),
    ],
)
def test_original_is_released_after_precheck(
    tmp_path: Path, data: bytes, media_type: MediaType
) -> None:
    """The original is destroyed after `dangerous_content` (FR-26), and Windows refuses to delete an
    open file: precheck closes what it opens, whatever the outcome. The error is kept while the
    original is deleted, as the worker does (its traceback keeps precheck's frames alive, so the
    garbage collector cannot be what closes the file)."""
    path = _write(tmp_path, data, f"original.{media_type}")
    kept: ReadError | None = None
    try:
        precheck(path, media_type, THREE_PAGES)
    except ReadError as error:
        kept = error
    path.unlink()
    assert not path.exists()
    assert kept is None or kept.__traceback__ is not None


def test_archive_limits_import_no_heavy_library() -> None:
    code = (
        "import sys, app.ingestion.archive_limits; "
        "heavy = [m for m in ('docling', 'torch', 'sentence_transformers') if m in sys.modules]; "
        "print(heavy)"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        cwd=Path(__file__).resolve().parents[2],
    )
    assert out.stdout.strip() == "[]"


# --- In the worker, through the reading child (T035; AC-30, FR-26, FR-36, FR-66, R14) ----------


@pytest.mark.parametrize("bomb", ["uncompressed", "entries"])
def test_bomb_documents_marked_dangerous_and_destroyed(
    kb_world: World, tmp_path: Path, bomb: str
) -> None:
    """AC-30: a DOCX of a few KiB that claims 2 GiB once decompressed, then a DOCX of 10 001
    entries, read by the worker in its child: `error` / `dangerous_content` (the reader is never
    called: the prechecks run first), original destroyed after the commit, no passage, nothing
    downloadable; the audit entry `document.rejected_dangerous` has no actor (written by
    `forge_worker`) and no name; the next document of the queue is indexed."""
    world = kb_world
    assert world.store is not None
    script = Script(world)
    calls = tmp_path / "calls.jsonl"
    content = (
        _lying_size(files.docx(21), MAIN_PART["docx"], TWO_GIB)
        if bomb == "uncompressed"
        else _with_extra_entries(files.docx(21), 10_001)
    )
    trapped = script.add(simple_document("Jamais lu."), name="Piège-Zorglub.docx", content=content)
    world.clock.advance(seconds=1)
    following = script.add(simple_document("Document suivant."))
    original = world.store.path_for(world.acme, trapped)
    before = world.audit(world.acme)

    assert run_worker_until_idle(world, reader=script.factory(calls), runner="process") == 2

    assert status_of(world, trapped) == ("error", "dangerous_content")
    assert job_row(world, trapped) is None
    assert chunk_rows(world, trapped) == []
    assert not original.exists()
    assert [c["file_name"] for c in read_calls(calls)] == [str(following)]
    assert status_of(world, following) == ("indexed", None)
    entries = world.audit(world.acme)[len(before) :]
    assert [
        (e["actor_user_id"], e["action"], e["outcome"], e["target_type"], e["target_id"])
        for e in entries
    ] == [(None, "document.rejected_dangerous", "denied", "document", str(trapped))]
    assert entries[0]["details"] == {
        "document_id": str(trapped),
        "knowledge_base_id": str(world.contrats.id),
        "media_type": "docx",
        "size_bytes": len(content),
        "reason": "dangerous_content",
    }
    assert "Zorglub" not in repr(entries) and "Piège" not in repr(entries)
    eve = world.client_as(world.eve, world.acme)
    response = eve.get(f"/api/knowledge-bases/{world.contrats.id}/documents/{trapped}/original")
    assert response.status_code == 404
