"""« La partie utile »: what to give of a result too long for the next call (spec 034, plan P5;
FR-4).

Its first line, which sums it up (notes are written from the most useful to the least), then the
lines that speak of what the task asks for, those with a number first, in their own order. Nothing
is called: the words of the task do the asking. What is left out is told by the caller.
"""

import re
import unicodedata
from collections.abc import Sequence
from typing import Final

from app.agents.rag.prompts import escape_text

_WORD: Final = re.compile(r"[^\W\d_]{4,}")
_ROOT: Final = 6  # letters kept of a word: « pénalité » and « pénalités » are the same


def words_of(*texts: str) -> frozenset[str]:
    """The words of a request that a line may share."""
    return frozenset(word[:_ROOT] for text in texts for word in _WORD.findall(_plain(text)))


def _plain(text: str) -> str:
    split = unicodedata.normalize("NFD", text.casefold())
    return "".join(char for char in split if not unicodedata.combining(char))


def line_size(line: str) -> int:
    """The bytes a line takes once sent, escaped."""
    return len(escape_text(line).encode("utf-8", "surrogatepass")) + 1


def useful_lines(lines: Sequence[str], room: int, wanted: frozenset[str]) -> list[str]:
    """The lines of `lines` to give in `room` bytes; all of them if they fit. A row of a table
    comes with the header of its table."""
    if sum(map(line_size, lines)) <= room:
        return list(lines)
    header = _headers(lines)

    def rank(place: int) -> tuple[bool, int, bool, int]:
        line = lines[place]
        shared = len(wanted & words_of(line))
        return place != 0, -shared, not any(char.isdigit() for char in line), place

    chosen: set[int] = set()
    for place in sorted(range(len(lines)), key=rank):
        more = {place, *header.get(place, ())} - chosen
        size = sum(line_size(lines[n]) for n in more)
        if size <= room:
            chosen |= more
            room -= size
    return [lines[n] for n in sorted(chosen)]


def _headers(lines: Sequence[str]) -> dict[int, tuple[int, int]]:
    """For each row of a table, the two lines that begin it."""
    found: dict[int, tuple[int, int]] = {}
    start: int | None = None
    for place, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            start = None
            continue
        start = place if start is None else start
        if place > start + 1:
            found[place] = (start, start + 1)
    return found
