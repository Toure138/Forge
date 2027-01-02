"""A checked recipe, calculated exactly (spec 035, plan P5; FR-5, FR-7 to FR-10).

No model, no clock, no chance: the same steps on the same tables always give the same result, which
its `digest` stands for. A row whose value an operation needs and that could not be read is set
aside with its reason; an empty value is told, never replaced. Each row keeps the rows of the source
tables it comes from. Only what comes from a division is rounded, once, at the end.
"""

import hashlib
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from functools import partial
from typing import Any, Final

from app.calculation.recipe import (
    AddStep,
    CompareStep,
    DedupeStep,
    FilterStep,
    GroupStep,
    JoinStep,
    Measured,
    SelectStep,
    SortStep,
    Step,
    Test,
    Value,
)
from app.calculation.values import (
    EXACT,
    MAX_ROWS,
    Aside,
    Cell,
    Column,
    Doubt,
    Row,
    Table,
    key_of,
    plain_digits,
    rounded,
    table_and_line,
    written,
)

MAX_JOINED: Final = 200_000  # rows: beyond, the pairs were wrong
NOT_COMPUTABLE: Final = Doubt("", "not_computable")


Shared = dict[int, set[int]]  # a row of a source table (`line_of`), and tables


class TooManyRows(Exception):
    """A match that gives more rows than any table may have."""


@dataclass(frozen=True)
class StepReport:
    """What one operation did. `empty`: the empty values that it did not count. Of a match: the rows
    without a pair on each side, and those with several. `totals`, of a grouping: each sum over all
    its groups, out of the digest: those already kept stay the same."""

    rows: int
    aside: int = 0
    empty: int = 0
    removed: int = 0
    unmatched_left: int = 0
    unmatched_right: int = 0
    several_left: int = 0
    several_right: int = 0
    totals: tuple[tuple[Column, Decimal], ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class Result:
    table: Table
    reports: tuple[StepReport, ...]
    aside: tuple[tuple[int, Aside], ...] = field(repr=False)  # with the step
    digest: str = ""
    # The rows of the source tables that a match gave to several rows of another one, and which
    # tables: two people of the same name, and one amount for both (spec 041, FR-6).
    shared: Shared = field(default_factory=dict, repr=False)


@dataclass
class _Done:
    rows: list[Row]
    report: dict[str, int] = field(default_factory=dict)
    aside: list[tuple[Row, int, Doubt]] = field(default_factory=list)  # and the column
    shared: Shared = field(default_factory=dict)


def calculate(name: str, steps: Sequence[Step], tables: Sequence[Table]) -> Result:
    """The result of the last of `steps`. The tables are not changed."""
    known: list[list[Row]] = [table.rows for table in tables]
    columns = [table.columns for table in tables]
    reports: list[StepReport] = []
    aside: list[tuple[int, Aside]] = []
    shared: Shared = {}
    for place, step in enumerate(steps):
        done = _run(step, known)
        names = columns[step.source]
        for row, column, doubt in done.aside:
            origin, line = table_and_line(row.lines[0]) if row.lines else (0, 0)
            aside.append((place, Aside(origin, line, names[column].name, doubt.written, doubt.why)))
        for line, of in done.shared.items():
            shared.setdefault(line, set()).update(of)
        known.append(done.rows)
        columns.append(step.columns)
        totals = _totals(step, done.rows)
        reports.append(
            StepReport(rows=len(done.rows), aside=len(done.aside), totals=totals, **done.report)
        )
    if len(known[-1]) > MAX_ROWS:
        raise TooManyRows
    last = steps[-1].columns
    table = Table(name, last, _final(known[-1], [column.rounded for column in last]))
    result = Result(table, tuple(reports), tuple(aside), shared=shared)
    return replace(result, digest=_digest(result))


def _run(step: Step, known: Sequence[list[Row]]) -> _Done:
    rows, work = known[step.source], step.work
    match work:
        case FilterStep():
            return _filter(rows, work)
        case SelectStep(places):
            return _Done([Row(tuple(r.cells[p] for p in places), r.lines) for r in rows])
        case SortStep():
            return _sort(rows, work)
        case JoinStep():
            return _join(rows, known[work.other], work)
        case GroupStep():
            return _group(rows, work)
        case AddStep():
            return _add(rows, work)
        case CompareStep():
            return _compare(rows, work)
        case DedupeStep(places):
            return _dedupe(rows, places)


def _sure(rows: Iterable[Row], places: Sequence[int]) -> _Done:
    """The rows whose `places` could all be read; the others, aside, for the first that was not."""
    done = _Done([])
    for row in rows:
        for place in places:
            cell = row.cells[place]
            if isinstance(cell, Doubt):
                done.aside.append((row, place, cell))
                break
        else:
            done.rows.append(row)
    return done


# --- one function for each operation ---


def _filter(rows: Sequence[Row], step: FilterStep) -> _Done:
    done = _sure(rows, [place for place, _, _ in step.conditions])
    checks = [(place, _test(test, values)) for place, test, values in step.conditions]
    done.rows = [row for row in done.rows if all(test(row.cells[p]) for p, test in checks)]
    return done


def _test(test: Test, values: Sequence[Value]) -> Callable[[Cell], bool]:
    kept = [key_of(value) if isinstance(value, str) else value for value in values]
    wanted: Any = kept[0] if kept else None
    among = frozenset(kept)

    def ordered(compare: Callable[[Any, Any], bool], cell: Any) -> bool:
        return cell is not None and compare(_comparable(cell), wanted)

    match test:
        case "empty":
            return lambda cell: cell is None
        case "not_empty":
            return lambda cell: cell is not None
        case "equal":
            return lambda cell: cell is not None and _comparable(cell) in among
        case "not_equal":
            return lambda cell: cell is None or _comparable(cell) not in among
        case "contains":
            return lambda cell: wanted in str(key_of(cell) or "")
        case "starts_with":
            return lambda cell: str(key_of(cell) or "").startswith(wanted)
        case "month":
            return lambda cell: isinstance(cell, datetime) and cell.month == wanted
        case "year":
            return lambda cell: isinstance(cell, datetime) and cell.year == wanted
        case "greater":
            return partial(ordered, lambda one, two: one > two)
        case "at_least":
            return partial(ordered, lambda one, two: one >= two)
        case "less":
            return partial(ordered, lambda one, two: one < two)
        case "at_most":
            return partial(ordered, lambda one, two: one <= two)


def _comparable(cell: Cell) -> Any:
    """A date is compared by its day, a text without its case and its blanks."""
    if isinstance(cell, datetime):
        return cell.replace(hour=0, minute=0, second=0, microsecond=0)
    return key_of(cell)


def _sort(rows: Sequence[Row], step: SortStep) -> _Done:
    done = _sure(rows, [place for place, _ in step.order])
    for place, descending in reversed(step.order):  # stable: the last key first

        def key(row: Row, place: int = place) -> Any:
            cell = key_of(row.cells[place])
            return _unaccented(cell) if isinstance(cell, str) else cell

        filled = [row for row in done.rows if row.cells[place] is not None]
        empty = [row for row in done.rows if row.cells[place] is None]
        done.rows = [*sorted(filled, key=key, reverse=descending), *empty]
    if step.first is not None:
        done.report["removed"] = max(0, len(done.rows) - step.first)
        done.rows = done.rows[: step.first]
    return done


def _unaccented(text: str) -> tuple[str, str]:
    """« Élodie » comes before « Fanny »."""
    bare = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return bare, text


def _join(rows: Sequence[Row], others: Sequence[Row], step: JoinStep) -> _Done:
    """An empty key has no pair. A doubtful one, on either side, puts its row aside."""

    def keys(row: Row, places: Sequence[int]) -> tuple[Any, ...] | None:
        found = tuple(
            str(key_of(_as_text(row.cells[p]))) if as_text else key_of(row.cells[p])
            for p, as_text in zip(places, step.as_text, strict=True)
        )
        return None if any(row.cells[p] is None for p in places) else found

    lefts, rights = [p for p, _ in step.pairs], [p for _, p in step.pairs]
    done, theirs = _sure(rows, lefts), _sure(others, rights)
    by_key: dict[tuple[Any, ...], list[Row]] = {}
    for row in theirs.rows:
        key = keys(row, rights)
        if key is not None:
            by_key.setdefault(key, []).append(row)
    met: dict[tuple[Any, ...], list[Row]] = {}
    nothing = (None,) * len(step.right)
    found: list[Row] = []
    alone = several = 0
    for row in done.rows:
        key = keys(row, lefts)
        pairs = by_key.get(key, []) if key is not None else []
        alone += not pairs
        several += len(pairs) > 1
        if pairs and key is not None:
            met.setdefault(key, []).append(row)
        if step.keep == "unmatched":
            if not pairs:
                found.append(row)
            continue
        for pair in pairs:
            taken = tuple(pair.cells[p] for p in step.right)
            found.append(Row(row.cells + taken, row.lines + pair.lines))
        if not pairs and step.keep == "all_left":
            found.append(Row(row.cells + nothing, row.lines))
        if len(found) > MAX_JOINED:
            raise TooManyRows
    paired = sum(len(by_key[key]) for key in met)
    done.report = {
        "unmatched_left": alone,
        "unmatched_right": len(theirs.rows) - paired,
        "several_left": several,
        "several_right": sum(len(by_key[key]) for key, times in met.items() if len(times) > 1),
    }
    if step.keep != "unmatched":
        for key, theirs_too in met.items():
            _share(done.shared, theirs_too, by_key[key])
            _share(done.shared, by_key[key], theirs_too)
    done.rows = found
    # Told with the row of its own table; its column is the pair of the left one.
    done.aside += [(row, lefts[rights.index(place)], doubt) for row, place, doubt in theirs.aside]
    return done


def _share(shared: Shared, rows: Sequence[Row], partners: Sequence[Row]) -> None:
    """Each of `rows` was given to all the `partners`: with the tables of which they hold several
    rows."""
    if len(partners) < 2:
        return
    of: dict[int, set[int]] = {}
    for partner in partners:
        for number in partner.lines:
            table, line = table_and_line(number)
            of.setdefault(table, set()).add(line)
    several = {table for table, lines in of.items() if len(lines) > 1}
    if several:
        for row in rows:
            for number in row.lines:
                shared.setdefault(number, set()).update(several)


def _as_text(cell: Cell) -> Cell:
    return plain_digits(cell) if isinstance(cell, Decimal) else cell


def _group(rows: Sequence[Row], step: GroupStep) -> _Done:
    used = [place for _, place in step.measures if place is not None]
    done = _sure(rows, [*step.by, *dict.fromkeys(used)])
    groups: dict[tuple[Any, ...], list[Row]] = {} if step.by else {(): []}
    for row in done.rows:
        groups.setdefault(tuple(key_of(row.cells[p]) for p in step.by), []).append(row)
    empty = {
        place: sum(row.cells[place] is None for row in done.rows) for place in dict.fromkeys(used)
    }
    done.report["empty"] = sum(empty.values())
    done.rows = [
        Row(
            (
                *(members[0].cells[p] for p in step.by),
                *(_measure(kind, place, members) for kind, place in step.measures),
            ),
            tuple(line for row in members for line in row.lines),
        )
        for members in groups.values()
    ]
    return done


def _totals(step: Step, groups: Sequence[Row]) -> tuple[tuple[Column, Decimal], ...]:
    """Each sum over all the groups: a text that gives them often gives their total too."""
    work = step.work
    if not isinstance(work, GroupStep) or not work.by or len(groups) < 2:
        return ()
    sums = [n for n, (kind, _) in enumerate(work.measures, len(work.by)) if kind == "sum"]
    return tuple(
        (step.columns[n], _sum(cell for row in groups if isinstance(cell := row.cells[n], Decimal)))
        for n in sums
        if step.columns[n].rounded is None and step.columns[n].unit != "%"
    )


def _measure(kind: Measured, place: int | None, rows: Sequence[Row]) -> Cell:
    if place is None:
        return Decimal(len(rows))
    values: list[Any] = [row.cells[place] for row in rows if row.cells[place] is not None]
    match kind:
        case "count":
            return Decimal(len(values))
        case "sum":
            return _sum(values)
        case "average":
            return EXACT.divide(_sum(values), Decimal(len(values))) if values else None
        case "min":
            return min(values, default=None)
        case "max":
            return max(values, default=None)


def _sum(values: Iterable[Decimal]) -> Decimal:
    total = Decimal(0)
    for value in values:
        total = EXACT.add(total, value)
    return total


def _add(rows: Sequence[Row], step: AddStep) -> _Done:
    column, other, kind = step.column, step.other, step.calculation
    done = _sure(rows, [column, other] if isinstance(other, int) else [column])
    empty = 0

    def value(row: Row) -> Cell:
        nonlocal empty
        one: Any = row.cells[column]
        two: Any = row.cells[other] if isinstance(other, int) else other
        if step.empty_as_zero:
            one, two = Decimal(0) if one is None else one, Decimal(0) if two is None else two
        if one is None or (two is None and other is not None):
            empty += 1
            return None
        match kind:
            case "add":
                return EXACT.add(one, two)
            case "subtract":
                return EXACT.subtract(one, two)
            case "multiply":
                return EXACT.multiply(one, two).scaleb(step.scale, EXACT)
            case "divide":
                if two == 0:
                    return NOT_COMPUTABLE
                return EXACT.divide(one, two).scaleb(step.scale, EXACT)
            case "days_between":
                return Decimal((one.date() - two.date()).days)
            case "month":
                return f"{one.year:04}-{one.month:02}"
            case "year":
                return f"{one.year:04}"

    done.rows = [Row((*row.cells, value(row)), row.lines) for row in done.rows]
    done.report["empty"] = empty
    return done


def _compare(rows: Sequence[Row], step: CompareStep) -> _Done:
    done = _sure(rows, [step.column, step.reference])
    empty = 0

    def both(row: Row) -> tuple[Cell, Cell]:
        nonlocal empty
        one: Any = row.cells[step.column]
        two: Any = row.cells[step.reference]
        if step.empty_as_zero:
            one, two = Decimal(0) if one is None else one, Decimal(0) if two is None else two
        if one is None or two is None:
            empty += 1
            return None, None
        difference = EXACT.subtract(one, two)
        if two == 0:
            return difference, NOT_COMPUTABLE
        return difference, EXACT.divide(difference, abs(two)).scaleb(2, EXACT)

    done.rows = [Row((*row.cells, *both(row)), row.lines) for row in done.rows]
    done.report["empty"] = empty
    return done


def _dedupe(rows: Sequence[Row], places: Sequence[int]) -> _Done:
    done = _sure(rows, places)
    first: dict[tuple[Any, ...], Row] = {}
    for row in done.rows:
        first.setdefault(tuple(key_of(row.cells[p]) for p in places), row)
    done.report["removed"] = len(done.rows) - len(first)
    done.rows = list(first.values())
    return done


# --- the end ---


def _final(rows: Sequence[Row], decimals: Sequence[int | None]) -> list[Row]:
    if all(one is None for one in decimals):
        return list(rows)
    return [
        Row(
            tuple(
                rounded(cell, places) if places is not None and isinstance(cell, Decimal) else cell
                for cell, places in zip(row.cells, decimals, strict=True)
            ),
            row.lines,
        )
        for row in rows
    ]


def _digest(result: Result) -> str:
    """Of the columns, the values, their origins and the counts: another result has another one."""
    seen = hashlib.sha256()

    def add(value: object) -> None:
        data = str(value).encode("utf-8", "surrogatepass")
        seen.update(len(data).to_bytes(8, "big") + data)

    for column in result.table.columns:
        add((column.name, column.kind, column.unit, column.rounded))
    for row in result.table.rows:
        for cell in row.cells:
            add((type(cell).__name__, written(cell)))
        add(len(row.lines))
        seen.update(b"".join(line.to_bytes(8, "big") for line in row.lines))
    for report in result.reports:
        add(report)
    return seen.hexdigest()
