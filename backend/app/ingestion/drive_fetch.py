"""Drive content brought to the staging area (spec 006, plan « Contenu » and P9).

For now, `package_fingerprint` only (T011): the fingerprint of a native file's export, compared
with the one of the indexed content to decide whether the export must be read again (FR-19,
AC-19). The download itself comes with the content jobs (T034).
"""

import hashlib
import struct
import zipfile
from pathlib import Path
from typing import Final

from app.ingestion.reader import ReadError
from app.services import zip_directory

# The document properties: `core.xml` carries the dates of the export, which change every time.
_IGNORED_PREFIX: Final = "docprops/"
_ENTRY: Final = struct.Struct("<IIQ")  # name length, CRC-32, uncompressed size


def package_fingerprint(path: Path, *, max_entries: int) -> str:
    """SHA-256 (hexadecimal) of the names, CRC-32 and declared sizes of the entries of the ZIP
    package at `path`, sorted by name, without `docProps/` (names compared case-insensitively,
    as OPC does). Neither the order of the entries nor their compression counts: only what
    they hold.

    Only the central directory is read, as the prechecks of the 004 read it: first its end
    records (`zip_directory`), then `zipfile` parses it; no entry is opened nor decompressed.
    An announced directory too large, or more than `max_entries` entries, is
    `ReadError("dangerous_content")`; anything unreadable is `ReadError("unreadable")`.
    """
    try:
        directory = zip_directory.announced_directory(path)
    except OSError:
        raise ReadError("unreadable") from None
    if directory is None:
        raise ReadError("unreadable")
    if zip_directory.directory_too_large(directory, max_entries):
        raise ReadError("dangerous_content")
    try:
        with zipfile.ZipFile(path) as package:
            entries = package.infolist()  # the central directory, already parsed
    except Exception:  # any unreadable directory
        raise ReadError("unreadable") from None
    if len(entries) > max_entries:
        raise ReadError("dangerous_content")
    digest = hashlib.sha256()
    for name, crc, size in sorted(
        (entry.filename.encode("utf-8"), entry.CRC, entry.file_size)
        for entry in entries
        if not entry.filename.lower().startswith(_IGNORED_PREFIX)
    ):
        digest.update(_ENTRY.pack(len(name), crc, size))
        digest.update(name)
    return digest.hexdigest()
