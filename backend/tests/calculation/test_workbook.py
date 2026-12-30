"""The Excel file: real values, nothing that acts, and none given if one value differs (AC-8)."""

import io
import zipfile
from dataclasses import replace
from datetime import datetime
from decimal import Decimal

import openpyxl
import pytest

from app.calculation import workbook
from app.calculation.values import Row
from app.calculation.workbook import INCOMPLETE, LAST_SHEET, Page, WorkbookRefused, check, write
from tests.calculation.tables import table

NOW = datetime(2026, 12, 30, 9, 0)
TABLE = table(
    "Total par client",
    ["Client", "Montant €", "Part %", "Le @", "Code #"],
    [
        ["Dupont", "1234.5", "12.5", "2026-03-31", "1"],
        ['=HYPERLINK("http://piege.test")', "-0.05", None, "2026-03-31T15:30", "2"],
        ["+33 1 <b> & fils", "1000000", "100", None, "12345678901234567890"],
        ["@SUM(A1)", None, None, "1899-05-02", None],
        [None, None, None, None, None],
    ],
)
PAGE = Page("Total par client", TABLE, ["Sources :", "- ventes.xlsx", "=1+1"], incomplete=True)


def test_the_file_holds_real_values_and_nothing_that_acts() -> None:
    data = write([PAGE, replace(PAGE, incomplete=False)], now=NOW)

    book = openpyxl.load_workbook(io.BytesIO(data))
    assert book.sheetnames == ["Total par client", "Total par client (2)", LAST_SHEET]
    first = book.worksheets[0]
    assert first["A1"].value == INCOMPLETE
    assert [cell.value for cell in first[3]] == ["Client", "Montant (€)", "Part (%)", "Le", "Code"]
    assert [cell.value for cell in first[4]] == ["Dupont", 1234.5, 12.5, datetime(2026, 3, 31), 1]
    assert first["B4"].number_format == "#,##0.00"
    assert first["D4"].is_date and first["D5"].value == datetime(2026, 3, 31, 15, 30)
    assert (first["A5"].value, first["A5"].data_type) == ('=HYPERLINK("http://piege.test")', "s")
    assert (first["A7"].value, first["A7"].data_type) == ("@SUM(A1)", "s")
    # Excel would change the first and does not know the second: written as texts.
    assert first["E6"].data_type == "s" and first["D7"].value == "02/05/1899"
    assert book.worksheets[1]["A1"].value == "Client"
    assert "=1+1" in [row[0].value for row in book.worksheets[2].iter_rows()]

    with zipfile.ZipFile(io.BytesIO(data)) as package:
        names = package.namelist()
        assert not [n for n in names if "vba" in n or "drawing" in n or "external" in n]
        assert all(b"<f>" not in package.read(n) for n in names if "worksheets" in n)


def _with(data: bytes, part: str, old: bytes, new: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as before, zipfile.ZipFile(out, "w") as after:
        for name in before.namelist():
            content = before.read(name)
            if name == part:
                assert old in content
                content = content.replace(old, new, 1)
            after.writestr(name, content)
    return out.getvalue()


def test_a_damaged_file_is_not_given(monkeypatch: pytest.MonkeyPatch) -> None:
    sheet = "xl/worksheets/sheet1.xml"
    data = write([PAGE], now=NOW)
    names = ["Total par client", LAST_SHEET]
    check(data, [PAGE], names)
    more = io.BytesIO(data)
    with zipfile.ZipFile(more, "a") as package:
        package.writestr("xl/vbaProject.bin", b"x")
    damaged = [
        _with(data, sheet, b"1234.5", b"1234.6"),
        _with(data, sheet, b"Dupont", b"Durand"),
        _with(data, sheet, b"<v>12.5</v>", b"<f>1+1</f><v>12.5</v>"),
        _with(data, "xl/worksheets/sheet2.xml", b"ventes.xlsx", b"achats.xlsx"),
        more.getvalue(),
        data[:-200],
    ]
    for one in damaged:
        with pytest.raises(WorkbookRefused):
            check(one, [PAGE], names)
    other = replace(PAGE, table=replace(TABLE, rows=[*TABLE.rows, Row((Decimal(1),) * 5, ())]))
    with pytest.raises(WorkbookRefused):
        check(data, [other], names)

    monkeypatch.setattr(workbook, "MAX_BYTES", 100)
    with pytest.raises(WorkbookRefused):
        write([PAGE], now=NOW)


def test_the_names_of_the_sheets_are_those_that_excel_allows() -> None:
    titles = ["Ventes [2026]: a/b*?", "x" * 60, "", "calculs et sources"]
    names = openpyxl.load_workbook(
        io.BytesIO(write([replace(PAGE, title=title) for title in titles], now=NOW))
    ).sheetnames
    assert names[0] == "Ventes 2026 a b"
    assert all(len(name) <= 31 for name in names)
    assert len({name.casefold() for name in names}) == 5
