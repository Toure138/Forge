"""The values of a table, exact, and how they are shown (spec 035, plan P3 and P5; FR-2, FR-7).

A number is a `Decimal`, never a float. What Forge could not read without guessing is a `Doubt`,
which no operation uses. A number that comes from a division is rounded once, when the calculation
is over; its column says to how many decimals.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Context, Decimal
from typing import Final, Literal

from app.agents.rag.numbers import CURRENCIES

ColumnKind = Literal["number", "date", "text"]
# Why a value, or a row, does not count: closed words.
Reason = Literal[
    "two_readings",  # `1,234`, `03/04/2026` with nothing to tell
    "not_a_number",
    "not_a_date",
    "no_unit",  # among several units
    "no_result",  # a formula whose result was not saved
    "excel_error",
    "total_row",  # of the source: it would count twice
    "not_computable",  # a division by zero, or a value that came from one
]

MAX_TABLES: Final = 5
MAX_ROWS: Final = 50_000
MAX_COLUMNS: Final = 100
MAX_CELLS: Final = 3_000_000  # filled, for a whole calculation: it stays under 1 GB

EXACT: Final = Context(prec=50, rounding=ROUND_HALF_UP)
MONEY_DECIMALS: Final = 2  # of a rounded amount or percentage
OTHER_DECIMALS: Final = 4
_ROUNDED: Final = ("%", *sorted(CURRENCIES))


@dataclass(frozen=True, slots=True)
class Doubt:
    written: str
    why: Reason


Cell = Decimal | datetime | str | Doubt | None


@dataclass(frozen=True)
class Column:
    """`unit`: `€`, `k€`, `%`, `kg`… `rounded`: to how many decimals its numbers are rounded at the
    end, when they come from a division."""

    name: str  # untrusted
    kind: ColumnKind
    unit: str | None = None
    rounded: int | None = None


@dataclass(frozen=True, slots=True)
class Row:
    """`lines`: the rows of the source tables that it comes from (`line_of`)."""

    cells: tuple[Cell, ...]
    lines: tuple[int, ...]


@dataclass(frozen=True)
class Aside:
    """A row that did not count, and why. `line`: in its source table, as the file numbers it."""

    table: int
    line: int
    column: str | None
    written: str
    why: Reason


@dataclass(frozen=True)
class Table:
    name: str  # untrusted
    columns: tuple[Column, ...]
    rows: list[Row] = field(repr=False)
    aside: tuple[Aside, ...] = ()

    def values(self, place: int) -> Iterator[Cell]:
        return (row.cells[place] for row in self.rows)


_LINE_BITS: Final = 32


def line_of(table: int, line: int) -> int:
    """One number for a row of a source table: a total may come from 50,000 of them."""
    return table << _LINE_BITS | line


def table_and_line(number: int) -> tuple[int, int]:
    return number >> _LINE_BITS, number & ((1 << _LINE_BITS) - 1)


def decimals_of(unit: str | None) -> int:
    return MONEY_DECIMALS if unit is not None and unit.endswith(_ROUNDED) else OTHER_DECIMALS


def rounded(value: Decimal, decimals: int) -> Decimal:
    """To the nearest, a half away from zero."""
    return value.quantize(Decimal(1).scaleb(-decimals), context=EXACT)


def key_of(cell: Cell) -> str | Decimal | datetime | None:
    """What makes two values the same: case and blanks do not count, nor do the zeros at the end of
    a number."""
    return " ".join(cell.split()).casefold() if isinstance(cell, str) else _plain(cell)


def _plain(cell: Decimal | datetime | Doubt | None) -> Decimal | datetime | None:
    return None if isinstance(cell, Doubt) else cell


# The code of a currency is one of ours: people write it, and read it, in another way.
SHOWN_UNITS: Final = {"XOF": "FCFA"}


def written(cell: Cell, unit: str | None = None, *, space: str = " ") -> str:
    """A value as a person reads it in French: « 1 234,50 € », « 03/04/2026 »."""
    if cell is None:
        return ""
    if isinstance(cell, str):
        return cell
    if isinstance(cell, Doubt):
        return "non calculable" if cell.why == "not_computable" else cell.written
    if isinstance(cell, datetime):
        is_day = (cell.hour, cell.minute, cell.second) == (0, 0, 0)
        return cell.strftime("%d/%m/%Y" if is_day else "%d/%m/%Y %H:%M")
    text = plain_digits(cell)
    if decimals_of(unit) == MONEY_DECIMALS and unit != "%":
        whole, _, rest = text.partition(".")
        text = f"{whole}.{rest.ljust(MONEY_DECIMALS, '0')}" if rest or cell % 1 else text
    whole, _, rest = text.partition(".")
    sign, whole = ("-", whole[1:]) if whole.startswith("-") else ("", whole)
    grouped = f"{int(whole):,}".replace(",", space)
    number = f"{sign}{grouped},{rest}" if rest else f"{sign}{grouped}"
    return number if unit is None else f"{number}{space}{SHOWN_UNITS.get(unit, unit)}"


def plain_digits(value: Decimal) -> str:
    """`1234.5`: no exponent, and no zero that says nothing."""
    text = f"{value:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def distinct(names: Sequence[str]) -> list[str]:
    """`names`, each one once: « Montant », « Montant (2) »."""
    seen: set[str] = set()
    found = []
    for name in names:
        shown, n = name, 2
        while key_of(shown) in seen:
            shown, n = f"{name} ({n})", n + 1
        seen.add(str(key_of(shown)))
        found.append(shown)
    return found
