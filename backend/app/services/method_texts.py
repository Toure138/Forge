"""What Forge takes out of the texts of a Mission before they are shown as those of a method (spec
039, plan P3; FR-4). Pure.

It only knows what it can recognize: an address, the name of a document, a number that the person
did not write in their request, eight words in a row of a cited passage. Each becomes `[…]`. The
rest is shown, whatever it is: the person reads it again, and this is the real protection.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Final

REMOVED: Final = "[…]"
WORDS_IN_A_ROW: Final = 8

_ADDRESS: Final = re.compile(r"\b(?:https?://|www\.)\S*[^\s,.;:)»]", re.IGNORECASE)
_EMAIL: Final = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_FILE: Final = re.compile(
    r"[^\s«»\"“”()<>,;:]+\.(?:pdf|docx?|xlsx?|xlsm|pptx?|csv|txt|md|odt|ods|html?|png|jpe?g|eml)\b",
    re.IGNORECASE,
)
_NUMBER: Final = re.compile(
    r"(?<![\w.,])(?P<number>\d+(?:[ \u00a0\u202f.,']\d+)*)"
    r"(?P<unit>\s?(?:€|\$|£|%|(?:euros?|eur|usd|dollars?|francs?|fcfa|xof|chf|cad|gbp)\b))?",
    re.IGNORECASE,
)
_CURRENCY_FIRST: Final = re.compile(r"[€$£]\s?$")
_YEAR: Final = re.compile(r"(?:19|20)\d{2}")
_WORD: Final = re.compile(r"\w+")


@dataclass
class Cleaner:
    """`request`: what the person wrote; a number of it is a rule of theirs. `documents`: the names
    of those that the Mission read. `passages`: the texts that its result cites."""

    request: str
    documents: Sequence[str] = ()
    passages: Sequence[str] = ()
    removed: int = 0
    _asked: frozenset[str] = field(init=False)
    _names: re.Pattern[str] | None = field(init=False)
    _rows: frozenset[tuple[str, ...]] = field(init=False)

    def __post_init__(self) -> None:
        self._asked = frozenset(_digits(m["number"]) for m in _NUMBER.finditer(self.request))
        self._names = _names(self.documents)
        self._rows = frozenset(row for text in self.passages for row, _ in _rows(text))

    def clean(self, text: str) -> str:
        """`text` without what was recognized; `removed` counts it."""
        text = self._without_extracts(text)
        for pattern in (_ADDRESS, _EMAIL, self._names, _FILE):
            if pattern is not None:
                text = pattern.sub(self._gone, text)
        text = _NUMBER.sub(self._number, text)
        return re.sub(rf"{re.escape(REMOVED)}(?:\s*{re.escape(REMOVED)})+", REMOVED, text)

    def _gone(self, found: re.Match[str]) -> str:
        self.removed += 1
        return REMOVED

    def _number(self, found: re.Match[str]) -> str:
        number, unit = _digits(found["number"]), found["unit"]
        priced = unit is not None or _CURRENCY_FIRST.search(found.string[: found.start()])
        if number in self._asked or (
            not priced and (len(number) < 3 or _YEAR.fullmatch(found["number"]))
        ):
            return found[0]
        return self._gone(found)

    def _without_extracts(self, text: str) -> str:
        spans: list[tuple[int, int]] = []
        for row, (start, end) in _rows(text):
            if row in self._rows:
                if spans and start <= spans[-1][1]:
                    spans[-1] = (spans[-1][0], end)
                else:
                    spans.append((start, end))
        for start, end in reversed(spans):
            text = text[:start] + REMOVED + text[end:]
            self.removed += 1
        return text


def without_holes(text: str) -> str:
    """What `text` says beside what was taken out; empty when nothing but small words is left."""
    left = " ".join(text.replace(REMOVED, " ").split())
    return left if any(len(word) > 3 for word in _WORD.findall(left)) else ""


def _digits(number: str) -> str:
    return re.sub(r"\D", "", number)


def _names(documents: Iterable[str]) -> re.Pattern[str] | None:
    """The names, and without their extension if this says more than one word: « bail » alone is
    what a task looks for, not the name of `Bail.pdf`. The longest first."""
    names = set(documents)
    names |= {s for s in (PurePath(n).stem for n in names) if re.search(r"\w[\W_]+\w|\d", s)}
    if not names:
        return None
    known = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
    return re.compile(rf"(?<!\w)(?:{known})(?!\w)", re.IGNORECASE)


def _rows(text: str) -> Iterable[tuple[tuple[str, ...], tuple[int, int]]]:
    """Every `WORDS_IN_A_ROW` words of `text`, with where they are."""
    words = [(m[0].casefold(), m.start(), m.end()) for m in _WORD.finditer(text)]
    for first in range(len(words) - WORDS_IN_A_ROW + 1):
        row = words[first : first + WORDS_IN_A_ROW]
        yield tuple(word for word, _, _ in row), (row[0][1], row[-1][2])


# --- variables in a text ---

_PLACE: Final = re.compile(r"\{\{([^{}]*)\}\}")


def variables_in(text: str) -> list[str]:
    return [name.strip() for name in _PLACE.findall(text)]


def fill(text: str, values: Mapping[str, str]) -> str:
    """`text` with the value of each of its variables: once, a value is never read again."""
    return _PLACE.sub(lambda found: values.get(found[1].strip(), found[0]), text)
