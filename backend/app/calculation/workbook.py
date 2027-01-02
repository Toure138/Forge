"""The Excel file of the calculations of a Mission (spec 035, plan P10; FR-13 to FR-15).

One sheet for each result, then « Calculs et sources ». Values only: real numbers and real dates,
and every text forced to be a text, so that `=HYPERLINK(…)` stays one. No formula, macro, link nor
image. Before it is given, the file is opened again with our own reader and compared cell by cell:
the smallest difference, or a part that should not be there, and it is not given at all.
"""

import io
import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Final

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from app.calculation.sheet_reader import raw_sheets
from app.calculation.values import (
    SHOWN_UNITS,
    Cell,
    Column,
    Table,
    decimals_of,
    distinct,
    written,
)

MAX_BYTES: Final = 20 * 1024 * 1024
LAST_SHEET: Final = "Calculs et sources"
INCOMPLETE: Final = "Résultat incomplet : des lignes ont été écartées (voir la dernière feuille)."
_MAX_DIGITS: Final = 15  # beyond, Excel would change the number
_FIRST_DAY: Final = datetime(1900, 3, 1)  # Excel counts a day that never was just before it
MAX_TEXT: Final = 32_767  # of a cell
_FORBIDDEN: Final = re.compile(r"[\[\]:*?/\\'\x00-\x1f]")
_CONTROL: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_PARTS: Final = re.compile(
    r"\[Content_Types\]\.xml|_rels/\.rels|docProps/(?:app|core)\.xml|xl/workbook\.xml"
    r"|xl/_rels/workbook\.xml\.rels|xl/(?:styles|sharedStrings)\.xml|xl/theme/theme1\.xml"
    r"|xl/worksheets/sheet[0-9]+\.xml"
)
_FORMULA: Final = re.compile(rb"<(?:\w+:)?(?:f|hyperlink|drawing|legacyDrawing|oleObject)[ />]")


class WorkbookRefused(Exception):
    """The file is not what it should be: it is not given."""


@dataclass(frozen=True)
class Page:
    """A result, and the lines that explain it on the last sheet. `incomplete`: rows were set
    aside, which its sheet says first."""

    title: str
    table: Table
    explained: Sequence[str]
    incomplete: bool


def write(pages: Sequence[Page], *, now: datetime) -> bytes:
    """The file, already checked. `WorkbookRefused`: it cannot be given."""
    names = _names([page.title for page in pages])
    data = _written(pages, names, now)
    if len(data) > MAX_BYTES:
        raise WorkbookRefused
    check(data, pages, names)
    return data


def _names(titles: Sequence[str]) -> list[str]:
    """The names of the sheets, as Excel allows them: 31 characters, each one once."""
    cleaned = [" ".join(_FORBIDDEN.sub(" ", title).split())[:26].strip() for title in titles]
    found = distinct([LAST_SHEET, *(name or "Calcul" for name in cleaned)])
    return [*found[1:], LAST_SHEET]


def _written(pages: Sequence[Page], names: Sequence[str], now: datetime) -> bytes:
    book = Workbook(write_only=True)
    book.properties.creator = "Forge"
    book.properties.created = book.properties.modified = now.replace(tzinfo=None)
    for name, page in zip(names, pages, strict=False):
        sheet = book.create_sheet(name)
        columns = page.table.columns
        for place, width in enumerate(_widths(page.table), 1):
            sheet.column_dimensions[get_column_letter(place)].width = width
        top = 3 if page.incomplete else 1
        sheet.freeze_panes = f"A{top + 1}"
        if page.incomplete:
            sheet.append([_text(sheet, INCOMPLETE, bold=True)])
            sheet.append([])
        sheet.append([_text(sheet, _title(column), bold=True) for column in columns])
        for row in page.table.rows:
            sheet.append([_cell(sheet, c, one) for c, one in zip(row.cells, columns, strict=True)])
    last = book.create_sheet(LAST_SHEET)
    last.column_dimensions["A"].width = 110
    for page in pages:
        last.append([_text(last, page.title, bold=True)])
        for line in page.explained:
            last.append([_text(last, line, wrapped=True)])
        last.append([])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _title(column: Column) -> str:
    """The unit is told once, unless its name already does."""
    if column.unit is None:
        return column.name
    unit = SHOWN_UNITS.get(column.unit, column.unit)
    # Either way of writing it: « Montant (XOF) » is said once too.
    is_told = column.unit in column.name or unit in column.name
    return column.name if is_told else f"{column.name} ({unit})"


def _widths(table: Table) -> list[int]:
    seen = table.rows[:200]
    return [
        min(60, max([10, len(_title(column)) + 2, *(len(written(r.cells[n])) + 4 for r in seen)]))
        for n, column in enumerate(table.columns)
    ]


def _text(sheet: Any, value: str, *, bold: bool = False, wrapped: bool = False) -> Any:
    cell = WriteOnlyCell(sheet, value=_plain(value))
    cell.data_type = "s"  # never a formula, whatever it starts with
    if bold:
        cell.font = Font(bold=True)
    if wrapped:
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    return cell


def _plain(text: str) -> str:
    return without_controls(text)[:MAX_TEXT]


def without_controls(text: str) -> str:
    """Without the characters that a file of Excel cannot hold."""
    return _CONTROL.sub(" ", text)


def is_exact(value: Cell) -> bool:
    """Whether Excel holds it as it is."""
    if isinstance(value, datetime):
        return value >= _FIRST_DAY
    return isinstance(value, Decimal) and (len(value.normalize().as_tuple().digits) <= _MAX_DIGITS)


def _cell(sheet: Any, value: Cell, column: Column) -> Any:
    if value is None:
        return None
    if isinstance(value, Decimal) and is_exact(value):
        cell = WriteOnlyCell(sheet, value=value)
        cell.number_format = _format(value, column)
        return cell
    if isinstance(value, datetime) and is_exact(value):
        cell = WriteOnlyCell(sheet, value=value)
        has_hour = (value.hour, value.minute, value.second) != (0, 0, 0)
        cell.number_format = "dd/mm/yyyy hh:mm" if has_hour else "dd/mm/yyyy"
        return cell
    return _text(sheet, written(value))


def _format(value: Decimal, column: Column) -> str:
    """The number keeps its value: only the way it is shown changes."""
    exponent = value.normalize().as_tuple().exponent
    places = max(0, -exponent) if isinstance(exponent, int) else 0
    if column.unit is not None and column.unit != "%" and decimals_of(column.unit) == 2:
        places = max(places, 2)
    return f"#,##0.{'0' * places}" if places else "#,##0"


# --- opened again ---


def check(data: bytes, pages: Sequence[Page], names: Sequence[str]) -> None:
    """`WorkbookRefused` unless the file holds each value of `pages`, in its place, and nothing
    else."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            for name in package.namelist():
                if _PARTS.fullmatch(name) is None:
                    raise WorkbookRefused
                if name.startswith("xl/worksheets/") and _FORMULA.search(package.read(name)):
                    raise WorkbookRefused
        found = raw_sheets(io.BytesIO(data))
    except WorkbookRefused:
        raise
    except Exception:
        raise WorkbookRefused from None
    if [name for name, _ in found] != list(names):
        raise WorkbookRefused
    for page, (_, rows) in zip(pages, found, strict=False):
        expected = _expected(page)
        if len(rows) != len(expected) or any(
            {n: _seen(v) for n, v in cells.items()} != wanted
            for (_, cells), wanted in zip(rows, expected, strict=True)
        ):
            raise WorkbookRefused
    said = [str(cells.get(0)) for _, cells in found[-1][1]]
    told = [line for page in pages for line in (page.title, *page.explained)]
    if said != [_plain(line).strip() for line in told if _plain(line).strip()]:
        raise WorkbookRefused


def _expected(page: Page) -> list[dict[int, Any]]:
    columns = page.table.columns
    rows: list[dict[int, Any]] = [{0: INCOMPLETE}] if page.incomplete else []
    rows.append({n: _title(c) for n, c in enumerate(columns)})
    for row in page.table.rows:
        cells = {n: _kept(cell) for n, cell in enumerate(row.cells) if cell is not None}
        if cells := {n: cell for n, cell in cells.items() if cell != ""}:
            rows.append(cells)
    return [{n: _seen(cell) for n, cell in row.items()} for row in rows]


def _kept(cell: Cell) -> Any:
    if is_exact(cell):
        return cell
    return _plain(written(cell)).strip()


def _seen(cell: Any) -> Any:
    """A text without the blanks at its ends, that the reader takes away."""
    return " ".join(cell.split()) if isinstance(cell, str) else cell
