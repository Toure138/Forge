"""ZIP files whose end records announce a central directory, forged by the tests (spec 004,
correction of the risk noted after T018: `zipfile.ZipFile` builds the whole central directory in
memory, so a package must be measured from its end records before it is opened).

Nothing here allocates the directory it announces: a forged end record is 22 bytes (98 with the
ZIP64 records) that CLAIM a huge directory. Honest packages with a large directory are built
with `zipfile`, small enough for a test.
"""

import io
import struct
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager

# A ZIP local file header signature: the file passes the prefix check of the OOXML formats.
LOCAL_HEADER = b"PK\x03\x04"
_EOCD = struct.Struct("<4s4H2LH")  # zipfile.structEndArchive
_ZIP64_LOCATOR = struct.Struct("<4sLQL")  # zipfile.structEndArchive64Locator
_ZIP64_EOCD = struct.Struct("<4sQ2H2L4Q")  # zipfile.structEndArchive64
EOCD_SIGNATURE = b"PK\x05\x06"
ZIP64_LOCATOR_SIGNATURE = b"PK\x06\x07"
ZIP64_EOCD_SIGNATURE = b"PK\x06\x06"
NO_COUNT, NO_SIZE = 0xFFFF, 0xFFFFFFFF  # « see the ZIP64 record »


def end_record(entries: int, size: int, offset: int = 0, comment: bytes = b"") -> bytes:
    """An end of central directory record (EOCD), with its comment."""
    return _EOCD.pack(EOCD_SIGNATURE, 0, 0, entries, entries, size, offset, len(comment)) + comment


def zip64_records(entries: int, size: int, record_offset: int, offset: int = 0) -> bytes:
    """A ZIP64 end record and its locator (the locator points at `record_offset`)."""
    record = _ZIP64_EOCD.pack(
        ZIP64_EOCD_SIGNATURE, 44, 45, 45, 0, 0, entries, entries, size, offset
    )
    return record + _ZIP64_LOCATOR.pack(ZIP64_LOCATOR_SIGNATURE, 0, record_offset, 1)


def forged(entries: int, size: int, *, filler: bytes = b"\x00" * 64) -> bytes:
    """A few bytes starting like a ZIP entry, whose end record announces `entries` entries and
    a central directory of `size` bytes: none of it exists."""
    return LOCAL_HEADER + filler + end_record(entries, size)


def forged_zip64(entries: int, size: int, *, filler: bytes = b"\x00" * 64) -> bytes:
    """Same, the figures being in the ZIP64 end record (the classic one says « see ZIP64 »)."""
    prefix = LOCAL_HEADER + filler
    return (
        prefix + zip64_records(entries, size, len(prefix)) + end_record(NO_COUNT, NO_SIZE, NO_SIZE)
    )


def with_comment(package: bytes, comment: bytes) -> bytes:
    """`package` with an archive comment (the end record is then no longer the last 22 bytes)."""
    out = io.BytesIO(package)
    with zipfile.ZipFile(out, "a") as archive:
        archive.comment = comment
    return out.getvalue()


def with_long_names(package: bytes, count: int, name_length: int) -> bytes:
    """`package` plus `count` empty stored entries whose names are `name_length` characters long:
    an honest central directory, large for its number of entries."""
    out = io.BytesIO(package)
    with zipfile.ZipFile(out, "a", compression=zipfile.ZIP_STORED) as archive:
        for i in range(count):
            stem = f"word/media/{i:05d}-"
            archive.writestr(stem + "x" * (name_length - len(stem) - 4) + ".bin", b"")
    return out.getvalue()


@contextmanager
def _zip64_end_records_always() -> Iterator[None]:
    """`zipfile` writes the ZIP64 end records only above 65 535 entries: lower that bound."""
    saved = zipfile.ZIP_FILECOUNT_LIMIT
    zipfile.ZIP_FILECOUNT_LIMIT = 0  # type: ignore[misc]
    try:
        yield
    finally:
        zipfile.ZIP_FILECOUNT_LIMIT = saved  # type: ignore[misc]


def with_zip64_placeholders(package: bytes) -> bytes:
    """`package` rewritten with ZIP64 end records, its classic end record holding only the
    placeholders `0xFFFF` / `0xFFFFFFFF` (as some writers always do): an honest, small package."""
    with zipfile.ZipFile(io.BytesIO(package)) as source:
        parts = [(info, source.read(info)) for info in source.infolist()]
    out = io.BytesIO()
    with _zip64_end_records_always(), zipfile.ZipFile(out, "w") as archive:
        for info, data in parts:
            archive.writestr(info, data)
    data = bytearray(out.getvalue())
    eocd = data.rfind(EOCD_SIGNATURE)
    assert data[eocd - _ZIP64_LOCATOR.size : eocd - _ZIP64_LOCATOR.size + 4] == (
        ZIP64_LOCATOR_SIGNATURE
    )
    struct.pack_into("<4H2L", data, eocd + 4, 0, 0, NO_COUNT, NO_COUNT, NO_SIZE, NO_SIZE)
    return bytes(data)


# --- Zip bombs built from a sound package (FR-26, AC-30; moved from test_archive_limits, T035) ---


def with_lying_size(package: bytes, entry: str, declared: int) -> bytes:
    """Rewrite the uncompressed size announced for `entry`, in its local header and in the
    central directory: a few bytes that claim `declared` bytes once decompressed."""
    data = bytearray(package)
    name = entry.encode()
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        local = archive.getinfo(entry).header_offset
    assert data[local : local + 4] == b"PK\x03\x04"
    struct.pack_into("<I", data, local + 22, declared)
    central = 0
    while (central := data.find(b"PK\x01\x02", central + 1)) != -1:
        (name_length,) = struct.unpack_from("<H", data, central + 28)
        if data[central + 46 : central + 46 + name_length] == name:
            struct.pack_into("<I", data, central + 24, declared)
            break
    else:
        raise AssertionError(f"{entry} not in the central directory")
    return bytes(data)


def with_extra_entries(
    package: bytes, count: int, *, inner: dict[str, bytes] | None = None
) -> bytes:
    """`package` plus `count` empty stored entries (and `inner` entries, stored as they are)."""
    out = io.BytesIO(package)
    with zipfile.ZipFile(out, "a", compression=zipfile.ZIP_STORED) as archive:
        for i in range(count):
            archive.writestr(f"word/media/empty{i}.bin", b"")
        for name, data in (inner or {}).items():
            archive.writestr(name, data)
    return out.getvalue()


def docx_bomb(limit: int, seed: int = 0) -> bytes:
    """A small, valid DOCX whose main part claims `limit + 1` bytes once decompressed (spec 006,
    AC-30: « contenu décompressé de plus de 1 Go »): refused before reading, never inflated."""
    from tests.fakes import files

    return with_lying_size(files.docx(seed), "word/document.xml", limit + 1)
