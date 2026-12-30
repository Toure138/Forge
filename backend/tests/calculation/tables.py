"""Tables written in a few words for the tests of the calculations (spec 035)."""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.calculation.engine import Result, calculate
from app.calculation.recipe import Recipe, check
from app.calculation.values import Cell, Column, Row, Table, line_of, written


def column(name: str) -> Column:
    """`Montant €` is a number in euros, `Nombre #` a number, `Le @` a date, `Nom` a text."""
    base, _, mark = name.rpartition(" ")
    if mark == "#":
        return Column(base, "number")
    if mark == "@":
        return Column(base, "date")
    if mark in ("€", "$", "%"):
        return Column(base, "number", mark)
    return Column(name, "text")


def table(name: str, titles: Sequence[str], rows: Sequence[Sequence[Any]], place: int = 0) -> Table:
    """Numbers are given as texts: never a float."""
    columns = tuple(map(column, titles))

    def cell(value: Any, kind: str) -> Cell:
        if kind == "number" and isinstance(value, (str, int)):
            return Decimal(value)
        if kind == "date" and isinstance(value, str):
            return datetime.fromisoformat(value)
        found: Cell = value
        return found

    return Table(
        name,
        columns,
        [
            Row(
                tuple(cell(v, c.kind) for v, c in zip(row, columns, strict=True)),
                (line_of(place, n + 2),),
            )
            for n, row in enumerate(rows)
        ],
    )


def recipe(*operations: dict[str, Any]) -> Recipe:
    return Recipe.model_validate({"title": "Essai", "operations": operations})


def made(tables: Sequence[Table], *operations: dict[str, Any]) -> Result:
    steps = check(recipe(*operations), [one.columns for one in tables])
    return calculate("Essai", steps, tables)


def shown(result: Result) -> list[list[str]]:
    columns = result.table.columns
    return [
        [written(cell, c.unit) for cell, c in zip(row.cells, columns, strict=True)]
        for row in result.table.rows
    ]
