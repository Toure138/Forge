"""From the blocks of a result to slides on which nothing overflows (spec 036, plan P4; FR-4 to
FR-7).

No model and no guess: the widths of the characters are counted a little larger than they are, so
that a slide always has the room that is supposed. What does not fit goes on to a slide with the
same title and « (suite) »: cut between two blocks, two rows, or two words, never lost. The markers
of the sources leave the text; each slide says its own below.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from app.result_files.charts import Drawing, drawings_of
from app.result_files.content import (
    Block,
    Code,
    Content,
    Heading,
    Item,
    Paragraph,
    Rule,
    Run,
    Runs,
    TableBlock,
    column_groups,
    is_right_to_left,
    numbers_of,
    plain,
    without_markers,
)
from app.schemas.answer_blocks import AnswerBlock

MAX_SLIDES: Final = 25
MAX_POINTS: Final = 6
SOURCES: Final = "Sources"
CONTINUED: Final = " (suite)"

# In points, on a slide of 960 by 540.
WIDTH: Final = 864.0
HEIGHT: Final = 352.0
TITLE_WIDTH: Final = 864.0
LINE: Final = 1.2
GAP: Final = 9.0  # after a piece of text
INDENT: Final = 24.0
CELL_MARGIN: Final = 6.0
CELL_PADDING: Final = 3.0
TEXT_SIZE: Final = 20.0
SMALL_SIZE: Final = 16.0
CODE_SIZE: Final = 14.0
MAX_COLUMNS: Final = 12
MAX_BARS: Final = 21  # on one slide
_TITLE_SIZES: Final = ((28.0, 2), (22.0, 3))  # and how many lines of each
_TABLE_GAP: Final = 14.0
_WORD: Final = re.compile(r"\S+\s*|\s+")


class TooManySlides(Exception):
    def __init__(self, count: int) -> None:
        super().__init__(str(count))
        self.count = count


# --- how wide a text is ---


def width_of(text: str, size: float, *, mono: bool = False, bold: bool = False) -> float:
    if mono:
        return sum(_wide(char) or 0.61 for char in text) * size
    return sum(_width(char) for char in text) * size * (1.07 if bold else 1.0)


def _wide(char: str) -> float | None:
    return 1.05 if unicodedata.east_asian_width(char) in "WF" or ord(char) > 0x1F000 else None


_THIN: Final = frozenset("ijl.,:;'|!\u00b7\u2018\u2019\u0131\u00ec\u00ed\u00ee\u00ef")
_NARROW: Final = frozenset('tfrI()[]{}/\\-"*`\u00b0\u201c\u201d')
_BROAD: Final = frozenset("mwMW%@&\u0152\u0153\u00c6\u00e6\u2014\u2026")
_SPACES: Final = frozenset(" \u00a0\u202f")


def _width(char: str) -> float:
    """In parts of the size, never less than Arial."""
    if (wide := _wide(char)) is not None:
        return wide
    if char in _SPACES:
        return 0.29
    if char in _THIN:
        return 0.34
    if char in _NARROW:
        return 0.41
    if char in _BROAD:
        return 1.02
    if unicodedata.category(char) == "So" or unicodedata.bidirectional(char) == "AL":
        return 1.0
    return 0.79 if char.isupper() else 0.61


Line = tuple[Run, ...]


def wrap(runs: Iterable[Run], width: float, size: float) -> list[Line]:
    """The lines of a paragraph; end to end, they are its text, blanks included."""
    lines: list[list[Run]] = [[]]
    used = 0.0
    for run in runs:
        for part in run.text.splitlines(keepends=True):
            for word in _WORD.findall(part.rstrip("\n")):
                shown = width_of(word.rstrip(), size, mono=run.mono, bold=run.bold)
                if used > 0 and used + shown > width:
                    lines.append([])
                    used = 0.0
                for piece in _pieces(word, width, size, run) if shown > width else (word,):
                    if used > 0 and shown > width:
                        lines.append([])
                        used = 0.0
                    lines[-1].append(replace(run, text=piece))
                    used += width_of(piece, size, mono=run.mono, bold=run.bold)
            if part.endswith("\n"):
                lines[-1].append(replace(run, text="\n"))
                lines.append([])
                used = 0.0
    return [tuple(line) for line in lines]


def _pieces(word: str, width: float, size: float, run: Run) -> Iterator[str]:
    """Of a word longer than a line."""
    piece, used = "", 0.0
    for char in word:
        one = width_of(char, size, mono=run.mono, bold=run.bold)
        if piece and used + one > width:
            yield piece
            piece, used = "", 0.0
        piece += char
        used += one
    yield piece


def joined(lines: Iterable[Line]) -> Runs:
    runs: list[Run] = []
    for run in (run for line in lines for run in line):
        if runs and runs[-1].alike(run):
            runs[-1] = replace(runs[-1], text=runs[-1].text + run.text)
        else:
            runs.append(run)
    return tuple(runs)


# --- what a slide holds ---


@dataclass(frozen=True)
class Text:
    """A paragraph, or a part of one. `sign`: what comes before its first line; `indent`: how deep
    it is; `goes_on`: it is the rest of a paragraph of the slide before."""

    runs: Runs
    size: float = TEXT_SIZE
    indent: int = 0
    sign: str = ""
    code: bool = False
    height: float = 0.0
    goes_on: bool = False
    heading: bool = False
    right_to_left: bool = False


@dataclass(frozen=True)
class Rows:
    """Rows of a table, its header first. `goes_on`: the header, and maybe the first column, were
    already written."""

    header: tuple[Runs, ...]
    rows: tuple[tuple[Runs, ...], ...]
    widths: tuple[float, ...]
    heights: tuple[float, ...]
    size: float
    goes_on: bool = False
    first_again: bool = False

    @property
    def height(self) -> float:
        return sum(self.heights)


@dataclass(frozen=True)
class Drawn:
    drawing: Drawing
    height: float = HEIGHT


Piece = Text | Rows | Drawn


@dataclass(frozen=True)
class Slide:
    title: str
    title_size: float
    pieces: tuple[Piece, ...] = ()
    sources: tuple[int, ...] = ()
    subtitle: str = ""
    goes_on: bool = False
    title_cut: bool = False  # its whole title is among its pieces


@dataclass
class _Open:
    """The slide being filled."""

    title: str
    pieces: list[Piece] = field(default_factory=list)
    sources: set[int] = field(default_factory=set)
    height: float = 0.0
    points: int = 0
    goes_on: bool = False
    title_cut: bool = False


@dataclass(frozen=True)
class _Section:
    title: Runs
    blocks: tuple[Block, ...]


def slides_of(content: Content, charts: Sequence[AnswerBlock]) -> list[Slide]:
    """The title, what the result says, then its sources. `TooManySlides`: beyond the limit."""
    first, sections = _sections(content)
    laid = _Laying(charts)
    slides = [_title_slide(content.title, first)]
    for section in sections:
        slides += laid.section(section, content.title)
    if content.sources:
        listed = tuple(
            Paragraph((Run(f"[{source.n}] {source.title}"),)) for source in content.sources
        )
        slides += laid.section(_Section((Run(SOURCES),), listed), SOURCES, size=SMALL_SIZE)
    if len(slides) > MAX_SLIDES:
        raise TooManySlides(len(slides))
    return slides


def _title_slide(title: str, subtitle: str) -> Slide:
    size, _ = _titled(title)
    return Slide(title, size, subtitle=subtitle if subtitle != title else "")


def _sections(content: Content) -> tuple[str, list[_Section]]:
    """What is under each heading of level 1 or 2. A first heading alone goes with the title."""
    sections: list[_Section] = []
    title, blocks = (Run(content.title),), list[Block]()
    opened: Runs = title
    for block in content.blocks:
        if isinstance(block, Heading) and block.level <= 2:
            if blocks or opened is not title:
                sections.append(_Section(opened, tuple(blocks)))
            opened, blocks = block.runs, []
        else:
            blocks.append(block)
    if blocks or opened is not title:
        sections.append(_Section(opened, tuple(blocks)))
    if len(sections) > 1 and not sections[0].blocks and not numbers_of(sections[0].title):
        alone = " ".join(plain(sections[0].title).split())
        if len(wrap([Run(alone)], TITLE_WIDTH, TEXT_SIZE)) <= 3:
            return alone, sections[1:]
    return "", sections


def _titled(title: str) -> tuple[float, bool]:
    """The size that lets a title fit, and whether one does."""
    for size, lines in _TITLE_SIZES:
        if len(wrap([Run(title, bold=True)], TITLE_WIDTH, size)) <= lines:
            return size, True
    return _TITLE_SIZES[-1][0], False


@dataclass
class _Laying:
    charts: Sequence[AnswerBlock]
    tables: int = 0

    def section(self, section: _Section, default: str, *, size: float = TEXT_SIZE) -> list[Slide]:
        runs = without_markers(section.title)
        title = " ".join(plain(runs).split()) or default
        blocks = section.blocks
        cut = False
        if not _titled(title + CONTINUED)[1]:  # nothing of it is lost
            blocks = (Paragraph(tuple(replace(run, bold=True) for run in runs)), *blocks)
            title, cut = _shortened(title), True
        self.done: list[Slide] = []
        self.open = _Open(title, sources=numbers_of(section.title), title_cut=cut)
        self.title = title
        for block in blocks:
            self._block(block, size)
        self._close()
        return self.done

    def _close(self) -> None:
        one = self.open
        size, _ = _titled(one.title)
        self.done.append(
            Slide(
                one.title,
                size,
                tuple(one.pieces),
                tuple(sorted(one.sources)),
                goes_on=one.goes_on,
                title_cut=one.title_cut,
            )
        )

    def _next(self, *, whole: bool = False) -> None:
        """Another slide; a heading never stays alone at the bottom of the one before, unless what
        follows takes the `whole` of the next one."""
        last = self.open.pieces[-1] if len(self.open.pieces) > 1 and not whole else None
        moved = None
        if isinstance(last, Text) and last.heading:
            moved = last
            self.open.pieces.pop()
        self._close()
        self.open = _Open(self.title + CONTINUED, goes_on=True)
        if moved is not None:
            self._put(moved, set())

    def _put(self, piece: Piece, sources: set[int]) -> None:
        self.open.pieces.append(piece)
        self.open.sources |= sources
        self.open.height += piece.height

    @property
    def _left(self) -> float:
        return HEIGHT - self.open.height

    def _block(self, block: Block, size: float) -> None:
        match block:
            case Heading(runs=runs):
                bold = tuple(replace(run, bold=run.source is None) for run in runs)
                self._text(bold, Text((), size, heading=True))
            case Item(runs=runs, level=level, number=number):
                if level == 0 and self.open.points >= MAX_POINTS:
                    self._next()
                small = SMALL_SIZE if level else size
                sign = "•" if number is None else f"{number}."
                self._text(runs, Text((), small, indent=min(level, 4) + 1, sign=sign))
                self.open.points += level == 0
            case Paragraph(runs=runs, quote=quote, indent=indent):
                if quote:
                    runs = tuple(replace(run, italic=run.source is None) for run in runs)
                self._text(runs, Text((), size, indent=min(indent, 5) or int(quote)))
            case Code(text=text):
                self._text((Run(text, mono=True),), Text((), CODE_SIZE, code=True))
            case TableBlock():
                self.tables += 1
                self._table(block)
            case Rule():
                pass

    def _text(self, runs: Runs, shape: Text) -> None:
        sources, runs = numbers_of(runs), without_markers(runs)
        if not runs:
            self.open.sources |= sources
            return
        backwards = not shape.code and is_right_to_left(plain(runs))
        width = WIDTH - INDENT * shape.indent
        lines = wrap(runs, width, shape.size)
        line = shape.size * LINE
        while lines:
            room = int((self._left - GAP) / line)
            # Two lines at least on each side of a cut.
            if self.open.pieces and room < min(len(lines), 2):
                self._next()
                continue
            taken, lines = lines[:room], lines[room:]
            piece = replace(
                shape,
                runs=joined(taken),
                height=len(taken) * line + GAP,
                right_to_left=backwards,
            )
            self._put(piece, sources)
            shape = replace(shape, sign="", goes_on=True)
            if lines:
                self._next()

    def _table(self, block: TableBlock) -> None:
        drawings = drawings_of(block, self.tables, self.charts)
        sources = {
            n for row in (block.header, *block.rows) for cell in row for n in numbers_of(cell)
        }
        for drawing in drawings:
            for part in _legible(drawing):
                if self.open.pieces:
                    self._next(whole=True)
                self._put(Drawn(part), sources)
        for number, columns in enumerate(column_groups(block.width, MAX_COLUMNS)):
            self._rows(block, columns, first_again=number > 0)

    def _rows(self, block: TableBlock, columns: Sequence[int], *, first_again: bool) -> None:
        header, *body = (
            tuple(row[n] if n < len(row) else () for n in columns)
            for row in (block.header, *block.rows)
        )
        size = 16.0 if len(columns) <= 4 else 13.0 if len(columns) <= 8 else 10.0
        texts = [[without_markers(cell) for cell in row] for row in (header, *body)]
        widths = _widths(texts, size)
        line = size * LINE
        head = _split(_lines(texts[0], widths, size, bold=True), int(HEIGHT * 0.45 / line))
        top = _height(head[0], size)
        most = int((HEIGHT - top - _TABLE_GAP - 2 * CELL_PADDING) / line)
        # A header too long for a slide: what is left of it comes as a first row.
        rows = [(part, _cited(header)) for part in head[1:]]
        for row, cells in zip(body, texts[1:], strict=True):
            parts = _split(_lines(cells, widths, size), most)
            rows += [(part, _cited(row)) for part in parts]
        needed = top + (_height(rows[0][0], size) if rows else 0) + _TABLE_GAP
        if self.open.pieces and self._left < min(needed + 40, HEIGHT):
            self._next()
        goes_on = False
        while True:
            taken, sources, used = list[Cells](), _cited(header), top + _TABLE_GAP
            while rows and used + _height(rows[0][0], size) <= self._left:
                part, cited = rows.pop(0)
                used += _height(part, size)
                taken.append(part)
                sources |= cited
            if rows and not taken and self.open.pieces:
                self._next()
                continue
            self._put(
                Rows(
                    tuple(joined(cell) for cell in head[0]),
                    tuple(tuple(joined(cell) for cell in row) for row in taken),
                    widths,
                    (top, *(_height(row, size) for row in taken)),
                    size,
                    goes_on=goes_on,
                    first_again=first_again,
                ),
                sources,
            )
            self.open.height += _TABLE_GAP
            if not rows:
                return
            goes_on = True
            self._next()


def _legible(drawing: Drawing) -> list[Drawing]:
    """Bars on as many slides as it takes to read them, all of the same scale."""
    if drawing.kind == "curve":
        return [drawing]
    step = max(1, MAX_BARS // len(drawing.series))
    return [
        replace(drawing, rows=drawing.rows[at : at + step])
        for at in range(0, len(drawing.rows), step)
    ]


def _shortened(title: str) -> str:
    words, kept = title.split(), ""
    for word in words:
        if len(wrap([Run(f"{kept} {word}…{CONTINUED}", bold=True)], TITLE_WIDTH, 28.0)) > 1:
            break
        kept = f"{kept} {word}".strip()
    return f"{kept or title[:30]}…"


def _widths(rows: Sequence[Sequence[Runs]], size: float) -> tuple[float, ...]:
    """In proportion of what each column holds, none too narrow."""
    count = len(rows[0])
    wanted = [
        min(
            WIDTH * 0.65,
            max(
                width_of(plain(row[n]), size, bold=place == 0) + 2 * CELL_MARGIN + 1
                for place, row in enumerate(rows)
            ),
        )
        for n in range(count)
    ]
    least = min(56.0, WIDTH / count)
    wanted = [max(least, one) for one in wanted]
    total = sum(wanted)
    if total <= WIDTH:
        stretch = min(WIDTH, max(total, WIDTH * 0.6)) / total
        return tuple(one * stretch for one in wanted)
    spare = WIDTH - least * count
    more = sum(one - least for one in wanted)
    return tuple(least + (one - least) * spare / more for one in wanted)


Cells = list[list[Line]]


def _lines(
    row: Sequence[Runs], widths: Sequence[float], size: float, *, bold: bool = False
) -> Cells:
    return [
        wrap([replace(run, bold=run.bold or bold) for run in cell], width - 2 * CELL_MARGIN, size)
        for cell, width in zip(row, widths, strict=True)
    ]


def _split(row: Cells, most: int) -> list[Cells]:
    """A row higher than a slide is cut between two lines."""
    height = max(1, *(len(cell) for cell in row))
    return [[cell[at : at + most] for cell in row] for at in range(0, height, most)]


def _cited(row: Iterable[Runs]) -> set[int]:
    return {n for cell in row for n in numbers_of(cell)}


def _height(row: Cells, size: float) -> float:
    return max(1, *(len(cell) for cell in row)) * size * LINE + 2 * CELL_PADDING


# --- nothing lost ---


def is_whole(content: Content, slides: Sequence[Slide]) -> bool:
    """Whether the slides hold every part of the result once: the texts in their order, the words of
    each table, and every source."""
    texts, tables = [content.title], list[str]()
    numbers = set[int]()
    for block in content.blocks:
        match block:
            case TableBlock():
                rows = (block.header, *block.rows)
                tables += [plain(without_markers(cell)) for row in rows for cell in row]
                numbers |= {n for row in rows for n in _cited(row)}
            case Heading() | Paragraph() | Item():
                texts.append(plain(without_markers(block.runs)))
                numbers |= numbers_of(block.runs)
            case Code(text=text):
                texts.append(text)
    if content.sources:
        texts += [SOURCES, *(f"[{source.n}] {source.title}" for source in content.sources)]
    written, cells, cited = list[str](), list[str](), set[int]()
    for slide in slides:
        cited |= set(slide.sources)
        if not slide.goes_on and not slide.title_cut:
            written += [slide.title, slide.subtitle]
        for piece in slide.pieces:
            if isinstance(piece, Text):
                written.append(plain(piece.runs))
            elif isinstance(piece, Rows):
                for row in piece.rows if piece.goes_on else (piece.header, *piece.rows):
                    cells += [plain(cell) for cell in row[int(piece.first_again) :]]
    same = _letters(_untitled(texts, content.title)) == _letters(_untitled(written, content.title))
    return same and Counter(_letters(tables)) == Counter(_letters(cells)) and numbers == cited


def _untitled(texts: Sequence[str], title: str) -> list[str]:
    """Without the title of the file, which also names what comes before any heading."""
    wanted = _letters([title])
    return [text for text in texts if _letters([text]) != wanted]


def _letters(texts: Iterable[str]) -> str:
    return "".join("".join(text.split()) for text in texts)
