"""The central directory announced by a ZIP file's end records, read without opening it (spec 004,
FR-26; correction of the risk noted after T018).

`zipfile.ZipFile` reads and parses the whole central directory, of the size its end record
announces, when it opens a file. `announced_directory` reads only the end records (at most the
last 64 KiB + 22 bytes), the same ones `zipfile` would use, so that a package whose directory is
too large is never opened (`directory_too_large`).
"""

import io
import zipfile
from pathlib import Path

import pytest

from app.services.zip_directory import (
    CENTRAL_DIRECTORY_BYTES_PER_ENTRY,
    ZipDirectory,
    announced_directory,
    central_directory_limit,
    directory_too_large,
)
from tests.fakes import files, zips


def _write(tmp_path: Path, data: bytes, name: str = "file.zip") -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _stdlib_directory(data: bytes) -> ZipDirectory:
    """What `zipfile` reads: its entries, and the size of the directory it parsed."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = len(archive.infolist())
        start = archive.start_dir
    end = data.rfind(zips.EOCD_SIGNATURE)
    if data[end - 20 : end - 16] == zips.ZIP64_LOCATOR_SIGNATURE:
        end -= 20 + 56
    return ZipDirectory(entries=entries, size=end - start)


@pytest.mark.parametrize("kind", ["docx", "pptx", "xlsx"])
def test_announced_directory_of_a_real_package(tmp_path: Path, kind: str) -> None:
    data = files.sample(kind, 4)
    assert announced_directory(_write(tmp_path, data)) == _stdlib_directory(data)


def test_end_record_found_behind_a_comment(tmp_path: Path) -> None:
    data = zips.with_comment(files.docx(5), b"commentaire fictif " * 100)
    assert announced_directory(_write(tmp_path, data)) == _stdlib_directory(data)


def test_honest_large_directory(tmp_path: Path) -> None:
    data = zips.with_long_names(files.docx(6), 20, 1_000)
    directory = announced_directory(_write(tmp_path, data))
    assert directory == _stdlib_directory(data)
    assert directory is not None and directory.size > 20 * 1_000


def test_zip64_placeholders_are_replaced_by_the_zip64_record(tmp_path: Path) -> None:
    """Some writers always put `0xFFFF` / `0xFFFFFFFF` in the classic end record: the figures are
    those of the ZIP64 record, as `zipfile` reads them (an honest small package stays small)."""
    data = zips.with_zip64_placeholders(files.docx(7))
    directory = announced_directory(_write(tmp_path, data))
    assert directory == _stdlib_directory(data)
    assert directory is not None and not directory_too_large(directory, 10_000)


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (zips.forged(1, 0xFFFF_FFFE), ZipDirectory(1, 0xFFFF_FFFE)),
        (zips.forged(0xFFFE, 46), ZipDirectory(0xFFFE, 46)),
        (zips.forged(zips.NO_COUNT, zips.NO_SIZE), ZipDirectory(zips.NO_COUNT, zips.NO_SIZE)),
        (zips.forged_zip64(1 << 40, 1 << 50), ZipDirectory(1 << 40, 1 << 50)),
        (zips.forged_zip64(3, 1 << 50), ZipDirectory(3, 1 << 50)),
    ],
    ids=["huge_size", "many_entries", "placeholders_without_zip64", "zip64_huge", "zip64_size"],
)
def test_forged_end_records_are_read_without_allocating(
    tmp_path: Path, data: bytes, expected: ZipDirectory
) -> None:
    """A few bytes that announce a huge directory: read as announced, nothing allocated."""
    assert len(data) < 256
    assert announced_directory(_write(tmp_path, data)) == expected


def test_comment_holding_an_end_record_is_the_one_zipfile_reads(tmp_path: Path) -> None:
    """`zipfile` takes the LAST end record signature of the file's tail: a comment can hold a
    forged one, which is then the one measured, whether it ends the file (read as a record
    without comment) or is followed by more bytes (found by the search of the tail)."""
    for trailer in (b"", b" et la suite du commentaire"):
        data = zips.with_comment(files.docx(8), zips.end_record(1, 0xFFFF_0000) + trailer)
        assert data.count(zips.EOCD_SIGNATURE) == 2
        assert announced_directory(_write(tmp_path, data)) == ZipDirectory(1, 0xFFFF_0000)


def test_zip64_record_measured_at_both_places(tmp_path: Path) -> None:
    """The ZIP64 record is read where `zipfile` looks (just before the locator) AND where the
    locator points: the largest figures count, whichever a reader believes."""
    prefix = zips.LOCAL_HEADER + b"\x00" * 64
    elsewhere = zips.zip64_records(1 << 40, 1 << 50, 0)[:56]  # a record far from the end
    near = zips.zip64_records(2, 100, len(prefix))  # points at `elsewhere`
    data = prefix + elsewhere + near + zips.end_record(zips.NO_COUNT, zips.NO_SIZE, zips.NO_SIZE)
    assert announced_directory(_write(tmp_path, data)) == ZipDirectory(1 << 40, 1 << 50)


@pytest.mark.parametrize(
    "data",
    [b"", b"PK\x03\x04", files.pdf(1), files.exe(1), zips.end_record(1, 46)[:21]],
    ids=["empty", "header_only", "pdf", "exe", "truncated_end_record"],
)
def test_no_end_record(tmp_path: Path, data: bytes) -> None:
    assert announced_directory(_write(tmp_path, data)) is None


def test_central_directory_limit_follows_the_entry_limit() -> None:
    assert CENTRAL_DIRECTORY_BYTES_PER_ENTRY == 512
    assert central_directory_limit(10_000) == 5_120_000
    assert central_directory_limit(3) == 1_536


@pytest.mark.parametrize(
    ("directory", "too_large"),
    [
        (ZipDirectory(10_000, 5_120_000), False),
        (ZipDirectory(10_001, 46), True),
        (ZipDirectory(1, 5_120_001), True),
        (ZipDirectory(0, 0), False),
    ],
    ids=["at_both_bounds", "one_entry_too_many", "one_byte_too_many", "empty"],
)
def test_directory_too_large_bounds(directory: ZipDirectory, too_large: bool) -> None:
    assert directory_too_large(directory, 10_000) is too_large
