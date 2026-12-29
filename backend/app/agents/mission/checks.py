"""« Vérifier »: whether a verified text holds what was expected, by rules (spec 034, plan P6 and
P7; FR-6, FR-8, FR-10).

Pure: a text whose citations are already checked (`rag.citations`), what its writer says of each
expected item, and the items. That say-so proves nothing alone: an item is answered only by a
source that the check of the citations kept. Nothing written in a document changes a rule.

A number is looked for in the sources written beside it, as a chart does (spec 027): in the same
cell, else in its row, else in its header; on the same line of a text. When in doubt, nothing is
said: a small number without a unit, a year, a date and the row of a total are not checked.
"""

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from app.agents.rag.citations import VerifiedAnswer, short_id
from app.agents.rag.numbers import (
    CURRENCIES,
    Number,
    Numbers,
    completed,
    is_among,
    numbers_in,
    numbers_written,
    unit_of_header,
)
from app.agents.rag.tables import Table, read_tables
from app.schemas.missions import (
    ExpectedItem,
    Finding,
    Language,
    MissionCause,
    MissionEnding,
)
from app.schemas.search import Citation
from app.services.answer_blocks import is_total

# What a writer says of an item, by its position: the short ids of the passages that answer it.
Claims = Mapping[int, frozenset[str]]

_CLAIM: Final = re.compile(r"[ \t]*[*`_-]{0,3}[ \t]*@[ \t]*([0-9]{1,2})\b(.*)")
_SHORT_ID: Final = re.compile(r"(?<![0-9a-zA-Z])[0-9a-f]{8}(?![0-9a-zA-Z])")
_SOURCE: Final = re.compile(r"\[([0-9]{1,3})\]")
_IN_A_LIST: Final = re.compile(r"\s*(?:[-*+]|[0-9]{1,3}[.)])\s+")
_UNANSWERED: Final[frozenset[MissionCause]] = frozenset(
    {"not_found", "limit", "task_failed", "not_read", "no_source"}
)
_WORD: Final = re.compile(r"[^\W\d_]+")
_FEW_WORDS: Final = 12
# The words that a text of each language cannot do without.
_COMMON: Final[dict[Language, str]] = {
    "fr": "le la les des du de et est dans pour que qui une sur avec par au aux",
    "en": "the of and to in is for that with on are by this be from as at it",
    "es": "el la los las de del y es en para que por con una se al lo su",
    "de": "der die das und ist in den von zu mit für auf dem ein eine im nicht",
    "it": "il la di che e è per un una con del della sono nel da le gli i",
    "pt": "o a os as de do da e é em para que por com uma não no na dos",
}
_WORDS: Final = {language: frozenset(words.split()) for language, words in _COMMON.items()}


def split_claims(text: str) -> tuple[str, dict[int, frozenset[str]]]:
    """`text` as its reader gets it, and what it says of each item."""
    kept, claims = [], {}
    for line in text.split("\n"):
        found = _CLAIM.fullmatch(line)
        if found is None:
            kept.append(line)
        elif found[1] != "0":
            claims[int(found[1]) - 1] = frozenset(_SHORT_ID.findall(found[2].lower()))
    return ("\n".join(kept).rstrip() if claims else text), claims


def check(
    items: Sequence[ExpectedItem],
    language: Language | None,
    answer: VerifiedAnswer,
    claims: Claims,
    *,
    unanswered: MissionCause,
) -> tuple[Finding, ...]:
    """What is wrong with `answer`: one cause at most for each item. `unanswered`: that of an item
    which the text says nothing of."""
    numbers = {short_id(citation.chunk_id): citation.n for citation in answer.citations}
    text = _Text(answer.answer, answer.citations)
    wrong = text.wrong_numbers()
    findings: list[Finding] = []
    blamed: set[int] = set()
    for n, item in enumerate(items):
        claimed = claims.get(n, frozenset())
        sources = {numbers[found] for found in claimed if found in numbers}
        cause: MissionCause | None = None
        if not sources:
            cause = "no_source" if claimed else unanswered
        elif any(sources & beside for beside in wrong):
            cause = "wrong_number"
            blamed |= sources
        elif not text.has(item.form, sources):
            cause = "form"
        if cause is not None:
            findings.append(Finding(item=n, cause=cause))
    if any(not beside & blamed for beside in wrong):
        findings.append(Finding(cause="wrong_number"))
    if language is not None and speaks_another(answer.answer, language):
        findings.append(Finding(cause="language"))
    return tuple(findings)


def ending_of(
    items: Sequence[ExpectedItem], findings: Sequence[Finding], *, short: bool
) -> MissionEnding:
    """« Failed »: not one item has an answer. `short`: something is missing that no item tells."""
    unanswered = {f.item for f in findings if f.item is not None and f.cause in _UNANSWERED}
    if items and len(unanswered) == len(items):
        return "failed"
    return "incomplete" if findings or short else "complete"


def speaks_another(text: str, language: Language) -> bool:
    """Whether `text` is clearly in another of the languages known here."""
    words = [word.casefold() for word in _WORD.findall(text)]
    count = {name: sum(word in common for word in words) for name, common in _WORDS.items()}
    most = max(count, key=lambda name: count[name])
    return most != language and count[most] >= max(_FEW_WORDS, 2 * count[language])


@dataclass(frozen=True)
class _Beside:
    """A number, and the sources written beside it."""

    number: Number
    sources: frozenset[int]


class _Text:
    def __init__(self, text: str, citations: Sequence[Citation]) -> None:
        self._passages = {citation.n: citation.text for citation in citations}
        self._tables = read_tables(text, self._passages)
        self._lines = list(_outside(text, self._tables))

    def has(self, form: str, sources: Iterable[int]) -> bool:
        """Whether one of `sources` is cited in this form."""
        wanted = set(sources)
        match form:
            case "table":
                cells = (c for t in self._tables for row in (t.header, *t.rows) for c in row)
                return any(wanted & set(cell.sources) for cell in cells)
            case "list":
                return any(
                    _IN_A_LIST.match(line) and wanted & self._cited(line) for line in self._lines
                )
        return True

    def wrong_numbers(self) -> list[frozenset[int]]:
        """The sources beside each number that none of them has."""
        beside = [found for found in self._numbers() if found.sources and _is_checked(found.number)]
        wanted: dict[int, set[Decimal]] = {}
        for found in beside:
            assert found.number.value is not None
            for n in found.sources:
                wanted.setdefault(n, set()).add(abs(found.number.value))
        read: dict[int, Numbers] = {
            n: numbers_in(self._passages[n], values) for n, values in wanted.items()
        }
        return [
            found.sources
            for found in beside
            if not any(is_among(found.number, read[n]) for n in found.sources)
        ]

    def _cited(self, line: str) -> frozenset[int]:
        return frozenset(int(n) for n in _SOURCE.findall(line) if int(n) in self._passages)

    def _numbers(self) -> Iterator[_Beside]:
        for line in self._lines:
            sources = self._cited(line)
            if sources:
                for number in numbers_written(_IN_A_LIST.sub("", _SOURCE.sub(" ", line), count=1)):
                    yield _Beside(number, sources)
        for table in self._tables:
            yield from _of_table(table)


def _outside(text: str, tables: Sequence[Table]) -> Iterator[str]:
    """The lines that are in no table."""
    at = 0
    for table in tables:
        yield from text[at : table.start].split("\n")
        at = table.end
    yield from text[at:].split("\n")


def _of_table(table: Table) -> Iterator[_Beside]:
    for row in table.rows:
        if is_total(row):
            continue
        of_row = frozenset(n for cell in row for n in cell.sources)
        for place, cell in enumerate(row):
            header = table.header[place] if place < len(table.header) else None
            sources = (
                frozenset(cell.sources) or of_row or frozenset(header.sources if header else ())
            )
            found = numbers_written(_SOURCE.sub(" ", cell.written))
            unit = unit_of_header(header.written) if header is not None else None
            for number in found:
                if unit is not None and len(found) == 1:
                    number = Number(number.value, completed(number.unit, unit))
                yield _Beside(number, sources)


def _is_checked(number: Number) -> bool:
    value, unit = number.value, number.unit
    if value is None:
        return False
    if unit.what in CURRENCIES or unit.what == "%":
        return True
    whole = value == value.to_integral_value()
    if whole and unit.what is None and 1900 <= abs(value) <= 2100:
        return False  # a year
    return abs(value) >= 100 or not whole
