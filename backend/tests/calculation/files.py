"""Excel files written by hand for the tests (spec 035): what a real one may hold, and what no
library would write."""

import io
import zipfile
from collections.abc import Sequence
from xml.sax.saxutils import escape

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_DOCUMENT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"

# The formats, by the number that a cell gives.
FORMATS = {
    "date": "dd/mm/yyyy",
    "euro": '#,##0.00\\ "€"',
    "dollar": "[$$-409]#,##0.00",
    "percent": "0.0%",
    "accounting": "_-* #,##0.00\\ [$€-40C]_-;\\-* #,##0.00\\ [$€-40C]_-",
    "weight": '0.0" kg"',
    "time": "hh:mm",
}
STYLES = ["", *FORMATS]


def text(value: str) -> str:
    return f't="inlineStr"><is><t>{escape(value)}</t></is>'


def number(value: str, style: str = "") -> str:
    return f's="{STYLES.index(style)}"><v>{value}</v>'


def formula(code: str, result: str | None) -> str:
    value = "" if result is None else f"<v>{result}</v>"
    return f"><f>{escape(code)}</f>{value}"


def row(line: int, *cells: str | None, hidden: bool = False) -> str:
    """`cells`: what follows the name of the cell (`text`, `number`, `formula`), or nothing."""
    written = "".join(
        f'<c r="{chr(65 + place)}{line}" {cell}</c>'
        for place, cell in enumerate(cells)
        if cell is not None
    )
    return f'<row r="{line}"{' hidden="1"' if hidden else ""}>{written}</row>'


def workbook(
    *sheets: tuple[str, Sequence[str]],
    before: str = "",
    after: str = "",
    hidden: Sequence[str] = (),
    more: dict[str, str] | None = None,
) -> bytes:
    """`before` and `after`: what surrounds the rows of every sheet; `more`: other parts."""
    entries, relations = "", ""
    parts: dict[str, str] = {}
    for n, (name, rows) in enumerate(sheets, 1):
        state = ' state="hidden"' if name in hidden else ""
        entries += f'<sheet name="{escape(name)}" sheetId="{n}"{state} r:id="rId{n}"/>'
        relations += (
            f'<Relationship Id="rId{n}" Type="{_DOCUMENT}/worksheet"'
            f' Target="worksheets/sheet{n}.xml"/>'
        )
        parts[f"xl/worksheets/sheet{n}.xml"] = (
            f'<worksheet xmlns="{_MAIN}">{before}<sheetData>{"".join(rows)}</sheetData>{after}'
            "</worksheet>"
        )
    relations += f'<Relationship Id="rIdS" Type="{_DOCUMENT}/styles" Target="styles.xml"/>'
    formats = "".join(
        f'<numFmt numFmtId="{164 + n}" formatCode="{escape(code, {chr(34): "&quot;"})}"/>'
        for n, code in enumerate(FORMATS.values())
    )
    used = "".join(f'<xf numFmtId="{164 + n}"/>' for n in range(len(FORMATS)))
    parts |= {
        "[Content_Types].xml": "<Types/>",
        "_rels/.rels": f'<Relationships xmlns="{_PACKAGE}"><Relationship Id="r"'
        f' Type="{_DOCUMENT}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{_MAIN}" xmlns:r="{_DOCUMENT}">'
        f"<sheets>{entries}</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{_PACKAGE}">{relations}'
        "</Relationships>",
        "xl/styles.xml": f'<styleSheet xmlns="{_MAIN}"><numFmts>{formats}</numFmts>'
        f'<cellStyleXfs><xf numFmtId="14"/></cellStyleXfs><cellXfs><xf numFmtId="0"/>{used}'
        "</cellXfs></styleSheet>",
    }
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in (parts | (more or {})).items():
            archive.writestr(name, content)
    return package.getvalue()
