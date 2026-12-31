"""The reader of a file read at once (spec 047, ADR-0037): its text, without any model.

It runs in the reading child (`reader_process.py`): no network, the archive checks first. Nothing of
a file is ever run: a formula is worth its saved result, a macro is not even opened, the scripts of
a page are dropped. A row of a table keeps its number in the file, so that an answer can be checked.
An image, or a PDF of images, has no text here: `no_text`.
"""

import csv as csv_module
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, Final

import pypdfium2
from lxml import etree, html

from app.calculation import sheet_reader
from app.ingestion.reader import Block, ParsedDocument, ReadError, ReadLimits
from app.schemas.documents import MediaType

LINE: Final = "Ligne"  # the column of the number of a row in its file
_TITLE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_ITEM = re.compile(r"^\s*(?:[-*+•]|\d{1,3}[.)])\s+(.+)$")
_HEADING_STYLE = re.compile(r"^(?:heading|titre)\s*(\d)$", re.IGNORECASE)
_DROPPED: Final = frozenset({"script", "style", "noscript", "template", "head", "svg", "iframe"})
_BLOCKS: Final = frozenset(
    {
        *("address", "article", "aside", "blockquote", "body", "br", "dd", "div", "dl", "dt"),
        *("fieldset", "figure", "footer", "form", "header", "hr", "main", "nav", "ol", "p"),
        *("pre", "section", "table", "tr", "ul"),
    }
)


class LightReader:
    def read(self, path: Path, media_type: MediaType, limits: ReadLimits) -> ParsedDocument:
        match media_type:
            case "txt" | "md":
                read = ParsedDocument(tuple(_text(_decoded(path), media_type)), 0, "none")
            case "html":
                read = ParsedDocument(tuple(_html(path)), 0, "none")
            case "csv" | "xlsx":
                read = _tables(path, media_type)
            case "docx":
                read = ParsedDocument(tuple(_docx(path)), 0, "none")
            case "pptx":
                read = _pptx(path)
            case "pdf":
                read = _pdf(path, limits)
            case _:
                raise ReadError("no_text")
        if not any(block.text.strip() or block.rows for block in read.blocks):
            raise ReadError("no_text")
        return read


def create() -> LightReader:
    return LightReader()


def _decoded(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\0" in text:
            break
        return text
    raise ReadError("unreadable")


def _text(text: str, media_type: str) -> Iterator[Block]:
    """Paragraphs, cut at the blank lines; the titles and the lists of Markdown."""
    waiting: list[str] = []

    def paragraph() -> Iterator[Block]:
        if waiting:
            yield Block("paragraph", "\n".join(waiting))
            waiting.clear()

    for line in text.splitlines():
        line = line.rstrip()
        title = _TITLE.match(line) if media_type == "md" else None
        item = _ITEM.match(line)
        if title is None and item is None and line:
            waiting.append(line)
            continue
        yield from paragraph()
        if title is not None:
            yield Block("heading", title[2], level=len(title[1]))
        elif item is not None:
            yield Block("list_item", line.strip())
    yield from paragraph()


# --- a page of the web ---


def _html(path: Path) -> Iterator[Block]:
    try:
        root = html.document_fromstring(_decoded(path).encode(), parser=_parser())
    except (etree.LxmlError, ValueError):
        raise ReadError("unreadable") from None
    waiting: list[str] = []

    def flush() -> Iterator[Block]:
        text = " ".join("".join(waiting).split())
        waiting.clear()
        if text:
            yield Block("paragraph", text)

    # Each step is an element that opens (True) or closes (False): no recursion on what is given.
    steps: list[tuple[Any, bool]] = [(root, True)]
    while steps:
        node, opens = steps.pop()
        tag = node.tag if isinstance(node.tag, str) else None
        if not opens:
            if tag in _BLOCKS:
                yield from flush()
            waiting.append(node.tail or "")
            continue
        if tag is None or tag in _DROPPED:
            waiting.append(node.tail or "")
            continue
        level = int(tag[1]) if re.fullmatch(r"h[1-6]", tag) else None
        if level is not None or tag in ("li", "table"):
            yield from flush()
            text = " ".join(node.text_content().split())
            if tag == "table":
                rows = tuple(
                    tuple(" ".join(c.text_content().split()) for c in row.iterfind("./*"))
                    for row in node.iter("tr")
                )
                if rows and any(rows):
                    yield Block("table", "", rows=rows)
            elif text:
                yield Block("list_item" if level is None else "heading", text, level=level)
            waiting.append(node.tail or "")
            continue
        if tag in _BLOCKS:
            yield from flush()
        waiting.append(node.text or "")
        steps.append((node, False))
        steps.extend((child, True) for child in reversed(node))
    yield from flush()


def _parser() -> html.HTMLParser:
    return html.HTMLParser(encoding="utf-8", no_network=True, huge_tree=False)


# --- tables ---


def _tables(path: Path, media_type: MediaType) -> ParsedDocument:
    is_workbook = media_type == "xlsx"
    try:
        sheets = sheet_reader.shown_sheets(path, "xlsx" if is_workbook else "csv")
    except sheet_reader.TableRefused as refused:
        too_large = refused.reason in ("too_large", "too_many_tables")
        raise ReadError("too_long" if too_large else "unreadable") from None
    except (OSError, csv_module.Error, RuntimeError):
        raise ReadError("unreadable") from None
    blocks: list[Block] = []
    for number, (name, rows) in enumerate(sheets, 1):
        page = number if is_workbook else None
        if name:
            blocks.append(Block("heading", name, level=1, page=page))
        if not rows:
            continue
        columns = sorted({column for _, cells in rows for column in cells})
        # The first row stands above the others, whatever it holds; its own number is kept too.
        lines = [
            (str(line), *(cells.get(column, "") for column in columns)) for line, cells in rows
        ]
        header = (f"{LINE} (titres : {lines[0][0]})", *lines[0][1:])
        blocks.append(Block("table", "", page=page, rows=(header, *lines[1:])))
    return ParsedDocument(
        tuple(blocks), len(sheets) if is_workbook else 0, "sheet" if is_workbook else "none"
    )


# --- Office ---


def _docx(path: Path) -> Iterator[Block]:
    import docx
    from docx.table import Table

    try:
        document = docx.Document(str(path))
        contents = list(document.iter_inner_content())
    except Exception:  # a package that is not a document
        raise ReadError("unreadable") from None
    for content in contents:
        if isinstance(content, Table):
            yield from _table(tuple(c.text.strip() for c in row.cells) for row in content.rows)
            continue
        text = content.text.strip()
        if not text:
            continue
        style = (content.style.name or "") if content.style is not None else ""
        level = _HEADING_STYLE.match(style)
        if level is not None or style.casefold() in ("title", "titre"):
            yield Block("heading", text, level=max(1, int(level[1])) if level else 1)
        else:
            yield Block("list_item" if style.startswith("List") else "paragraph", text)


def _pptx(path: Path) -> ParsedDocument:
    import pptx

    try:
        slides = list(pptx.Presentation(str(path)).slides)
    except Exception:
        raise ReadError("unreadable") from None
    blocks: list[Block] = []
    for number, slide in enumerate(slides, 1):
        title = slide.shapes.title
        if title is not None and title.text_frame.text.strip():
            text = " ".join(title.text_frame.text.split())
            blocks.append(Block("heading", text, level=1, page=number))
        shapes: list[Any] = list(reversed(slide.shapes))
        while shapes:
            shape = shapes.pop()
            if hasattr(shape, "shapes"):  # a group
                shapes.extend(reversed(shape.shapes))
            elif shape.has_text_frame and (title is None or shape.shape_id != title.shape_id):
                for paragraph in shape.text_frame.paragraphs:
                    if text := "".join(run.text for run in paragraph.runs).strip():
                        blocks.append(Block("paragraph", text, page=number))
            elif getattr(shape, "has_table", False):
                rows = (tuple(c.text.strip() for c in row.cells) for row in shape.table.rows)
                blocks.extend(_table(rows, page=number))
    return ParsedDocument(tuple(blocks), len(slides), "slide")


def _table(rows: Iterable[tuple[str, ...]], *, page: int | None = None) -> Iterator[Block]:
    kept = tuple(row for row in rows if any(row))
    if kept:
        yield Block("table", "", page=page, rows=kept)


# --- PDF ---


def _pdf(path: Path, limits: ReadLimits) -> ParsedDocument:
    try:
        document = pypdfium2.PdfDocument(path)
    except Exception:
        raise ReadError("unreadable") from None
    try:
        count = len(document)
        if count > limits.max_pages:
            raise ReadError("too_long")
        blocks: list[Block] = []
        for number in range(1, count + 1):
            page = document[number - 1]
            text_page = page.get_textpage()
            text = text_page.get_text_bounded()
            text_page.close()
            page.close()
            blocks.extend(
                Block("paragraph", block.text, page=number)
                for block in _text(text.replace("\ufffe", "").replace("\0", ""), "txt")
            )
    except pypdfium2.PdfiumError:
        raise ReadError("unreadable") from None
    finally:
        document.close()
    return ParsedDocument(tuple(blocks), count, "page")
