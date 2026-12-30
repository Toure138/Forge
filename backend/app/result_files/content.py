"""A verified text as blocks, the same for Word and PowerPoint (spec 036, plan P2; FR-2, FR-9).

The text is read as for a Google Doc (spec 022): CommonMark, tables and strikethrough, raw HTML off,
formulas set aside. Nothing of it can act in a file: a link is « label (address) », an image is its
alternative text, and what a screen does not show is left out, or named in a code, as on the screen.
"""

import re
import unicodedata
from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from markdown_it.token import Token

from app.services.export_content import ReadText, link_address

_MARKER: Final = re.compile(r"\[([0-9]+)\]")
_MAX_HEADING: Final = 3
# Joins letters or the parts of an emoji, or says a direction without changing that of the rest.
_USEFUL: Final = frozenset("\u200c\u200d\u200e\u200f\ufe0f")
_OTHERS_UNSEEN: Final = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2028\u2029\u2065\u2800\u3164\ufe00-\ufe0e\uffa0"
    "\ufff0-\uffff\U000e0000-\U000e0fff]"
)
_RIGHT_TO_LEFT: Final = frozenset({"R", "AL"})


@dataclass(frozen=True)
class Run:
    """A piece of text in one shape. `source`: this is the marker of a source."""

    text: str
    bold: bool = False
    italic: bool = False
    strike: bool = False
    mono: bool = False
    source: int | None = None

    def alike(self, other: "Run") -> bool:
        return self.source is None is other.source and replace(self, text="") == replace(
            other, text=""
        )


Runs = tuple[Run, ...]


@dataclass(frozen=True)
class Heading:
    level: int  # 1 to 3
    runs: Runs


@dataclass(frozen=True)
class Paragraph:
    """`indent`: how deep in a list it goes on, 0 out of any list."""

    runs: Runs
    quote: bool = False
    indent: int = 0


@dataclass(frozen=True)
class Item:
    """The first paragraph of an item. `level` from 0; `number`: of an ordered list; `group`: the
    list it belongs to, as each one counts for itself."""

    runs: Runs
    level: int
    number: int | None
    group: int


@dataclass(frozen=True)
class TableBlock:
    """`line`: that of the header in the text, from 1, as the blocks of a chart say it (027)."""

    header: tuple[Runs, ...]
    rows: tuple[tuple[Runs, ...], ...]
    line: int

    @property
    def width(self) -> int:
        return max(len(row) for row in (self.header, *self.rows))


@dataclass(frozen=True)
class Code:
    text: str


@dataclass(frozen=True)
class Rule:
    pass


Block = Heading | Paragraph | Item | TableBlock | Code | Rule


@dataclass(frozen=True)
class Source:
    n: int
    title: str


@dataclass(frozen=True)
class Content:
    """All that a file says. `sources`: empty if the person took them away."""

    title: str
    blocks: tuple[Block, ...]
    sources: tuple[Source, ...] = ()
    incomplete: bool = False
    confidential: bool = False


def read(text: str, numbers: Collection[int]) -> tuple[Block, ...]:
    """The blocks of `text`. `numbers`: those of its sources; another number between brackets is
    part of the text."""
    return tuple(_Reading(text, frozenset(numbers)).blocks())


def plain(runs: Iterable[Run], *, sources: bool = True) -> str:
    """The words alone."""
    return "".join(run.text for run in runs if sources or run.source is None)


def is_right_to_left(text: str) -> bool:
    """By its first letter, as on the screen (`direction.ts`)."""
    letter = next((char for char in text if unicodedata.category(char)[0] == "L"), None)
    return letter is not None and unicodedata.bidirectional(letter) in _RIGHT_TO_LEFT


def seen(text: str, *, named: bool = False) -> str:
    """`text` without what cannot be written in a file or cannot be seen; `named`: with its name
    instead (« U+202E »), for a code."""
    return "".join(_seen(text, named))


def _seen(text: str, named: bool) -> Iterator[str]:
    for char in text:
        category = unicodedata.category(char)
        if char in "\t\n" or char in _USEFUL:
            yield char
        elif category in ("Cc", "Cf", "Cs") or _OTHERS_UNSEEN.match(char):
            if named:
                yield f"U+{ord(char):04X}"
        else:
            yield char


# --- reading ---


@dataclass
class _List:
    group: int
    number: int | None
    opened: bool = False  # its item has its first paragraph


@dataclass
class _Reading:
    text: str
    numbers: frozenset[int]
    lists: list[_List] = field(default_factory=list)
    groups: int = 0
    quotes: int = 0

    def blocks(self) -> Iterator[Block]:
        read = ReadText(self.text)
        self.read = read
        tokens = iter(read.tokens)
        for token in tokens:
            match token.type:
                case "bullet_list_open" | "ordered_list_open":
                    self.groups += 1
                    start = int(token.attrGet("start") or 1) if token.tag == "ol" else None
                    self.lists.append(_List(self.groups, None if start is None else start - 1))
                case "bullet_list_close" | "ordered_list_close":
                    self.lists.pop()
                case "list_item_open":
                    self._next_item()
                case "blockquote_open":
                    self.quotes += 1
                case "blockquote_close":
                    self.quotes -= 1
                case "heading_open":
                    runs = self._runs(next(tokens))
                    if runs:
                        yield Heading(min(int(token.tag[1:]), _MAX_HEADING), runs)
                case "table_open":
                    yield self._table(tokens, read.line_of(token))
                case "inline":
                    if runs := self._runs(token):
                        yield self._paragraph(runs)
                case "fence" | "code_block":
                    code = seen(read.text(token.content.removesuffix("\n")), named=True)
                    if code.strip():
                        yield Code(code)
                case "hr":
                    yield Rule()
                case kind if token.content:  # nothing else is expected: its text
                    assert kind
                    yield Paragraph((Run(seen(read.text(token.content))),))

    def _next_item(self) -> None:
        current = self.lists[-1]
        current.opened = False
        if current.number is not None:
            current.number += 1

    def _paragraph(self, runs: Runs) -> Paragraph | Item:
        if not self.lists:
            return Paragraph(runs, quote=self.quotes > 0)
        current = self.lists[-1]
        if current.opened:
            return Paragraph(runs, quote=self.quotes > 0, indent=len(self.lists))
        current.opened = True
        return Item(runs, len(self.lists) - 1, current.number, current.group)

    def _table(self, tokens: Iterator[Token], line: int) -> TableBlock:
        rows: list[list[Runs]] = []
        for token in tokens:
            if token.type == "table_close":
                break
            if token.type == "tr_open":
                rows.append([])
            elif token.type == "inline":
                rows[-1].append(self._runs(token))
        header, *body = (tuple(row) for row in rows)
        return TableBlock(header, tuple(body), line)

    def _runs(self, token: Token) -> Runs:
        merged: list[Run] = []
        for run in self._written(token.children or [], Run("")):
            if not run.text:
                continue
            if merged and merged[-1].alike(run):
                merged[-1] = replace(merged[-1], text=merged[-1].text + run.text)
            else:
                merged.append(run)
        return _trimmed(merged)

    def _written(self, children: Sequence[Token], shape: Run) -> Iterator[Run]:
        links: list[Token] = []
        for child in children:
            match child.type:
                case "code_inline":
                    code = seen(self.read.text(child.content), named=True)
                    yield replace(shape, text=code, mono=True)
                case "softbreak":
                    yield replace(shape, text=" ")
                case "hardbreak":
                    yield replace(shape, text="\n")
                case "strong_open" | "strong_close":
                    shape = replace(shape, bold=child.nesting == 1)
                case "em_open" | "em_close":
                    shape = replace(shape, italic=child.nesting == 1)
                case "s_open" | "s_close":
                    shape = replace(shape, strike=child.nesting == 1)
                case "link_open":
                    links.append(child)
                case "link_close":
                    opened = links.pop() if links else None
                    if opened is not None and opened.markup != "autolink":
                        address = self.read.text(link_address(opened))
                        yield replace(shape, text=f" ({seen(address)})")
                case "image":  # its alternative text, never its address
                    yield from self._written(child.children or [], shape)
                case _:
                    yield from self._marked(seen(self.read.text(child.content)), shape)

    def _marked(self, text: str, shape: Run) -> Iterator[Run]:
        at = 0
        for marker in _MARKER.finditer(text):
            if int(marker[1]) in self.numbers:
                yield replace(shape, text=text[at : marker.start()])
                yield Run(marker[0], source=int(marker[1]))
                at = marker.end()
        yield replace(shape, text=text[at:])


def _trimmed(runs: Sequence[Run]) -> Runs:
    """Without the blanks at both ends."""
    kept = list(runs)
    while kept and not kept[0].text.strip():
        kept.pop(0)
    while kept and not kept[-1].text.strip():
        kept.pop()
    if kept:
        kept[0] = replace(kept[0], text=kept[0].text.lstrip())
        kept[-1] = replace(kept[-1], text=kept[-1].text.rstrip())
    return tuple(kept)


def column_groups(width: int, most: int) -> list[list[int]]:
    """The columns of a table too wide to be read: several tables, each with the first column."""
    if width <= most:
        return [list(range(width))]
    return [[0, *range(at, min(at + most - 1, width))] for at in range(1, width, most - 1)]


def without_markers(runs: Runs) -> Runs:
    """The text of a slide: its sources are written below it (plan P4)."""
    kept: list[Run] = []
    for run in runs:
        if run.source is not None:
            continue
        if kept and _no_space_before(run.text):
            kept[-1] = replace(kept[-1], text=kept[-1].text.rstrip(" "))
        if kept and kept[-1].alike(run):
            kept[-1] = replace(kept[-1], text=kept[-1].text + run.text)
        else:
            kept.append(run)
    return _trimmed(kept)


def _no_space_before(text: str) -> bool:
    return text[:1] in (".", ",", " ", ")", "\n")


def numbers_of(runs: Iterable[Run]) -> set[int]:
    return {run.source for run in runs if run.source is not None}
