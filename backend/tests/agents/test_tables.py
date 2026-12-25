"""The reader of the tables of a text (spec 027, T002; plan P2; FR-3, FR-5, AC-3, AC-16).

The interface has its own reader. Both must pass `frontend/src/features/answer/tables.cases.json`,
read as it is by pytest and by vitest:

    [{"name": "plain", "text": "a | b\\n- | -\\n1 | `2`",
      "tables": [{"line": 1, "rows": [["a", "b"], ["1", {"shown": "2"}]]}]}]

- `name` is there to find the case; the sources known for each text are 1, 2 and 3;
- `line`: the line of the header in `text`, from 1. A line ends with `\\n`, `\\r\\n` or `\\r`;
- `rows`: the header, then the rows, each with as many cells as the header (a missing one is `""`);
- a cell is the text that the interface gives (`cellText`). `{"shown": …}` is a cell that only the
  interface reads: for the server it must be unreadable (`text` is None), never another text.
"""

import json
import time
from pathlib import Path
from typing import Any

import pytest

from app.agents.rag.tables import read_tables

CASES = Path(__file__).parents[3] / "frontend" / "src" / "features" / "answer" / "tables.cases.json"
SOURCES = (1, 2, 3)


def expected(tables: list[dict[str, Any]]) -> list[tuple[int, list[list[str | None]]]]:
    return [
        (
            table["line"],
            [[cell if isinstance(cell, str) else None for cell in row] for row in table["rows"]],
        )
        for table in tables
    ]


def tables_of(text: str) -> list[tuple[int, list[list[str | None]]]]:
    return [
        (
            table.line,
            [
                [cell.text for cell in table.header],
                *(
                    [table.cell(row, column).text for column in range(len(table.header))]
                    for row in range(len(table.rows))
                ),
            ],
        )
        for table in read_tables(text, SOURCES)
        if table.is_whole
    ]


def test_common_cases() -> None:
    """AC-3: what the interface reads too. All of them at once: the wrong ones are listed."""
    cases: list[dict[str, Any]] = json.loads(CASES.read_bytes())
    wrong = {
        case["name"]: tables_of(case["text"])
        for case in cases
        if tables_of(case["text"]) != expected(case["tables"])
    }
    assert wrong == {}
    assert len({case["name"] for case in cases}) == len(cases)


def test_sources_of_a_cell() -> None:
    """FR-6: only the known numbers, and never one written in a code."""
    text = "| a [3] | b |\n| - | - |\n| 1 [1][2] [1] | `[2]` 5 [9] [3] |"
    table = read_tables(text, SOURCES)[0]
    assert [cell.sources for cell in table.header] == [(3,), ()]
    assert [cell.sources for cell in table.rows[0]] == [(1, 2), (3,)]


@pytest.mark.parametrize(
    "repeated",
    [
        *("|", "| ", "|\n", "a|b\n-|-\n", "a|b\n-|-\n1|2\n", "a|b\n-|-\n1|2|3\n", "-|", "|-\n"),
        *("\\", "\\|", "**", "**a ", "**a**", "[1]", "[1] ", "[1", "&", "&a", "_", "$|", "`|"),
        *("> ", "- ", "> |\n", "- |\n", " ", " |", "\r", "\r\n", "\n|", "$$\n|", "\\[|\n"),
    ],
)
def test_hostile_tables_are_linear(repeated: str) -> None:
    """AC-16: 100 000 characters. A text whose time explodes takes minutes; the limit is wide."""
    text = (repeated * 100_000)[:100_000]
    in_a_cell = f"| a | b |\n| - | - |\n| 1 | {' '.join(text.splitlines())} |"
    for hostile in (text, in_a_cell, "a|b\n-|-\n" + text):
        started = time.perf_counter()
        read_tables(hostile, SOURCES)
        assert time.perf_counter() - started < 3


def test_wide_table_with_short_rows_is_linear() -> None:
    """AC-16: its missing cells would be 400 millions."""
    text = "|" * 20_001 + "\n" + "|-" * 20_000 + "|\n" + "|\n" * 20_000
    started = time.perf_counter()
    assert len(read_tables(text)[0].header) == 20_000
    assert time.perf_counter() - started < 3
