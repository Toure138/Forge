"""The text of a page (spec 037, plan P1; FR-3, FR-10): what a reader would see, without its menus,
in passages. Neither script, form, image nor file is kept, nor what the page itself marks as hidden:
a text hidden by a style sheet or by its colour is not recognized, and gets nothing more than any
other, since a page decides nothing.

A page is untrusted: its title and its text are data, cleaned of the characters that no one sees.
"""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Final

from lxml import etree, html

MAX_CHARACTERS: Final = 60_000  # FR-8
PASSAGE_CHARACTERS: Final = 1_200
MAX_TITLE: Final = 200
_LEFT_OUT: Final = frozenset(
    {
        *("script", "style", "noscript", "template", "svg", "math", "iframe", "object", "embed"),
        *("canvas", "video", "audio", "picture", "img", "form", "button", "select", "textarea"),
        *("input", "option", "datalist", "dialog", "nav", "header", "footer", "aside", "menu"),
        "head",
    }
)
_BLOCKS: Final = frozenset(
    {
        *("address", "article", "blockquote", "body", "br", "caption", "dd", "div", "dl", "dt"),
        *("fieldset", "figcaption", "figure", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li"),
        *("main", "ol", "p", "pre", "section", "table", "tbody", "tfoot", "thead", "tr", "ul"),
    }
)
_HEADINGS: Final = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_CHARSET: Final = re.compile(rb"<meta[^>]+charset=[\"' ]*([a-zA-Z0-9_:.-]+)", re.IGNORECASE)
_HIDDEN_STYLE: Final = re.compile(
    r"display:none|visibility:(hidden|collapse)|opacity:0?\.?0*(;|!|$)|font-size:0[a-z%]*(;|!|$)"
    r"|(text-indent|left|right|top|margin-left):-[0-9]{3,}|clip:rect\(0|clip-path:inset\((50|100)%"
)


@dataclass(frozen=True)
class PagePassage:
    heading: str
    text: str


@dataclass(frozen=True)
class PageText:
    """`cut`: the page went on after `MAX_CHARACTERS`."""

    title: str
    passages: tuple[PagePassage, ...]
    cut: bool = False

    @property
    def characters(self) -> int:
        return sum(len(passage.text) for passage in self.passages)


def visible(text: str) -> str:
    """`text` on one line, without control, direction nor zero-width characters."""
    kept = "".join(
        " " if char.isspace() or unicodedata.category(char) in ("Cc", "Zl", "Zp") else char
        for char in unicodedata.normalize("NFC", text)
        if unicodedata.category(char) not in ("Cf", "Cs", "Co", "Cn")
    )
    return " ".join(kept.split())


def of_text(text: str) -> PageText:
    """A page of plain text."""
    lines = (("", visible(line)) for line in text.splitlines())
    return _page("", (line for line in lines if line[1]))


def of_html(data: bytes, charset: str | None) -> PageText:
    """`ValueError`: this is no page. `charset`: the one that the site told, if any."""
    root = _parsed(data, charset)
    title = visible("".join(root.xpath("string(//head/title[1])")))
    body = root.find(".//body")
    if body is None:
        body = root
    mains = [one for one in body.iter("main", "article") if not _hidden_with_parents(one)]
    lines = list(_lines(mains[0])) if len(mains) == 1 else []
    if sum(len(text) for _, text in lines) < PASSAGE_CHARACTERS // 2:
        lines = list(_lines(body))
    return _page(title, iter(lines))


def _parsed(data: bytes, charset: str | None) -> Any:
    parser = html.HTMLParser(
        encoding="utf-8", no_network=True, huge_tree=False, remove_comments=True, remove_pis=True
    )
    try:
        text = decoded(data, charset).encode("utf-8", "replace")
        return html.document_fromstring(text, parser=parser)
    except (etree.LxmlError, ValueError, AssertionError):
        raise ValueError("not a page") from None


def decoded(data: bytes, charset: str | None) -> str:
    """With the charset that the site told, else that of the page, else the usual ones."""
    told = _CHARSET.search(data[:2_048])
    for name in (charset, told.group(1).decode("ascii") if told else None):
        if name is not None:
            try:
                return data.decode(name, "replace")
            except (LookupError, ValueError):  # nobody knows it, or it is no text
                continue
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("windows-1252", "replace")


def _hidden(element: Any) -> bool:
    if element.tag in _LEFT_OUT or not isinstance(element.tag, str):
        return True
    if element.get("hidden") is not None or element.get("aria-hidden", "").strip() == "true":
        return True
    style = "".join(element.get("style", "").lower().split())
    return bool(style) and _HIDDEN_STYLE.search(style) is not None


def _hidden_with_parents(element: Any) -> bool:
    return _hidden(element) or any(_hidden(parent) for parent in element.iterancestors())


def _lines(root: Any) -> Iterator[tuple[str, str]]:
    """Each block of text, with the heading it is under. Without recursion: a page may be as deep
    as it likes."""
    heading, parts = "", list[str]()
    inside: str | None = None  # the heading being read

    def flush() -> tuple[str, str] | None:
        text = visible("".join(parts))
        parts.clear()
        return (heading, text) if text else None

    # (element, whether it is being left)
    left: list[tuple[Any, bool]] = [(root, False)]
    while left:
        element, leaving = left.pop()
        tag = element.tag if isinstance(element.tag, str) else ""
        if leaving:
            if tag in _BLOCKS and (line := flush()) is not None:
                if inside == tag:
                    heading = line[1][:MAX_TITLE]
                    line = (heading, line[1])
                yield line
            if inside == tag:
                inside = None
            if tag in ("td", "th"):
                parts.append(" | ")
            if element is not root and element.tail:
                parts.append(element.tail)
            continue
        if _hidden(element):
            if element is not root and element.tail:
                parts.append(element.tail)
            continue
        if tag in _BLOCKS and (line := flush()) is not None:
            yield line
        if tag in _HEADINGS:
            inside = tag
        if element.text:
            parts.append(element.text)
        left.append((element, True))
        left.extend((child, False) for child in reversed(element))
    if (line := flush()) is not None:
        yield line


def _page(title: str, lines: Iterator[tuple[str, str]]) -> PageText:
    passages: list[PagePassage] = []
    room, cut = MAX_CHARACTERS, False
    under, text = "", ""

    def close() -> None:
        nonlocal text
        if text:
            passages.append(PagePassage(under, text))
            text = ""

    for heading, line in lines:
        if room <= 0:
            cut = True
            break
        if len(line) > room:
            line, cut = line[:room].rstrip(), True
        room -= len(line)
        for piece in _pieces(line):
            if heading != under or len(text) + len(piece) + 1 > PASSAGE_CHARACTERS:
                close()
                under = heading
            text = f"{text}\n{piece}" if text else piece
        if cut:
            break
    close()
    return PageText(title[:MAX_TITLE].strip(), tuple(passages), cut)


def _pieces(line: str) -> Iterator[str]:
    """`line` in parts of a passage at most, cut between two words."""
    while len(line) > PASSAGE_CHARACTERS:
        at = line.rfind(" ", PASSAGE_CHARACTERS // 2, PASSAGE_CHARACTERS)
        at = PASSAGE_CHARACTERS if at < 0 else at
        yield line[:at].rstrip()
        line = line[at:].lstrip()
    if line:
        yield line
