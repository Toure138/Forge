"""The Excel file of a sending to Google Sheets (spec 022, ADR-0045).

Drive turns it into a Sheet, as it turns the HTML of a sending into a Doc: one Google API for both.
It holds what `export_content.spreadsheet_of` gives and nothing else: numbers, and texts forced to
be texts, so that `=HYPERLINK(…)` stays one (FR-10). `quotePrefix` says it a second time, as the
apostrophe a person types before such a text.
"""

import io
from collections.abc import Sequence
from typing import Any, Final

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.comments import Comment
from openpyxl.styles import Font

from app.calculation.workbook import MAX_TEXT, without_controls
from app.services.export_content import ResultTooLarge

_LOOKS_LIKE_A_FORMULA: Final = ("=", "+", "-", "@")


def spreadsheet_file(sheets: Sequence[dict[str, Any]]) -> bytes:
    """`ResultTooLarge`: a text is longer than a cell, which is never cut in silence."""
    rows = (row for sheet in sheets for row in sheet["data"][0]["rowData"])
    values = (cell.get("userEnteredValue", {}) for row in rows for cell in row["values"])
    if any(len(value.get("stringValue", "")) > MAX_TEXT for value in values):
        raise ResultTooLarge  # before the file is begun
    book = Workbook(write_only=True)
    for sheet in sheets:
        page = book.create_sheet(sheet["properties"]["title"])
        frozen = sheet["properties"]["gridProperties"]["frozenRowCount"]
        page.freeze_panes = f"A{frozen + 1}"
        for row in sheet["data"][0]["rowData"]:
            page.append([_cell(page, cell) for cell in row["values"]])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _cell(page: Any, given: dict[str, Any]) -> Any:
    value = given.get("userEnteredValue", {})
    text = value.get("stringValue")
    if text is None:
        cell = WriteOnlyCell(page, value=value.get("numberValue"))
    else:
        cell = WriteOnlyCell(page, value=without_controls(text))
        cell.data_type = "s"  # never a formula, whatever it starts with
        cell.quotePrefix = text.startswith(_LOOKS_LIKE_A_FORMULA)
    if "userEnteredFormat" in given:
        cell.font = Font(bold=True)
    if "note" in given:
        cell.comment = Comment(given["note"], "Forge")
    return cell
