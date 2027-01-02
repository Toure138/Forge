"""The charts of a verified answer (spec 027, plan P1, P4 and P5), and of a direct one (spec 065).

`blocks_of` is pure: the text, the sources that it cites, and nothing else. It has neither the
person, the database, the network nor a model, so a block reveals nothing that the answer does not
(FR-27, FR-29). For each table:

- the rows of a total are left out: neither drawn nor checked;
- a column of numbers is drawn only if each of its numbers is in a source cited for it, by its cell,
  else by its row, else by its header (FR-6). One is missing: the whole column is refused (FR-7);
- the columns of the same unit share a chart; a column without unit has its own (FR-11).

When in doubt, nothing is drawn. Blocks are neither kept nor logged, and a failure costs only them:
the answer is already paid for.
"""

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final, Literal

from app.agents.rag.numbers import (
    MONTHS,
    NO_UNIT,
    Number,
    Numbers,
    Unit,
    completed,
    is_among,
    number_of,
    numbers_in,
    unit_given,
    unit_of_header,
)
from app.agents.rag.tables import Cell, Table, read_tables
from app.schemas.answer_blocks import (
    MAX_BLOCKS,
    MAX_COLUMNS,
    MAX_INDICATORS,
    MAX_ROWS,
    MAX_SERIES,
    AnswerBlock,
    Chart,
    ChartCell,
    ChartColumn,
    ChartDay,
    View,
)
from app.schemas.search import Citation

logger = logging.getLogger("forge.agents")

MAX_NAME_LENGTH: Final = 200
MAX_ANSWER_LENGTH: Final = 100_000  # the interface reads no table beyond
MAX_PASSAGES_LENGTH: Final = 1_000_000

_TOTALS: Final = frozenset(
    (
        *("total", "totaux", "total général", "total ht", "total ttc", "sous-total", "somme"),
        *("moyenne", "ensemble", "tous", "grand total", "subtotal", "sum", "average", "mean"),
        *("overall", "all"),
    )
)
# « Total des trois postes », and not « Total Énergies », which is a name.
_TOTAL_OF: Final = re.compile(
    r"(?:total|sous-total|somme|moyenne|sum|average)(?: général)? (?:des?|du|d['\u2019]|of)\b"
)
# What a name may hold beside its words: its form and its sources.
_AROUND: Final = re.compile(r"\[[0-9]{1,3}\]|[*_~`:]")
_MONTH: Final = re.compile(rf"\b(?:{'|'.join(' '.join(MONTHS).split())})\b", re.IGNORECASE)
_YEAR: Final = re.compile(r"(?:19|20)[0-9]{2}")


def blocks_of(
    text: str,
    citations: Sequence[Citation],
    outcome: str,
    truncated: bool,
    calculated: Mapping[int, bool] | None = None,
    web: Mapping[int, str] | None = None,
) -> list[AnswerBlock]:
    """The blocks of a verified answer, in the order of its tables. `truncated`: rows of the last
    one may be missing. `calculated`: the calculations of Forge that the text cites, by their
    number, and whether the tables take the right numbers from them (spec 035, FR-12). `web`: the
    extracts of the pages that it cites (spec 037), or of what a service gave (spec 044)."""
    if outcome != "answered" or "|" not in text or len(text) > MAX_ANSWER_LENGTH:
        return []
    try:
        passages = {citation.n: citation.text for citation in citations} | dict(web or {})
        return _blocks(text, passages, truncated, calculated or {})
    except Exception as error:
        logger.warning("answer_blocks_not_made exception=%s", type(error).__name__)
        return []


def direct_blocks(text: str, asked: str, truncated: bool) -> list[AnswerBlock]:
    """Those of a direct answer (spec 065, FR-3): it has no source, so each block says whether its
    numbers are all in `asked`, what the person wrote until then, or only in the answer."""
    if "|" not in text or len(text) > MAX_ANSWER_LENGTH:
        return []
    try:
        tables = read_tables(text)
        if truncated:
            tables = tables[:-1]
        drafts = [_Draft(table) for table in tables if table.is_whole][:MAX_BLOCKS]
        sizes = {value.size for one in drafts for column in one.columns for value in column.values}
        # « janvier 120000 » is a month and its number here, not a date.
        said = numbers_in(_MONTH.sub(" : ", asked[-MAX_PASSAGES_LENGTH:]), sizes)
        return [block for draft in drafts if (block := draft.direct_block(said)) is not None]
    except Exception as error:
        logger.warning("answer_blocks_not_made exception=%s", type(error).__name__)
        return []


def _blocks(
    text: str, passages: Mapping[int, str], truncated: bool, calculated: Mapping[int, bool]
) -> list[AnswerBlock]:
    tables = read_tables(text, passages.keys() | calculated)
    if truncated:
        tables = tables[:-1]
    drafts = [_Draft(table) for table in tables if table.is_whole][:MAX_BLOCKS]

    # Each passage is read once, and only if a number is looked for in it.
    wanted: dict[int, set[Decimal]] = {}
    for draft in drafts:
        for column in draft.columns:
            for value in column.values:
                for n in value.sources:
                    if n in passages:
                        wanted.setdefault(n, set()).add(value.size)
    if sum(len(passages[n]) for n in wanted) > MAX_PASSAGES_LENGTH:
        return []
    found = {n: numbers_in(passages[n], sizes) for n, sizes in wanted.items()}
    return [block for draft in drafts if (block := draft.block(found, calculated)) is not None]


@dataclass(frozen=True)
class _Value:
    row: int
    text: str
    number: Number | None  # with the unit of its header; None: this unit is doubtful
    sources: tuple[int, ...]

    @property
    def size(self) -> Decimal:
        return abs(self.number.value) if self.number and self.number.value is not None else _ZERO

    def found_in(
        self, passages: Mapping[int, Numbers], calculated: Mapping[int, bool]
    ) -> list[int]:
        if self.number is None:
            return []
        number = self.number
        return [
            n
            for n in self.sources
            if calculated.get(n) or (n in passages and is_among(number, passages[n]))
        ]


_ZERO: Final = Decimal(0)


@dataclass(frozen=True)
class _Column:
    place: int
    values: list[_Value]
    unit: Unit | None  # None: not the same everywhere

    @property
    def makes_a_chart(self) -> bool:
        return self.unit is not None and len(self.values) > 1


class _Draft:
    """One table: what could be drawn, before looking for its numbers in the sources."""

    def __init__(self, table: Table) -> None:
        self._table = table
        self._left_out = [i for i, row in enumerate(table.rows) if is_total(row)]
        out = set(self._left_out)
        self._rows = [row for row in range(len(table.rows)) if row not in out]
        width = len(table.header)
        is_large = width > MAX_COLUMNS or len(self._rows) > MAX_ROWS
        # Of a large table, only whether it holds numbers matters: its first cells tell it.
        read = self._rows[:MAX_ROWS]
        columns = [
            column
            for place in range(1, min(width, MAX_COLUMNS))
            if (column := self._column(place, read)) is not None
            and (column.makes_a_chart or self._makes_indicators)
        ]
        self.too_large = bool(columns) and (is_large or self._has_long_name(columns))
        self.columns = [] if self.too_large else _without_totals(columns)

    @property
    def _makes_indicators(self) -> bool:
        return len(self._table.header) == 2 and len(self._rows) <= MAX_INDICATORS

    def _has_long_name(self, columns: Sequence[_Column]) -> bool:
        table = self._table
        names = [table.header[0], *(table.header[column.place] for column in columns)]
        names += [table.cell(row, 0) for row in self._rows]
        return any(len(_shown(name)) > MAX_NAME_LENGTH for name in names)

    def _column(self, place: int, rows: Sequence[int]) -> _Column | None:
        """A column of numbers, more than of missing ones; None if it is something else."""
        table = self._table
        numbers: list[tuple[int, str, Number]] = []
        for row in rows:
            cell = table.cell(row, place)
            number = number_of(cell.text) if cell.text else None
            if cell.text and number is not None:
                numbers.append((row, cell.text, number))
            elif _may_hold_a_number(cell):
                return None
        if 2 * len(numbers) <= len(rows):
            return None
        header = unit_of_header(_shown(table.header[place]))
        if header == NO_UNIT and all(
            number.unit == NO_UNIT and _YEAR.fullmatch(text) for _, text, number in numbers
        ):
            return None  # dates
        values = [
            _Value(
                row, text, _with_unit(number, header, table.cell(row, 0)), self._sources(row, place)
            )
            for row, text, number in numbers
        ]
        units = {value.number.unit if value.number else None for value in values}
        return _Column(place, values, units.pop() if len(units) == 1 else None)

    def _sources(self, row: int, place: int) -> tuple[int, ...]:
        """FR-6: those of the cell, else of its row, else of its header."""
        cell = self._table.cell(row, place)
        of_row = dict.fromkeys(n for other in self._table.rows[row] for n in other.sources)
        return cell.sources or tuple(of_row) or self._table.header[place].sources

    def block(
        self, passages: Mapping[int, Numbers], calculated: Mapping[int, bool]
    ) -> AnswerBlock | None:
        """None if there is nothing to draw, nor to say."""
        not_found: list[int] = []
        columns: list[tuple[_Column, list[int]]] = []
        for column in self.columns:
            sources = [value.found_in(passages, calculated) for value in column.values]
            if all(sources):
                columns.append((column, sorted({n for found in sources for n in found})))
            else:
                not_found.append(column.place)
        return self._made(columns, not_found, "sources")

    def direct_block(self, said: Numbers) -> AnswerBlock | None:
        columns = [
            (column, list[int]())
            for column in self.columns
            if all(value.number and value.number.value is not None for value in column.values)
        ]
        are_said = all(
            value.number is not None and is_among(value.number, said)
            for column, _ in columns
            for value in column.values
        )
        return self._made(columns, [], "message" if are_said else "answer")

    def _made(
        self,
        columns: list[tuple[_Column, list[int]]],
        not_found: list[int],
        origin: Literal["sources", "message", "answer"],
    ) -> AnswerBlock | None:
        groups: list[list[tuple[_Column, list[int]]]] = []
        by_unit: dict[Unit, list[tuple[_Column, list[int]]]] = {}
        for column, found in columns:
            if column.unit is None or column.unit == NO_UNIT:
                groups.append([(column, found)])
            elif column.unit in by_unit:
                by_unit[column.unit].append((column, found))
            else:
                by_unit[column.unit] = [(column, found)]
                groups.append(by_unit[column.unit])
        drawn = [group for group in groups if len(group) <= MAX_SERIES]
        too_large = self.too_large or len(drawn) < len(groups)
        if not drawn and not not_found and not too_large:
            return None

        days = self._days() if any(group[0][0].makes_a_chart for group in drawn) else None
        line = self._table.line
        return AnswerBlock(
            id=f"table-{line}",
            state="ready" if drawn else "impossible",
            origin=origin,
            line=line,
            rows=len(self._table.rows),
            columns=len(self._table.header),
            charts=[
                Chart(
                    views=self._views(group[0][0], days),
                    columns=[self._chart_column(column, found) for column, found in group],
                )
                for group in drawn
            ],
            days=days,
            left_out=self._left_out if drawn else [],
            not_found=not_found,
            too_large=too_large,
        )

    def _views(self, column: _Column, days: list[ChartDay] | None) -> list[View]:
        views: list[View] = []
        if column.makes_a_chart:
            views += ["bars"] if days is None else ["curve", "bars"]
        if self._makes_indicators:
            views.append("indicators")
        return views

    def _chart_column(self, column: _Column, sources: list[int]) -> ChartColumn:
        values = {value.row: value for value in column.values}
        cells = []
        for row in self._rows:
            value = values.get(row)
            number = value.number.value if value and value.number else None
            if value is None or number is None:
                cells.append(ChartCell(row=row, text=None, value=None))
            else:
                cells.append(ChartCell(row=row, text=value.text, value=f"{number:f}"))
        return ChartColumn(column=column.place, sources=sources, cells=cells)

    def _days(self) -> list[ChartDay] | None:
        """The dates of the first column, if each row has its own, all written alike."""
        texts = [self._table.cell(row, 0).text or "" for row in self._rows]
        for read in _DATES:
            days = [day for text in texts if (day := read(_plain(text))) is not None]
            if len(days) == len(texts) == len(set(days)):
                if read is _month_alone and days != sorted(days):
                    return None
                rows = zip(self._rows, texts, days, strict=True)
                return [ChartDay(row=row, text=text, day=day) for row, text, day in rows]
        return None


def _without_totals(columns: list[_Column]) -> list[_Column]:
    """Without a grand total that is written again on each row, beside the parts it adds up."""
    read = [[v.number.value if v.number else None for v in column.values] for column in columns]
    sums = {sum(one) for one in read if len(one) > 1 and None not in one}  # type: ignore[arg-type]
    return [
        column
        for column, values in zip(columns, read, strict=True)
        if not (len(values) > 1 and len(set(values)) == 1 and values[0] and values[0] in sums)
    ]


def _shown(cell: Cell) -> str:
    return cell.written if cell.text is None else cell.text


def _plain(text: str) -> str:
    return " ".join(text.lower().split())


def is_total(row: Sequence[Cell]) -> bool:
    return is_total_name(row[0].written if row else "")


def is_total_name(name: str) -> bool:
    if len(name) > MAX_NAME_LENGTH:
        return False
    words = _plain(_AROUND.sub("", name))
    return words in _TOTALS or _TOTAL_OF.match(words) is not None


def _may_hold_a_number(cell: Cell) -> bool:
    """« ½ » too, and a coded character: it is not an absent value."""
    text = _shown(cell)
    return any(char.isnumeric() for char in text) or (cell.text is None and "&" in text)


def _with_unit(number: Number, header: Unit, name: Cell) -> Number | None:
    if number.unit.what is not None:
        return Number(number.value, completed(number.unit, header))
    given = unit_given(header, unit_of_header(_shown(name)))
    return None if given is None else Number(number.value, completed(number.unit, given))


_MONTHS: Final = {name: n for n, names in enumerate(MONTHS, 1) for name in names.split()}


def _date_of(pattern: str) -> Callable[[str], date | None]:
    form = re.compile(pattern)

    def read(text: str) -> date | None:
        found = form.fullmatch(text)
        if found is None:
            return None
        parts = {name: int(part) for name, part in found.groupdict().items()}
        return _day(parts["year"], parts.get("month", 1), parts.get("day", 1))

    return read


def _day(year: int, month: int, day: int = 1) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _month_and_year(text: str) -> date | None:
    name, _, year = text.partition(" ")
    month = _MONTHS.get(name.removesuffix("."))
    return _day(int(year), month) if month and _YEAR.fullmatch(year) else None


def _month_alone(text: str) -> date | None:
    month = _MONTHS.get(text.removesuffix("."))
    return _day(2001, month) if month else None  # any year: only the distances count


_DATES: Final = (
    _date_of(r"(?P<year>[0-9]{4})-(?P<month>[0-9]{2})-(?P<day>[0-9]{2})"),
    _date_of(r"(?P<day>[0-9]{2})/(?P<month>[0-9]{2})/(?P<year>[0-9]{4})"),
    _date_of(r"(?P<year>(?:19|20)[0-9]{2})"),
    _date_of(r"(?P<year>[0-9]{4})-(?P<month>[0-9]{2})"),
    _date_of(r"(?P<month>[0-9]{2})/(?P<year>[0-9]{4})"),
    _month_and_year,
    _month_alone,
)
