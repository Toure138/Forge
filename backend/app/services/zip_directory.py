"""The central directory a ZIP file announces, read from its end records only (spec 004, FR-26;
correction of the risk noted after T018).

`zipfile.ZipFile` reads, then parses into one `ZipInfo` per record, the WHOLE central directory
when it opens a file, of the size its end record announces (bounded only by the file's size). A
fake DOCX of 100 MiB made almost only of directory records (about two million minimal records)
would cost the API, and the worker, in the order of a gigabyte of memory before any limit is
checked. So a package is measured first from its end records, which `announced_directory` reads
without opening it (at most the last 64 KiB + 22 bytes), and it is opened only if
`directory_too_large` is false:

- the upload check (`file_checks.check_signature`) then accepts it unopened: the worker's
  `archive_limits.precheck` refuses it as `dangerous_content` (FR-26, AC-30: the document is
  created, then « en erreur », its original destroyed);
- the worker's precheck raises `ReadError("dangerous_content")`.

The end record is located as `zipfile` locates it (CPython 3.12 `_EndRecData`: the last 22 bytes
if they are a record without comment, otherwise the LAST signature in the tail), so the figures
measured are the ones `zipfile` would use. A ZIP64 record is read both where `zipfile` reads it
(just before its locator) and where the locator points; the largest figures count, whichever a
reader believes. The classic record's placeholders (`0xFFFF`, `0xFFFFFFFF`) stand for « see the
ZIP64 record » when one is there.
"""

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Final

_EOCD: Final = struct.Struct("<4s4H2LH")  # signature, disks, entries (disk, total), size, offset
_EOCD_SIGNATURE: Final = b"PK\x05\x06"
_ZIP64_LOCATOR: Final = struct.Struct("<4sLQL")  # signature, disk, record offset, disks
_ZIP64_LOCATOR_SIGNATURE: Final = b"PK\x06\x07"
_ZIP64_EOCD: Final = struct.Struct("<4sQ2H2L4Q")  # …, entries (disk, total), size, offset
_ZIP64_EOCD_SIGNATURE: Final = b"PK\x06\x06"
_MAX_COMMENT: Final = 0xFFFF
_NO_COUNT: Final = 0xFFFF
_NO_SIZE: Final = 0xFFFFFFFF

# The memory `zipfile` spends on a directory grows with its size: its bytes, plus one `ZipInfo`
# (a few hundred bytes) per record of at least 46 bytes. A record of a real OOXML package is
# 46 bytes plus a part name of a few dozen characters and, at most, a few dozen bytes of extra
# fields: about 100 to 200 bytes. 512 bytes per allowed entry on average leaves room for long part
# names and bounds the directory to 5 MB at the default limit of 10 000 entries (READ_MAX_ARCHIVE_
# ENTRIES), so that opening an accepted package costs at most a few dozen MB (at most ~110 000
# minimal records), instead of about a gigabyte for 100 MB of records.
CENTRAL_DIRECTORY_BYTES_PER_ENTRY: Final = 512


@dataclass(frozen=True)
class ZipDirectory:
    """What the end records announce: the number of entries and the size of the central
    directory in bytes (the largest figures, when several records give some)."""

    entries: int
    size: int


def central_directory_limit(max_entries: int) -> int:
    """The largest central directory opened, for a limit of `max_entries` entries."""
    return max_entries * CENTRAL_DIRECTORY_BYTES_PER_ENTRY


def directory_too_large(directory: ZipDirectory, max_entries: int) -> bool:
    """Whether a package announcing `directory` must not be opened (`dangerous_content`)."""
    return directory.entries > max_entries or directory.size > central_directory_limit(max_entries)


def announced_directory(path: Path) -> ZipDirectory | None:
    """The directory announced by the end records of the file at `path`; None when it has no
    end record (not a ZIP file: `zipfile` would refuse it too). Nothing else is read."""
    with path.open("rb") as stream:
        stream.seek(0, 2)
        file_size = stream.tell()
        found = _end_record(stream, file_size)
        if found is None:
            return None
        offset, record = found
        _, _, _, disk_entries, total_entries, size, _, _ = _EOCD.unpack(record)
        zip64 = _zip64_records(stream, offset, file_size)
    counts, sizes = [disk_entries, total_entries], [size]
    if zip64:  # the placeholders say « see the ZIP64 record »
        counts = [count for count in counts if count != _NO_COUNT]
        sizes = [value for value in sizes if value != _NO_SIZE]
    return ZipDirectory(
        entries=max(counts + [record.entries for record in zip64], default=0),
        size=max(sizes + [record.size for record in zip64], default=0),
    )


def _end_record(stream: BinaryIO, file_size: int) -> tuple[int, bytes] | None:
    """(offset, bytes) of the end record `zipfile` would use, or None."""
    if file_size < _EOCD.size:
        return None
    stream.seek(file_size - _EOCD.size)
    last = stream.read(_EOCD.size)
    if last[:4] == _EOCD_SIGNATURE and last[-2:] == b"\x00\x00":  # no comment
        return file_size - _EOCD.size, last
    start = max(file_size - _MAX_COMMENT - 1 - _EOCD.size, 0)  # 1 << 16 == _MAX_COMMENT + 1
    stream.seek(start)
    tail = stream.read()
    position = tail.rfind(_EOCD_SIGNATURE)
    record = tail[position : position + _EOCD.size] if position >= 0 else b""
    if len(record) != _EOCD.size:
        return None
    return start + position, record


def _zip64_records(stream: BinaryIO, eocd_offset: int, file_size: int) -> list[ZipDirectory]:
    """The ZIP64 end records announced by a locator just before the end record, read where
    `zipfile` reads one and where the locator points (each only if its signature is right)."""
    locator_offset = eocd_offset - _ZIP64_LOCATOR.size
    if locator_offset < 0:
        return []
    stream.seek(locator_offset)
    signature, _, pointed, _ = _ZIP64_LOCATOR.unpack(stream.read(_ZIP64_LOCATOR.size))
    if signature != _ZIP64_LOCATOR_SIGNATURE:
        return []
    records = []
    for offset in sorted({locator_offset - _ZIP64_EOCD.size, pointed}):
        if not 0 <= offset <= file_size - _ZIP64_EOCD.size:
            continue
        stream.seek(offset)
        fields = _ZIP64_EOCD.unpack(stream.read(_ZIP64_EOCD.size))
        if fields[0] == _ZIP64_EOCD_SIGNATURE:
            records.append(ZipDirectory(entries=max(fields[6], fields[7]), size=fields[8]))
    return records
