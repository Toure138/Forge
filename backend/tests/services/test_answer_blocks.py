"""The charts of a verified answer (spec 027, plan P1, P4 and P5). No database, no model."""

import logging
import re
import time
from typing import Annotated, Any
from uuid import UUID, uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas.agents import RagFinal, RagResult
from app.schemas.analyses import AnalysisFinal
from app.schemas.answer_blocks import AnswerBlock
from app.schemas.search import Citation, PassageAddress
from app.schemas.workflows import WorkflowApproval, WorkflowFinal
from app.services import answer_blocks
from app.services.answer_blocks import blocks_of, direct_blocks


def cell(row: int, text: str | None = "12 €", value: str | None = "12") -> dict[str, Any]:
    return {"row": row, "text": text, "value": value}


def series(column: int = 1, **changes: Any) -> dict[str, Any]:
    return {"column": column, "sources": [1, 2], "cells": [cell(0), cell(1, None, None)]} | changes


def sent(**changes: Any) -> dict[str, Any]:
    """A block, as it is sent: three rows, the last one a total."""
    return {
        "version": 1,
        "id": "table-3",
        "kind": "chart",
        "state": "ready",
        "origin": "sources",
        "line": 3,
        "rows": 3,
        "columns": 4,
        "charts": [{"views": ["bars"], "columns": [series()]}],
        "days": None,
        "left_out": [2],
        "not_found": [3],
        "too_large": False,
    } | changes


def chart(*columns: dict[str, Any], views: tuple[str, ...] = ("bars",)) -> dict[str, Any]:
    return {"views": list(views), "columns": list(columns)}


DAYS = [
    {"row": 0, "text": "2024", "day": "2024-01-01"},
    {"row": 1, "text": "2025", "day": "2025-01-01"},
]


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"charts": [chart(series(1), series(2))]},
        {"charts": [chart(series(1)), chart(series(2))]},
        {"charts": [chart(series(), views=("curve", "bars"))], "days": DAYS},
        {"columns": 2, "not_found": [], "charts": [chart(series(), views=("bars", "indicators"))]},
        {"state": "impossible", "charts": []},
        {"state": "impossible", "charts": [], "not_found": [], "too_large": True, "rows": 900},
        {"origin": "message", "not_found": [], "charts": [chart(series(sources=[]))]},
    ],
)
def test_schema_accepts_what_is_coherent(changes: dict[str, Any]) -> None:
    block = AnswerBlock.model_validate(sent(**changes))
    assert block.model_dump(mode="json") == sent(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        # Closed lists, and a field that is not known: a name, an address.
        *({"version": 2}, {"kind": "diagram"}, {"state": "late"}, {"title": "Loyers"}),
        *({"charts": [{**chart(series()), "url": "https://exemple.example"}]}, {"id": "table-4"}),
        {"charts": [chart(series(name="Montant"))]},
        # A number has its sources, or its origin says that it has none (spec 065, AC-5).
        *({"origin": "answer"}, {"origin": "web"}, {"charts": [chart(series(sources=[]))]}),
        {"origin": "answer", "charts": [chart(series(sources=[]))]},  # one was « not found »
        {"charts": [chart(series(), views=("pie",))]},
        # The state, and a block with nothing to say.
        *({"state": "impossible"}, {"charts": []}),
        {"state": "impossible", "charts": [], "not_found": []},
        # Sizes.
        *({"line": 0}, {"rows": -1}, {"columns": 1}, {"columns": 21}),
        {"charts": [chart()]},
        {"charts": [chart(series(), views=())]},
        {"charts": [chart(*(series(n) for n in range(1, 6)))], "columns": 9, "not_found": []},
        {
            "rows": 32,
            "left_out": [31],
            "charts": [chart(series(cells=[cell(row) for row in range(31)]))],
        },
        {"charts": [chart(series(cells=[cell(0, "1" * 61, "1"), cell(1)]))]},
        # Order, repeats, and places outside of the table.
        {"charts": [chart(series(2), series(1))]},
        {"charts": [chart(series(1)), chart(series(1))]},
        *({"charts": [chart(series(n))]} for n in (0, 3, 4)),  # 3 was refused
        *({"left_out": out} for out in ([3], [2, 2], [], [1, 2], [2, 1])),
        *({"not_found": out} for out in ([4], [0], [3, 3], [3, 2])),
        {"charts": [chart(series(cells=[cell(1), cell(0)]))]},
        {"charts": [chart(series(cells=[cell(0)]))]},
        {"charts": [chart(series(1), series(2, cells=[cell(0), cell(2)]))]},
        *({"charts": [chart(series(sources=n))]} for n in ([], [0], [2, 1], [1, 1])),
        {"charts": [chart(series(), views=("bars", "bars"))]},
        # Values: both or none, exact, never the empty series.
        {"charts": [chart(series(cells=[cell(0), cell(1, None, "1")]))]},
        {"charts": [chart(series(cells=[cell(0), cell(1, "1", None)]))]},
        {"charts": [chart(series(cells=[cell(0, None, None), cell(1, None, None)]))]},
        *(
            {"charts": [chart(series(cells=[cell(0, "x", v), cell(1)]))]}
            for v in ("1e5", "NaN", "")
        ),
        # A curve goes with its days; the indicators with one column, on six rows at most.
        {"days": DAYS},
        {"charts": [chart(series(), views=("curve", "bars"))]},
        {"charts": [chart(series(), views=("curve", "bars"))], "days": DAYS[:1]},
        {"charts": [chart(series(), views=("curve",))], "days": [DAYS[0], {**DAYS[0], "row": 1}]},
        {"charts": [chart(series(), views=("bars", "indicators"))]},
        {
            "rows": 7,
            "columns": 2,
            "left_out": [],
            "not_found": [],
            "charts": [chart(series(cells=[cell(n) for n in range(7)]), views=("indicators",))],
        },
    ],
)
def test_schema_refuses_what_is_not_coherent(changes: dict[str, Any]) -> None:
    """FR-1, FR-22: whatever a mistake of the server would send, the block is not."""
    with pytest.raises(ValidationError):
        AnswerBlock.model_validate(sent(**changes))


def test_every_answer_may_carry_ten_blocks() -> None:
    """FR-1, FR-22: none by default, ten at most."""
    ten = [AnswerBlock.model_validate(sent()).model_dump(mode="json")] * 10
    for schema in (RagResult, RagFinal, AnalysisFinal, WorkflowFinal, WorkflowApproval):
        field = schema.model_fields["blocks"]
        assert field.get_default(call_default_factory=True) == []
        blocks: TypeAdapter[Any] = TypeAdapter(Annotated[field.annotation, *field.metadata])
        assert len(blocks.validate_python(ten)) == 10
        with pytest.raises(ValidationError):
            blocks.validate_python([*ten, ten[0]])


# --- the blocks of an answer ---


def citations(*passages: str) -> list[Citation]:
    address = PassageAddress(location_kind="none", page_start=None, page_end=None, heading_path=[])
    return [
        Citation(
            n=n,
            chunk_id=uuid4(),
            document_id=uuid4(),
            document_name="Baux.pdf",
            knowledge_base_id=UUID(int=1),
            address=address,
            drive_path=None,
            text=text,
        )
        for n, text in enumerate(passages, 1)
    ]


def table(header: str, *rows: str) -> str:
    dashes = "|" + "---|" * len(header.split("|"))
    return "\n".join([f"| {header} |", dashes, *(f"| {row} |" for row in rows)])


def block_of(text: str, *passages: str) -> AnswerBlock:
    [block] = blocks_of(text, citations(*passages), "answered", truncated=False)
    return block


def drawn(block: AnswerBlock) -> list[tuple[list[str], list[int]]]:
    """The charts of a block: their views, and their columns."""
    return [(list(c.views), [column.column for column in c.columns]) for c in block.charts]


def test_a_block_holds_the_numbers_and_nothing_else() -> None:
    """FR-1, FR-29: places, values and texts of the table; the exact form of the plan (P5)."""
    text = "Voici.\n\n" + table(
        "Bail | Montant | Écart | Note",
        "**Nord** | 1 234,50 € [1] | 12 | bon",
        "Sud | — | 13 | non trouvé",
        "Est | 800 € [2] | 14 | [1]",
        "Total | 2 034,50 € | 39 |",
    )
    block = block_of(text, "Nord : 1234,50 EUR, secret Zorglub", "Est : 800 euros")
    assert block.model_dump(mode="json") == {
        "version": 1,
        "id": "table-3",
        "kind": "chart",
        "state": "ready",
        "origin": "sources",
        "line": 3,
        "rows": 4,
        "columns": 4,
        "charts": [
            {
                "views": ["bars"],
                "columns": [
                    {
                        "column": 1,
                        "sources": [1, 2],
                        "cells": [
                            {"row": 0, "text": "1 234,50 €", "value": "1234.50"},
                            {"row": 1, "text": None, "value": None},
                            {"row": 2, "text": "800 €", "value": "800"},
                        ],
                    }
                ],
            }
        ],
        "days": None,
        "left_out": [3],
        "not_found": [2],
        "too_large": False,
    }


@pytest.mark.parametrize(
    ("text", "sources"),
    [
        (table("Bail | Loyer", "Nord | 12 € [1]", "Sud | 13 € [2]"), [1, 2]),
        # Without any in the cell, all those of the row.
        (table("Bail | Loyer | Note", "Nord [3] | 12 € | [1]", "Sud | 13 € | [2]"), [1, 2]),
        # Without any in the row, those of the header.
        (table("Bail | Loyer [1][2]", "Nord | 12 €", "Sud | 13 €"), [1, 2]),
        # The cell goes first: its own source does not have this number, the row or the header do.
        (table("Bail | Loyer", "Nord [1] | 12 € [3]", "Sud | 13 € [2]"), None),
        (table("Bail | Loyer [1]", "Nord | 12 € [3]", "Sud | 13 € [2]"), None),
        (table("Bail | Loyer [1]", "Nord [3] | 12 €", "Sud | 13 € [2]"), None),
        # None at all, or a number in brackets that is no source.
        (table("Bail | Loyer", "Nord | 12 €", "Sud | 13 € [2]"), None),
        (table("Bail [1] | Loyer", "Nord | 12 €", "Sud | 13 € [2]"), None),
        # The number of the other row, of the other source.
        (table("Bail | Loyer", "Nord | 12 € [2]", "Sud | 13 € [1]"), None),
    ],
)
def test_source_in_the_cell_the_row_or_the_header(text: str, sources: list[int] | None) -> None:
    """FR-6, AC-3."""
    block = block_of(text, "Le loyer est de 12 €.", "Le loyer est de 13 €.", "Rien ici.")
    if sources is None:
        assert (block.state, block.charts, block.not_found) == ("impossible", [], [1])
    else:
        assert block.charts[0].columns[0].sources == sources
        assert block.not_found == []


@pytest.mark.parametrize(
    "loyers",
    [
        *(("12 €", wrong, "14 €") for wrong in ("99 €", "1,234 €", "13,1 €", "-13 €")),
        *(("12 k€", "13 k€", "14 k€"), ("12 %", "13 %", "14 %")),
    ],
)
def test_one_number_not_found_refuses_its_column(loyers: tuple[str, str, str]) -> None:
    """FR-7, AC-4: the whole column, and this one only."""
    text = table(
        "Bail | Loyer | Charges",
        *(f"{loyer} | {loyer} | {n} € [1]" for n, loyer in enumerate(loyers, 5)),
    )
    block = block_of(text, "Loyers de 12 €, 13 €, 14 € et 1,234 €. Charges de 5 €, 6 € et 7 €.")
    assert (drawn(block), block.not_found, block.too_large) == ([(["bars"], [2])], [1], False)


def test_unit_of_a_row_name_or_a_header_counts() -> None:
    """FR-6: « 1 200 » under or beside « k€ » is not the « 1 200 € » of the source."""
    by_header = table("Bail | Loyer (k€)", "Nord | 1 200 [1]", "Sud | 1 300 [1]")
    by_name = table(
        "Poste | Nord | Sud", "Loyer (k€) | 1 200 [1] | 1 300 [1]", "Aide (k€) | 5 | 6 [1]"
    )
    for text, refused in ((by_header, [1]), (by_name, [1, 2])):
        assert block_of(text, "1 200 €, 1 300 €, 5 €, 6 €").not_found == refused
        assert block_of(text, "1 200 k€, 1 300 k€, 5 k€, 6 k€").not_found == []


@pytest.mark.parametrize(
    ("text", "charts"),
    [
        (table("Bail | A | B", "Nord | 1 € | 2 €", "Sud | 3 € | 4 €"), [(["bars"], [1, 2])]),
        (table("Bail | A", "Nord | 1 €", "Sud | 3 €"), [(["bars", "indicators"], [1])]),
        (table("Bail | A", "Nord | 1 €"), [(["indicators"], [1])]),
        (table("Donnée | Valeur", "Loyer | 1 €", "Durée | 2 mois"), [(["indicators"], [1])]),
        (table("Bail | A", *(f"B{n} | 1 €" for n in "abcdefg")), [(["bars"], [1])]),
        (table("An | A | B", "2023 | 1 | x", "2024 | 2 | y"), [(["curve", "bars"], [1])]),
        (table("An | A", "2023 | 1", "2024 | 2"), [(["curve", "bars", "indicators"], [1])]),
        (table("Trimestre | A | B", "T1 2024 | 1 | x", "T2 2024 | 2 | y"), [(["bars"], [1])]),
        # Two units in one column, three columns: nothing to draw, and nothing to say.
        (table("Donnée | A | B", "Loyer | 1 € | x", "Durée | 2 mois | y"), None),
        (table("Bail | A | B", "Nord | 1 € | x"), None),
        (table("Bail | Note", "Nord | bon", "Sud | mauvais"), None),
        (table("Bail | Préavis", "Nord | 2 à 3 mois", "Sud | 1 mois"), None),
        (table("Bail | A", "Nord | 1 €", "Sud |", "Est | —", "Ouest | non trouvé"), None),
        (table("Bail | A", "Nord | 1 €", "Sud | &#49;"), None),
        (table("Bail | A", "Nord | 1 €", "Sud | \u00bd"), None),
        (table("Nombre", "1", "2"), None),
        (table("Bail | A"), None),
        (table("Bail | A", "Total | 1 €"), None),
    ],
)
def test_views_of_each_table(text: str, charts: list[tuple[list[str], list[int]]] | None) -> None:
    """FR-10, FR-11, AC-6: by fixed rules, the first view by default."""
    text = re.sub(r"(?m)^\| ([^|]*?) \|", r"| \1 [1] |", text)  # the source of each row
    blocks = blocks_of(text, citations("1 €, 2 €, 3 €, 4 €, 1, 2, 2 mois"), "answered", False)
    assert [drawn(block) for block in blocks] == ([] if charts is None else [charts])
    assert all(not block.not_found and not block.too_large for block in blocks)


def test_two_units_never_share_a_chart() -> None:
    """FR-11, AC-6: columns of one unit go together; without unit, each one alone."""
    text = table(
        "Bail | Loyer (€) | Durée | Charges | Lots | Étages | Net HT",
        "Nord | 1 | 2 mois | 3 € | 4 | 5 | 6 € HT",
        "Sud [1] | 2 | 3 mois | 4 EUR | 5 | 6 | 7 € HT",
        "Est [1] | 3 | 4 mois | 5 € | 6 | 7 | 8 € HT",
    ).replace("Nord", "Nord [1]")
    block = block_of(text, "1 2 3 4 5 6 7 8".replace(" ", ", puis "))
    bars = ["bars"]
    assert drawn(block) == [(bars, [1, 3]), (bars, [2]), (bars, [4]), (bars, [5]), (bars, [6])]


def test_absent_values_dates_and_totals() -> None:
    """FR-12, AC-7."""
    text = table(
        "Mois | Loyer | Année | Écart",
        "2024-01 | 10 € [1] | 2024 | -5 % [1]",
        "2024-02 | | 2024 | non trouvé",
        "2024-07 | 0 € [1] | 2025 | \u22126 % [1]",
        "**Total :** | 999 € [1] | 2024 | 1,234 %",
        "Moyenne | 500 € | |",
    )
    block = block_of(text, "10 €, 0 €, -5 %, -6 %")
    assert drawn(block) == [(["curve", "bars"], [1]), (["curve", "bars"], [3])]
    assert (block.left_out, block.not_found) == ([3, 4], [])
    assert [cell.value for cell in block.charts[0].columns[0].cells] == ["10", None, "0"]
    assert [cell.value for cell in block.charts[1].columns[0].cells] == ["-5", None, "-6"]
    assert block.days is not None
    assert [(day.row, day.text, str(day.day)) for day in block.days] == [
        (0, "2024-01", "2024-01-01"),
        (1, "2024-02", "2024-02-01"),
        (2, "2024-07", "2024-07-01"),
    ]


@pytest.mark.parametrize(
    ("name", "total"),
    [
        ("Total des trois postes", True),
        ("Somme de l'année", True),
        ("Total général du mois", True),
        ("Total Énergies", False),
        ("Destination", False),
    ],
)
def test_a_total_told_with_its_words(name: str, total: bool) -> None:
    assert answer_blocks.is_total_name(name) is total


@pytest.mark.parametrize(
    ("dates", "days"),
    [
        (["2024-01-15", "2024-03-01"], ["2024-01-15", "2024-03-01"]),
        (["15/01/2024", "01/03/2024"], ["2024-01-15", "2024-03-01"]),
        (["2025", "2023"], ["2025-01-01", "2023-01-01"]),
        (["01/2024", "12/2024"], ["2024-01-01", "2024-12-01"]),
        (["Janvier 2024", "févr. 2024"], ["2024-01-01", "2024-02-01"]),
        (["January 2024", "Dec 2024"], ["2024-01-01", "2024-12-01"]),
        (["janvier", "mars"], ["2001-01-01", "2001-03-01"]),
        # Out of the calendar order, twice the same, two forms, or no such day.
        (["mars", "janvier"], None),
        (["2024", "2024"], None),
        (["2024", "2025-01"], None),
        (["30/02/2024", "01/03/2024"], None),
        (["1200", "1300"], None),
        (["2024-13", "2024-01"], None),
        (["2024", "Nord"], None),
        (["2024", ""], None),
        (["*2024*", "2025"], None),
    ],
)
def test_dates_of_the_first_column(dates: list[str], days: list[str] | None) -> None:
    """FR-10, FR-12: the same form everywhere, or they are names."""
    block = block_of(
        table("Date | A [1]", *(f"{date} | {n}" for n, date in enumerate(dates))), "0 1"
    )
    assert (None if block.days is None else [str(day.day) for day in block.days]) == days
    assert block.charts[0].views[0] == ("bars" if days is None else "curve")


def one_column(rows: int, name: str = "Bail") -> str:
    return table("Bail | Loyer [1]", *(f"{name} {n} | 12 €" for n in "x" * rows))


@pytest.mark.parametrize(
    ("text", "too_large", "columns"),
    [
        (one_column(30), False, [1]),
        (one_column(31), True, []),
        (one_column(30) + "\n| Total | 360 € |", False, [1]),
        (
            table("|".join("ab" * 10), "|".join(["12 [1]"] * 20), "|".join(["12 [1]"] * 20)),
            False,
            19,
        ),
        (
            table("|".join("ab" * 11), "|".join(["12 [1]"] * 22), "|".join(["12 [1]"] * 22)),
            True,
            [],
        ),
        (one_column(2, "n" * 198), False, [1]),
        (one_column(2, "n" * 199), True, []),
        (one_column(2, "n" * 2_000), True, []),
        (one_column(2).replace("Loyer", "L" * 201), True, []),
        # Five columns of one unit are too many; the others are still drawn.
        (
            table(
                "Bail [1] | A | B | C | D | E | F",
                *(f"{name} [1]" + " | 12 €" * 5 + " | 12 %" for name in ("Nord", "Sud")),
            ),
            True,
            [6],
        ),
    ],
)
def test_limits_and_the_eleventh_table(text: str, too_large: bool, columns: Any) -> None:
    """FR-22, AC-14: at the limit, then beyond."""
    block = block_of(text, "12 €, 12 %, 12")
    places = [column.column for chart in block.charts for column in chart.columns]
    assert (block.too_large, block.not_found) == (too_large, [])
    assert places == (list(range(1, 20)) if columns == 19 else columns)

    # A large table without any number has nothing to say; neither has the eleventh one.
    assert blocks_of(table("a | b", *["x | y"] * 40), [], "answered", False) == []
    small = one_column(2) + "\n\n"
    blocks = blocks_of(small * 11, citations("12 €"), "answered", False)
    assert [block.line for block in blocks] == [1 + 5 * n for n in range(10)]


def test_texts_too_long_have_no_block() -> None:
    """FR-22: the answer, or all the passages to read."""
    text = one_column(2)
    assert blocks_of(text + "\n" + "x" * 100_000, citations("12 €"), "answered", False) == []
    assert blocks_of(text, citations("12 €" + "x" * 1_000_000), "answered", False) == []
    # A passage that no table cites is not even counted.
    assert len(blocks_of(text, citations("12 €", "x" * 1_000_000), "answered", False)) == 1


def test_last_table_of_a_cut_answer_has_none() -> None:
    """FR-20, AC-13: rows may be missing."""
    text = one_column(2) + "\n\nPuis :\n\n" + one_column(3)
    whole = blocks_of(text, citations("12 €"), "answered", truncated=False)
    cut = blocks_of(text, citations("12 €"), "answered", truncated=True)
    assert (len(whole), cut) == (2, whole[:1])
    assert blocks_of(one_column(2), citations("12 €"), "answered", truncated=True) == []


@pytest.mark.parametrize("outcome", ["not_found", "no_source", "no_documents"])
def test_only_an_answer_has_blocks(outcome: str) -> None:
    """FR-16, AC-11: « not found » stays so, even with a table."""
    assert blocks_of(one_column(2), citations("12 €"), outcome, False) == []


@pytest.mark.parametrize(
    ("repeated", "passage"),
    [
        ("|", "12 "),
        ("a|1\n-|-\n1|2\n", "a|1\n-|-\n1|2\n"),
        ("| 1 [1] | 12 € |\n", "| 1 | 12 |\n"),
        ("| 1 [1] | 12 € |\n|-|-|\n", "1,2 "),
        ("|-", "1 à "),
        ("**1** [1] |", "1-"),
        ("1 234 ", "1 234 "),
    ],
)
def test_hostile_answer_is_linear(repeated: str, passage: str) -> None:
    """AC-16: 100 000 characters, and as many in its passage. The limit is wide."""
    text = "| a | b [1] |\n|-|-|\n" + repeated * 100_000
    sources = citations((passage * 100_000)[:100_000])
    started = time.perf_counter()
    blocks_of(text[:100_000], sources, "answered", truncated=False)
    assert time.perf_counter() - started < 3


def test_failed_blocks_keep_the_answer(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-14, AC-19: no block, and the log gets the kind of the error, never its text."""

    def fail(*_: Any) -> None:
        raise ValueError("Bail Zorglub 1 234 €")

    monkeypatch.setattr(answer_blocks, "read_tables", fail)
    with caplog.at_level(logging.DEBUG):
        assert blocks_of(one_column(2), citations("12 €"), "answered", False) == []
    assert [record.getMessage() for record in caplog.records] == [
        "answer_blocks_not_made exception=ValueError"
    ]
    assert caplog.records[0].exc_info is None
    assert "Zorglub" not in caplog.text


DIRECT = (
    "Voici :\n\n| Mois | Ventes |\n| --- | --- |\n| Janvier | 120 000 |\n| Février | 95 000 |\n"
)


@pytest.mark.parametrize(
    ("question", "origin"),
    [
        ("Un graphique : janvier 120000, février 95 000", "message"),
        ("Un graphique : janvier 120000", "answer"),
        ("Un graphique de mes ventes", "answer"),
    ],
)
def test_direct_answer_says_where_its_numbers_come_from(question: str, origin: str) -> None:
    """Spec 065, AC-3."""
    (block,) = direct_blocks(DIRECT, question, False)
    assert (block.state, block.origin) == ("ready", origin)
    (column,) = block.charts[0].columns
    assert ([one.value for one in column.cells], column.sources) == (["120000", "95000"], [])
    assert direct_blocks(DIRECT, question, True) == []  # cut: rows may be missing
    assert blocks_of(DIRECT, [], "unsourced", False) == []


def test_a_grand_total_on_each_row_is_not_drawn() -> None:
    def drawn(last: str) -> list[int]:
        rows = (
            f"| Poste | Montant | Total |\n| - | - | - |\n| A | 40 | {last} |\n| B | 20 | {last} |"
        )
        (block,) = direct_blocks(rows, "", False)
        return [column.column for chart in block.charts for column in chart.columns]

    assert drawn("60") == [1]
    assert drawn("50") == [1, 2]  # the same amount each time, and no total
