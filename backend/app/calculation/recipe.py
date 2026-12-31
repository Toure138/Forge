"""A recipe: 1 to 15 operations of a closed list, proposed by a model, checked before anything is
calculated (spec 035, plan P4; FR-5, FR-6, FR-7).

`Recipe` is what the model writes and what is kept: names, never a formula nor code. `check` follows
it one operation after the other on the real columns, and gives the steps that `engine` runs, or
what is wrong, in words of a closed list: the whole recipe is then refused.

A column is designated by its name, whatever the case and the blanks. Two units never meet in an
addition; a number without unit agrees with any.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.rag.numbers import number_of
from app.calculation.values import (
    MAX_COLUMNS,
    Column,
    ColumnKind,
    decimals_of,
    distinct,
    key_of,
)

MAX_OPERATIONS: Final = 15
MAX_LISTED: Final = 20  # conditions, measures, columns to sort by or to match
MAX_VALUES: Final = 50
MAX_NEW_NAME: Final = 60
MAX_FIRST: Final = 50_000

OperationName = Literal[
    "filter", "select", "sort", "join", "group", "add_column", "compare", "dedupe"
]
OPERATIONS: Final[tuple[OperationName, ...]] = (
    *("filter", "select", "sort", "join"),
    *("group", "add_column", "compare", "dedupe"),
)
Test = Literal[
    "equal",
    "not_equal",
    "greater",
    "at_least",
    "less",
    "at_most",
    "contains",
    "starts_with",
    "empty",
    "not_empty",
    "month",
    "year",
]
Keep = Literal["matched", "all_left", "unmatched"]
Measured = Literal["count", "sum", "average", "min", "max"]
Arithmetic = Literal["add", "subtract", "multiply", "divide", "days_between", "month", "year"]
RecipeProblem = Literal[
    "unreadable",
    "no_operation",
    "too_many_operations",
    "unknown_operation",
    "unknown_table",
    "unknown_column",
    "wrong_kind",
    "different_units",
    "missing_setting",
    "wrong_value",
    "wrong_name",
    "too_many_columns",
]
_ORDERED: Final = ("greater", "at_least", "less", "at_most")


class _Flat(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class Condition(_Flat):
    """A row is kept when every condition is true."""

    column: str
    test: str = Field(
        description="equal, not_equal, greater, at_least, less, at_most, contains, starts_with, "
        "empty, not_empty; month (1 to 12) and year, for dates only."
    )
    values: tuple[str, ...] = Field(
        default=(),
        description="One value, or several for equal and not_equal; a number like 1234.5, a date "
        "like 2026-03-31; nothing for empty and not_empty.",
    )


class Chosen(_Flat):
    column: str
    name: str | None = Field(default=None, description="Its new name, to rename it.")


class Order(_Flat):
    column: str
    descending: bool = False


class Pair(_Flat):
    """The two columns that must hold the same value."""

    left: str = Field(description="Of the table.")
    right: str = Field(description="Of with_table.")


class Measure(_Flat):
    measure: str = Field(description="count, sum, average, min or max.")
    column: str | None = Field(
        default=None, description="Of numbers; for min and max, of dates too; none to count rows."
    )
    name: str = Field(description="The name of the new column.")


class Operation(_Flat):
    """One operation. Fill only the settings of its kind."""

    op: str = Field(description="filter, select, sort, join, group, add_column, compare or dedupe.")
    table: str | None = Field(
        default=None,
        description="What it works on: a table given (T1, T2…) or the result of an earlier "
        "operation (R1, R2…). Empty: the result just before, or T1 for the first operation.",
    )
    conditions: tuple[Condition, ...] = Field(default=(), description="filter only, required.")
    columns: tuple[Chosen, ...] = Field(
        default=(),
        description="select: the columns to keep, in order. dedupe: those that make two rows the "
        "same.",
    )
    order: tuple[Order, ...] = Field(default=(), description="sort only, required.")
    first: int | None = Field(default=None, description="sort only: keep this many first rows.")
    with_table: str | None = Field(default=None, description="join only, required: T2, R1…")
    pairs: tuple[Pair, ...] = Field(default=(), description="join only, required.")
    keep: str | None = Field(
        default=None,
        description="join only: matched keeps the rows with a match; all_left keeps every row of "
        "the table, with blanks when there is none; unmatched keeps only the rows without one.",
    )
    by: tuple[str, ...] = Field(
        default=(), description="group only: one row for each value; empty: one total row."
    )
    measures: tuple[Measure, ...] = Field(default=(), description="group only, required.")
    column: str | None = Field(default=None, description="add_column and compare: the first one.")
    calculation: str | None = Field(
        default=None,
        description="add_column only: add, subtract, multiply, divide (column by other_column or "
        "by number), days_between (column minus other_column, both dates), month or year (of a "
        "date).",
    )
    other_column: str | None = Field(
        default=None, description="add_column, or compare: the reference."
    )
    number: str | None = Field(
        default=None, description="add_column only: instead of other_column, like 1234.5."
    )
    empty_as_zero: bool = Field(
        default=False, description="add_column and compare: an empty number counts as 0."
    )
    name: str | None = Field(
        default=None,
        description="add_column and compare, required: the name of the new column. compare gives "
        "two: the difference, and the same name followed by (%).",
    )


class Recipe(_Flat):
    """The operations, in order. The last one gives the result."""

    title: str = Field(description="What it calculates, in a few words, 80 characters at most.")
    operations: tuple[Operation, ...]


@dataclass(frozen=True)
class Problem:
    """`operation`: its position, from 0; None: the whole recipe."""

    kind: RecipeProblem
    operation: int | None = None


class RecipeRefused(Exception):
    def __init__(self, problem: Problem) -> None:
        super().__init__(problem.kind)
        self.problem = problem


# --- the steps, as they run: columns by position, values by kind ---

Value = str | Decimal | datetime | int


@dataclass(frozen=True)
class FilterStep:
    conditions: tuple[tuple[int, Test, tuple[Value, ...]], ...]


@dataclass(frozen=True)
class SelectStep:
    places: tuple[int, ...]


@dataclass(frozen=True)
class SortStep:
    order: tuple[tuple[int, bool], ...]
    first: int | None


@dataclass(frozen=True)
class JoinStep:
    """`other`: the result it is matched with. `right`: the columns taken from it. `as_text`: for
    each pair, whether a number is matched with a text."""

    other: int
    pairs: tuple[tuple[int, int], ...]
    as_text: tuple[bool, ...]
    keep: Keep
    right: tuple[int, ...]


@dataclass(frozen=True)
class GroupStep:
    by: tuple[int, ...]
    measures: tuple[tuple[Measured, int | None], ...]


@dataclass(frozen=True)
class AddStep:
    """`scale`: the power of ten of the result, when a percentage multiplies or divides."""

    calculation: Arithmetic
    column: int
    other: int | Decimal | None
    empty_as_zero: bool
    scale: int = 0


@dataclass(frozen=True)
class CompareStep:
    column: int
    reference: int
    empty_as_zero: bool


@dataclass(frozen=True)
class DedupeStep:
    places: tuple[int, ...]


Work = (
    FilterStep | SelectStep | SortStep | JoinStep | GroupStep | AddStep | CompareStep | DedupeStep
)


@dataclass(frozen=True)
class Step:
    """`source`: what it works on, by position: the tables given, then the results. `columns`:
    those that it gives."""

    source: int
    work: Work
    columns: tuple[Column, ...]


def check(recipe: Recipe, tables: Sequence[Sequence[Column]]) -> list[Step]:
    """The steps of `recipe` on tables with these columns; `RecipeRefused` for the first thing that
    is wrong."""
    operations = recipe.operations
    if not operations:
        raise RecipeRefused(Problem("no_operation"))
    if len(operations) > MAX_OPERATIONS:
        raise RecipeRefused(Problem("too_many_operations"))
    known: list[tuple[Column, ...]] = [tuple(columns) for columns in tables]
    steps: list[Step] = []
    for place, operation in enumerate(operations):
        try:
            step = _step(operation, known, len(tables))
        except _Wrong as wrong:
            raise RecipeRefused(Problem(wrong.kind, place)) from None
        steps.append(step)
        known.append(step.columns)
    return steps


class _Wrong(Exception):
    def __init__(self, kind: RecipeProblem) -> None:
        super().__init__(kind)
        self.kind: RecipeProblem = kind


def _step(operation: Operation, known: Sequence[tuple[Column, ...]], tables: int) -> Step:
    if operation.op not in _CHECKS:
        raise _Wrong("unknown_operation")
    default = len(known) - 1 if len(known) > tables else 0
    source = default if not operation.table else _table(operation.table, len(known), tables)
    work, columns = _CHECKS[operation.op](operation, known[source], known, tables)
    if len(columns) > MAX_COLUMNS:
        raise _Wrong("too_many_columns")
    return Step(source, work, tuple(columns))


def _table(name: str, known: int, tables: int) -> int:
    found = re.fullmatch(r"([TR])([1-9][0-9]?)", name.strip().upper())
    if found is None:
        raise _Wrong("unknown_table")
    number = int(found[2]) - 1
    place = number if found[1] == "T" else tables + number
    if (found[1] == "T" and number >= tables) or place >= known:
        raise _Wrong("unknown_table")
    return place


def _place(columns: Sequence[Column], name: str | None) -> int:
    if not name:
        raise _Wrong("missing_setting")
    wanted = key_of(name)
    for place, column in enumerate(columns):
        if key_of(column.name) == wanted:
            return place
    raise _Wrong("unknown_column")


def _listed[T](given: Sequence[T], most: int = MAX_LISTED) -> Sequence[T]:
    if not given:
        raise _Wrong("missing_setting")
    if len(given) > most:
        raise _Wrong("wrong_value")
    return given


_NAME: Final = re.compile(r"[\w .,:%/()°€$£&'\u2019\-]+")


def _new_name(name: str | None, columns: Sequence[Column]) -> str:
    """A plain name that no other column has."""
    if not name or not name.strip():
        raise _Wrong("missing_setting")
    shown = " ".join(name.split())
    if len(shown) > MAX_NEW_NAME or _NAME.fullmatch(shown) is None:
        raise _Wrong("wrong_name")
    if key_of(shown) in {key_of(column.name) for column in columns}:
        raise _Wrong("wrong_name")
    return shown


def _of_kind(columns: Sequence[Column], place: int, *kinds: ColumnKind) -> int:
    if columns[place].kind not in kinds:
        raise _Wrong("wrong_kind")
    return place


def _number(text: str) -> Decimal:
    """`1234.5`, or as a person writes it, when it has one reading."""
    text = text.strip()
    if re.fullmatch(r"-?[0-9]{1,15}(?:\.[0-9]{1,15})?", text):
        return Decimal(text)
    found = number_of(text)
    if found is None or found.value is None:
        raise _Wrong("wrong_value")
    return found.value


def _day(text: str) -> datetime:
    try:
        return datetime.strptime(text.strip()[:10], "%Y-%m-%d")
    except ValueError:
        raise _Wrong("wrong_value") from None


# --- one check for each operation ---

_Known = Sequence[tuple[Column, ...]]
_Checked = tuple[Work, Sequence[Column]]


def _filter(op: Operation, columns: Sequence[Column], _: _Known, __: int) -> _Checked:
    conditions = []
    for condition in _listed(op.conditions):
        place = _place(columns, condition.column)
        test, kind = condition.test, columns[place].kind
        values = [value for value in condition.values if value.strip()]
        found: list[Value]
        if test in ("empty", "not_empty"):
            found = []
        elif not values:
            raise _Wrong("missing_setting")
        elif len(values) > (MAX_VALUES if test in ("equal", "not_equal") else 1):
            raise _Wrong("wrong_value")
        elif test in ("month", "year"):
            _of_kind(columns, place, "date")
            found = [_whole(values[0], 1, 12) if test == "month" else _whole(values[0], 1, 9999)]
        elif test in ("contains", "starts_with"):
            _of_kind(columns, place, "text")
            found = [_as_said(values[0])]
        elif test in ("equal", "not_equal", *_ORDERED):
            if test in _ORDERED:
                _of_kind(columns, place, "number", "date")
            if kind == "number":
                found = [_number(value) for value in values]
            elif kind == "date":
                found = [_day(value) for value in values]
            else:
                found = [_as_said(value) for value in values]
        else:
            raise _Wrong("wrong_value")
        conditions.append((place, test, tuple(found)))
    return FilterStep(tuple(conditions)), columns  # type: ignore[arg-type]  # tests known above


def _as_said(text: str) -> str:
    """As the person or the file wrote it: `engine` compares it without its case (spec 050)."""
    return " ".join(text.split())


def _whole(text: str, least: int, most: int) -> int:
    text = text.strip()
    if not text.isascii() or not text.isdigit() or not least <= int(text[:9]) <= most:
        raise _Wrong("wrong_value")
    return int(text)


def _select(op: Operation, columns: Sequence[Column], _: _Known, __: int) -> _Checked:
    places: list[int] = []
    kept: list[Column] = []
    for chosen in _listed(op.columns, MAX_COLUMNS):
        place = _place(columns, chosen.column)
        column = columns[place]
        if chosen.name and key_of(chosen.name) != key_of(column.name):
            column = replace(column, name=_new_name(chosen.name, kept))
        elif key_of(column.name) in {key_of(one.name) for one in kept}:
            raise _Wrong("wrong_name")
        places.append(place)
        kept.append(column)
    return SelectStep(tuple(places)), kept


def _sort(op: Operation, columns: Sequence[Column], _: _Known, __: int) -> _Checked:
    order = tuple((_place(columns, one.column), one.descending) for one in _listed(op.order))
    if op.first is not None and not 1 <= op.first <= MAX_FIRST:
        raise _Wrong("wrong_value")
    return SortStep(order, op.first), columns


_KEEPS: Final[dict[str, Keep]] = {
    "matched": "matched",
    "all_left": "all_left",
    "unmatched": "unmatched",
}


def _join(op: Operation, columns: Sequence[Column], known: _Known, tables: int) -> _Checked:
    if not op.with_table:
        raise _Wrong("missing_setting")
    other = _table(op.with_table, len(known), tables)
    theirs = known[other]
    keep = _KEEPS.get(op.keep or "matched")
    if keep is None:
        raise _Wrong("wrong_value")
    pairs, as_text = [], []
    for pair in _listed(op.pairs):
        left, right = _place(columns, pair.left), _place(theirs, pair.right)
        one, two = columns[left], theirs[right]
        if one.kind != two.kind and "date" in (one.kind, two.kind):
            raise _Wrong("wrong_kind")
        if one.kind == two.kind == "number":
            _same_unit(one, two)
        pairs.append((left, right))
        as_text.append(one.kind != two.kind)
    if keep == "unmatched":
        return JoinStep(other, tuple(pairs), tuple(as_text), keep, ()), columns
    matched = {right for _, right in pairs}
    taken = tuple(place for place in range(len(theirs)) if place not in matched)
    names = distinct([*(c.name for c in columns), *(theirs[place].name for place in taken)])
    added = [
        replace(theirs[place], name=name)
        for place, name in zip(taken, names[len(columns) :], strict=True)
    ]
    return JoinStep(other, tuple(pairs), tuple(as_text), keep, taken), [*columns, *added]


def _group(op: Operation, columns: Sequence[Column], _: _Known, __: int) -> _Checked:
    if len(op.by) > MAX_LISTED:
        raise _Wrong("wrong_value")
    by = tuple(dict.fromkeys(_place(columns, name) for name in op.by))
    given = [columns[place] for place in by]
    measures: list[tuple[Measured, int | None]] = []
    for measure in _listed(op.measures):
        name = _new_name(measure.name, given)
        if measure.measure == "count":
            place = _place(columns, measure.column) if measure.column else None
            measures.append(("count", place))
            given.append(Column(name, "number"))
            continue
        place = _place(columns, measure.column)
        column = columns[place]
        match measure.measure:
            case "sum" | "average" as kind:
                _of_kind(columns, place, "number")
                decimals = column.rounded
                if kind == "average":
                    decimals = _rounding(column.unit, column)
                measures.append((kind, place))
                given.append(replace(column, name=name, rounded=decimals))
            case "min" | "max" as kind:
                _of_kind(columns, place, "number", "date")
                measures.append((kind, place))
                given.append(replace(column, name=name))
            case _:
                raise _Wrong("wrong_value")
    return GroupStep(by, tuple(measures)), given


def _add(op: Operation, columns: Sequence[Column], _: _Known, __: int) -> _Checked:
    place = _place(columns, op.column)
    column, name = columns[place], _new_name(op.name, columns)
    added: Column
    match op.calculation:
        case None:
            raise _Wrong("missing_setting")
        case "month" | "year" as kind:
            _of_kind(columns, place, "date")
            return AddStep(kind, place, None, False), [*columns, Column(name, "text")]
        case "days_between":
            other = _of_kind(columns, _place(columns, op.other_column), "date")
            _of_kind(columns, place, "date")
            added = Column(name, "number", "jours")
            return AddStep("days_between", place, other, False), [*columns, added]
        case "add" | "subtract" | "multiply" | "divide" as kind:
            pass
        case _:
            raise _Wrong("wrong_value")
    _of_kind(columns, place, "number")
    by: int | Decimal
    if op.other_column:
        by = _of_kind(columns, _place(columns, op.other_column), "number")
        second = columns[by]
    elif op.number and op.number.strip():
        by, second = _number(op.number), Column("", "number")
    else:
        raise _Wrong("missing_setting")
    decimals = max((c.rounded for c in (column, second) if c.rounded is not None), default=None)
    scale, unit = 0, column.unit
    if kind in ("add", "subtract"):
        unit = _same_unit(column, second)
    elif kind == "multiply":
        if second.unit == "%":
            scale = -2
        elif column.unit == "%":
            scale, unit = -2, second.unit
        elif column.unit is not None and second.unit is not None:
            raise _Wrong("different_units")
        else:
            unit = column.unit or second.unit
    else:
        if second.unit == "%" and column.unit != "%":
            scale = 2
        elif second.unit is not None:
            if column.unit != second.unit:
                raise _Wrong("different_units")
            unit = None
        decimals = _rounding(unit, column, second)
    added = Column(name, "number", unit, decimals)
    return AddStep(kind, place, by, op.empty_as_zero, scale), [*columns, added]


def _compare(op: Operation, columns: Sequence[Column], _: _Known, __: int) -> _Checked:
    place = _of_kind(columns, _place(columns, op.column), "number")
    reference = _of_kind(columns, _place(columns, op.other_column), "number")
    one, two = columns[place], columns[reference]
    unit = _same_unit(one, two)
    if unit == "%":  # a difference of percentages is in points
        unit = "point"
    decimals = max((c.rounded for c in (one, two) if c.rounded is not None), default=None)
    difference = Column(_new_name(op.name, columns), "number", unit, decimals)
    share = _new_name(f"{difference.name} (%)", columns)
    added = Column(share, "number", "%", decimals_of("%"))
    return CompareStep(place, reference, op.empty_as_zero), [*columns, difference, added]


def _dedupe(op: Operation, columns: Sequence[Column], _: _Known, __: int) -> _Checked:
    chosen = _listed(op.columns, MAX_COLUMNS)
    return DedupeStep(tuple(_place(columns, one.column) for one in chosen)), columns


def _same_unit(one: Column, two: Column) -> str | None:
    if one.unit is not None and two.unit is not None and one.unit != two.unit:
        raise _Wrong("different_units")
    return one.unit or two.unit


def _rounding(unit: str | None, *columns: Column) -> int:
    return max(decimals_of(unit), *(column.rounded or 0 for column in columns))


_CHECKS: Final = {
    "filter": _filter,
    "select": _select,
    "sort": _sort,
    "join": _join,
    "group": _group,
    "add_column": _add,
    "compare": _compare,
    "dedupe": _dedupe,
}
