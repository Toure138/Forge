"""Upload checks of a file (spec 004, FR-15, FR-16, FR-19; plan P5, « Dépôt et contrôles » steps 3,
4 and 6, R10, R11).

Pure functions, on the name sent by the browser or on the staging file, in the order of the upload:

1. `check_file_name(raw)`: the name, NFC-normalized, 1 to 255 characters; refused if it holds a
   control character (C0, DEL, C1), a bidirectional control character (Unicode `Bidi_Control`:
   they disguise an extension, R11) or a lone surrogate. `/`, `\\`, `..` and `<` are kept as they
   are: the name is data, never a path nor markup (FR-19, AC-27).
2. `media_type_for(name)`: the extension, case-insensitive, in the closed list of FR-15; anything
   else (`.zip`, `.doc`, `.xls`, `.ppt`, `.exe`…) is `unsupported_format` (AC-24).
3. `check_content(path, media_type, max_archive_entries=…)`: the real type (FR-16). Binary
   formats by a signature table written here (`check_signature`); OOXML packages by their ZIP
   signature and their main part, found in the central directory without decompressing any entry
   (a package whose directory is too large to be opened is left to the worker, `zip_directory`).
   Text formats have no signature: no forbidden control byte, and decodable as UTF-8 (BOM
   accepted) or else as Windows-1252 (`check_text`), read by blocks.

`name_key(name)` is the key of the « same name » rule of FR-21 (R10): `lower(NFC(name))`.

A failed check raises `FileCheckError(code)`, whose code is the API error code (`invalid_file_name`
422, `unsupported_format` 415, `file_type_mismatch` 422, `invalid_text_file` 422); the route maps
it to its HTTP status. The error carries nothing of the file (neither its name nor its content).
"""

import codecs
import re
import unicodedata
import zipfile
from pathlib import Path
from typing import Final, Literal, get_args

from app.schemas.documents import MediaType
from app.services import zip_directory

FileCheckCode = Literal[
    "invalid_file_name", "unsupported_format", "file_type_mismatch", "invalid_text_file"
]
_CODES = frozenset(get_args(FileCheckCode))

MAX_FILE_NAME_LENGTH: Final = 255

# FR-15: several extensions for some types.
EXTENSIONS: Final[dict[str, MediaType]] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".pptx": "pptx",
    ".xlsx": "xlsx",
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".tif": "tiff",
    ".tiff": "tiff",
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".csv": "csv",
    ".html": "html",
    ".htm": "html",
}

TEXT_MEDIA_TYPES: Final[frozenset[MediaType]] = frozenset({"txt", "md", "csv", "html"})

# Binary signatures: the file starts with one of these (PDF: anywhere in the first 1 024 bytes,
# as PDF readers accept).
_PDF_MARKER: Final = b"%PDF-"
_PDF_WINDOW: Final = 1024
_PREFIXES: Final[dict[MediaType, tuple[bytes, ...]]] = {
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpeg": (b"\xff\xd8\xff",),
    "tiff": (b"II*\x00", b"MM\x00*"),
    "docx": (b"PK\x03\x04",),
    "pptx": (b"PK\x03\x04",),
    "xlsx": (b"PK\x03\x04",),
}
_CONTENT_TYPES: Final = "[Content_Types].xml"
OOXML_MAIN_PARTS: Final[dict[MediaType, str]] = {
    "docx": "word/document.xml",
    "pptx": "ppt/presentation.xml",
    "xlsx": "xl/workbook.xml",
}

# Text formats: bytes 00-08, 0B, 0E-1F and 7F are refused (tab, line feed, form feed and carriage
# return are allowed).
_FORBIDDEN_BYTES: Final = re.compile(rb"[\x00-\x08\x0b\x0e-\x1f\x7f]")
READ_SIZE = 1 << 20  # text files are read by blocks of 1 MiB (module variable: tests lower it)

# Unicode `Bidi_Control` (UAX #9): ALM, LRM, RLM, LRE, RLE, PDF, LRO, RLO, LRI, RLI, FSI, PDI.
_BIDI_CONTROLS: Final = frozenset(
    "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
)


class FileCheckError(Exception):
    """An upload check failed. Carries the API error code only."""

    code: FileCheckCode

    def __init__(self, code: FileCheckCode) -> None:
        if code not in _CODES:
            raise ValueError(f"unknown file check code {code!r}")
        super().__init__(code)
        self.code = code


# --- Name -----------------------------------------------------------------------------------------


# Why a name is refused for a security reason (FR-66: such a refusal is audited, R11); a name
# that is merely empty or too long is refused without being a threat.
FileNameThreat = Literal["control_character", "bidi_control"]


def file_name_threat(raw: str) -> FileNameThreat | None:
    """The first threat found in `raw`: a control character (C0, DEL, C1) or a lone surrogate, or
    a bidirectional control character (it disguises an extension); None when there is none."""
    for character in raw:
        if unicodedata.category(character) in ("Cc", "Cs"):
            return "control_character"
        if character in _BIDI_CONTROLS:
            return "bidi_control"
    return None


def check_file_name(raw: str) -> str:
    """The displayed name of the document: `raw` in NFC, or `invalid_file_name`."""
    if file_name_threat(raw) is not None:
        raise FileCheckError("invalid_file_name")
    name = unicodedata.normalize("NFC", raw)
    if not 1 <= len(name) <= MAX_FILE_NAME_LENGTH:
        raise FileCheckError("invalid_file_name")
    return name


def name_key(name: str) -> str:
    """Two names are the same name in a base when their keys are equal (R10, FR-21)."""
    return unicodedata.normalize("NFC", name).lower()


def media_type_for(name: str) -> MediaType:
    """The media type announced by the extension (FR-15), or `unsupported_format`."""
    dot = name.rfind(".")
    media_type = EXTENSIONS.get(name[dot:].lower()) if dot > 0 else None
    if media_type is None:
        raise FileCheckError("unsupported_format")
    return media_type


# --- Content --------------------------------------------------------------------------------------


def check_content(path: Path, media_type: MediaType, *, max_archive_entries: int) -> None:
    """The real type of the staging file matches `media_type` (FR-16)."""
    if media_type in TEXT_MEDIA_TYPES:
        check_text(path)
    else:
        check_signature(path, media_type, max_archive_entries=max_archive_entries)


def check_signature(path: Path, media_type: MediaType, *, max_archive_entries: int) -> None:
    """Binary formats: signature, and for OOXML the main part in the central directory.

    An OOXML package is measured from its end records first (`zip_directory`): one whose central
    directory is too large for `max_archive_entries` is NOT opened (`zipfile` would build the
    whole directory in memory) and is accepted on its ZIP signature alone; the worker's precheck
    then refuses it as `dangerous_content` and destroys it (FR-26, AC-30). A file without any end
    record is not a package."""
    with path.open("rb") as stream:
        head = stream.read(_PDF_WINDOW)
    if media_type == "pdf":
        if _PDF_MARKER not in head:
            raise FileCheckError("file_type_mismatch")
        return
    prefixes = _PREFIXES.get(media_type)
    if prefixes is None or not head.startswith(prefixes):
        raise FileCheckError("file_type_mismatch")
    main_part = OOXML_MAIN_PARTS.get(media_type)
    if main_part is None:
        return
    directory = zip_directory.announced_directory(path)
    if directory is None:
        raise FileCheckError("file_type_mismatch")
    if zip_directory.directory_too_large(directory, max_archive_entries):
        return  # left to the worker: `dangerous_content` (never opened here)
    if not _package_has(path, (_CONTENT_TYPES, main_part)):
        raise FileCheckError("file_type_mismatch")


def _package_has(path: Path, names: tuple[str, ...]) -> bool:
    """Whether the ZIP central directory lists `names`. Only the directory is read (`ZipFile`
    parses it when opened); no entry is opened nor decompressed."""
    try:
        with zipfile.ZipFile(path) as package:
            listed = set(package.namelist())
    except Exception:  # any unreadable directory: not a package
        return False
    return all(name in listed for name in names)


def check_text(path: Path) -> None:
    """Text formats: no forbidden control byte; UTF-8 (BOM accepted) or else Windows-1252."""
    utf8 = codecs.getincrementaldecoder("utf-8-sig")()
    cp1252 = codecs.getincrementaldecoder("cp1252")()
    utf8_ok = cp1252_ok = True
    with path.open("rb") as stream:
        while block := stream.read(READ_SIZE):
            if _FORBIDDEN_BYTES.search(block):
                raise FileCheckError("invalid_text_file")
            utf8_ok = utf8_ok and _decodes(utf8, block)
            cp1252_ok = cp1252_ok and _decodes(cp1252, block)
    utf8_ok = utf8_ok and _decodes(utf8, b"", final=True)
    cp1252_ok = cp1252_ok and _decodes(cp1252, b"", final=True)
    if not (utf8_ok or cp1252_ok):
        raise FileCheckError("invalid_text_file")


def _decodes(decoder: codecs.IncrementalDecoder, block: bytes, *, final: bool = False) -> bool:
    try:
        decoder.decode(block, final)
    except UnicodeDecodeError:
        return False
    return True
