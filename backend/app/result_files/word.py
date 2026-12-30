"""The Word file of a result (spec 036, plan P3; FR-2, FR-3, FR-8, FR-11, FR-14, FR-17).

Real styles, one numbering for each list, a header row that comes back on every page, and a
direction for each block. The empty file of the library is cleaned first: it has a picture, a piece
of XML and properties of its own.
"""

import io
import struct
import zlib
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any, Final

from docx import Document
from docx.document import Document as Word
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Pt, RGBColor
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph as WordParagraph

from app.result_files.charts import (
    COLOURS,
    CURVE_SIZE,
    SIGNS,
    Drawing,
    curve_picture,
    drawings_of,
)
from app.result_files.content import (
    Block,
    Code,
    Content,
    Heading,
    Item,
    Paragraph,
    Run,
    Runs,
    TableBlock,
    column_groups,
    is_right_to_left,
    plain,
)
from app.schemas.answer_blocks import AnswerBlock

FONT: Final = "Arial"
MONO: Final = "Courier New"
INCOMPLETE: Final = "Résultat incomplet"
CONFIDENTIAL: Final = "Confidentiel"
SOURCES: Final = "Sources"
_WIDTH: Final = Pt(468)  # between the margins of a page
_DEEPEST: Final = 9  # levels of a list
_FEW_COLUMNS: Final = 6  # beyond, smaller letters
_MOST_COLUMNS: Final = 9
# What comes after « w:bidi » in the properties of a paragraph: their order counts.
_AFTER_BIDI: Final = (
    *("w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing"),
    *("w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment"),
    *("w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr"),
    "w:pPrChange",
)


def write(content: Content, charts: Sequence[AnswerBlock]) -> bytes:
    document = _empty(content)
    numbering = _Numbering(document)
    title = document.add_paragraph(style="Title")
    _fill(title, [Run(content.title)])
    if content.incomplete:
        _fill(document.add_paragraph(style="Forge Notice"), [Run(INCOMPLETE)])
    tables = 0
    for block in content.blocks:
        if isinstance(block, TableBlock):
            tables += 1
            for drawing in drawings_of(block, tables, charts):
                _draw(document, drawing)
            _table(document, block)
        else:
            _write(document, numbering, block)
    if content.sources:
        _fill(document.add_paragraph(style="Heading 1"), [Run(SOURCES)])
        for source in content.sources:
            _fill(document.add_paragraph(), [Run(f"[{source.n}] {source.title}")])
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def texts(content: Content, charts: Sequence[AnswerBlock]) -> list[str]:
    """What the file must say, paragraph by paragraph: `check` compares both."""
    said = [content.title]
    if content.incomplete:
        said.append(INCOMPLETE)
    tables = 0
    for block in content.blocks:
        match block:
            case TableBlock():
                tables += 1
                for drawing in drawings_of(block, tables, charts):
                    said += _said(drawing)
                for columns in column_groups(block.width, _MOST_COLUMNS):
                    for row in (block.header, *block.rows):
                        said += [plain(row[n]) if n < len(row) else "" for n in columns]
            case Code(text=text):
                said.append(text)
            case Heading() | Paragraph() | Item():
                said.append(plain(block.runs))
    if content.sources:
        said.append(SOURCES)
        said += [f"[{source.n}] {source.title}" for source in content.sources]
    return [text for text in said if text]


def _said(drawing: Drawing) -> list[str]:
    said = [drawing.label, _legend_text(drawing)]
    if drawing.kind == "bars":
        for row, name in drawing.rows:
            said += [name, *(one.values[row][0] for one in drawing.series if row in one.values)]
    return said


# --- the empty file ---


def _empty(content: Content) -> Word:
    document = Document()
    package = document.part.package
    for key, relation in list(package.rels.items()):  # the thumbnail of the library
        if relation.reltype.endswith("/thumbnail"):
            del package.rels[key]
    for key, relation in list(document.part.rels.items()):
        if relation.reltype.endswith(("/customXml", "/stylesWithEffects")):
            del document.part.rels[key]
    properties = document.core_properties
    for name in ("author", "comments", "keywords", "last_modified_by", "subject", "title"):
        setattr(properties, name, "")
    properties.created = properties.modified = datetime(2000, 1, 1, tzinfo=UTC)
    properties.revision = 1
    _styles(document)
    section = document.sections[0]
    section.page_width, section.page_height = Emu(7560310), Emu(10692130)  # A4
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Pt(63.6))
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    if content.confidential:
        header = section.header.paragraphs[0]
        header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        _fill(header, [Run(CONFIDENTIAL, bold=True)], direction=False)
    return document


def _styles(document: Word) -> None:
    styles = document.styles
    shapes: tuple[tuple[str, float, bool, float, float], ...] = (
        ("Normal", 11, False, 0, 8),
        ("Title", 24, True, 0, 14),
        ("Heading 1", 17, True, 18, 6),
        ("Heading 2", 14, True, 14, 5),
        ("Heading 3", 12, True, 12, 4),
        ("Header", 9, False, 0, 0),
        ("Footer", 9, False, 0, 0),
    )
    for name, size, bold, before, after in shapes:
        _shape(styles[name], size, bold, before, after)
    line = styles["Title"].element.pPr.find(qn("w:pBdr"))
    if line is not None:
        styles["Title"].element.pPr.remove(line)
    shapes = (
        ("Forge Notice", 11, True, 0, 12),
        ("Forge Quote", 11, False, 0, 8),
        ("Forge Code", 9.5, False, 0, 10),
        ("Forge Cell", 10, False, 2, 2),
        ("Forge Drawing", 10, True, 10, 4),
        ("Forge Item", 11, False, 0, 4),
    )
    for name, size, bold, before, after in shapes:
        style = styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = styles["Normal"]
        _shape(style, size, bold, before, after, MONO if name == "Forge Code" else FONT)
    styles["Forge Quote"].font.italic = True
    styles["Forge Quote"].paragraph_format.left_indent = Pt(24)
    styles["Forge Drawing"].paragraph_format.keep_with_next = True


def _shape(
    style: Any, size: float, bold: bool, before: float, after: float, font: str = FONT
) -> None:
    properties = style.element.get_or_add_rPr()
    fonts = properties.get_or_add_rFonts()
    for key in list(fonts.attrib):
        del fonts.attrib[key]
    for key in ("ascii", "hAnsi", "cs", "eastAsia"):
        fonts.set(qn(f"w:{key}"), font)
    style.font.size, style.font.bold, style.font.italic = Pt(size), bold, False
    style.font.cs_bold = bold
    style.font.color.rgb = RGBColor(0x1A, 0x1A, 0x1A)
    small = properties.find(qn("w:szCs"))
    if small is None:
        small = OxmlElement("w:szCs")
        properties.find(qn("w:sz")).addnext(small)
    small.set(qn("w:val"), str(int(size * 2)))
    spacing = style.paragraph_format
    spacing.space_before, spacing.space_after, spacing.line_spacing = Pt(before), Pt(after), 1.15


# --- the blocks ---


def _write(document: Word, numbering: "_Numbering", block: Block) -> None:
    match block:
        case Heading(level=level, runs=runs):
            _fill(document.add_paragraph(style=f"Heading {level}"), runs)
        case Item():
            paragraph = document.add_paragraph(style="Forge Item")
            numbering.count(paragraph, block)
            _fill(paragraph, block.runs)
        case Paragraph(runs=runs, quote=quote, indent=indent):
            paragraph = document.add_paragraph(style="Forge Quote" if quote else "Normal")
            if indent:
                paragraph.paragraph_format.left_indent = Pt(18 * min(indent, _DEEPEST) + 18)
            _fill(paragraph, runs)
        case Code(text=text):
            paragraph = document.add_paragraph(style="Forge Code")
            _shade(paragraph._p.get_or_add_pPr(), "F3F3F3", before="w:tabs")
            _fill(paragraph, [Run(text)], direction=False)
        case _:
            _line(document.add_paragraph())


def _fill(paragraph: WordParagraph, runs: Iterable[Run], *, direction: bool = True) -> None:
    """The runs, as they are; a block starts on the side of its first letter."""
    runs = tuple(runs)
    backwards = direction and is_right_to_left(plain(runs))
    if backwards:
        paragraph._p.get_or_add_pPr().insert_element_before(OxmlElement("w:bidi"), *_AFTER_BIDI)
    for run in runs:
        written = paragraph.add_run(run.text)
        font = written.font
        if run.bold:
            font.bold = font.cs_bold = True
        if run.italic:
            font.italic = font.cs_italic = True
        if run.strike:
            font.strike = True
        if run.mono:
            font.name = MONO
        if run.source is not None:
            font.size = Pt(8.5)
        if backwards:
            font.rtl = True


def _line(paragraph: WordParagraph) -> None:
    border = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for key, value in (("val", "single"), ("sz", "6"), ("space", "1"), ("color", "BFBFBF")):
        bottom.set(qn(f"w:{key}"), value)
    border.append(bottom)
    paragraph._p.get_or_add_pPr().append(border)


def _shade(properties: Any, colour: str, *, before: str) -> None:
    shade = OxmlElement("w:shd")
    for key, value in (("val", "clear"), ("color", "auto"), ("fill", colour)):
        shade.set(qn(f"w:{key}"), value)
    properties.insert_element_before(shade, before, "w:suppressAutoHyphens", *_AFTER_BIDI)


class _Numbering:
    """One definition of bullets and one of numbers, and for each list a count of its own."""

    def __init__(self, document: Word) -> None:
        self._root = document.part.numbering_part.element
        for child in list(self._root):
            self._root.remove(child)
        self._groups: dict[tuple[int, int], int] = {}
        for ordered in (False, True):
            self._root.append(self._definition(ordered))

    @staticmethod
    def _definition(ordered: bool) -> Any:
        definition = OxmlElement("w:abstractNum")
        definition.set(qn("w:abstractNumId"), str(int(ordered)))
        for level in range(_DEEPEST):
            one = OxmlElement("w:lvl")
            one.set(qn("w:ilvl"), str(level))
            for name, value in (
                ("start", "1"),
                ("numFmt", "decimal" if ordered else "bullet"),
                ("lvlText", f"%{level + 1}." if ordered else "•"),
                ("lvlJc", "left"),
            ):
                setting = OxmlElement(f"w:{name}")
                setting.set(qn("w:val"), value)
                one.append(setting)
            properties, indent = OxmlElement("w:pPr"), OxmlElement("w:ind")
            indent.set(qn("w:left"), str(360 * (level + 1) + 60))
            indent.set(qn("w:hanging"), "360")
            properties.append(indent)
            one.append(properties)
            definition.append(one)
        return definition

    def count(self, paragraph: WordParagraph, item: Item) -> None:
        level = min(item.level, _DEEPEST - 1)
        key = (item.group, level)
        if key not in self._groups:
            self._groups[key] = len(self._groups) + 1
            self._root.append(self._list(self._groups[key], level, item.number))
        properties = paragraph._p.get_or_add_pPr().get_or_add_numPr()
        properties.get_or_add_ilvl().val = level
        properties.get_or_add_numId().val = self._groups[key]

    @staticmethod
    def _list(id_: int, level: int, number: int | None) -> Any:
        one, definition = OxmlElement("w:num"), OxmlElement("w:abstractNumId")
        one.set(qn("w:numId"), str(id_))
        definition.set(qn("w:val"), str(int(number is not None)))
        one.append(definition)
        if number is not None:
            again, start = OxmlElement("w:lvlOverride"), OxmlElement("w:startOverride")
            again.set(qn("w:ilvl"), str(level))
            start.set(qn("w:val"), str(number))
            again.append(start)
            one.append(again)
        return one


# --- tables and drawings ---


def _table(document: Word, block: TableBlock) -> None:
    for columns in column_groups(block.width, _MOST_COLUMNS):
        _columns(document, block, columns)


def _columns(document: Word, block: TableBlock, columns: Sequence[int]) -> None:
    rows = [
        [row[n] if n < len(row) else () for n in columns] for row in (block.header, *block.rows)
    ]
    table = document.add_table(len(rows), len(columns), style="Table Grid")
    if is_right_to_left(" ".join(plain(cell) for cell in block.header)):
        _backwards(table)
    _repeat(table.rows[0]._tr)
    for place, (written, given) in enumerate(zip(table.rows, rows, strict=True)):
        written._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for cell, runs in zip(written.cells, given, strict=False):
            _cell(cell, runs, header=place == 0, small=len(columns) > _FEW_COLUMNS)
    document.add_paragraph().paragraph_format.space_after = Pt(4)


def _repeat(row: Any) -> None:
    row.get_or_add_trPr().append(OxmlElement("w:tblHeader"))


def _backwards(table: Table) -> None:
    properties = table._tbl.tblPr
    style = properties.find(qn("w:tblStyle"))
    style.addnext(OxmlElement("w:bidiVisual"))


def _cell(cell: _Cell, runs: Runs, *, header: bool, small: bool) -> None:
    paragraph = cell.paragraphs[0]
    paragraph.style = "Forge Cell"
    if header:
        shade = OxmlElement("w:shd")
        for key, value in (("val", "clear"), ("color", "auto"), ("fill", "EDEDED")):
            shade.set(qn(f"w:{key}"), value)
        cell._tc.get_or_add_tcPr().append(shade)
    _fill(paragraph, runs)
    for run in paragraph.runs:
        if header:
            run.font.bold = run.font.cs_bold = True
        if small:
            run.font.size = Pt(8)


def _legend_text(drawing: Drawing) -> str:
    """« ● Ventes   ■ Retours »."""
    return "   ".join(f"{SIGNS[n % len(SIGNS)]} {one.name}" for n, one in enumerate(drawing.series))


def _draw(document: Word, drawing: Drawing) -> None:
    _fill(document.add_paragraph(style="Forge Drawing"), [Run(drawing.label)])
    legend = document.add_paragraph()
    legend.paragraph_format.keep_with_next = True
    if is_right_to_left(_legend_text(drawing)):
        legend._p.get_or_add_pPr().insert_element_before(OxmlElement("w:bidi"), *_AFTER_BIDI)
    for n, one in enumerate(drawing.series):
        sign = legend.add_run(f"{'   ' if n else ''}{SIGNS[n % len(SIGNS)]}")
        sign.font.color.rgb = RGBColor.from_string(COLOURS[n % len(COLOURS)])
        legend.add_run(f" {one.name}")
    if drawing.kind == "curve":
        paragraph = document.add_paragraph()
        height = Emu(int(_WIDTH * CURVE_SIZE[1] / CURVE_SIZE[0]))
        _picture(paragraph, curve_picture(drawing), _WIDTH, height, drawing.label)
    else:
        _bars(document, drawing)


def _bars(document: Word, drawing: Drawing) -> None:
    """A table without borders: the name, the bar on its side of the zero, the value."""
    least, greatest = drawing.span
    length = _WIDTH * 0.5
    scale = length / ((greatest - least) or 1)
    negative, positive = int(-least * scale), int(greatest * scale)
    widths = [int(_WIDTH * 0.28), negative, positive, int(_WIDTH * 0.22)]
    sides = [place for place in (1, 2) if widths[place]]
    kept = [0, *sides, 3]
    lines = [
        (name if first else "", n, one.values[row])
        for row, name in drawing.rows
        for first, (n, one) in _first_of(
            [(n, one) for n, one in enumerate(drawing.series) if row in one.values]
        )
    ]
    table = document.add_table(len(lines), len(kept))
    table.autofit = False
    for place, kept_place in enumerate(kept):
        table.columns[place].width = Emu(widths[kept_place])
    for written, (name, n, (text, value)) in zip(table.rows, lines, strict=True):
        written._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for place, cell in enumerate(written.cells):
            cell.width = Emu(widths[kept[place]])
            cell.paragraphs[0].style = "Forge Cell"
        if name:
            _fill(written.cells[0].paragraphs[0], [Run(name)])
        _fill(written.cells[-1].paragraphs[0], [Run(text)])
        side = 1 if value < 0 else 2
        size = int(abs(float(value)) * scale)
        if size > 0 and side in sides:
            paragraph = written.cells[1 + sides.index(side)].paragraphs[0]
            if side == 1:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            label = f"{drawing.series[n].name} : {text}"
            _picture(paragraph, _plain_picture(COLOURS[n % len(COLOURS)]), size, Pt(11), label)
    _without_padding(table, sides)
    document.add_paragraph().paragraph_format.space_after = Pt(4)


def _first_of[T](items: Sequence[T]) -> list[tuple[bool, T]]:
    return [(place == 0, item) for place, item in enumerate(items)]


def _without_padding(table: Table, places: Sequence[int]) -> None:
    """The bars of both sides touch the same zero."""
    for row in table.rows:
        for place, _ in enumerate(places):
            margins = OxmlElement("w:tcMar")
            for side in ("left", "right"):
                margin = OxmlElement(f"w:{side}")
                margin.set(qn("w:w"), "0")
                margin.set(qn("w:type"), "dxa")
                margins.append(margin)
            row.cells[1 + place]._tc.get_or_add_tcPr().append(margins)


def _picture(paragraph: WordParagraph, data: bytes, width: int, height: int, label: str) -> None:
    shape: Any = paragraph.add_run().add_picture(io.BytesIO(data), Emu(width), Emu(height))
    shape._inline.docPr.set("descr", label)
    shape._inline.docPr.set("name", "Graphique")
    shape._inline.graphic.graphicData.pic.nvPicPr.cNvPr.set("name", "Graphique")


def _plain_picture(colour: str) -> bytes:
    """A small PNG of one colour, stretched to the length of a bar."""
    side = 8
    rows = (b"\x00" + bytes.fromhex(colour) * side) * side

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    head = struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )
