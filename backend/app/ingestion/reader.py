"""Reading contract (spec 004, plan « Lecteur Docling et contrat commun », P2, P8, P19).

A reader turns an original into a `ParsedDocument`: an ordered list of blocks (heading, paragraph,
list item, table) with their page, slide or sheet number. The chunker (`chunker.py`) only knows this
representation, so it is tested without Docling. A reader that cannot read raises `ReadError` with a
reason from the closed list of FR-28; nothing else of the failure leaves the reader (an exception
text may contain the document's content).

The real reader (`docling_reader.py`) runs in the reading child (`reader_process.py`); the tests use
`tests.fakes.reader.FakeReader`. Every value here crosses the child's pipe: plain frozen
dataclasses, picklable. This module never imports Docling nor PyTorch.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol, get_args, runtime_checkable

from app.schemas.documents import DocumentErrorReason, MediaType
from app.schemas.search import LocationKind

if TYPE_CHECKING:
    from app.core.config import Settings

BlockKind = Literal["heading", "paragraph", "list_item", "table"]

_BLOCK_KINDS = frozenset(get_args(BlockKind))
_LOCATION_KINDS = frozenset(get_args(LocationKind))
_REASONS = frozenset(get_args(DocumentErrorReason))


@dataclass(frozen=True)
class Block:
    kind: BlockKind
    text: str  # tables: "" (the cells are in `rows`)
    level: int | None = None  # headings only: 1 = top
    page: int | None = None  # page, slide or sheet number, from 1; None when the format has none
    rows: tuple[tuple[str, ...], ...] = ()  # tables only: the first row is the header

    def __post_init__(self) -> None:
        if self.kind not in _BLOCK_KINDS:
            raise ValueError(f"unknown block kind {self.kind!r}")
        if (self.kind == "heading") != (self.level is not None):
            raise ValueError("a level is given for headings, and only for them")
        if self.level is not None and self.level < 1:
            raise ValueError("heading levels start at 1")
        if self.page is not None and self.page < 1:
            raise ValueError("pages start at 1")
        if self.kind == "table":
            if self.text:
                raise ValueError("a table has no text: its cells are in rows")
        elif self.rows:
            raise ValueError("rows are given for tables only")


@dataclass(frozen=True)
class ParsedDocument:
    blocks: tuple[Block, ...]
    page_count: int  # pages, slides or sheets (0 when the format has none: stored as NULL)
    location_kind: LocationKind  # what `Block.page` counts (plan R3)

    def __post_init__(self) -> None:
        if self.location_kind not in _LOCATION_KINDS:
            raise ValueError(f"unknown location_kind {self.location_kind!r}")
        if self.page_count < 0:
            raise ValueError("page_count is >= 0")
        if any(b.page is not None and b.page > self.page_count for b in self.blocks):
            raise ValueError("a block's page is within page_count")


class ReadError(Exception):
    """Reading failed for a reason of the closed list (FR-28). Carries nothing else."""

    reason: DocumentErrorReason

    def __init__(self, reason: DocumentErrorReason) -> None:
        if reason not in _REASONS:
            raise ValueError(f"unknown reading error reason {reason!r}")
        super().__init__(reason)  # `args == (reason,)`: picklable through the child's pipe
        self.reason = reason


@dataclass(frozen=True)
class ReadLimits:
    """Platform limits a reader honors (FR-17, FR-26): beyond them, `too_long` or
    `dangerous_content`. The reading time limit is enforced by the worker, not by the reader."""

    max_pages: int
    max_uncompressed_bytes: int
    max_archive_entries: int

    @classmethod
    def from_settings(cls, settings: "Settings") -> "ReadLimits":
        return cls(
            max_pages=settings.read_max_pages,
            max_uncompressed_bytes=settings.read_max_uncompressed_bytes,
            max_archive_entries=settings.read_max_archive_entries,
        )


@runtime_checkable
class DocumentReader(Protocol):
    def read(self, path: Path, media_type: MediaType, limits: ReadLimits) -> ParsedDocument:
        """Read the original at `path` (named by its id only, never by the user's file name).

        Raises `ReadError` for a document that cannot be indexed.
        """
        ...
