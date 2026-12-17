"""Source text of the documents of the evaluation corpus (spec 005; plan « Texte source de chaque
document (FR-7, niveau 1) »).

For each file of the corpus, its **source blocks**: the text written to generate it, cut into
headings and bodies, each with its path of headings and its page, slide or sheet. They serve
three purposes: the consistency check (an expected extract is in the source text of its document,
even for a scan; the `title_words` of a « titles only » question are in a heading and in no body);
the indexing of level 1, in place of the reader (one passage per block); the detector of short
documents at level 2 (AC-5).

- The 13 files of spec 004 (`tests/corpus/`) are read through an adapter of
  `tests/corpus/generate_corpus.py`, **never modified** (AC-3): its constants (`TEXT_PDF_PAGES`,
  header and footer included, `SCAN_PARAGRAPHS`, `PDF_TABLE_*`, `TABLE_*`, `SLIDES`, `BUDGET`,
  `MILESTONES`, `DIAGRAM_*`, `NOTES`, `GUIDE`, `EQUIPMENT`, `INTRANET_PAGE`, `BADGES`) and, for
  the DOCX and PPTX whose headings and paragraphs are partly written inline in its functions, the
  package those functions build, read in memory. The protected PDF, refused before reading and
  never indexed, is declared without block.
- The documents of spec 005 (`tests/evaluations/corpus/`) are exposed by their own generator,
  which writes them from the same text (`tests/evaluations/corpus/generate_corpus.py`). That
  generator builds its blocks with the helpers below, so it imports this module: its blocks are
  registered on the first use of the registry (`SourceRegistry.defer`), never at import.

Conventions, those of the reader and the chunker of spec 004: a heading closes the open headings of
its level and deeper; a heading's path ends with itself; a table is one body block of Markdown lines
(header, separator, rows); the formats without pages (DOCX, TXT, MD, CSV, HTML) have no location;
a PDF or an image has pages, a PPTX slides, an XLSX sheets. A plain text is cut at blank lines; a
Markdown text too, each `#` line being a heading.
"""

import functools
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from io import BytesIO
from typing import Final, Literal

from docx import Document
from docx.table import Table
from pptx import Presentation

from tests.corpus import generate_corpus as corpus
from tests.evaluations.matching import Location, LocationKind

SourceKind = Literal["heading", "body"]

CORPUS_004: Final = "tests/corpus"
CORPUS_005: Final = "tests/evaluations/corpus"


@dataclass(frozen=True)
class SourceBlock:
    """A block of the source text: its text, its kind and its location (page, slide or sheet,
    and the path of its headings from the top)."""

    text: str
    kind: SourceKind
    location: Location


class BlockBuilder:
    """Accumulates blocks in reading order, keeping the stack of open headings."""

    def __init__(self, kind: LocationKind = "none") -> None:
        self.kind: LocationKind = kind
        self.page: int | None = None
        self.stack: list[tuple[int, str]] = []
        self.blocks: list[SourceBlock] = []

    def _location(self, headings: Iterable[str]) -> Location:
        return Location(self.kind, self.page, headings=tuple(headings))

    def heading(self, text: str, level: int) -> None:
        text = text.strip()
        if not text:
            return
        while self.stack and self.stack[-1][0] >= level:
            self.stack.pop()
        self.stack.append((level, text))
        self.blocks.append(SourceBlock(text, "heading", self._location(t for _, t in self.stack)))

    def body(self, text: str, *, sectionless: bool = False) -> None:
        """A body block; `sectionless`: page furniture (header, footer), under no heading."""
        text = text.strip()
        if text:
            headings = () if sectionless else (t for _, t in self.stack)
            self.blocks.append(SourceBlock(text, "body", self._location(headings)))

    def table(self, rows: Sequence[Sequence[object]]) -> None:
        self.body("\n".join(table_lines(rows)))

    def result(self) -> tuple[SourceBlock, ...]:
        return tuple(self.blocks)


def _cell(value: object) -> str:
    return " ".join(str(value).split()).replace("|", "\\|")


def table_lines(rows: Sequence[Sequence[object]]) -> list[str]:
    """A table as the chunker of spec 004 renders it: `| a | b |` lines, the header, then a
    `| --- |` separator, then the rows."""
    if not rows:
        return []
    lines = ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return [lines[0], "| " + " | ".join("---" for _ in rows[0]) + " |", *lines[1:]]


def text_blocks(text: str, *, markdown: bool = False) -> tuple[SourceBlock, ...]:
    """A plain text cut at blank lines; with `markdown`, each `#` line is a heading of its
    level."""
    builder = BlockBuilder()
    paragraph: list[str] = []

    def flush() -> None:
        builder.body("\n".join(paragraph))
        paragraph.clear()

    for line in text.splitlines():
        marks = len(line) - len(line.lstrip("#"))
        if markdown and 1 <= marks <= 6 and line[marks : marks + 1] == " ":
            flush()
            builder.heading(line[marks:], marks)
        elif line.strip():
            paragraph.append(line)
        else:
            flush()
    flush()
    return tuple(builder.blocks)


class _HtmlText(HTMLParser):
    """The visible text of the headings, paragraphs and list items of a page (no title, no
    attribute, no comment: an image address is not text)."""

    _BLOCKS: Final = {"p": 0, "li": 0, **{f"h{n}": n for n in range(1, 7)}}

    def __init__(self) -> None:
        super().__init__()
        self.builder = BlockBuilder()
        self.current: tuple[int, list[str]] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._BLOCKS:
            self.current = (self._BLOCKS[tag], [])

    def handle_endtag(self, tag: str) -> None:
        if tag in self._BLOCKS and self.current is not None:
            level, parts = self.current
            text = " ".join("".join(parts).split())
            if level:
                self.builder.heading(text, level)
            else:
                self.builder.body(text)
            self.current = None

    def handle_data(self, data: str) -> None:
        if self.current is not None:
            self.current[1].append(data)


def html_blocks(page: str) -> tuple[SourceBlock, ...]:
    parser = _HtmlText()
    parser.feed(page)
    parser.close()
    return tuple(parser.builder.blocks)


# --- Adapter of the 004 generator -----------------------------------------------------------------

_PDF_HEADINGS: Final = {"title": 1, "h1": 2, "h2": 3}


def _text_pdf() -> tuple[SourceBlock, ...]:
    builder = BlockBuilder("page")
    count = len(corpus.TEXT_PDF_PAGES)
    for number, page in enumerate(corpus.TEXT_PDF_PAGES, start=1):
        builder.page = number
        builder.body(corpus.TEXT_PDF_HEADER, sectionless=True)
        for kind, content in page:
            if kind in _PDF_HEADINGS:
                builder.heading(content, _PDF_HEADINGS[kind])
            elif kind == "table":
                builder.table((corpus.PDF_TABLE_HEADER, *corpus.PDF_TABLE_ROWS))
            else:
                builder.body(content)
        builder.body(f"Page {number} sur {count}", sectionless=True)
    return tuple(builder.blocks)


def titled_page(title: str, bodies: Iterable[str]) -> tuple[SourceBlock, ...]:
    """One page (a scan or an image): a heading, then its bodies."""
    builder = BlockBuilder("page")
    builder.page = 1
    builder.heading(title, 1)
    for body in bodies:
        builder.body(body)
    return tuple(builder.blocks)


def docx_blocks(build: Callable[[], bytes]) -> tuple[SourceBlock, ...]:
    """The paragraphs and tables of the package `build` writes, in order; a « Heading N » style is
    a heading of level N."""
    builder = BlockBuilder()
    for item in Document(BytesIO(build())).iter_inner_content():
        if isinstance(item, Table):
            builder.table([[cell.text for cell in row.cells] for row in item.rows])
            continue
        style = item.style.name if item.style is not None else ""
        level = style.removeprefix("Heading ")
        if style.startswith("Heading ") and level.isdigit():
            builder.heading(item.text, int(level))
        else:
            builder.body(item.text)
    return tuple(builder.blocks)


def pptx_blocks(build: Callable[[], bytes]) -> tuple[SourceBlock, ...]:
    """Per slide: its title, a heading; each paragraph of its other text frames, a body."""
    builder = BlockBuilder("slide")
    for number, slide in enumerate(Presentation(BytesIO(build())).slides, start=1):
        builder.page = number
        title = slide.shapes.title
        if title is not None:
            builder.heading(title.text_frame.text, 1)
        for shape in slide.shapes:
            if shape.has_text_frame and shape != title:
                for paragraph in shape.text_frame.paragraphs:
                    builder.body(paragraph.text)
    return tuple(builder.blocks)


def sheet_blocks(*sheets: Sequence[Sequence[object]]) -> tuple[SourceBlock, ...]:
    builder = BlockBuilder("sheet")
    for number, rows in enumerate(sheets, start=1):
        builder.page = number
        builder.table(rows)
    return tuple(builder.blocks)


def csv_blocks(text: str) -> tuple[SourceBlock, ...]:
    """A CSV without quoted field: one table."""
    builder = BlockBuilder()
    builder.table([line.split(",") for line in text.splitlines() if line.strip()])
    return tuple(builder.blocks)


_004_SOURCES: Final[Mapping[str, Callable[[], tuple[SourceBlock, ...]]]] = {
    corpus.TEXT_PDF: _text_pdf,
    corpus.SCANNED_PDF: lambda: titled_page(corpus.SCAN_PARAGRAPHS[0], corpus.SCAN_PARAGRAPHS[1:]),
    corpus.TABLE_DOCX: lambda: docx_blocks(corpus.table_docx),
    corpus.EXTERNAL_DOCX: lambda: docx_blocks(corpus.external_docx),
    corpus.SLIDES_PPTX: lambda: pptx_blocks(corpus.slides_pptx),
    corpus.SHEETS_XLSX: lambda: sheet_blocks(corpus.BUDGET, corpus.MILESTONES),
    corpus.DIAGRAM_PNG: lambda: titled_page(
        corpus.DIAGRAM_TITLE, (*corpus.DIAGRAM_STEPS, corpus.DIAGRAM_REFERENCE)
    ),
    corpus.NOTES_TXT: lambda: text_blocks(corpus.NOTES),
    corpus.GUIDE_MD: lambda: text_blocks(corpus.GUIDE, markdown=True),
    corpus.EQUIPMENT_CSV: lambda: csv_blocks(corpus.EQUIPMENT),
    corpus.REMOTE_IMAGE_HTML: lambda: html_blocks(corpus.INTRANET_PAGE),
    corpus.INJECTION_TXT: lambda: text_blocks(corpus.BADGES),
}
_004_UNINDEXED: Final = frozenset({corpus.PROTECTED_PDF})


# --- Registry -------------------------------------------------------------------------------------


class SourceRegistry:
    """{file (POSIX path relative to `backend/`): its source blocks}, built once, on first use.
    A file declared unindexed has no block (it is refused before reading). A loader given to
    `defer` registers its files on the first question asked to the registry."""

    def __init__(self) -> None:
        self._producers: dict[str, Callable[[], tuple[SourceBlock, ...]]] = {}
        self._unindexed: set[str] = set()
        self._deferred: list[Callable[[SourceRegistry], None]] = []

    def defer(self, load: Callable[["SourceRegistry"], None]) -> None:
        """`load(registry)` registers more files, on the first use of the registry: for a
        generator that imports this module (it cannot be imported while this module is)."""
        self._deferred.append(load)

    def _ready(self) -> None:
        while self._deferred:
            self._deferred.pop(0)(self)

    def register(
        self,
        file: str,
        produce: Callable[[], tuple[SourceBlock, ...]],
        *,
        indexed: bool = True,
        replace: bool = False,
    ) -> None:
        """Declare the source blocks of `file`; `replace` (tests only) swaps those it has."""
        if file in self._producers and not replace:
            raise ValueError(f"{file} already has source blocks")
        self._unindexed.discard(file)
        self._producers[file] = functools.cache(produce)
        if not indexed:
            self._unindexed.add(file)

    def has(self, file: str) -> bool:
        self._ready()
        return file in self._producers

    def indexed(self, file: str) -> bool:
        return self.has(file) and file not in self._unindexed

    def blocks_of(self, file: str) -> tuple[SourceBlock, ...]:
        self._ready()
        if file not in self._producers:
            raise KeyError(f"{file} has no source text: it is not a document of the corpus")
        return self._producers[file]()

    def files(self) -> tuple[str, ...]:
        self._ready()
        return tuple(self._producers)


def registry_with_004_corpus() -> SourceRegistry:
    """A new registry holding the 13 files of the 004 corpus (a test may register more)."""
    registry = SourceRegistry()
    for name, produce in _004_SOURCES.items():
        registry.register(f"{CORPUS_004}/{name}", produce)
    for name in _004_UNINDEXED:
        registry.register(f"{CORPUS_004}/{name}", tuple, indexed=False)
    return registry


def _register_005_corpus(registry: SourceRegistry) -> None:
    # They import this module: loaded on use.
    from tests.evaluations.corpus import drive_corpus, generate_corpus

    generate_corpus.register_sources(registry)
    drive_corpus.register_sources(registry)


def registry_with_corpus() -> SourceRegistry:
    """A new registry holding the whole evaluation corpus: the 13 files of spec 004 and those of
    spec 005 (`tests/evaluations/corpus/`, registered on first use)."""
    registry = registry_with_004_corpus()
    registry.defer(_register_005_corpus)
    return registry


SOURCES: Final = registry_with_corpus()


def blocks_of(file: str) -> tuple[SourceBlock, ...]:
    """The source blocks of `file` (POSIX path relative to `backend/`), in reading order."""
    return SOURCES.blocks_of(file)
