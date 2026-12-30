"""What Forge writes into Google for a workflow result (spec 022, plan P4; FR-7 to FR-11).

The text of the result is read with `markdown-it-py` (CommonMark, tables and strikethrough, raw HTML
off), its formulas set aside first (`rag.zones`, the rule of the screen), so that Markdown takes
neither their stars nor their backslashes. Everything else comes from Forge:

- **Doc**: HTML written by Forge alone. Every text of the result is escaped, a link is « label
  (address) », never active (FR-8), an image is its alternative text, a code and a diagram are in a
  fixed-width font, a formula is written as it is. A chart is drawn from a table of the text (spec
  027: its block only says where): that table is in the Doc, as a table. « Résultat incomplet »
  comes first (FR-11), and the « Sources » section last, with the titles the caller read in the
  database, never those the page sent (FR-9).
- **Sheet**: one tab per table, in the order of the text, « Tableau N », its header first; for an
  incomplete result, the first tab is « Tableau 1 (incomplet) » and its first cell has the note
  « Résultat incomplet » (FR-11), so that the header row does not move. A column
  whose filled cells are all bare numbers, as the table of the screen reads them (spec 026,
  `tableSort.ts`), holds numbers; anything else is a text, and never a formula (FR-10, Q4).

Nothing here logs, and a too large result raises `ResultTooLarge` without saying anything of it.
"""

import html
import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Final

from markdown_it import MarkdownIt
from markdown_it.token import Token

from app.agents.rag.zones import read_zones
from app.schemas.workflows import WorkflowFinal

INCOMPLETE: Final = "Résultat incomplet"
SOURCES: Final = "Sources"
MAX_TABS: Final = 50
MAX_ROWS: Final = 5_000  # of a tab, its header included
MAX_HTML_BYTES: Final = 2 * 1024 * 1024
TAB_TITLE: Final = "Tableau {n}"
INCOMPLETE_TAB: Final = " (incomplet)"  # after the first tab's title (FR-11)

_MONOSPACE: Final = "font-family:'Courier New',monospace"
_HEAD: Final = '<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>'
_TAIL: Final = "</body></html>"
_MARKDOWN: Final = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])

# The blocks of Markdown, and the tag Forge writes for each; a heading is h1 to h3.
_BLOCKS: Final = {
    "paragraph": "p",
    "bullet_list": "ul",
    "ordered_list": "ol",
    "list_item": "li",
    "blockquote": "blockquote",
    "table": "table",
    "thead": "thead",
    "tbody": "tbody",
    "tr": "tr",
    "th": "th",
    "td": "td",
}
_INLINES: Final = {"strong": "strong", "em": "em", "s": "s"}
_MAX_HEADING: Final = 3


class ResultTooLarge(Exception):
    """Beyond the bounds of plan P4: the route answers 422 `result_too_large`."""


@dataclass(frozen=True)
class Source:
    """A cited document, its number in the text and its title, as the database gives it."""

    n: int
    title: str


@dataclass(frozen=True)
class Counts:
    """What the confirmation and the journal say of a file: never a text."""

    sections: int  # the headings of the result
    tables: int
    sources: int


@dataclass(frozen=True)
class ExportDocument:
    html: str
    counts: Counts


@dataclass(frozen=True)
class ExportSpreadsheet:
    sheets: list[dict[str, Any]]  # the `sheets` of a new spreadsheet, as the Sheets API takes them
    counts: Counts


@dataclass(frozen=True)
class Sent:
    """A verified text on its way to Google. `numbers`: those of its sources."""

    text: str = field(repr=False)
    numbers: frozenset[int]
    incomplete: bool

    @classmethod
    def of(cls, final: WorkflowFinal) -> "Sent":
        """The result of a workflow."""
        numbers = (
            {one.n for one in final.citations}
            | {one.n for one in final.email_sources}
            | {one.n for one in final.event_sources}
        )
        return cls(final.text, frozenset(numbers), final.incomplete)


def counts_of(final: Sent, sources: Sequence[Source] = ()) -> Counts:
    tokens = ReadText(final.text).tokens
    return Counts(
        sections=sum(token.type == "heading_open" for token in tokens),
        tables=sum(token.type == "table_open" for token in tokens),
        sources=len(sources),
    )


def document_of(final: Sent, *, with_sources: bool, sources: Sequence[Source]) -> ExportDocument:
    """The HTML of the Doc. Without the sources, neither their numbers nor their section."""
    numbers = final.numbers | {source.n for source in sources}
    read = ReadText(final.text if with_sources else without_sources(final.text, numbers))
    body = [f"<p><strong>{INCOMPLETE}</strong></p>"] if final.incomplete else []
    body.append(read.html())
    if with_sources and sources:
        body.append(f"<h2>{SOURCES}</h2>")
        body.extend(
            f"<p>[{source.n}] {_escaped(source.title)}</p>"
            for source in sorted(sources, key=lambda source: source.n)
        )
    document = _HEAD + "".join(body) + _TAIL
    if len(document.encode("utf-8")) > MAX_HTML_BYTES:
        raise ResultTooLarge
    return ExportDocument(document, counts_of(final, sources))


def spreadsheet_of(final: Sent) -> ExportSpreadsheet:
    """The tabs of the Sheet: none if the result has no table. A Sheet has no sources."""
    tables = ReadText(without_sources(final.text, final.numbers)).tables()
    if len(tables) > MAX_TABS or any(len(rows) > MAX_ROWS for rows in tables):
        raise ResultTooLarge
    sheets = [_sheet(index, rows) for index, rows in enumerate(tables)]
    if sheets and final.incomplete:  # seen in the first tab's title; the header stays in A1
        sheets[0]["properties"]["title"] += INCOMPLETE_TAB
        sheets[0]["data"][0]["rowData"][0]["values"][0]["note"] = INCOMPLETE
    return ExportSpreadsheet(sheets, counts_of(final))


# --- reading the text ---


class ReadText:
    """The tokens of a text whose formulas were set aside, and how to put them back."""

    def __init__(self, text: str) -> None:
        formulas = [zone for zone in read_zones(text) if zone.kind == "formula"]
        self._formulas = [text[zone.start : zone.end] for zone in formulas]
        self._mark = _absent_sign(text) if formulas else ""
        masked, at = "", 0
        for index, zone in enumerate(formulas):
            masked += text[at : zone.start] + f"{self._mark}{index}{self._mark}"
            at = zone.end
        self._masked = masked + text[at:]
        self.tokens = _MARKDOWN.parse(self._masked)
        self._placed = re.compile(f"{self._mark}([0-9]+){self._mark}") if formulas else None

    def text(self, written: str) -> str:
        """`written` with its formulas back, as they were written."""
        if self._placed is None:
            return written
        return self._placed.sub(lambda found: self._formulas[int(found[1])], written)

    def line_of(self, token: Token) -> int:
        """The line of the text where a block starts, from 1: a formula may hold several lines."""
        line = token.map[0] if token.map else 0
        before = "".join(self._masked.split("\n")[:line])
        placed = self._placed.findall(before) if self._placed is not None else []
        return line + 1 + sum(self._formulas[int(index)].count("\n") for index in placed)

    def html(self) -> str:
        out: list[str] = []
        for token in self.tokens:
            kind = token.type
            if kind in ("heading_open", "heading_close"):
                level = min(int(token.tag[1:]), _MAX_HEADING)
                out.append(f"<h{level}>" if token.nesting == 1 else f"</h{level}>")
            elif (tag := _BLOCKS.get(kind.rpartition("_")[0])) is not None:
                if not token.hidden:  # the paragraphs of a tight list
                    out.append(f"<{tag}>" if token.nesting == 1 else f"</{tag}>")
            elif kind == "inline":
                out.append(self._inline(token.children or [], markup=True))
            elif kind in ("fence", "code_block"):
                code = _escaped(self.text(token.content.removesuffix("\n")))
                out.append(f'<pre style="{_MONOSPACE}"><code>{code}</code></pre>')
            elif kind == "hr":
                out.append("<hr>")
            elif token.content:  # nothing else is expected: its text, escaped
                out.append(f"<p>{_escaped(self.text(token.content))}</p>")
        return "".join(out)

    def tables(self) -> list[list[list[str]]]:
        """Each table of the text, its rows of plain texts, the header first."""
        tables: list[list[list[str]]] = []
        inside = 0  # a table holds nothing but cells: an inline there is one
        for token in self.tokens:
            if token.type == "table_open":
                tables.append([])
                inside += 1
            elif token.type == "table_close":
                inside -= 1
            elif token.type == "tr_open":
                tables[-1].append([])
            elif token.type == "inline" and inside:
                tables[-1][-1].append(self._inline(token.children or [], markup=False).strip())
        return tables

    def _inline(self, children: Iterable[Token], *, markup: bool) -> str:
        out: list[str] = []
        links: list[Token] = []
        for child in children:
            kind = child.type
            if kind in ("text", "html_inline"):
                out.append(_escaped(self.text(child.content), markup))
            elif kind == "code_inline":
                code = _escaped(self.text(child.content), markup)
                out.append(f'<code style="{_MONOSPACE}">{code}</code>' if markup else code)
            elif kind == "softbreak":
                out.append(" ")
            elif kind == "hardbreak":
                out.append("<br>" if markup else " ")
            elif (tag := _INLINES.get(kind.rpartition("_")[0])) is not None:
                if markup:
                    out.append(f"<{tag}>" if child.nesting == 1 else f"</{tag}>")
            elif kind == "link_open":
                links.append(child)
            elif kind == "link_close":
                opened = links.pop() if links else None
                if opened is not None and opened.markup != "autolink":
                    out.append(f" ({_escaped(self.text(link_address(opened)), markup)})")
            elif kind == "image":  # its alternative text, never its address
                out.append(_escaped(self._inline(child.children or [], markup=False), markup))
            else:
                out.append(_escaped(self.text(child.content), markup))
        return "".join(out)


def link_address(opened: Token) -> str:
    return str(_MARKDOWN.normalizeLinkText(str(opened.attrGet("href") or "")))


def _absent_sign(text: str) -> str:
    """A sign of the private use area that `text` does not hold, to mark its formulas."""
    held = set(text)
    for point in range(0xE000, 0xF900):
        if chr(point) not in held:
            return chr(point)
    raise ResultTooLarge  # 6,400 different private signs: nobody writes such a text


def _escaped(text: str, markup: bool = True) -> str:
    return html.escape(text, quote=True) if markup else text


# --- the source numbers (spec 018, FR-21; the rule of `withoutSources.ts`) ---

_MARKER: Final = re.compile(r"\[([0-9]+)\]")
_HOLDS_TO_THE_WORD: Final = re.compile(r"[\s.,;:!?…)\]}»|*]")


def without_sources(text: str, numbers: Collection[int]) -> str:
    """The text without the markers of known sources, with the space that came before them. Any
    other number in brackets is part of the text, as on the screen; so is one in a code or a
    formula. A marker at the start of a line keeps its blanks: they make the level of a list."""
    zones = read_zones(text)
    written, space, last, following = "", "", 0, 0

    def write(part: str) -> None:
        nonlocal written, space
        if part == "":
            return
        written += part if _HOLDS_TO_THE_WORD.match(part) else space + part
        space = ""

    for marker in _MARKER.finditer(text):
        if int(marker[1]) not in numbers:
            continue
        while following < len(zones) and zones[following].end <= marker.start():
            following += 1
        if following < len(zones) and zones[following].start <= marker.start():
            continue
        write(text[last : marker.start()])
        last = marker.end()
        end = len(written)
        while end > 0 and written[end - 1] in " \t":
            end -= 1
        if end == len(written) or end == 0 or written[end - 1] == "\n":
            continue
        space, written = written[end:], written[:end]
    write(text[last:])
    return written


# --- the Sheet ---

# Nothing, or a dash alone: « none » (spec 026).
_EMPTY: Final = re.compile(r"[-\u2013\u2014]?")
_MAX_NUMBER_LENGTH: Final = 40
_MAX_DIGITS: Final = 15  # beyond, a double would not keep them (spec 027)
_BARE: Final = re.compile(r"([+\-\u2212]?) ?([0-9][0-9., ]*?) ?")
_AMBIGUOUS: Final = re.compile(r"[1-9][0-9]{0,2}[.,][0-9]{3}")
_PLAIN: Final = re.compile(r"[0-9]+(?:[.,][0-9]+)?")
_GROUPED: Final = re.compile(
    r"[1-9][0-9]{0,2}(?:([., ])[0-9]{3})(?:\1[0-9]{3})*(?:(?!\1)[.,][0-9]+)?"
)


def number_of(text: str) -> int | float | None:
    """The value of a cell that is a bare number, as the table of the screen reads it (spec 026,
    `tableSort.ts`): a sign, digits grouped by three with one separator, a decimal part. No unit:
    a number without it would say less than the screen. `1,234` has two readings, and `007` is a
    code (spec 027): neither is a number."""
    text = text.replace("\u00a0", " ").replace("\u202f", " ")
    found = _BARE.fullmatch(text) if len(text) <= _MAX_NUMBER_LENGTH else None
    if found is None:
        return None
    sign, digits = found.groups()
    if _AMBIGUOUS.fullmatch(digits):
        return None
    if _PLAIN.fullmatch(digits):
        separator = ""
    elif (grouped := _GROUPED.fullmatch(digits)) is not None:
        separator = grouped[1]
    else:
        return None
    written = (digits.replace(separator, "") if separator else digits).replace(",", ".", 1)
    whole = written.partition(".")[0]
    if (len(whole) > 1 and whole.startswith("0")) or len(written.replace(".", "")) > _MAX_DIGITS:
        return None
    value = Decimal(written)
    if sign in ("-", "\u2212"):
        value = -value
    return int(value) if value == value.to_integral_value() else float(value)


def _sheet(index: int, rows: list[list[str]]) -> dict[str, Any]:
    header, body = rows[0], rows[1:]
    width = max(len(row) for row in rows)
    numeric = [_is_numeric([row[c] if c < len(row) else "" for row in body]) for c in range(width)]
    data = [{"values": [_cell(text, number=False, bold=True) for text in header]}]
    data.extend(
        {"values": [_cell(text, number=numeric[c]) for c, text in enumerate(row)]} for row in body
    )
    return {
        "properties": {
            "title": TAB_TITLE.format(n=index + 1),
            "index": index,
            "gridProperties": {"rowCount": len(rows), "columnCount": width, "frozenRowCount": 1},
        },
        "data": [{"startRow": 0, "startColumn": 0, "rowData": data}],
    }


def _is_numeric(cells: Sequence[str]) -> bool:
    filled = [text for text in cells if not _EMPTY.fullmatch(text)]
    return bool(filled) and all(number_of(text) is not None for text in filled)


def _cell(text: str, *, number: bool, bold: bool = False) -> dict[str, Any]:
    """A number, a text or nothing: never a formula, whatever the text starts with."""
    cell: dict[str, Any] = {}
    value = number_of(text) if number and not _EMPTY.fullmatch(text) else None
    if value is not None:
        cell["userEnteredValue"] = {"numberValue": value}
    elif text:
        cell["userEnteredValue"] = {"stringValue": text}
    if bold:
        cell["userEnteredFormat"] = {"textFormat": {"bold": True}}
    return cell
