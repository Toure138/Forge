"""Reading contract (`app/ingestion/reader.py`) and the fake reader (spec 004, T013; FR-73, P19).

The fake reader recognizes a file by the SHA-256 of its content and answers what the test scripted:
a `ParsedDocument`, a `ReadError` (closed reason, FR-28), or a behavior (`blocked`, `pages`).
"""

import pickle
import sys
import threading
from pathlib import Path

import pytest

from app.ingestion.reader import (
    Block,
    DocumentReader,
    ParsedDocument,
    ReadError,
    ReadLimits,
)
from tests.conftest import settings_for_tests
from tests.fakes import files
from tests.fakes.reader import FakeReader, UnscriptedContent, blocked, pages

LIMITS = ReadLimits(max_pages=1_000, max_uncompressed_bytes=1 << 30, max_archive_entries=10_000)

DOC = ParsedDocument(
    blocks=(
        Block(kind="heading", text="Contrat fictif", level=1, page=1),
        Block(kind="paragraph", text="Le préavis est de trois mois.", page=1),
        Block(kind="table", text="", page=2, rows=(("Article", "Durée"), ("Préavis", "3 mois"))),
    ),
    page_count=2,
    location_kind="page",
)


def _sample(tmp_path: Path, kind: str, seed: int) -> Path:
    return files.write_sample(tmp_path, kind, seed=seed)


@pytest.mark.parametrize("answer", ["parsed", "read_error"])
def test_script_by_sha256(tmp_path: Path, answer: str) -> None:
    scripted = _sample(tmp_path, "pdf", seed=1)
    other = _sample(tmp_path, "docx", seed=1)
    reader = FakeReader(
        {
            files.sha256_hex(scripted.read_bytes()): (
                DOC if answer == "parsed" else ReadError("password_protected")
            ),
            files.sha256_hex(other.read_bytes()): ParsedDocument((), 0, "none"),
        }
    )
    if answer == "parsed":
        assert reader.read(scripted, "pdf", LIMITS) == DOC
    else:
        with pytest.raises(ReadError) as caught:
            reader.read(scripted, "pdf", LIMITS)
        assert caught.value.reason == "password_protected"
    # The other file gets its own answer: the content decides, not the call order.
    assert reader.read(other, "docx", LIMITS).location_kind == "none"
    assert reader.calls == [
        (files.sha256_hex(scripted.read_bytes()), "pdf"),
        (files.sha256_hex(other.read_bytes()), "docx"),
    ]


def test_blocked_waits_for_event(tmp_path: Path) -> None:
    sample = _sample(tmp_path, "png", seed=2)
    release = threading.Event()
    behavior = blocked(release, then=DOC)
    reader = FakeReader({files.sha256_hex(sample.read_bytes()): behavior})
    results: list[ParsedDocument] = []
    thread = threading.Thread(target=lambda: results.append(reader.read(sample, "png", LIMITS)))
    thread.start()
    try:
        assert behavior.started.wait(5)
        thread.join(0.2)
        assert thread.is_alive() and results == []  # still reading
    finally:
        release.set()
        thread.join(5)
    assert results == [DOC]


def test_blocked_never_released_fails_instead_of_hanging(tmp_path: Path) -> None:
    sample = _sample(tmp_path, "png", seed=3)
    reader = FakeReader(
        {files.sha256_hex(sample.read_bytes()): blocked(threading.Event(), timeout=0.05)}
    )
    with pytest.raises(TimeoutError, match="never released"):
        reader.read(sample, "png", LIMITS)


@pytest.mark.parametrize("count", [1, 3, 1_000])
def test_pages_behavior_sets_page_count(tmp_path: Path, count: int) -> None:
    sample = _sample(tmp_path, "pdf", seed=4)
    reader = FakeReader({files.sha256_hex(sample.read_bytes()): pages(count)})
    parsed = reader.read(sample, "pdf", LIMITS)
    assert parsed.page_count == count
    assert parsed.location_kind == "page"
    assert [block.page for block in parsed.blocks] == list(range(1, count + 1))
    assert all(block.text for block in parsed.blocks)


def test_pages_over_the_limit_is_too_long(tmp_path: Path) -> None:
    """A reader honors `ReadLimits` (FR-17): 1,001 pages with the default limit -> `too_long`."""
    sample = _sample(tmp_path, "pdf", seed=5)
    reader = FakeReader({files.sha256_hex(sample.read_bytes()): pages(1_001)})
    with pytest.raises(ReadError) as caught:
        reader.read(sample, "pdf", LIMITS)
    assert caught.value.reason == "too_long"


def test_unscripted_content_fails_loudly(tmp_path: Path) -> None:
    scripted = _sample(tmp_path, "txt", seed=6)
    unknown = _sample(tmp_path, "md", seed=6)
    reader = FakeReader({files.sha256_hex(scripted.read_bytes()): DOC})
    with pytest.raises(UnscriptedContent, match=files.sha256_hex(unknown.read_bytes())) as caught:
        reader.read(unknown, "md", LIMITS)
    # Never mistaken for a legitimate reading outcome.
    assert not isinstance(caught.value, ReadError)


def test_script_keys_are_sha256_hex() -> None:
    with pytest.raises(ValueError, match="SHA-256"):
        FakeReader({"not-a-digest": DOC})


def test_fake_reader_implements_the_protocol() -> None:
    assert isinstance(FakeReader({}), DocumentReader)


# --- Contract of reader.py ----------------------------------------------------------------------


def test_read_error_reason_is_closed_and_picklable() -> None:
    """The reason crosses the pipe of the reading child (T034): it must survive pickling."""
    error = pickle.loads(pickle.dumps(ReadError("dangerous_content")))
    assert isinstance(error, ReadError)
    assert error.reason == "dangerous_content"
    with pytest.raises(ValueError, match="reason"):
        ReadError("Traceback: something technical")  # type: ignore[arg-type]


def test_parsed_document_is_picklable_and_frozen() -> None:
    assert pickle.loads(pickle.dumps(DOC)) == DOC
    with pytest.raises(AttributeError):
        DOC.page_count = 3  # type: ignore[misc]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"kind": "image", "text": "x"}, "kind"),
        ({"kind": "heading", "text": "Titre"}, "level"),
        ({"kind": "paragraph", "text": "x", "level": 2}, "level"),
        ({"kind": "paragraph", "text": "x", "page": 0}, "page"),
        ({"kind": "paragraph", "text": "x", "rows": (("a",),)}, "rows"),
        ({"kind": "table", "text": "x", "rows": (("a",),)}, "text"),
    ],
)
def test_block_rules(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Block(**kwargs)  # type: ignore[arg-type]


def test_parsed_document_rules() -> None:
    with pytest.raises(ValueError, match="page_count"):
        ParsedDocument((), -1, "page")
    with pytest.raises(ValueError, match="location_kind"):
        ParsedDocument((), 0, "chapter")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="page_count"):
        ParsedDocument((Block(kind="paragraph", text="x", page=3),), 2, "page")


def test_read_limits_from_settings() -> None:
    settings = settings_for_tests(
        read_max_pages=12, attachment_read_max_pages=12, read_max_archive_entries=34
    )
    assert ReadLimits.from_settings(settings) == ReadLimits(
        max_pages=12, max_uncompressed_bytes=1_073_741_824, max_archive_entries=34
    )


def test_reader_contract_imports_no_heavy_library() -> None:
    """The contract is shared by the worker, the child and the tests: no Docling, no PyTorch."""
    import subprocess

    code = (
        "import sys, app.ingestion.reader, tests.fakes.reader, tests.fakes.files; "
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
