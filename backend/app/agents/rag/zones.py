"""Where the codes and the formulas of an answer are (spec 025; plan P3; FR-19, FR-22, AC-13).

A number in brackets there is `prix[1]` or `\\sqrt[3]{x}`, not a source: the check of the citations
leaves it as it is (`rag.citations`), and the interface never makes a button of it. If the two
disagreed, a `[1]` written by the model would become a false source. So the rule is written twice,
here and in `frontend/src/features/answer/zones.ts`, and both pass the same cases
(`zones.cases.json`; its format: `tests/agents/test_zones.py`). Never change one of the three alone.

One pass, from left to right: the first zone opened wins, and nothing is looked for inside it.

- `block`: a line which, after blanks and the marks of lists (`-`, `*`, `+`, `1.`, `1)`, each with
  a blank) and quotations (`>`), starts with 3 or more backquotes or tildes. After backquotes, no
  other one on the line. Up to the end of the line made of as many of them or more, with nothing but
  blanks, and `>` if the block is in a quotation; without it, up to the end of the text.
- `code`: a run of N backquotes, up to the next run of exactly N, no empty line between them.
- `formula`: `\\[…\\]` or `\\(…\\)`, no empty line in it; `$$…$$` too (`_double_formula`); or `$…$`
  (`_short_formula`).
- A mark after an odd number of backslashes opens nothing, and closes no formula: in a code, a
  backslash is only a backslash.
- A mark that nothing closes is text; the reading goes on after it.

To read the same in both languages, nothing depends on what they know of Unicode or of regular
expressions: blanks are the space and the tab, a line ends with `\\n`, `\\r\\n` or `\\r` only,
letters are ranges of code points, and lengths count code points. The time is proportional to the
length, whatever the text: each search goes on from where the previous one of its kind stopped.
"""

import re
from bisect import bisect_left
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Final, Literal

ZoneKind = Literal["block", "code", "formula"]

MAX_SHORT_FORMULA: Final = 200  # code points between the dollars

_END_OF_LINE: Final = re.compile(r"\r\n|\r|\n")
# The marks of lists and quotations at the start of a line.
_HEAD: Final = re.compile(r"[ \t]*(?:(?:>|[-*+][ \t]|[0-9]{1,9}[.)][ \t])[ \t]*)*")
_FENCE: Final = re.compile(
    r"([ \t]*(?:(?:>|[-*+][ \t]|[0-9]{1,9}[.)][ \t])[ \t]*)*)(`{3,}|~{3,})([^\r\n]*)"
)
_CLOSING_FENCE: Final = re.compile(r"([ \t>]*)(`{3,}|~{3,})[ \t]*")
_MARK: Final = re.compile(r"\r\n|\r|\n|\\+|`+|\$")
# At the end of the line before it. `\r` alone is never the first half of `\r\n`.
_EMPTY_LINE: Final = re.compile(r"(?:\r\n|\r(?!\n)|\n)[ \t]*(?=[\r\n])")
_BACKQUOTES: Final = re.compile(r"`+")

_BLANK_INSIDE: Final = re.compile(r"[ \t\u00a0\u2000-\u200b\u202f\u205f\u3000]")
# A letter, a digit or another dollar: Latin, Greek, Cyrillic, Arabic… up to U+1FFF, then the
# scripts of Asia. The signs of these ranges count as letters (when in doubt, no formula), but for
# the comma, the semicolon and the question mark of Arabic.
_HOLDS_OUTSIDE: Final = re.compile(
    r"[$0-9A-Za-z\u00c0-\u060b\u060d-\u061a\u061c-\u061e\u0620-\u1fff\u3040-\ud7ff]"
)
_ONE_LETTER: Final = re.compile(r"[A-Za-z\u0370-\u03ff]")
_FORMULA_SIGN: Final = re.compile(r"[\\^_]")
_DOUBLE_FORMULA_SIGN: Final = re.compile(r"[\\^_=]")
_REST_OF_LINE_EMPTY: Final = re.compile(r"[ \t]*[\r\n]")


@dataclass(frozen=True)
class Zone:
    """`text[start:end]`; `opening` and `closing`: the lengths of what surrounds its content, for a
    block its first line and its last one. `closing` is 0 for a block that is not closed."""

    kind: ZoneKind
    start: int
    end: int
    opening: int
    closing: int
    before: str = ""  # of a block: what its first line holds before it


def read_zones(text: str) -> list[Zone]:
    """The codes and the formulas of `text`, in order."""
    return _Reader(text).read()


def end_of_line(text: str, start: int) -> tuple[int, int]:
    """Where the line that holds `start` ends, and where the next one starts."""
    found = _END_OF_LINE.search(text, start)
    return found.span() if found else (len(text), len(text))


class _Next:
    """The first place, from any point on, that `find` gives: remembered, for points asked from left
    to right."""

    def __init__(self, find: Callable[[int], int]) -> None:
        self._find, self._found = find, -1

    def __call__(self, start: int) -> int:
        if start > self._found:
            self._found = self._find(start)
        return self._found


class _Reader:
    """`len(text)` stands for a place that does not exist."""

    def __init__(self, text: str) -> None:
        self._text = text
        # Where the line being read starts, and where its first text does, once asked for.
        self._line = 0
        self._line_text: int | None = None
        self._runs: dict[int, list[int]] = {}
        for run in _BACKQUOTES.finditer(text):
            self._runs.setdefault(len(run[0]), []).append(run.start())
        self._empty_line = _Next(self._find_empty_line)
        self._ends = {
            mark: _Next(partial(self._find_end, mark)) for mark in ("$$", "$", "\\]", "\\)")
        }

    def read(self) -> list[Zone]:
        zones: list[Zone] = []
        at, starts_line = 0, True
        while True:
            if starts_line:
                self._line, self._line_text = at, None
                zone = self._block(at)
                if zone is not None:
                    zones.append(zone)
                    at = zone.end
            mark = _MARK.search(self._text, at)
            if mark is None:
                return zones
            starts_line = mark[0][0] in "\r\n"
            if starts_line:
                at = mark.end()
                continue
            zone, at = self._in_line(mark)
            if zone is not None:
                zones.append(zone)

    def _block(self, start: int) -> Zone | None:
        """The block whose first line starts at `start`."""
        text = self._text
        opened = _FENCE.match(text, start)
        if opened is None or (opened[2][0] == "`" and "`" in opened[3]):
            return None
        first, opening = opened.start(2), opened.end() - opened.start(2)
        _, line = end_of_line(text, opened.end())
        while line < len(text):
            end, following = end_of_line(text, line)
            closed = _CLOSING_FENCE.fullmatch(text, line, end)
            if (
                closed is not None
                and closed[2].startswith(opened[2])
                and (">" in opened[1] or ">" not in closed[1])
            ):
                return Zone("block", first, end, opening, end - line, opened[1])
            line = following
        return Zone("block", first, len(text), opening, 0, opened[1])

    def _in_line(self, mark: re.Match[str]) -> tuple[Zone | None, int]:
        """The code or the formula that `mark` opens, if any, and where the reading goes on."""
        text, start, after = self._text, mark.start(), mark.end()
        if mark[0][0] == "`":
            return self._code(start, after)
        if mark[0] == "$":
            if text.startswith("$$", start):
                return self._double_formula(start)
            return self._short_formula(start)
        protected = text[after : after + 1] if len(mark[0]) % 2 else ""
        if protected == "[":
            return self._formula(after - 1, "\\]")
        if protected == "(":
            return self._formula(after - 1, "\\)")
        return None, after + (1 if protected in ("`", "$") else 0)

    def _code(self, start: int, after: int) -> tuple[Zone | None, int]:
        size = after - start
        runs = self._runs.get(size, [])
        found = bisect_left(runs, after)
        if found == len(runs) or self._empty_line(after) < runs[found]:
            return None, after
        end = runs[found] + size
        return Zone("code", start, end, size, size), end

    def _formula(self, start: int, closing: str) -> tuple[Zone | None, int]:
        after = start + 2
        end = self._ends[closing](after)
        if end == len(self._text) or self._empty_line(after) < end:
            return None, after
        return Zone("formula", start, end + 2, 2, 2), end + 2

    def _double_formula(self, start: int) -> tuple[Zone | None, int]:
        """`$$…$$`, unless it looks like two prices (« Le Zinc ($$), la Table ($$) », the items of a
        list, the rows of a table). On one line, it starts its line, or has `\\`, `^`, `_`, `=` or a
        single letter. On several, it starts its line, and has one of these signs or nothing after
        its first dollars. No third dollar follows it."""
        text = self._text
        zone, at = self._formula(start, "$$")
        if zone is None:
            return None, at
        content = text[start + 2 : zone.end - 2]
        signed = _DOUBLE_FORMULA_SIGN.search(content) is not None
        if _END_OF_LINE.search(content):
            accepted = signed or _REST_OF_LINE_EMPTY.match(content) is not None
            accepted = accepted and self._starts_its_line(start)
        else:
            accepted = signed or _ONE_LETTER.fullmatch(content) is not None
            accepted = accepted or self._starts_its_line(start)
        if not accepted or text.startswith("$", zone.end):
            return None, start + 2
        return zone, at

    def _starts_its_line(self, start: int) -> bool:
        """Whether only marks of lists and quotations come before `start` on its line."""
        if self._line_text is None:
            head = _HEAD.match(self._text, self._line)
            self._line_text = head.end() if head else self._line
        return start == self._line_text

    def _short_formula(self, start: int) -> tuple[Zone | None, int]:
        """`$…$` on one line, `MAX_SHORT_FORMULA` at most, no blank just inside, nothing that holds
        to it outside, and a content that no amount has: `\\`, `^` or `_`, or a single letter."""
        text, after = self._text, start + 1
        end = self._ends["$"](after)
        if end == len(text) or not 0 < end - after <= MAX_SHORT_FORMULA:
            return None, after
        content = text[after:end]
        if (
            _END_OF_LINE.search(content)
            or _BLANK_INSIDE.match(content[0])
            or _BLANK_INSIDE.match(content[-1])
            or (start > 0 and _HOLDS_OUTSIDE.match(text[start - 1]))
            or _HOLDS_OUTSIDE.match(text[end + 1 : end + 2])
            or not (_FORMULA_SIGN.search(content) or _ONE_LETTER.fullmatch(content))
        ):
            return None, after
        return Zone("formula", start, end + 1, 1, 1), end + 1

    def _find_empty_line(self, start: int) -> int:
        found = _EMPTY_LINE.search(self._text, start)
        return found.start() if found else len(self._text)

    def _find_end(self, mark: str, start: int) -> int:
        """The next `mark` that no backslash protects."""
        text = self._text
        at = text.find(mark, start)
        while at != -1:
            before = at
            while before > 0 and text[before - 1] == "\\":
                before -= 1
            if (at - before) % 2 == 0:
                return at
            at = text.find(mark, at + 1)
        return len(text)
