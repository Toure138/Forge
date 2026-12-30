"""Reading a sheet or a CSV exactly (spec 035, T001 and T002; FR-1 to FR-4; AC-1, AC-2)."""

import io
import zipfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.calculation import sheet_reader
from app.calculation.sheet_reader import Budget, Sheet, TableRefused, read_tables
from app.calculation.values import Doubt, table_and_line, written
from app.ingestion.reader import ReadLimits
from tests.calculation.files import formula, number, row, text, workbook

LIMITS = ReadLimits(max_pages=100, max_uncompressed_bytes=1 << 30, max_archive_entries=1_000)
TITLES = ("Nom", "Montant")


def read(tmp_path: Path, content: bytes | str, **more: Any) -> list[Sheet]:
    is_csv = isinstance(content, str) or not content.startswith(b"PK")
    path = tmp_path / "table"
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    return read_tables(path, "csv" if is_csv else "xlsx", LIMITS, **more)


def column(sheet: Sheet, name: str) -> tuple[str, str | None, list[Any]]:
    names = [one.name for one in sheet.table.columns]
    place = names.index(name)
    found = sheet.table.columns[place]
    return found.kind, found.unit, list(sheet.table.values(place))


def test_a_workbook_is_read_as_it_was_saved(tmp_path: Path) -> None:
    """Formats, results of formulas, hidden rows and columns: exact, and nothing is run."""
    rows = [
        row(1, text("Impayés 2026")),
        row(3, text("Nom"), text("Dû"), text("Échéance"), text("Taux"), text("Reste")),
        row(
            4,
            text("Awa"),
            number("1234.5600000000001", "euro"),
            number("46115", "date"),
            number("0.125", "percent"),
            formula("B4*2", "0.30000000000000004"),
        ),
        row(
            5,
            text('=HYPERLINK("http://mal.example")'),
            number("-3", "accounting"),
            number("46115.5", "date"),
            number("1", "percent"),
            formula("WEBSERVICE(A1)", None),
            hidden=True,
        ),
        row(6, text("Total"), number("1231.56", "euro")),
    ]
    macro = {"xl/vbaProject.bin": "Shell", "xl/externalLinks/externalLink1.xml": "<x/>"}
    content = workbook(
        ("Impayés", rows),
        before='<cols><col min="2" max="2" hidden="1"/></cols>',
        after='<mergeCells><mergeCell ref="A1:B1"/></mergeCells>',
        more=macro,
    )
    (sheet,) = read(tmp_path, content, first=2)
    assert sheet.table.name == "Impayés"
    assert column(sheet, "Dû") == ("number", "€", [Decimal("1234.56"), Decimal("-3")])
    day = datetime(2026, 4, 3)
    assert column(sheet, "Échéance") == ("date", None, [day, day.replace(hour=12)])
    assert column(sheet, "Taux") == ("number", "%", [Decimal("12.5"), Decimal(100)])
    assert column(sheet, "Reste")[2] == [Decimal("0.3"), Doubt("", "no_result")]
    assert column(sheet, "Nom")[2][1] == '=HYPERLINK("http://mal.example")'
    assert (sheet.above, sheet.hidden_rows, sheet.hidden_columns) == (1, 1, ("Dû",))
    assert sheet.merged == 1 and sheet.titled and not sheet.hidden
    assert [table_and_line(one.lines[0]) for one in sheet.table.rows] == [(2, 4), (2, 5)]
    (total,) = sheet.table.aside
    assert (total.line, total.written, total.why) == (6, "Total", "total_row")


def test_an_ambiguous_value_is_never_guessed(tmp_path: Path) -> None:
    """Even when the rest of its column leans to one side."""
    content = "Nom;Montant\na;1.234,00\nb;1,234\nc;12,5\nd;1 234\ne;n.c.\nf;0,125\ng;7\n"
    (sheet,) = read(tmp_path, content)
    kind, unit, values = column(sheet, "Montant")
    assert (kind, unit) == ("number", None)
    assert values == [
        Decimal(1234),
        Doubt("1,234", "two_readings"),
        Decimal("12.5"),
        Decimal(1234),
        Doubt("n.c.", "not_a_number"),
        Decimal("0.125"),
        Decimal(7),
    ]


@pytest.mark.parametrize(
    ("dates", "expected"),
    [
        # Nothing tells: both readings exist.
        (["03/04/2026", "05/05/2026"], [None, "05/05/2026"]),
        (["03/04/2026", "25/04/2026"], ["03/04/2026", "25/04/2026"]),
        (["03/04/2026", "04/25/2026"], ["04/03/2026", "25/04/2026"]),
        (["03/04/2026", "25/04/2026", "04/25/2026"], [None, "25/04/2026", "25/04/2026"]),
        (["2026-04-03", "3 avril 2026", "03/04/26"], ["03/04/2026", "03/04/2026", None]),
        (["31/02/2026", "2026-02-31"], [None, None]),
    ],
)
def test_a_date_is_read_when_its_column_proves_it(
    tmp_path: Path, dates: list[str], expected: list[str | None]
) -> None:
    (sheet,) = read(tmp_path, "Nom;Le\n" + "".join(f"x;{one}\n" for one in dates))
    kind, _, values = column(sheet, "Le")
    assert kind == "date"
    assert [None if isinstance(v, Doubt) else written(v) for v in values] == expected


def test_two_currencies_make_two_columns(tmp_path: Path) -> None:
    content = "Nom;Montant\na;12 €\nb;$3.50\nc;7\n"
    (sheet,) = read(tmp_path, content)
    lost = Doubt("7", "no_unit")
    assert [c.name for c in sheet.table.columns] == ["Nom", "Montant ($)", "Montant (€)"]
    assert column(sheet, "Montant (€)") == ("number", "€", [Decimal(12), None, lost])
    assert column(sheet, "Montant ($)") == ("number", "$", [None, Decimal("3.50"), lost])


def test_the_unit_and_the_scale_of_a_title_count(tmp_path: Path) -> None:
    content = "Nom;Budget (k€);Poids\na;12;3 kg\nb;1,5 M€;4 kg\nc;5 €;5\nd;8;6\ne;9;7\n"
    (sheet,) = read(tmp_path, content)
    kind, unit, values = column(sheet, "Budget (k€)")
    assert (kind, unit) == ("number", "k€")
    assert values[:3] == [Decimal(12), Decimal(1500), Doubt("5 €", "two_readings")]
    assert column(sheet, "Poids")[1] == "kg"


@pytest.mark.parametrize("delimiter", [";", "\t", ",", "|"])
def test_every_usual_csv_is_read(tmp_path: Path, delimiter: str) -> None:
    lines = [["Élève", "Code"], ["Zoé", "007"], ['Léa "L"', "0612"], ["", ""], ["Ana", "12"]]
    content = "\r\n".join(
        delimiter.join('"' + cell.replace('"', '""') + '"' for cell in line) for line in lines
    )
    for encoding in ("utf-8-sig", "cp1252"):
        (sheet,) = read(tmp_path, content.encode(encoding))
        assert column(sheet, "Élève")[2] == ["Zoé", 'Léa "L"', "Ana"]
        assert column(sheet, "Code") == ("text", None, ["007", "0612", "12"])  # not a number


def test_a_table_without_titles_loses_no_row(tmp_path: Path) -> None:
    (sheet,) = read(tmp_path, "Awa;12,5\nBob;7\n")
    assert not sheet.titled and len(sheet.table.rows) == 2
    assert [c.name for c in sheet.table.columns] == ["Colonne A", "Colonne B"]


def test_each_sheet_is_a_table_and_names_are_distinct(tmp_path: Path) -> None:
    rows = [row(1, text("A"), text("A")), row(2, text("x"), number("1"))]
    content = workbook(("Un", rows), ("Vide", []), ("Trois", rows), hidden=["Trois"])
    found = read(tmp_path, content)
    assert [(s.place, s.table.name, s.hidden) for s in found] == [
        (0, "Un", False),
        (2, "Trois", True),
    ]
    assert [c.name for c in found[0].table.columns] == ["A", "A (2)"]
    assert [s.place for s in read(tmp_path, content, only=[2])] == [2]


def test_a_limit_refuses_the_whole_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-2: 50,001 rows, 101 columns, 6 tables, too many cells: never a part."""

    def refused(content: bytes | str, **more: Any) -> str:
        with pytest.raises(TableRefused) as caught:
            read(tmp_path, content, **more)
        return caught.value.reason

    header = "Nom;Montant\n"
    assert len(read(tmp_path, header + "a;1\n" * 50_000)[0].table.rows) == 50_000
    assert refused(header + "a;1\n" * 50_001) == "too_large"
    assert (
        len(read(tmp_path, ";".join(["a"] * 100) + "\n" + "b;" * 99 + "b")[0].table.columns) == 100
    )
    assert refused(";".join(["a"] * 101) + "\n" + "b;" * 100 + "b") == "too_large"
    assert refused(header + "a;1\n" * 10, budget=Budget(21)) == "too_large"
    rows = [row(1, text("A")), row(2, text("x"))]
    assert len(read(tmp_path, workbook(*[(f"F{n}", rows) for n in range(5)]))) == 5
    six = workbook(*[(f"F{n}", rows) for n in range(6)])
    assert refused(six) == "too_many_tables"
    assert refused(workbook(*[(f"F{n}", rows) for n in range(3)]), first=3) == "too_many_tables"


def test_a_hostile_file_is_refused_and_says_nothing(tmp_path: Path) -> None:
    good = workbook(("Un", [row(1, text("A")), row(2, text("x"))]))
    bomb = "<!DOCTYPE x [<!ENTITY a 'aaaa'>]><worksheet><sheetData/></worksheet>"
    outside = (
        '<Relationships><Relationship Id="rId1" TargetMode="External"'
        ' Type="x/worksheet" Target="http://mal.example/s.xml"/></Relationships>'
    )
    for content in (
        b"PK not a package",
        workbook(("Un", []), more={"xl/worksheets/sheet1.xml": bomb}),
        workbook(("Un", []), more={"xl/worksheets/sheet1.xml": "<worksheet><sheetData>"}),
        good[: len(good) // 2],
    ):
        with pytest.raises(TableRefused) as caught:
            read(tmp_path, content)
        assert caught.value.reason == "unreadable"
        assert caught.value.__cause__ is None
    assert read(tmp_path, workbook(("Un", []), more={"xl/_rels/workbook.xml.rels": outside})) == []
    locked = io.BytesIO(good)
    with zipfile.ZipFile(locked) as archive:
        assert archive.namelist()


def test_the_formats_of_numbers() -> None:
    kinds = {
        "General": "plain",
        "yyyy-mm-dd hh:mm:ss.000": "date",
        "mmm yy": "date",
        '"d"0': "plain",
        "[Red]-0.00%": "percent",
        "[h]:mm:ss": "time",
        "0.00E+00": "plain",
        "[$-40C]d mmmm yyyy;@": "date",
    }
    assert {code: sheet_reader._style(code)[0] for code in kinds} == kinds
