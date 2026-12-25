"""The tables of a text, read as the interface reads them (spec 027, plan P2; FR-3, FR-5, AC-16).

A small reader, on purpose: the interface has its own (`frontend/src/features/answer`), and draws a
number only if it finds the same text in the same cell. So a table read in another way loses its
chart, and never shows a wrong number. Both pass the same cases (`tables.cases.json`; its format:
`tests/agents/test_tables.py`).

- A header with a `|`, then a line of dashes with a `|` and as many cells, then the rows, up to the
  first line without `|`. The marks of the lists and quotations around are left out.
- A `|` after a backslash or in a formula is in its cell. There is no table in a block of code.
- A row may have fewer cells than the header (`Table.cell`); with more, the table is not whole.
- The text of a cell has neither its bold nor its source numbers. With any other sign of form, it is
  unreadable: never guessed.

One pass, from left to right: the time is proportional to the length, whatever the text.
"""

import re
from bisect import bisect_right
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from typing import Final

from app.agents.rag.zones import Zone, read_zones

_END_OF_LINE: Final = re.compile(r"\r\n|\r|\n")
_PIPE: Final = re.compile(r"\\[\\|]|\|")
_DASHES: Final = re.compile(r":?-+:?")
# The marks of quotations and lists at the start of a line.
_HEAD: Final = re.compile(r"[ \t]*(?:(?:>|[-*+][ \t]|[0-9]{1,9}[.)][ \t])[ \t]*)*")
_QUOTED: Final = re.compile(r"[ \t]*>")
_BLANKS: Final = re.compile(r"[ \t]*")
_TITLE: Final = re.compile(r"#{1,6}[ \t]")
_OTHER_BLOCK: Final = re.compile(r">|(?:#{1,6}|[-*+]|[0-9]{1,9}[.)])[ \t]")

_SOURCE: Final = re.compile(r"\[([0-9]{1,3})\]")
_BOLD: Final = re.compile(r"(?<!\S)\*\*([^\s*](?:[^*]*[^\s*])?)\*\*(?![^\s.,;:)])")
# An escape, a code, a tag, a coded character, a link, an emphasis. `_` inside a word is a letter.
_FORM: Final = re.compile(r"[\\`<*]|&[#0-9A-Za-z]{1,40};|\]\(|~~|(?<![^\W_])_|_(?![^\W_])")
_MARKED: Final = re.compile(r"[\\`<*&\[~_]")  # neither a form nor a source without one of these
MAX_CELL_LENGTH: Final = 1_000  # beyond, a cell is unreadable
# As `cellText` does it: the blanks of JavaScript, and what may follow a word without a space.
_BLANK: Final = (
    " \t\n\v\f\r\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000\ufeff"
)
_HOLDS_TO_THE_WORD: Final = frozenset(_BLANK + ".,;:!?…)]}»|*")


@dataclass(frozen=True)
class Cell:
    written: str
    text: str | None  # as the screen shows it, without its sources; None: unreadable
    sources: tuple[int, ...] = ()


@dataclass(frozen=True)
class Table:
    line: int  # of its header, from 1
    start: int  # its place in the text
    end: int
    header: tuple[Cell, ...]
    rows: tuple[tuple[Cell, ...], ...]  # as written: a row may be shorter than the header
    is_whole: bool  # no row is longer

    def cell(self, row: int, column: int) -> Cell:
        cells = self.rows[row]
        return cells[column] if column < len(cells) else _MISSING


_MISSING: Final = Cell("", "")


@dataclass(frozen=True)
class _Line:
    number: int
    start: int
    end: int
    in_code: bool


def read_tables(text: str, sources: Collection[int] = ()) -> list[Table]:
    """The tables of `text`, in order. `sources`: the numbers in brackets that are sources."""
    return _Reader(text, sources).read()


class _Reader:
    def __init__(self, text: str, sources: Collection[int]) -> None:
        self._text = text
        self._known = {str(n) for n in sources}
        self._zones = read_zones(text)
        self._starts = [zone.start for zone in self._zones]

    def read(self) -> list[Table]:
        tables: list[Table] = []
        lines = self._lines()
        above = next(lines, None)
        while above is not None:
            line = next(lines, None)
            opened = self._open(above, line) if line is not None else None
            if line is None or opened is None:
                above = line
                continue
            header, quotes, in_list = opened
            rows: list[tuple[Cell, ...]] = []
            start, end, number = above.start, line.end, above.number
            above = None
            for line in lines:
                row = self._row(line, quotes, in_list)
                if row is None:
                    above = line
                    break
                rows.append(row)
                end = line.end
            is_whole = all(len(row) <= len(header) for row in rows)
            tables.append(Table(number, start, end, header, tuple(rows), is_whole))
        return tables

    def _lines(self) -> Iterator[_Line]:
        """A formula of several lines is in one line, as for the interface."""
        zones, at = self._zones, 0
        number = first = 1
        start = 0
        text = self._text
        ends = [(found.start(), found.end()) for found in _END_OF_LINE.finditer(text)]
        for end, following in [*ends, (len(text), len(text))]:
            while at < len(zones) and zones[at].end <= end:
                at += 1
            kind = zones[at].kind if at < len(zones) and zones[at].start < end else None
            number += 1
            if kind == "formula" and end < len(text):
                continue
            yield _Line(first, start, end, kind == "block")
            start, first = following, number

    def _open(self, above: _Line, line: _Line) -> tuple[tuple[Cell, ...], int, bool] | None:
        """The header of a table, the quotations around it and whether it is in a list, if `line`
        is its line of dashes."""
        text = self._text
        if above.in_code or line.in_code or "-" not in text[line.start : line.end]:
            return None
        head = _HEAD.match(text, above.start, above.end)
        at = head.end() if head else above.start
        marks = text[above.start : at]
        quotes = marks.count(">")
        in_list = bool(marks.replace(">", "").strip(" \t"))
        start = self._inside(line, quotes, in_list)
        if start is None or _TITLE.match(text, at, above.end):
            return None
        if not (self._has_pipe(at, above.end) and self._has_pipe(start, line.end)):
            return None
        dashes = self._cuts(start, line.end)
        if not all(_DASHES.fullmatch(text, *cut) for cut in dashes):
            return None
        cuts = self._cuts(at, above.end)
        if len(cuts) != len(dashes):
            return None
        return tuple(self._cell(*cut) for cut in cuts), quotes, in_list

    def _row(self, line: _Line, quotes: int, in_list: bool) -> tuple[Cell, ...] | None:
        if line.in_code or self._text.find("|", line.start, line.end) == -1:
            return None
        start = self._inside(line, quotes, in_list)
        if start is None or (self._zones and not self._has_pipe(start, line.end)):
            return None
        return tuple([self._cell(*cut) for cut in self._cuts(start, line.end)])

    def _inside(self, line: _Line, quotes: int, in_list: bool) -> int | None:
        """Where a line that goes on with a table starts; None if it does not."""
        at = line.start
        for _ in range(quotes):
            mark = _QUOTED.match(self._text, at, line.end)
            if mark is None:
                return None
            at = mark.end()
        blanks = _BLANKS.match(self._text, at, line.end)
        start = blanks.end() if blanks else at
        if (in_list and start == at) or _OTHER_BLOCK.match(self._text, start, line.end):
            return None
        return start

    def _has_pipe(self, start: int, end: int) -> bool:
        return any(True for _ in self._pipes(start, end))

    def _pipes(self, start: int, end: int) -> Iterator[re.Match[str]]:
        """The `|` outside of the formulas, and the escapes that may hide one."""
        zones, at = self._zones, max(0, bisect_right(self._starts, start) - 1)
        for found in _PIPE.finditer(self._text, start, end):
            while at < len(zones) and zones[at].end <= found.start():
                at += 1
            in_zone = at < len(zones) and zones[at].start <= found.start()
            if not (in_zone and zones[at].kind == "formula"):
                yield found

    def _cuts(self, start: int, end: int) -> list[tuple[int, int]]:
        """Where the cells of a line are, without the blanks around them."""
        text = self._text
        while start < end and text[start] in " \t":
            start += 1
        while start < end and text[end - 1] in " \t":
            end -= 1
        cuts, at = [], start
        for pipe in self._pipes(start, end):
            if pipe[0] != "|":
                continue
            if pipe.start() > start:  # the first one is the side of the table
                cuts.append((at, pipe.start()))
            at = pipe.end()
        if at < end:
            cuts.append((at, end))
        return [self._trimmed(*cut) for cut in cuts]

    def _trimmed(self, start: int, end: int) -> tuple[int, int]:
        while start < end and self._text[start] in " \t":
            start += 1
        while start < end and self._text[end - 1] in " \t":
            end -= 1
        return start, end

    def _cell(self, start: int, end: int) -> Cell:
        if start == end:
            return _MISSING
        written = self._text[start:end]
        if not self._zones and "[" not in written and end - start <= MAX_CELL_LENGTH:
            return Cell(written, self._shown(written))
        zones: Sequence[Zone] = self._zones
        first = bisect_right(self._starts, start) - 1
        if first < 0 or zones[first].end <= start:
            first += 1
        is_plain = first == len(zones) or zones[first].start >= end
        sources: dict[int, None] = {}
        for found in _SOURCE.finditer(written):
            while first < len(zones) and zones[first].end <= start + found.start():
                first += 1
            in_zone = first < len(zones) and zones[first].start <= start + found.start()
            if found[1] in self._known and not in_zone:
                sources[int(found[1])] = None
        text = self._shown(written) if is_plain and len(written) <= MAX_CELL_LENGTH else None
        return Cell(written, text, tuple(sources))

    def _shown(self, written: str) -> str | None:
        """As `cellText` does it: a space taken away before a source is given back if two words
        would touch."""
        if _MARKED.search(written) is None:
            return written.strip(_BLANK)
        plain = _BOLD.sub(r"\1", written)
        if _FORM.search(plain):
            return None
        shown, space, at = "", "", 0
        for source in [*_SOURCE.finditer(plain), None]:
            if source is not None and source[1] not in self._known:
                continue
            part = plain[at : source.start() if source else len(plain)]
            if part:
                shown += part if part[0] in _HOLDS_TO_THE_WORD else space + part
                space = ""
            if source is not None:
                kept = shown.rstrip(_BLANK)
                space = space or shown[len(kept) :]
                shown, at = kept, source.end()
        return shown.strip(_BLANK)
