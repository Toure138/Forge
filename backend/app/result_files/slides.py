"""The PowerPoint file of a result (spec 036, plan P4 and P5; FR-4 to FR-8, FR-11, FR-14, FR-17).

It draws what `layout` decided, at the place it decided, and chooses nothing. The empty file of the
library is cleaned and widened first.
"""

import io
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Final

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Pt

from app.result_files.charts import (
    COLOURS,
    CURVE_SIZE,
    SIGNS,
    Drawing,
    curve_picture,
)
from app.result_files.content import Content, Run, Runs, is_right_to_left, plain
from app.result_files.layout import (
    CELL_MARGIN,
    CELL_PADDING,
    HEIGHT,
    INDENT,
    LINE,
    TEXT_SIZE,
    WIDTH,
    Drawn,
    Rows,
    Slide,
    Text,
    width_of,
    wrap,
)
from app.result_files.word import CONFIDENTIAL, FONT, INCOMPLETE, MONO

_LEFT: Final = 48.0
_TOP: Final = 124.0
_FOOT: Final = 494.0
_TITLE_ONLY: Final = 5  # the layout of the library with a title and nothing else
_GRID: Final = "{5940675A-B579-460E-94D1-54222C63F5DA}"  # a table with simple borders
_INK: Final = RGBColor(0x1A, 0x1A, 0x1A)
_GREY: Final = RGBColor(0x55, 0x55, 0x55)


def write(content: Content, slides: Sequence[Slide]) -> bytes:
    deck = _empty()
    layout = deck.slide_layouts[_TITLE_ONLY]
    for place, slide in enumerate(slides):
        page = deck.slides.add_slide(layout)
        _title(page, slide, first=place == 0)
        if place == 0:
            _opening(page, content, slide)
        else:
            _pieces(page, slide)
        _foot(page, slide, place + 1, content.confidential)
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def texts(content: Content, slides: Sequence[Slide]) -> list[list[str]]:
    """What each slide must say, paragraph by paragraph: `check` compares both."""
    said = []
    for place, slide in enumerate(slides):
        one = [slide.title]
        if place == 0:
            one += [slide.subtitle, INCOMPLETE if content.incomplete else ""]
        for piece in slide.pieces:
            match piece:
                case Text(runs=runs, sign=sign):
                    one += [sign, *plain(runs).split("\n")]
                case Rows(header=header, rows=rows):
                    one += [plain(cell) for row in (header, *rows) for cell in row]
                case Drawn(drawing=drawing):
                    one += _said(drawing)
        one.append(_sources(slide.sources))
        one += [CONFIDENTIAL] if content.confidential else []
        one += [str(place + 1)] if place else []
        said.append([text for text in one if text.strip()])
    return said


def _said(drawing: Drawing) -> list[str]:
    said = [drawing.label, _legend(drawing)]
    if drawing.kind == "bars":
        for row, name in drawing.rows:
            said += [name, *(one.values[row][0] for one in drawing.series if row in one.values)]
    return said


def _legend(drawing: Drawing) -> str:
    return "   ".join(f"{SIGNS[n % len(SIGNS)]} {one.name}" for n, one in enumerate(drawing.series))


def _sources(numbers: Sequence[int]) -> str:
    """« Sources : 1 à 4, 7 »."""
    if not numbers:
        return ""
    groups: list[list[int]] = []
    for n in numbers:
        if groups and groups[-1][-1] == n - 1:
            groups[-1].append(n)
        else:
            groups.append([n])
    written = [
        f"{one[0]} à {one[-1]}" if len(one) > 2 else ", ".join(str(n) for n in one)
        for one in groups
    ]
    return f"{'Sources' if len(numbers) > 1 else 'Source'} : {', '.join(written)}"


# --- the empty file ---


def _empty() -> Any:
    deck = Presentation()
    package = deck.part.package
    for owner in (package, deck.part):
        for key, relation in list(owner._rels.items()):
            if relation.reltype.endswith(("/thumbnail", "/printerSettings")):
                owner._rels.pop(key)
    properties = deck.core_properties
    for name in ("author", "comments", "keywords", "last_modified_by", "subject", "title"):
        setattr(properties, name, "")
    properties.created = properties.modified = datetime(2000, 1, 1, tzinfo=UTC)
    properties.revision = 1
    wider = Pt(960) / deck.slide_width
    deck.slide_width, deck.slide_height = Pt(960), Pt(540)
    for layout in (deck.slide_master, *deck.slide_layouts):
        for shape in layout.placeholders:
            if shape._element.spPr.find(qn("a:xfrm")) is not None:
                shape.left, shape.width = int(shape.left * wider), int(shape.width * wider)
    _fonts(deck)
    return deck


def _fonts(deck: Any) -> None:
    for relation in deck.slide_master.part.rels.values():
        if relation.reltype.endswith("/theme"):
            theme = relation.target_part
            root = etree.fromstring(theme.blob)
            for font in root.iter(qn("a:majorFont"), qn("a:minorFont")):
                for kind in ("latin", "ea", "cs"):
                    font.find(qn(f"a:{kind}")).set("typeface", FONT if kind != "ea" else "")
                for script in font.findall(qn("a:font")):
                    if script.get("script") in ("Arab", "Hebr"):
                        script.set("typeface", FONT)
            theme._blob = etree.tostring(
                root, xml_declaration=True, encoding="UTF-8", standalone=True
            )


# --- one slide ---


def _title(page: Any, slide: Slide, *, first: bool) -> None:
    title = page.shapes.title
    top, height = (170.0, 100.0) if first else (28.0, 80.0)
    title.left, title.top = Pt(_LEFT), Pt(top)
    title.width, title.height = Pt(WIDTH), Pt(height)
    frame = title.text_frame
    _flat(frame, MSO_ANCHOR.BOTTOM if first else MSO_ANCHOR.MIDDLE)
    size = slide.title_size if not first or slide.title_size < 28 else 34.0
    if first and len(wrap([Run(slide.title, bold=True)], WIDTH, size)) > 2:
        size = slide.title_size
    paragraph = frame.paragraphs[0]
    _write(paragraph, (Run(slide.title, bold=True),), size)


def _opening(page: Any, content: Content, slide: Slide) -> None:
    lines = [line for line in (slide.subtitle, INCOMPLETE if content.incomplete else "") if line]
    if lines:
        frame = _box(page, _LEFT, 284.0, WIDTH, 130.0)
        for place, line in enumerate(lines):
            paragraph = frame.paragraphs[0] if place == 0 else frame.add_paragraph()
            _write(paragraph, (Run(line, bold=line == INCOMPLETE),), TEXT_SIZE)
            paragraph.space_after = Pt(8)


def _pieces(page: Any, slide: Slide) -> None:
    top = _TOP
    for piece in slide.pieces:
        match piece:
            case Text():
                _text(page, piece, top)
            case Rows():
                _table(page, piece, top)
                top += 14.0
            case Drawn(drawing=drawing):
                _drawing(page, drawing)
        top += piece.height


def _text(page: Any, piece: Text, top: float) -> None:
    indent = INDENT * piece.indent
    left, width = _LEFT + indent, WIDTH - indent
    if piece.right_to_left:
        left = _LEFT
    if piece.sign:
        at = _LEFT + WIDTH - indent if piece.right_to_left else left - INDENT
        _write(
            _box(page, at, top, INDENT, piece.size * LINE).paragraphs[0],
            (Run(piece.sign),),
            piece.size,
            align=PP_ALIGN.RIGHT if piece.right_to_left else PP_ALIGN.LEFT,
        )
    frame = _box(page, left, top, width, piece.height)
    for place, runs in enumerate(_by_line(piece.runs)):
        paragraph = frame.paragraphs[0] if place == 0 else frame.add_paragraph()
        _write(paragraph, runs, piece.size, right_to_left=piece.right_to_left)


def _by_line(runs: Runs) -> list[Runs]:
    lines: list[list[Run]] = [[]]
    for run in runs:
        first, *others = run.text.split("\n")
        lines[-1].append(Run(first, run.bold, run.italic, run.strike, run.mono))
        lines += [[Run(text, run.bold, run.italic, run.strike, run.mono)] for text in others]
    return [tuple(line) for line in lines]


def _box(page: Any, left: float, top: float, width: float, height: float) -> Any:
    frame = page.shapes.add_textbox(Pt(left), Pt(top), Pt(width), Pt(height)).text_frame
    _flat(frame, MSO_ANCHOR.TOP)
    return frame


def _flat(frame: Any, anchor: Any) -> None:
    frame.word_wrap = True
    frame.vertical_anchor = anchor
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0


def _write(
    paragraph: Any,
    runs: Runs,
    size: float,
    *,
    colour: RGBColor = _INK,
    right_to_left: bool | None = None,
    align: Any = PP_ALIGN.LEFT,
) -> None:
    backwards = is_right_to_left(plain(runs)) if right_to_left is None else right_to_left
    paragraph.alignment = PP_ALIGN.RIGHT if backwards else align
    if backwards:
        paragraph._p.get_or_add_pPr().set("rtl", "1")
    paragraph.line_spacing = 1.0
    for run in runs:
        written = paragraph.add_run()
        written.text = run.text
        font = written.font
        font.size, font.bold, font.italic = Pt(size), run.bold, run.italic
        font.color.rgb = colour
        if run.strike:
            written._r.get_or_add_rPr().set("strike", "sngStrike")
        if run.mono:
            font.name = MONO


def _foot(page: Any, slide: Slide, number: int, confidential: bool) -> None:
    said = _sources(slide.sources)
    if said:
        size = 12.0
        while size > 7 and len(wrap([Run(said)], 620.0, size)) * size * LINE > 30:
            size -= 1
        _write(_box(page, _LEFT, _FOOT, 640, 32).paragraphs[0], (Run(said),), size, colour=_GREY)
    if confidential:
        box = _box(page, 700, _FOOT, 150, 16)
        _write(box.paragraphs[0], (Run(CONFIDENTIAL, bold=True),), 12, align=PP_ALIGN.RIGHT)
    if number > 1:
        box = _box(page, 862, _FOOT, 50, 16)
        _write(box.paragraphs[0], (Run(str(number)),), 12, colour=_GREY, align=PP_ALIGN.RIGHT)


# --- tables and drawings ---


def _table(page: Any, piece: Rows, top: float) -> None:
    rows = (piece.header, *piece.rows)
    width = sum(piece.widths)
    backwards = is_right_to_left(" ".join(plain(cell) for cell in piece.header))
    left = _LEFT + WIDTH - width if backwards else _LEFT
    shape = page.shapes.add_table(
        len(rows), len(piece.widths), Pt(left), Pt(top), Pt(width), Pt(piece.height)
    )
    table = shape.table
    properties = table._tbl.tblPr
    properties.find(qn("a:tableStyleId")).text = _GRID
    properties.set("bandRow", "0")
    if backwards:
        properties.set("rtl", "1")
    for place, one_width in enumerate(piece.widths):
        table.columns[place].width = Pt(one_width)
    for place, (cells, height) in enumerate(zip(rows, piece.heights, strict=True)):
        table.rows[place].height = Pt(height)
        for column, runs in enumerate(cells):
            cell = table.cell(place, column)
            cell.margin_left = cell.margin_right = Pt(CELL_MARGIN)
            cell.margin_top = cell.margin_bottom = Pt(CELL_PADDING)
            if place == 0:
                cell.fill.solid()
                cell.fill.fore_color.rgb = RGBColor(0xED, 0xED, 0xED)
            # Lines stay in one paragraph: a cell is one text.
            one = tuple(
                Run(r.text.replace("\n", " "), r.bold, r.italic, r.strike, r.mono) for r in runs
            )
            _write(cell.text_frame.paragraphs[0], one, piece.size)


def _drawing(page: Any, drawing: Drawing) -> None:
    _write(_box(page, _LEFT, _TOP, WIDTH, 18).paragraphs[0], (Run(drawing.label, bold=True),), 14)
    legend = _box(page, _LEFT, _TOP + 22, WIDTH, 18).paragraphs[0]
    for n, one in enumerate(drawing.series):
        sign = f"{'   ' if n else ''}{SIGNS[n % len(SIGNS)]}"
        colour = RGBColor.from_string(COLOURS[n % len(COLOURS)])
        _write(legend, (Run(sign),), 14, colour=colour, right_to_left=False)
        _write(legend, (Run(f" {one.name}"),), 14, right_to_left=False)
    top, room = _TOP + 50, HEIGHT - 54
    if drawing.kind == "curve":
        width = min(WIDTH, room * CURVE_SIZE[0] / CURVE_SIZE[1])
        height = width * CURVE_SIZE[1] / CURVE_SIZE[0]
        picture = page.shapes.add_picture(
            io.BytesIO(curve_picture(drawing)), Pt(_LEFT), Pt(top), Pt(width), Pt(height)
        )
        _named(picture, drawing.label)
        return
    lines = [
        (name if first else "", n, one.values[row])
        for row, name in drawing.rows
        for first, (n, one) in _first_of(
            [(n, one) for n, one in enumerate(drawing.series) if row in one.values]
        )
    ]
    step = min(28.0, room / max(1, len(lines)))
    size = max(5.0, min(14.0, step / LINE - 0.5))
    least, greatest = drawing.span
    names, length = 260.0, 440.0
    scale = length / ((greatest - least) or 1)
    zero = _LEFT + names + 12 - least * scale
    for place, (name, n, (text, value)) in enumerate(lines):
        at = top + place * step
        if name:
            fits = min(size, size * names / max(1.0, width_of(name, size)))
            _write(_box(page, _LEFT, at, names, step).paragraphs[0], (Run(name),), max(4.0, fits))
        end = float(value) * scale
        if end:
            left = zero if end > 0 else zero + end
            bar = page.shapes.add_shape(
                MSO_SHAPE.RECTANGLE, Pt(left), Pt(at + step * 0.1), Pt(abs(end)), Pt(step * 0.7)
            )
            bar.fill.solid()
            bar.fill.fore_color.rgb = RGBColor.from_string(COLOURS[n % len(COLOURS)])
            bar.line.fill.background()
            bar.shadow.inherit = False
            _named(bar, f"{drawing.series[n].name} : {text}")
        box = _box(page, _LEFT + names + length + 24, at, WIDTH - names - length - 24, step)
        _write(box.paragraphs[0], (Run(text),), size)


def _first_of[T](items: Sequence[T]) -> list[tuple[bool, T]]:
    return [(place == 0, item) for place, item in enumerate(items)]


def _named(shape: Any, label: str) -> None:
    properties = shape._element.xpath(".//p:cNvPr")[0]
    properties.set("name", "Graphique")
    properties.set("descr", label)
