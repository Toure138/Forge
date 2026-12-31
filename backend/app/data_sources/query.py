"""From a choice to a query (spec 052, FR-16): pure functions.

The only place that writes SQL for a database of an organization. A name comes from the opened
table, never from the request; a value is always a parameter. The session has
`search_path = pg_catalog` and the timezone of the person, which gives its meaning to a day.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Final

from psycopg import sql

from app.data_sources.errors import DataSourceError
from app.schemas.data_sources import (
    ColumnKind,
    DataFilter,
    DataGroup,
    DataMeasure,
    DataRequest,
    DataSummary,
)

COUNT: Final = "Nombre de lignes"
_DOES: Final = {"sum": "Total", "average": "Moyenne", "min": "Minimum", "max": "Maximum"}
_EACH: Final = {"day": "jour", "week": "semaine du", "month": "mois", "year": "année"}
_YES: Final = frozenset({"oui", "true", "vrai", "1"})
_NO: Final = frozenset({"non", "false", "faux", "0"})


@dataclass(frozen=True)
class Opened:
    """An opened table, as Forge keeps it."""

    schema: str
    name: str
    columns: Mapping[str, ColumnKind]


@dataclass(frozen=True)
class Query:
    """`headers`: the shown name of each column. `blanks`: those that only say how many rows had no
    value, dropped from the result when none had."""

    statement: sql.Composed
    values: tuple[Any, ...]
    headers: tuple[str, ...]
    blanks: frozenset[int] = frozenset()


def _invalid() -> DataSourceError:
    return DataSourceError("invalid")


def _kind(table: Opened, name: str) -> ColumnKind:
    """A column that is not opened does not exist (AC-5)."""
    kind = table.columns.get(name)
    if kind is None:
        raise DataSourceError("changed")
    return kind


def _number(text: str) -> Decimal:
    try:
        value = Decimal(text.replace(" ", "").replace("\u202f", "").replace(",", "."))
    except InvalidOperation:
        raise _invalid() from None
    if not value.is_finite():
        raise _invalid()
    return value


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _invalid() from None


def _boolean(text: str) -> bool:
    said = text.strip().lower()
    if said not in _YES | _NO:
        raise _invalid()
    return said in _YES


def _condition(table: Opened, one: DataFilter) -> tuple[sql.Composable, list[Any]]:
    kind = _kind(table, one.column)
    column = sql.Identifier(one.column)
    expected = {"empty": 0, "contains": 1, "at_least": 1, "at_most": 1}.get(one.test)
    if len(one.values) != expected if expected is not None else not one.values:
        raise _invalid()
    if one.test == "empty":
        return sql.SQL("{} IS NULL").format(column), []
    if one.test == "contains":
        if kind != "text" or not one.values[0]:
            raise _invalid()
        # Not LIKE: « % » and « _ » are ordinary characters of a value.
        written = sql.SQL("position(lower(%s::text) IN lower({}::text)) > 0").format(column)
        return written, [one.values[0]]
    if one.test in ("at_least", "at_most"):
        if kind == "number":
            sign = ">=" if one.test == "at_least" else "<="
            return sql.SQL("{} " + sign + " %s::numeric").format(column), [_number(one.values[0])]
        if kind != "date":
            raise _invalid()
        day = _day(one.values[0])
        if one.test == "at_least":
            return sql.SQL("{} >= %s::date").format(column), [day]
        try:  # the whole of the last day, whatever the hour
            return sql.SQL("{} < %s::date").format(column), [day + timedelta(days=1)]
        except OverflowError:
            raise _invalid() from None
    within: sql.Composable
    if kind == "number":
        within = sql.SQL("{} = ANY (%s::numeric[])").format(column)
        given: list[Any] = [_number(value) for value in one.values]
    elif kind == "date":
        within = sql.SQL("{}::date = ANY (%s::date[])").format(column)
        given = [_day(value) for value in one.values]
    elif kind == "boolean":
        within = sql.SQL("{} = ANY (%s::boolean[])").format(column)
        given = [_boolean(value) for value in one.values]
    else:
        within = sql.SQL("{}::text = ANY (%s::text[])").format(column)
        given = list(one.values)
    if one.test == "different":
        # A row without a value is different too, and must not vanish in silence.
        within = sql.SQL("({} IS NULL OR NOT ({}))").format(column, within)
    return within, [given]


def _where(table: Opened, filters: Sequence[DataFilter]) -> tuple[sql.Composable, list[Any]]:
    if not filters:
        return sql.SQL(""), []
    conditions: list[sql.Composable] = []
    values: list[Any] = []
    for one in filters:
        condition, given = _condition(table, one)
        conditions.append(condition)
        values += given
    return sql.SQL(" WHERE ") + sql.SQL(" AND ").join(conditions), values


def _source(table: Opened) -> sql.Composable:
    return sql.Identifier(table.schema, table.name)


def _grouped(table: Opened, by: DataGroup) -> tuple[sql.Composable, str]:
    kind = _kind(table, by.column)
    column = sql.Identifier(by.column)
    if by.each == "value":
        return column, by.column
    if kind != "date":
        raise _invalid()
    # `by.each` is one of a closed list; as a literal, since GROUP BY repeats the expression.
    start = sql.SQL("date_trunc({}, {})::date").format(sql.Literal(by.each), column)
    return start, f"{by.column} ({_EACH[by.each]})"


def _measured(
    table: Opened, one: DataMeasure
) -> tuple[sql.Composable, sql.Composable, tuple[str, str]]:
    kind = _kind(table, one.column)
    if kind != "number" and not (kind == "date" and one.does in ("min", "max")):
        raise _invalid()
    column = sql.Identifier(one.column)
    # An average has endless decimals: six are more than what anybody reads.
    written = "round(avg({})::numeric, 6)" if one.does == "average" else f"{one.does}({{}})"
    value = sql.SQL(written).format(column)
    blank = sql.SQL("count(*) - count({})").format(column)
    shown = f"{_DOES[one.does]} : {one.column}"
    return value, blank, (shown, f"Lignes sans valeur : {one.column}")


def _summary(table: Opened, summary: DataSummary, filters: Sequence[DataFilter]) -> Query:
    groups = [_grouped(table, one) for one in summary.by]
    chosen: list[sql.Composable] = [written for written, _ in groups]
    headers = [shown for _, shown in groups]
    chosen.append(sql.SQL("count(*)"))
    headers.append(COUNT)
    blanks: set[int] = set()
    said: set[str] = set()
    for one in summary.measures:
        value, blank, (shown, without) = _measured(table, one)
        chosen.append(value)
        headers.append(shown)
        if without not in said:
            said.add(without)
            blanks.add(len(chosen))
            chosen.append(blank)
            headers.append(without)
    if len(set(headers)) != len(headers):
        raise _invalid()  # the same thing asked twice
    where, values = _where(table, filters)
    statement = (
        sql.SQL("SELECT ") + sql.SQL(", ").join(chosen) + sql.SQL(" FROM ") + _source(table) + where
    )
    if groups:
        places = sql.SQL(", ").join(sql.SQL(str(place + 1)) for place in range(len(groups)))
        statement += sql.SQL(" GROUP BY ") + places + sql.SQL(" ORDER BY ") + places
    return Query(statement, tuple(values), tuple(headers), frozenset(blanks))


def _detail(table: Opened, filters: Sequence[DataFilter]) -> Query:
    where, values = _where(table, filters)
    names = sql.SQL(", ").join(sql.Identifier(name) for name in table.columns)
    statement = sql.SQL("SELECT ") + names + sql.SQL(" FROM ") + _source(table) + where
    return Query(statement, tuple(values), tuple(table.columns))


def asked(table: Opened, request: DataRequest) -> Query:
    """`DataSourceError`: `changed` for a column that is not opened, `invalid` for a request that
    does not fit."""
    if request.summary is None:
        return _detail(table, request.filters)
    return _summary(table, request.summary, request.filters)


def counted(query: Query, most: int) -> tuple[sql.Composed, tuple[Any, ...]]:
    """How many rows `query` has, up to `most` + 1."""
    statement = sql.SQL("SELECT count(*) FROM (SELECT 1 FROM ({}) AS q LIMIT {}) AS n").format(
        query.statement, sql.Literal(most + 1)
    )
    return statement, query.values
