"""A table that an external tool answered (spec 044, FR-13; plan P10).

A rule recognizes it, never a model: the whole answer is a JSON list of flat objects, or an object
that holds this list and nothing else. A text that looks like a table stays a text. It is given to
the calculations as a workbook, with the types of its values: nothing has to be guessed.
"""

import io
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

MAX_ROWS: Final = 5_000
MAX_COLUMNS: Final = 100
MAX_CELL: Final = 1_000  # characters of a text; a longer one is no cell of a table
MAX_DIGITS: Final = 15  # beyond, a workbook would not keep them: written as a text

Value = str | int | float | bool | None


@dataclass(frozen=True)
class ReplyTable:
    columns: tuple[str, ...] = field(repr=False)
    rows: tuple[tuple[Value, ...], ...] = field(repr=False)


def table_of(result: Mapping[str, Any]) -> ReplyTable | None:
    """The table of the result of a call, or None."""
    if result.get("isError") is True:
        return None
    given = result.get("structuredContent")
    if given is None:
        content = result.get("content")
        if not isinstance(content, list) or len(content) != 1 or not isinstance(content[0], dict):
            return None
        text = content[0].get("text")
        if content[0].get("type") != "text" or not isinstance(text, str):
            return None
        try:
            given = json.loads(text, parse_constant=_no_number)
        except (ValueError, RecursionError):
            return None
    if isinstance(given, dict) and len(given) == 1:
        (given,) = given.values()
    return _rows(given) if isinstance(given, list) else None


def _rows(given: Sequence[Any]) -> ReplyTable | None:
    if not 1 <= len(given) <= MAX_ROWS or not all(isinstance(row, dict) and row for row in given):
        return None
    columns = list(dict.fromkeys(str(name) for row in given for name in row))
    if len(columns) > MAX_COLUMNS or not all(0 < len(name) <= MAX_CELL for name in columns):
        return None
    if not all(_is_value(value) for row in given for value in row.values()):
        return None
    return ReplyTable(tuple(columns), tuple(tuple(row.get(c) for c in columns) for row in given))


def _no_number(name: str) -> None:
    raise ValueError("not a number of JSON")


def _is_value(value: Any) -> bool:
    return value is None or type(value) in (int, float, bool) or _is_short(value)


def _is_short(value: Any) -> bool:
    return isinstance(value, str) and len(value) <= MAX_CELL


def workbook_of(table: ReplyTable) -> bytes:
    """One sheet, the names of the columns first. A text is never a formula."""
    book = Workbook(write_only=True)
    sheet = book.create_sheet("Réponse")

    def cell(value: Value) -> Any:
        if value is None:
            return None
        if type(value) is bool:
            value = "oui" if value else "non"
        elif type(value) is int and len(str(abs(value))) > MAX_DIGITS:
            value = str(value)
        if not isinstance(value, str):
            return value
        written = WriteOnlyCell(sheet, value="")
        written.value = ILLEGAL_CHARACTERS_RE.sub("\ufffd", value)
        written.data_type = "s"
        return written

    sheet.append([cell(name) for name in table.columns])
    for row in table.rows:
        sheet.append([cell(value) for value in row])
    made = io.BytesIO()
    book.save(made)
    return made.getvalue()
