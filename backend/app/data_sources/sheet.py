"""Taken rows as an Excel file (spec 052, FR-11, FR-13): real numbers and real dates, every text
forced to be a text (`app/calculation/workbook.py`, which opens the file again to check it)."""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.calculation.values import Cell, Column, ColumnKind, Row, Table, distinct
from app.calculation.workbook import Page, write
from app.data_sources.client import Rows


def cell_of(value: Any) -> Cell:
    """A value of PostgreSQL as a cell. An hour loses its timezone, already that of the person."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, int | Decimal | float):
        number = Decimal(str(value))
        return number if number.is_finite() else str(value)
    if isinstance(value, datetime):
        return value.replace(tzinfo=None, microsecond=0)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    return str(value)


def table_of(title: str, found: Rows) -> Table:
    rows = [
        Row(tuple(cell_of(value) for value in row), (number,))
        for number, row in enumerate(found.rows, 2)
    ]
    names = distinct(found.headers)
    return Table(
        name=title,
        columns=tuple(
            Column(name, _kind([row.cells[place] for row in rows]))
            for place, name in enumerate(names)
        ),
        rows=rows,
    )


def _kind(cells: Sequence[Cell]) -> ColumnKind:
    if any(isinstance(cell, str) for cell in cells):
        return "text"
    return "date" if any(isinstance(cell, datetime) for cell in cells) else "number"


def file_of(title: str, found: Rows, explained: Sequence[str], *, now: datetime) -> bytes:
    """`WorkbookRefused`: more than a file may hold."""
    return write([Page(title, table_of(title, found), explained, incomplete=False)], now=now)
