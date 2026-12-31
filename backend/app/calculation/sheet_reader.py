"""An Excel sheet or a CSV file read whole and exactly (spec 035, plan P3; FR-1 to FR-4).

Nothing is run and nothing is guessed. A formula is worth the result saved with it; a macro, a link
and an image are not even opened: only the parts named below are, with a parser that refuses any
document type declaration. A value with two readings is a `Doubt`. Hidden rows and columns are read,
and told. Beyond a limit the table is refused whole.

Written for this because a library that reads fast does not tell what is hidden, and gives numbers
as floats. The package was checked first (`archive_limits`): bombs, passwords.
"""

import csv
import io
import posixpath
import re
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import IO, Any, Final, Literal
from xml.parsers import expat

from app.agents.rag.numbers import (
    CURRENCIES,
    MONTHS,
    NO_UNIT,
    Number,
    Unit,
    number_of,
    unit_of_header,
)
from app.calculation.values import (
    MAX_CELLS,
    MAX_COLUMNS,
    MAX_ROWS,
    MAX_TABLES,
    Aside,
    Cell,
    Column,
    Doubt,
    Row,
    Table,
    distinct,
    key_of,
    line_of,
    written,
)
from app.ingestion.archive_limits import precheck
from app.ingestion.reader import ReadError, ReadLimits
from app.services.answer_blocks import is_total_name

TableMediaType = Literal["xlsx", "csv"]
RefusalReason = Literal["too_large", "too_many_tables", "unreadable", "no_table"]

HEADER_ROWS: Final = 50  # where the titles are looked for
MAX_NAME: Final = 80
MAX_UNITS: Final = 4  # in one column: beyond, it is a text
_SIGNIFICANT: Final = 15  # digits, as Excel keeps them


class TableRefused(Exception):
    """No part of a table is ever given instead of the whole."""

    def __init__(self, reason: RefusalReason) -> None:
        super().__init__(reason)
        self.reason: RefusalReason = reason


@dataclass(frozen=True)
class Sheet:
    """A table with what must be told of it. `place`: that of its sheet in the workbook, 0 for a
    CSV. `above`: the rows before its titles, not read; `titled`: whether it has any."""

    place: int
    table: Table
    above: int = 0
    titled: bool = True
    hidden_rows: int = 0
    hidden_columns: tuple[str, ...] = ()
    hidden: bool = False
    merged: int = 0


# A number of the file with the unit that its cell gives, before its column is understood.
_Measured = tuple[Decimal, Unit]
_Raw = Decimal | _Measured | datetime | str | Doubt


@dataclass
class _Grid:
    name: str
    place: int
    hidden: bool = False
    rows: list[tuple[int, dict[int, _Raw]]] = field(default_factory=list)
    hidden_rows: set[int] = field(default_factory=set)
    hidden_columns: set[int] = field(default_factory=set)
    merged: int = 0


class Budget:
    """The cells that a whole calculation may still hold."""

    def __init__(self, cells: int = MAX_CELLS) -> None:
        self.left = cells

    def take(self, cells: int) -> None:
        self.left -= cells
        if self.left < 0:
            raise TableRefused("too_large")


def read_tables(
    path: Path,
    media_type: TableMediaType,
    limits: ReadLimits,
    *,
    first: int = 0,
    only: Sequence[int] | None = None,
    named: str = "",
    budget: Budget | None = None,
) -> list[Sheet]:
    """The tables of a file, in the order of its sheets; `only` those places. `first`: the number of
    the first one among the tables of a calculation, for the origin of its rows. `named`: the words
    of what is asked; of a file with too many sheets, only those whose name is there are read. The
    places of `only` were chosen before: they are not counted again. `TableRefused`: unreadable, or
    beyond a limit; a file without a table gives none."""
    budget = budget or Budget()
    try:
        precheck(path, media_type, limits)
        grids = _workbook(path, only, budget) if media_type == "xlsx" else [_csv(path, budget)]
    except (ReadError, _Unreadable, OSError, zipfile.BadZipFile, KeyError, NotImplementedError):
        raise TableRefused("unreadable") from None
    except RuntimeError:  # an encrypted entry
        raise TableRefused("unreadable") from None
    if only is None and first + sum(bool(grid.rows) for grid in grids) > MAX_TABLES:
        asked = str(key_of(named))
        grids = [g for g in grids if g.name and str(key_of(g.name)) in asked] or grids
    found: list[Sheet] = []
    for grid in grids:
        sheet = _sheet(grid, first + len(found))
        grid.rows.clear()  # one table at a time in both forms
        if sheet is not None:
            found.append(sheet)
        if only is None and first + len(found) > MAX_TABLES:
            raise TableRefused("too_many_tables")
    return found


def raw_sheets(data: IO[bytes]) -> list[tuple[str, list[tuple[int, dict[int, Any]]]]]:
    """The sheets of a workbook that Forge has just written, cell by cell, to check it."""
    return [(grid.name, grid.rows) for grid in _workbook(data, None, Budget(2**40))]


def shown_sheets(
    path: Path, media_type: TableMediaType
) -> list[tuple[str, list[tuple[int, dict[int, str]]]]]:
    """Every sheet that holds something, by its name: the number of each of its rows and its cells
    as a person reads them, by their place. For a reading (spec 047), never for a calculation. The
    package was checked first."""
    budget = Budget()
    try:
        grids = _workbook(path, None, budget) if media_type == "xlsx" else [_csv(path, budget)]
    except (_Unreadable, zipfile.BadZipFile, KeyError, NotImplementedError):
        raise TableRefused("unreadable") from None
    return [
        (grid.name, [(line, _shown(cells)) for line, cells in grid.rows])
        for grid in grids
        if grid.rows
    ]


def _shown(cells: dict[int, _Raw]) -> dict[int, str]:
    return {
        place: written(cell[0], _label(cell[1])) if isinstance(cell, tuple) else written(cell)
        for place, cell in cells.items()
    }


# --- the package ---


class _Unreadable(Exception):
    pass


_Start = Callable[[str, dict[str, str]], None]


def _parse(
    stream: IO[bytes],
    start: _Start,
    end: Callable[[str], None] | None = None,
    characters: Callable[[str], None] | None = None,
) -> None:
    """Names come without their prefix. A document type declaration is refused: OPC forbids it, and
    it is the door to the expansion of entities."""

    def refuse(*_: object) -> None:
        raise _Unreadable

    parser = expat.ParserCreate()
    parser.buffer_text = True
    parser.StartDoctypeDeclHandler = refuse
    prefixed: dict[str, str] = {}

    def local(name: str) -> str:
        if name not in prefixed:
            prefixed[name] = name.rpartition(":")[2]
        return prefixed[name]

    parser.StartElementHandler = lambda name, attributes: start(local(name), attributes)
    if end is not None:
        ended = end
        parser.EndElementHandler = lambda name: ended(local(name))
    if characters is not None:
        parser.CharacterDataHandler = characters
    try:
        parser.ParseFile(stream)
    except expat.ExpatError:
        raise _Unreadable from None


@dataclass
class _Entry:
    name: str
    place: int
    relation: str
    hidden: bool


def _workbook(path: Path | IO[bytes], only: Sequence[int] | None, budget: Budget) -> list[_Grid]:
    with zipfile.ZipFile(path) as package:
        parts = {name.lower(): name for name in package.namelist()}
        relations = _relations(package, parts, "_rels/.rels", "")
        main = next((t for kind, t in relations.values() if kind == "officedocument"), None)
        if main is None:
            raise _Unreadable
        folder, base = posixpath.split(main)
        related = _relations(package, parts, f"{folder}/_rels/{base}.rels", folder)
        entries, epoch_1904 = _entries(package, parts, main)
        shared = _shared(package, parts, related)
        styles = _styles(package, parts, related)
        grids = []
        for entry in entries:
            kind, target = related.get(entry.relation, ("", ""))
            if kind != "worksheet" or (only is not None and entry.place not in only):
                continue
            grid = _Grid(entry.name, entry.place, entry.hidden)
            with _open(package, parts, target) as stream:
                _SheetParser(grid, shared, styles, epoch_1904, budget).parse(stream)
            grids.append(grid)
        return grids


def _open(package: zipfile.ZipFile, parts: dict[str, str], name: str) -> IO[bytes]:
    known = parts.get(name.lower())
    if known is None:
        raise _Unreadable
    return package.open(known)


def _relations(
    package: zipfile.ZipFile, parts: dict[str, str], name: str, folder: str
) -> dict[str, tuple[str, str]]:
    """By identifier: the last word of the type, in lower case, and the part. External ones are
    left out: nothing outside of the package is ever opened."""
    found: dict[str, tuple[str, str]] = {}

    def start(tag: str, given: dict[str, str]) -> None:
        if tag != "Relationship" or given.get("TargetMode", "").lower() == "external":
            return
        target = given.get("Target", "")
        target = target[1:] if target.startswith("/") else posixpath.join(folder, target)
        kind = given.get("Type", "").rpartition("/")[2].lower()
        found[given.get("Id", "")] = (kind, posixpath.normpath(target))

    if name.lower().lstrip("/") in parts:
        with _open(package, parts, name.lstrip("/")) as stream:
            _parse(stream, start)
    return found


def _entries(
    package: zipfile.ZipFile, parts: dict[str, str], main: str
) -> tuple[list[_Entry], bool]:
    entries: list[_Entry] = []
    epoch_1904 = False

    def start(tag: str, given: dict[str, str]) -> None:
        nonlocal epoch_1904
        if tag == "workbookPr":
            epoch_1904 = given.get("date1904", "").lower() in ("1", "true")
        elif tag == "sheet":
            relation = next((v for k, v in given.items() if k.rpartition(":")[2] == "id"), "")
            hidden = given.get("state", "visible") != "visible"
            entries.append(_Entry(_one_line(given.get("name", "")), len(entries), relation, hidden))

    with _open(package, parts, main) as stream:
        _parse(stream, start)
    return entries, epoch_1904


def _target(related: dict[str, tuple[str, str]], wanted: str) -> str | None:
    return next((target for kind, target in related.values() if kind == wanted), None)


def _shared(
    package: zipfile.ZipFile, parts: dict[str, str], related: dict[str, tuple[str, str]]
) -> list[str]:
    target = _target(related, "sharedstrings")
    if target is None:
        return []
    texts: list[str] = []
    pieces: list[str] = []
    reading = phonetic = False

    def start(tag: str, _: dict[str, str]) -> None:
        nonlocal reading, phonetic
        if tag == "si":
            pieces.clear()
        elif tag == "rPh":
            phonetic = True
        elif tag == "t":
            reading = not phonetic

    def end(tag: str) -> None:
        nonlocal reading, phonetic
        if tag == "si":
            texts.append("".join(pieces))
        elif tag == "rPh":
            phonetic = False
        elif tag == "t":
            reading = False

    def characters(text: str) -> None:
        if reading:
            pieces.append(text)

    with _open(package, parts, target) as stream:
        _parse(stream, start, end, characters)
    return texts


# --- the formats: a date, a percentage, a unit ---

_Style = tuple[Literal["plain", "date", "time", "percent"], Unit]
_PLAIN: Final[_Style] = ("plain", NO_UNIT)
_BUILT_IN: Final[dict[int, _Style]] = {
    **dict.fromkeys((9, 10), ("percent", NO_UNIT)),
    **dict.fromkeys((*range(14, 18), 22, *range(27, 32), *range(34, 37)), ("date", NO_UNIT)),
    **dict.fromkeys(range(50, 59), ("date", NO_UNIT)),
    **dict.fromkeys((18, 19, 20, 21, 32, 33, 45, 46, 47), ("time", NO_UNIT)),
}
_CURRENCY: Final = re.compile(r"\[\$([^\]\-]*)[^\]]*\]")
_QUOTED: Final = re.compile(r'"([^"]*)"|\\(.)')
_BRACKETS: Final = re.compile(r"\[[^\]]*\]")
_ELAPSED: Final = re.compile(r"\[(?:h+|m+|s+)\]", re.IGNORECASE)
_NOT_A_UNIT: Final = re.compile(r"[#0?.,_*()\-+/@\s]|E[+-]", re.IGNORECASE)


def _style(code: str) -> _Style:
    """What a format of numbers says: only its first section counts, that of positive numbers."""
    section = _first_section(code)
    if _ELAPSED.search(section):
        return ("time", NO_UNIT)
    texts = [found[1] for found in _CURRENCY.finditer(section)]
    texts += ["".join(pair) for pair in _QUOTED.findall(section)]
    bare = _BRACKETS.sub("", _QUOTED.sub("", section))
    letters = bare.lower().replace("am/pm", "").replace("general", "").replace("standard", "")
    if re.search("[dy]|m{3}", letters) and "0" not in letters.replace(".000", ""):
        return ("date", NO_UNIT)
    if re.search("[hs]", letters):
        return ("time", NO_UNIT)
    if "%" in bare:
        return ("percent", NO_UNIT)
    texts.append(_NOT_A_UNIT.sub("", bare))
    said = " ".join(text.strip() for text in texts if text.strip())
    if not said or said.lower() in ("general", "standard"):
        return _PLAIN
    number = number_of(f"1 {said}")
    return ("plain", number.unit) if number is not None else _PLAIN


def _first_section(code: str) -> str:
    quoted = False
    for at, char in enumerate(code):
        if char == '"':
            quoted = not quoted
        elif char == ";" and not quoted and code[at - 1 : at] != "\\":
            return code[:at]
    return code


def _styles(
    package: zipfile.ZipFile, parts: dict[str, str], related: dict[str, tuple[str, str]]
) -> list[_Style]:
    target = _target(related, "styles")
    if target is None:
        return []
    codes: dict[str, str] = {}
    used: list[str] = []
    inside = False

    def start(tag: str, given: dict[str, str]) -> None:
        nonlocal inside
        if tag == "numFmt":
            codes[given.get("numFmtId", "")] = given.get("formatCode", "")
        elif tag == "cellXfs":
            inside = True
        elif tag == "xf" and inside:
            used.append(given.get("numFmtId", "0"))

    def end(tag: str) -> None:
        nonlocal inside
        if tag == "cellXfs":
            inside = False

    with _open(package, parts, target) as stream:
        _parse(stream, start, end)
    known = {
        one: _style(codes[one]) if one in codes else _BUILT_IN.get(_whole(one), _PLAIN)
        for one in set(used)
    }
    return [known[one] for one in used]


def _whole(text: str) -> int:
    return int(text) if text.isascii() and text.isdigit() else 0


# --- a sheet ---

_FALSE: Final = frozenset(("0", "false", "False"))


class _SheetParser:
    """Fills a grid from the XML of a sheet. The text of a formula is never even kept."""

    def __init__(
        self,
        grid: _Grid,
        shared: list[str],
        styles: list[_Style],
        epoch_1904: bool,
        budget: Budget,
    ) -> None:
        self.grid, self.shared, self.styles = grid, shared, styles
        self.epoch = datetime(1904, 1, 1) if epoch_1904 else datetime(1899, 12, 30)
        self.budget = budget
        self.line = 0
        self.column = -1
        self.cells: dict[int, _Raw] = {}
        self.kind, self.style = "n", 0
        self.text: list[str] = []
        self.reading = self.has_formula = self.has_value = False
        self.columns: dict[str, int] = {}

    def parse(self, stream: IO[bytes]) -> None:
        _parse(stream, self.start, self.end, self.characters)

    def start(self, tag: str, given: dict[str, str]) -> None:
        if tag == "c":
            place = given.get("r")
            self.column = self.column + 1 if place is None else self.column_of(place)
            self.kind = given.get("t", "n")
            self.style = _whole(given.get("s", "0"))
            self.text.clear()
            self.has_formula = self.has_value = False
        elif tag == "v" or tag == "t":
            self.reading = self.has_value = True
        elif tag == "f":
            self.has_formula = True
        elif tag == "row":
            self.line = _whole(given.get("r", "")) or self.line + 1
            self.column, self.cells = -1, {}
            if given.get("hidden", "0") not in _FALSE:
                self.grid.hidden_rows.add(self.line)
        elif tag == "col" and given.get("hidden", "0") not in _FALSE:
            first, last = _whole(given.get("min", "0")), _whole(given.get("max", "0"))
            self.grid.hidden_columns.update(range(first - 1, min(last, first + 20_000)))
        elif tag == "mergeCell":
            self.grid.merged += 1

    def end(self, tag: str) -> None:
        if tag == "v" or tag == "t":
            self.reading = False
        elif tag == "c":
            value = self.value("".join(self.text))
            if value is not None:
                self.cells[self.column] = value
        elif tag == "row" and self.cells:
            self.budget.take(len(self.cells))
            self.grid.rows.append((self.line, self.cells))
            if len(self.grid.rows) > MAX_ROWS + HEADER_ROWS + 1:
                raise TableRefused("too_large")

    def characters(self, text: str) -> None:
        if self.reading:
            self.text.append(text)

    def column_of(self, place: str) -> int:
        """`AB12` is the 28th column."""
        letters = place.rstrip("0123456789")
        if letters not in self.columns:
            number = 0
            for letter in letters.upper():
                if not "A" <= letter <= "Z":
                    raise _Unreadable
                number = number * 26 + ord(letter) - ord("A") + 1
            self.columns[letters] = number - 1
        return self.columns[letters]

    def value(self, text: str) -> _Raw | None:
        if self.has_formula and not self.has_value:
            return Doubt("", "no_result")
        if self.kind == "n":
            return self.number(text) if text else None
        if self.kind == "s":
            place = _whole(text) if text else -1
            if not 0 <= place < len(self.shared):
                raise _Unreadable
            return _text(self.shared[place])
        if self.kind == "b":
            return "VRAI" if text == "1" else "FAUX"
        if self.kind == "e":
            return Doubt(text[:MAX_NAME], "excel_error")
        if self.kind == "d":
            return _iso(text) or _text(text)
        return _text(text)

    def number(self, text: str) -> _Raw:
        try:
            value = Decimal(text)
            if not value.is_finite():
                raise InvalidOperation
            if len(value.as_tuple().digits) > _SIGNIFICANT:  # the rest is noise of the float
                value = Decimal(format(float(value), f".{_SIGNIFICANT}g"))
        except (InvalidOperation, ValueError, OverflowError):
            return Doubt(text[:MAX_NAME], "not_a_number")
        kind, unit = self.styles[self.style] if self.style < len(self.styles) else _PLAIN
        if kind == "plain":
            return value if unit is NO_UNIT or unit == NO_UNIT else (value, unit)
        if kind == "percent":
            return (value.scaleb(2), Unit("%"))
        return self.moment(value, text, is_time=kind == "time")

    def moment(self, days: Decimal, text: str, *, is_time: bool) -> _Raw:
        """A date is a number of days; 29 February 1900 never was, so the days before it are not
        read."""
        if is_time and days >= 0:
            minutes = round(days * 24 * 60)
            return f"{minutes // 60:02}:{minutes % 60:02}"
        if not 61 <= days < 2_958_466:
            return Doubt(text[:MAX_NAME], "not_a_date")
        moment = self.epoch + timedelta(days=int(days))
        return moment + timedelta(seconds=round((days % 1) * 86_400))


def _text(text: str) -> str | None:
    return text.strip() or None


# --- a CSV ---


def _csv(path: Path, budget: Budget) -> _Grid:
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1252")
        except UnicodeDecodeError:
            raise _Unreadable from None
    if "\0" in text:
        raise _Unreadable
    grid = _Grid("", 0)
    csv.field_size_limit(1_000_000)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text), strict=False)
    try:
        for row in reader:
            cells: dict[int, _Raw] = {
                place: value for place, cell in enumerate(row) if (value := _text(cell)) is not None
            }
            if not cells:
                continue
            budget.take(len(cells))
            grid.rows.append((reader.line_num, cells))
            if len(grid.rows) > MAX_ROWS + HEADER_ROWS + 1:
                raise TableRefused("too_large")
    except csv.Error:
        raise _Unreadable from None
    return grid


def _delimiter(text: str) -> str:
    """The one that cuts the most of the first lines in the same number of cells, several at
    least; a comma if none does."""
    lines = [line for line in text[:200_000].splitlines()[:HEADER_ROWS] if line.strip()][:20]
    best, score = ",", 0
    for delimiter in (";", "\t", ",", "|"):
        counts = Counter(len(row) for row in csv.reader(lines, delimiter=delimiter))
        width, times = max(counts.items(), key=lambda one: (one[1], one[0]), default=(1, 0))
        if width > 1 and times > score:
            best, score = delimiter, times
    return best


# --- the table of a grid ---


def _sheet(grid: _Grid, number: int) -> Sheet | None:
    """The table of a sheet; None when it holds none."""
    rows = grid.rows
    if not rows:
        return None
    start = _header(rows)
    titles = rows[start][1] if start is not None else {}
    data = rows if start is None else rows[start + 1 :]
    if not data:
        return None
    used = sorted({place for _, cells in data for place in cells} | titles.keys())
    if len(used) > MAX_COLUMNS or len(data) > MAX_ROWS:
        raise TableRefused("too_large")
    names = distinct([_title(titles.get(place)) or f"Colonne {_letters(place)}" for place in used])

    kept: list[tuple[int, dict[int, _Raw]]] = []
    aside: list[Aside] = []
    for line, cells in data:
        name = next((cells[place] for place in used if place in cells), None)
        if isinstance(name, str) and is_total_name(name):
            aside.append(Aside(number, line, None, name[:MAX_NAME], "total_row"))
        else:
            kept.append((line, cells))
    columns: list[Column] = []
    values: list[list[Cell]] = []
    for name, place in zip(names, used, strict=True):
        for column, cells_of in _column(name, [cells.get(place) for _, cells in kept]):
            columns.append(column)
            values.append(cells_of)
    if len(columns) > MAX_COLUMNS:
        raise TableRefused("too_large")
    columns = [
        Column(name, column.kind, column.unit)
        for name, column in zip(distinct([c.name for c in columns]), columns, strict=True)
    ]
    across: Iterable[tuple[Cell, ...]] = zip(*values, strict=True)
    table = Table(
        grid.name,
        tuple(columns),
        [
            Row(cells, (line_of(number, line),))
            for (line, _), cells in zip(kept, across, strict=True)
        ],
        tuple(aside),
    )
    lines = {line for line, _ in data}
    return Sheet(
        place=grid.place,
        table=table,
        above=start or 0,
        titled=start is not None,
        hidden_rows=len(lines & grid.hidden_rows),
        hidden_columns=tuple(
            name for name, place in zip(names, used, strict=True) if place in grid.hidden_columns
        ),
        hidden=grid.hidden,
        merged=grid.merged,
    )


def _header(rows: Sequence[tuple[int, dict[int, _Raw]]]) -> int | None:
    """Where the titles are: the first row that is wide enough, if it is made of titles. None: the
    table has none, and its first row is a row like the others."""
    first = rows[:HEADER_ROWS]
    width = max(len(cells) for _, cells in first)
    for place, (_, cells) in enumerate(first):
        if 10 * len(cells) >= 6 * width:
            return place if all(map(_is_title, cells.values())) else None
    return None


def _is_title(cell: _Raw) -> bool:
    if isinstance(cell, str):
        return _is_year(cell) or (number_of(cell) is None and _date_of(cell) is None)
    if isinstance(cell, Decimal):  # a year
        return _is_year(str(cell))
    return isinstance(cell, datetime)


def _is_year(text: str) -> bool:
    return re.fullmatch(r"(?:19|20|21)[0-9]{2}", text) is not None


def _title(cell: _Raw | None) -> str:
    if cell is None or isinstance(cell, (tuple, Doubt)):
        return ""
    return _one_line(written(cell).replace(" ", "") if isinstance(cell, Decimal) else written(cell))


def _one_line(text: str) -> str:
    shown = "".join(char if char.isprintable() else " " for char in text)
    return " ".join(shown.split())[:MAX_NAME].strip()


def _letters(place: int) -> str:
    letters, place = "", place + 1
    while place:
        place, rest = divmod(place - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


# --- the kind of a column ---

_CODE: Final = re.compile(r"0[0-9]+|[0-9]{16,}")  # a phone, a postcode, an account: no number
_SLASHED: Final = re.compile(
    r"([0-9]{1,2})([/.\-])([0-9]{1,2})\2([0-9]{2}|[0-9]{4})"
    r"(?: ([0-9]{1,2}):([0-9]{2})(?::[0-9]{2})?)?"
)
_ISO: Final = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})"
    r"(?:[T ]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.[0-9]+)?)?(?:Z|[+\-][0-9]{2}:?[0-9]{2})?)?"
)
_MONTHS: Final = {name: n + 1 for n, names in enumerate(MONTHS) for name in names.split()}
_NAMED: Final = re.compile(r"([0-9]{1,2})(?:er|st|nd|rd|th)? ([^\W\d_]+)\.?,? ([0-9]{4})")
_SCALES: Final = {"k": 3, "M": 6, "Md": 9, "dizaine": 1, "centaine": 2}
_DAY_FIRST, _MONTH_FIRST = 1, 2


@dataclass(frozen=True)
class _Slashed:
    """`03/04/2026`: its two readings."""

    text: str
    first: int
    second: int
    year: int | None  # None: `26`, whose century nobody says
    hour: int
    minute: int

    def read(self, *, day_first: bool) -> datetime | None:
        day, month = (self.first, self.second) if day_first else (self.second, self.first)
        return None if self.year is None else _day(self.year, month, day, self.hour, self.minute)


def _day(
    year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0
) -> datetime | None:
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def _iso(text: str) -> datetime | None:
    found = _ISO.fullmatch(text)
    return None if found is None else _day(*(int(part or 0) for part in found.groups()))


def _date_of(text: str) -> datetime | _Slashed | Doubt | None:
    """A date written in a cell; a `Doubt` when it is one that does not exist."""
    if len(text) > 30 or not text[:1].isdigit():
        return None
    if _ISO.fullmatch(text):
        return _iso(text) or Doubt(text, "not_a_date")
    if slashed := _SLASHED.fullmatch(text):
        first, _, second, year, hour, minute = slashed.groups()
        full = int(year) if len(year) == 4 else None
        return _Slashed(text, int(first), int(second), full, int(hour or 0), int(minute or 0))
    if (named := _NAMED.fullmatch(text)) and named[2].casefold() in _MONTHS:
        month = _MONTHS[named[2].casefold()]
        return _day(int(named[3]), month, int(named[1])) or Doubt(text, "not_a_date")
    return None


def is_date(text: str) -> bool:
    """Whether a whole text is a day that exists, whichever of its two readings is the right one."""
    found = _date_of(text)
    if isinstance(found, _Slashed):
        return found.year is not None and any(found.read(day_first=way) for way in (True, False))
    return isinstance(found, datetime)


def _column(name: str, raw: Sequence[_Raw | None]) -> Iterator[tuple[Column, list[Cell]]]:
    """A column with its kind, by fixed rules: numbers or dates when four filled cells out of five
    are; one column for each unit when it has several."""
    numbers: dict[str, Number | None] = {}
    dates: dict[str, Any] = {}
    counted = Counter[str]()
    for cell in raw:
        if isinstance(cell, str):
            if cell not in numbers:
                has_digit = any(char.isdigit() for char in cell)
                numbers[cell] = number_of(cell) if has_digit else None
                dates[cell] = _date_of(cell) if has_digit else None
            if _CODE.fullmatch(cell):
                counted["code"] += 1
            if dates[cell] is not None:
                counted["date"] += 1
            elif numbers[cell] is not None:
                counted["number"] += 1
            counted["filled"] += 1
        elif isinstance(cell, datetime):
            counted.update(("date", "filled"))
        elif isinstance(cell, (Decimal, tuple)):
            counted.update(("number", "filled"))
        elif isinstance(cell, Doubt):
            counted["doubt"] += 1
            if cell.why in ("not_a_number", "not_a_date"):
                counted.update(("filled", "number" if cell.why == "not_a_number" else "date"))
    filled = counted["filled"]
    if counted["code"] == 0 and 5 * counted["number"] >= 4 * filled and filled + counted["doubt"]:
        split = _numbers(name, raw, numbers)
        if split is not None:
            yield from split
            return
    elif filled and 5 * counted["date"] >= 4 * filled:
        yield Column(name, "date"), _dates(raw, dates)
        return
    yield Column(name, "text"), [_as_text(cell) for cell in raw]


def _as_text(cell: _Raw | None) -> Cell:
    if isinstance(cell, tuple):
        return written(cell[0], _label(cell[1]) or None)
    if isinstance(cell, Decimal):
        return written(cell).replace(" ", "")
    return written(cell) if isinstance(cell, datetime) else cell


def _dates(raw: Sequence[_Raw | None], dates: dict[str, Any]) -> list[Cell]:
    """The order of the day and the month is that of the column: another value proves it, and none
    proves the other one."""
    proved = 0
    for one in dates.values():
        if isinstance(one, _Slashed) and one.year is not None and one.first != one.second:
            proved |= _DAY_FIRST if one.first > 12 else 0
            proved |= _MONTH_FIRST if one.second > 12 else 0

    def of(cell: _Raw | None) -> Cell:
        if cell is None or isinstance(cell, (datetime, Doubt)):
            return cell
        if not isinstance(cell, str):
            shown = _as_text(cell)
            return Doubt(str(shown), "not_a_date")
        found = dates[cell]
        if not isinstance(found, _Slashed):
            return found if found is not None else Doubt(cell[:MAX_NAME], "not_a_date")
        readings = {found.read(day_first=True), found.read(day_first=False)} - {None}
        if found.year is not None and not readings:
            return Doubt(cell, "not_a_date")
        if len(readings) == 1:
            return readings.pop()
        if found.year is None or proved not in (_DAY_FIRST, _MONTH_FIRST):
            return Doubt(cell, "two_readings")
        return found.read(day_first=proved == _DAY_FIRST)

    return [of(cell) for cell in raw]


def _numbers(
    name: str, raw: Sequence[_Raw | None], numbers: dict[str, Number | None]
) -> list[tuple[Column, list[Cell]]] | None:
    """None: too many units, it is a text."""
    header = unit_of_header(name)
    measured: list[tuple[Cell, str | None]] = []
    labels: dict[str, None] = {}
    for cell in raw:
        value, label = _measure(cell, numbers, header)
        measured.append((value, label))
        if label is not None:
            labels.setdefault(label)
    if len(labels) > MAX_UNITS:
        return None
    if len(labels) <= 1:
        unit = next(iter(labels), _label(header) or None)
        return [(Column(name, "number", unit), [value for value, _ in measured])]

    def only(label: str) -> list[Cell]:
        return [
            Doubt(written(value), "no_unit")
            if own is None and isinstance(value, Decimal)
            else (value if own in (None, label) else None)
            for value, own in measured
        ]

    return [(Column(f"{name} ({label})", "number", label), only(label)) for label in sorted(labels)]


def _measure(
    cell: _Raw | None, numbers: dict[str, Number | None], header: Unit
) -> tuple[Cell, str | None]:
    """The value of a cell in the unit of its column, and this unit if the cell writes one."""
    if cell is None or isinstance(cell, Doubt):
        return cell, None
    if isinstance(cell, Decimal):
        return cell, None
    if isinstance(cell, datetime):
        return Doubt(written(cell), "not_a_number"), None
    if isinstance(cell, tuple):
        shown, (value, unit) = _as_text(cell), cell
    else:
        shown, number = cell, numbers[cell]
        if number is None:
            return Doubt(cell[:MAX_NAME], "not_a_number"), None
        if number.value is None:
            return Doubt(cell, "two_readings"), None
        value, unit = number.value, number.unit
    if unit == NO_UNIT:
        return value, None
    if unit.scale != header.scale:
        own, wanted = _SCALES.get(unit.scale or ""), _SCALES.get(header.scale or "")
        if unit.scale is None or own is None or (header.scale is not None and wanted is None):
            return Doubt(str(shown), "two_readings"), None  # « 12 € » under « k€ »
        value = value.scaleb(own - (wanted or 0))
    what = unit.what or header.what
    return value, _label(Unit(what, header.scale)) or None


_PERIODS: Final = {
    **{"day": "jours", "week": "semaines", "month": "mois", "quarter": "trimestres"},
    **{"year": "ans", "hour": "heures", "minute": "minutes"},
}


def _label(unit: Unit) -> str:
    what = _PERIODS.get(unit.what or "", unit.what or "")
    if what in CURRENCIES or not unit.scale or not what:
        return f"{unit.scale or ''}{what}"
    return f"{unit.scale} {what}"
