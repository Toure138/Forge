"""Structured chunking (spec 004, FR-31, AC-37; plan P8 and « Découpage structuré », T015).

`chunk()` turns a `ParsedDocument` into passages. Pure function: no model, no I/O; tokens are
counted by the injected `count_tokens` (the embedder's tokenizer in the worker, whitespace words for
`FakeEmbedder`), always on the passage text itself, so a counter that is not additive is honored.

Rules:

1. **Sections.** A heading opens a section; `heading_path` is the stack of the open headings (a
   heading closes those of a level greater or equal). A passage belongs to one section only.
   Headings live in `heading_path`, not in the text, except a heading followed neither by a body
   nor by a subsection (a title-only slide, a last heading): it becomes a passage of its own, so no
   text of the document is lost. A blank heading is ignored.
2. **Prose.** Paragraphs and list items are split into sentences (`sentences.py`) and grouped
   while the passage stays within `max_tokens`. Sentences of one block are joined by a space,
   blocks by a line break (one line per block). A sentence longer than `max_tokens` on its own is
   the only thing cut: at spaces, and a single word longer than that by characters.
3. **Overlap.** The next passage of the same section starts with the last whole sentences of the
   previous one, as many as fit in `overlap_tokens` (none if the last sentence alone does not fit:
   a sentence is never cut to overlap). The overlap gives way when it would push the next passage
   over `max_tokens`. Never across sections; never a table nor a piece of a cut sentence.
4. **Tables.** Rendered as Markdown lines (`| a | b |`, header, then `| --- |`, then the rows;
   `|` escaped, whitespace runs folded). A table that fits in `max_tokens` is a unit of the
   section's flow (it may share a passage with the sentence that introduces it); otherwise it gets
   passages of its own, groups of rows each preceded by the header and separator lines. A row too
   long even under the header is cut at spaces; a header too long to leave room for any row is not
   repeated (the lines are then grouped like prose, without overlap).
5. **Address.** `heading_path`, `page_start` and `page_end` (the smallest and largest page of the
   blocks in the passage), `location_kind` (the document's, or `none` for a passage without page,
   and every passage of a format without pages), `ordinal` (0, 1, 2… in the document).
6. The text of a passage is exactly what is embedded, stored and cited (plan, step 6).
"""

import itertools
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from app.ingestion.reader import Block, ParsedDocument
from app.ingestion.sentences import split_sentences
from app.schemas.search import LocationKind

TokenCounter = Callable[[str], int]


@dataclass(frozen=True)
class ChunkDraft:
    """A passage before embedding: what the worker writes in `chunks` (with its vector)."""

    ordinal: int
    text: str
    heading_path: tuple[str, ...]
    page_start: int | None
    page_end: int | None
    location_kind: LocationKind
    token_count: int


@dataclass(frozen=True)
class _Unit:
    text: str
    block: int  # index of the source block: a space inside a block, a line break between blocks
    page: int | None
    sentence: bool  # a whole sentence: the only unit repeated as overlap


class _MaxTooSmall(Exception):
    """Not even one character fits under the limit."""


def chunk(
    doc: ParsedDocument,
    count_tokens: TokenCounter,
    max_tokens: int = 400,
    overlap_tokens: int = 50,
) -> list[ChunkDraft]:
    """Cut `doc` into passages of at most `max_tokens` tokens (see the module docstring)."""
    if max_tokens < 1:
        raise ValueError("max_tokens is at least 1")
    if not 0 <= overlap_tokens < max_tokens:
        raise ValueError("overlap_tokens is at least 0 and less than max_tokens")
    chunker = _Chunker(doc.location_kind, count_tokens, max_tokens, overlap_tokens)
    try:
        chunker.run(doc.blocks)
    except _MaxTooSmall:
        raise ValueError(
            f"max_tokens={max_tokens} is too small to hold a single character"
        ) from None
    return chunker.out


class _Chunker:
    def __init__(
        self, location_kind: LocationKind, count: TokenCounter, max_tokens: int, overlap: int
    ) -> None:
        self.location_kind = location_kind
        self.count = count
        self.max = max_tokens
        self.overlap = overlap
        self.out: list[ChunkDraft] = []

    def fits(self, text: str) -> bool:
        return self.count(text) <= self.max

    # --- sections ---------------------------------------------------------------------------------

    def run(self, blocks: Iterable[Block]) -> None:
        stack: list[tuple[int, str]] = []
        body: list[tuple[int, Block]] = []
        bare: tuple[int, Block] | None = None  # the last heading, while nothing followed it
        for index, block in enumerate(blocks):
            if block.kind != "heading":
                body.append((index, block))
                bare = None
                continue
            title = block.text.strip()
            level = block.level
            if not title or level is None:
                continue
            path = tuple(t for _, t in stack)
            if bare is not None and level <= (bare[1].level or 0):
                self._heading_alone(path, *bare)
            self._section(path, body)
            body = []
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            bare = (index, block)
        path = tuple(t for _, t in stack)
        if bare is not None:
            self._heading_alone(path, *bare)
        self._section(path, body)

    def _heading_alone(self, path: tuple[str, ...], index: int, heading: Block) -> None:
        self._section(path, [(index, Block("paragraph", heading.text.strip(), page=heading.page))])

    def _section(self, path: tuple[str, ...], body: list[tuple[int, Block]]) -> None:
        units: list[_Unit] = []
        for index, block in body:
            if block.kind == "table":
                lines = _table_lines(block.rows)
                if not lines:
                    continue
                whole = "\n".join(lines)
                if self.fits(whole):
                    units.append(_Unit(whole, index, block.page, sentence=False))
                    continue
                self._flow(path, units)
                units = []
                for group in self._split_table(lines):
                    self._emit(path, group, [block.page])
                continue
            for text in split_sentences(block.text):
                if self.fits(text):
                    units.append(_Unit(text, index, block.page, sentence=True))
                else:
                    units += [
                        _Unit(piece, index, block.page, sentence=False)
                        for piece in self._cut(text, self.fits)
                    ]
        self._flow(path, units)

    # --- grouping ---------------------------------------------------------------------------------

    def _flow(self, path: tuple[str, ...], units: list[_Unit]) -> None:
        """Group the units of one section (each fits alone) into passages, with overlap."""
        current: list[_Unit] = []
        for unit in units:
            if current and not self.fits(_join([*current, unit])):
                self._emit(path, _join(current), [u.page for u in current])
                kept = self._overlap(current)
                while kept and not self.fits(_join([*kept, unit])):
                    kept = kept[1:]
                current = kept
            current.append(unit)
        if current:
            self._emit(path, _join(current), [u.page for u in current])

    def _overlap(self, passage: list[_Unit]) -> list[_Unit]:
        """The last whole sentences of `passage` that fit together in `overlap` tokens."""
        kept: list[_Unit] = []
        for unit in reversed(passage):
            if not unit.sentence:
                break
            candidate = [unit, *kept]
            if self.count(_join(candidate)) > self.overlap:
                break
            kept = candidate
        return kept

    def _split_table(self, lines: list[str]) -> list[str]:
        """Groups of rows of a table too long for one passage, each one under the header."""
        head, rows = "\n".join(lines[:2]), lines[2:]
        try:
            return self._rows_under_header(head, rows)
        except _MaxTooSmall:
            # The header leaves no room for a row: plain lines, grouped without overlap.
            units = [
                _Unit(piece, 0, None, sentence=False)
                for line in lines
                for piece in ([line] if self.fits(line) else self._cut(line, self.fits))
            ]
            return self._group(units)

    def _rows_under_header(self, head: str, rows: list[str]) -> list[str]:
        if not rows:
            raise _MaxTooSmall
        groups: list[str] = []
        current: list[str] = []

        def under_header(text: str) -> bool:
            return self.fits(f"{head}\n{text}")

        for row in rows:
            if under_header("\n".join([*current, row])):
                current.append(row)
                continue
            if current:
                groups.append("\n".join([head, *current]))
                current = []
            if under_header(row):
                current = [row]
            else:
                groups += [f"{head}\n{piece}" for piece in self._cut(row, under_header)]
        if current:
            groups.append("\n".join([head, *current]))
        return groups

    def _group(self, units: list[_Unit]) -> list[str]:
        texts: list[str] = []
        current: list[_Unit] = []
        for unit in units:
            if current and not self.fits(_join([*current, unit])):
                texts.append(_join(current))
                current = []
            current.append(unit)
        if current:
            texts.append(_join(current))
        return texts

    # --- cutting ----------------------------------------------------------------------------------

    def _cut(self, text: str, fits: Callable[[str], bool]) -> list[str]:
        """Cut `text` at spaces into pieces that each satisfy `fits`; a word that does not fit
        alone is cut by characters. Raises `_MaxTooSmall` if one character does not fit."""
        pieces: list[str] = []
        current = ""
        for word in text.split():
            candidate = f"{current} {word}" if current else word
            if fits(candidate):
                current = candidate
                continue
            if current:
                pieces.append(current)
            current = word
            while not fits(current):
                size = _longest_prefix(current, fits)
                pieces.append(current[:size])
                current = current[size:]
        if current:
            pieces.append(current)
        return pieces

    def _emit(self, path: tuple[str, ...], text: str, pages: list[int | None]) -> None:
        known = [page for page in pages if page is not None]
        located = bool(known) and self.location_kind != "none"
        self.out.append(
            ChunkDraft(
                ordinal=len(self.out),
                text=text,
                heading_path=path,
                page_start=min(known) if located else None,
                page_end=max(known) if located else None,
                location_kind=self.location_kind if located else "none",
                token_count=self.count(text),
            )
        )


def _join(units: list[_Unit]) -> str:
    parts = [units[0].text]
    for before, unit in itertools.pairwise(units):
        parts.append(" " if unit.block == before.block else "\n")
        parts.append(unit.text)
    return "".join(parts)


def _longest_prefix(text: str, fits: Callable[[str], bool]) -> int:
    """The length of the longest prefix of `text` that fits (`text` itself does not)."""
    if not fits(text[:1]):
        raise _MaxTooSmall
    low, high = 1, len(text)  # fits(text[:low]), not fits(text[:high])
    while high - low > 1:
        middle = (low + high) // 2
        if fits(text[:middle]):
            low = middle
        else:
            high = middle
    return low


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def _table_lines(rows: tuple[tuple[str, ...], ...]) -> list[str]:
    """Markdown lines: the header, the separator, then the rows (as given, even ragged)."""
    if not rows:
        return []
    lines = ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    separator = "| " + " | ".join("---" for _ in rows[0]) + " |"
    return [lines[0], separator, *lines[1:]]
