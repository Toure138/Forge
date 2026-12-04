"""Archive and page limits, checked before reading (spec 004, FR-17, FR-26, FR-28; plan P6 and
« Lecteur Docling et contrat commun », T018).

`precheck(path, media_type, limits)` runs in the reading child, before Docling sees the file, and
raises `ReadError` with a reason of the closed list:

- **DOCX, PPTX, XLSX** (ZIP packages): first the end records only (`zip_directory`): a central
  directory announced with more than `max_archive_entries` entries, or larger than
  `zip_directory.central_directory_limit`, is `dangerous_content` and the package is never opened
  (`zipfile` would build the whole directory in memory). Then only the central directory is read
  (`zipfile.ZipFile` parses it when opened); no entry is ever opened nor decompressed. More than
  `max_archive_entries` entries, or a sum of declared uncompressed sizes above
  `max_uncompressed_bytes`, is `dangerous_content` (zip bomb). The readers Docling uses never read
  an entry beyond its declared size, so bounding the declared sizes bounds the real decompression.
  An archive nested in the package is one entry among others, counted by its declared size and
  never opened (depth 1). Then the pages: slides (`ppt/slides/*.xml`) or worksheets
  (`xl/worksheets/*.xml`) above `max_pages` is `too_long`. An unreadable directory is `unreadable`.
- **PDF**: opened by pdfium; a password needed to open it is `password_protected`, any other
  failure `unreadable`, more than `max_pages` pages `too_long`.
- Images and text formats: nothing to measure before reading.

The dangerous check comes first: a bomb is reported as such even if it is also too long. Whatever
the outcome, what is opened is closed (Windows refuses to delete an open original, and FR-26 wants
it destroyed). The `ReadError` carries its reason only: the library's exception is not chained.
This module never imports Docling nor PyTorch.
"""

import re
import zipfile
from pathlib import Path
from typing import Final

import pypdfium2

from app.ingestion.reader import ReadError, ReadLimits
from app.schemas.documents import MediaType
from app.services import zip_directory

# The parts counted as pages, by package type (names compared case-insensitively, as OPC does).
_PAGE_PARTS: Final[dict[MediaType, re.Pattern[str]]] = {
    "pptx": re.compile(r"ppt/slides/[^/]+\.xml", re.IGNORECASE),
    "xlsx": re.compile(r"xl/worksheets/[^/]+\.xml", re.IGNORECASE),
}
_PACKAGES: Final[frozenset[MediaType]] = frozenset({"docx", "pptx", "xlsx"})


def precheck(path: Path, media_type: MediaType, limits: ReadLimits) -> None:
    """Raise `ReadError` if the original at `path` must not be read (see the module docstring)."""
    if media_type in _PACKAGES:
        _check_package(path, media_type, limits)
    elif media_type == "pdf":
        _check_pdf(path, limits)


def _check_package(path: Path, media_type: MediaType, limits: ReadLimits) -> None:
    try:
        directory = zip_directory.announced_directory(path)
    except OSError:
        raise ReadError("unreadable") from None
    if directory is None:  # no end record: `zipfile` would refuse it too
        raise ReadError("unreadable")
    if zip_directory.directory_too_large(directory, limits.max_archive_entries):
        raise ReadError("dangerous_content")  # never opened: its directory is never built
    try:
        with zipfile.ZipFile(path) as package:
            entries = package.infolist()  # the central directory, already parsed
    except Exception:  # any unreadable directory
        raise ReadError("unreadable") from None
    if len(entries) > limits.max_archive_entries:
        raise ReadError("dangerous_content")
    if sum(entry.file_size for entry in entries) > limits.max_uncompressed_bytes:
        raise ReadError("dangerous_content")
    pattern = _PAGE_PARTS.get(media_type)
    if pattern is not None:
        pages = sum(1 for entry in entries if pattern.fullmatch(entry.filename))
        if pages > limits.max_pages:
            raise ReadError("too_long")


def _check_pdf(path: Path, limits: ReadLimits) -> None:
    try:
        document = pypdfium2.PdfDocument(path)
    except pypdfium2.PdfiumError as error:
        if error.err_code == pypdfium2.raw.FPDF_ERR_PASSWORD:
            raise ReadError("password_protected") from None
        raise ReadError("unreadable") from None
    except Exception:
        raise ReadError("unreadable") from None
    try:
        pages = len(document)
    finally:
        document.close()
    if pages > limits.max_pages:
        raise ReadError("too_long")
