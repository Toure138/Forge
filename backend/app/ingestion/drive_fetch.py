"""Drive content brought to the staging area (spec 006, plan « Contenu » and P9; FR-25, FR-31,
FR-49).

`fetch` brings one file with the token of the holder, into `STAGING_DIR/drive/<organization>/
<document>.<extension>`: identifiers and an extension of a closed list, never a name of Drive. A
native file is exported to its OOXML format (FR-32). The download stops one byte past the size
limit, whatever Google announced, then the content goes through the checks of an upload
(`file_checks`); a content an upload would refuse is `ContentRefused`. Only this step talks to
Google: the file is read afterwards by the reading child, which has no network.

The staged copy is the only one ever made of a Drive file. The worker removes it as soon as the
file is read (`discard`); what a killed worker left, or a file still locked (Windows), is removed
by `sweep_staging`.

`package_fingerprint` (T011): the fingerprint of a native file's export, compared with the one
of the indexed content to decide whether the export must be read again (FR-19, AC-19).
"""

import hashlib
import os
import struct
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Final
from uuid import UUID

import anyio

from app.drive.client import DriveClient, ExportRefused
from app.ingestion.drive_mirror import NATIVE_EXPORTS
from app.ingestion.jobs import DriveContent, DriveSource
from app.ingestion.reader import ReadError
from app.schemas.documents import MediaType
from app.schemas.drive import DriveSkipReason
from app.services import zip_directory
from app.services.file_checks import FileCheckError, check_content
from app.services.storage import DELETE_ATTEMPTS, DELETE_PAUSE_SECONDS, STAGING_MAX_AGE

DRIVE_STAGING: Final = "drive"  # below `STAGING_DIR`
_READ_SIZE: Final = 1 << 20


class ContentRefused(Exception):
    """The content of the file is one that an upload would refuse: the file is ignored (FR-25).
    Closed: it carries its reason only."""

    def __init__(self, reason: DriveSkipReason) -> None:
        super().__init__(reason)
        self.reason: DriveSkipReason = reason


def staging_path(
    staging: Path, organization_id: UUID, document_id: UUID, media_type: MediaType
) -> Path:
    """Where the content of the document is put while it is read. `media_type` is of a closed
    list, and is its own extension."""
    return staging / DRIVE_STAGING / str(organization_id) / f"{document_id}.{media_type}"


async def fetch(
    client: DriveClient,
    source: DriveSource,
    path: Path,
    media_type: MediaType,
    *,
    max_bytes: int,
    max_archive_entries: int,
) -> DriveContent:
    """The file of `source` put in `path` and checked, with its fingerprint when it is an export.
    `ContentRefused`, `ReadError`, or `DriveError` when Google did not give it."""
    native = NATIVE_EXPORTS.get(source.mime_type)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as sink:
        if native is None:
            size = await client.download(source.file_id, sink, max_bytes=max_bytes)
        else:
            try:
                size = await client.export(source.file_id, native[1], sink, max_bytes=max_bytes)
            except ExportRefused:
                raise ContentRefused("export_failed") from None
    if size > max_bytes:
        raise ContentRefused("file_too_large")

    def check() -> DriveContent:
        try:
            check_content(path, media_type, max_archive_entries=max_archive_entries)
        except FileCheckError:
            raise ContentRefused("file_type_mismatch") from None
        fingerprint = native and package_fingerprint(path, max_entries=max_archive_entries)
        return DriveContent(source, _sha256(path), size, fingerprint or None)

    return await anyio.to_thread.run_sync(check)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(_READ_SIZE):
            digest.update(block)
    return digest.hexdigest()


def discard(path: Path) -> None:
    """Remove the staged copy. One still in use (Windows: a reading that was abandoned) is left to
    the sweep after a few attempts."""
    for attempt in range(1, DELETE_ATTEMPTS + 1):
        try:
            path.unlink(missing_ok=True)
        except PermissionError:
            if attempt < DELETE_ATTEMPTS:
                time.sleep(DELETE_PAUSE_SECONDS)
        else:
            return


def sweep_staging(staging: Path, *, now: datetime) -> int:
    """Remove the staged copies written more than an hour before `now` (FR-49); returns how many.
    A file in use is left for the next sweep."""
    threshold = (now - STAGING_MAX_AGE).timestamp()
    removed = 0
    for folder, _, names in os.walk(staging / DRIVE_STAGING):
        for name in names:
            path = Path(folder, name)
            try:
                if path.stat(follow_symlinks=False).st_mtime < threshold:
                    path.unlink()
                    removed += 1
            except (FileNotFoundError, PermissionError):
                continue
    return removed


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
