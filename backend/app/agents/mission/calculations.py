"""A calculation inside a Mission: what the model is shown of it, and how a text cites it (spec
035, plan P4 and P7; FR-6, FR-11, FR-17, FR-18).

A text cites the calculation of the third task as `[C3]`. The first time, Forge writes beside it the
short ids of the documents that it comes from: the check of the citations then holds their rights
like those of any source. Once checked, `[C3]` becomes a number after those of the citations. One
that the text was never given, or whose documents are lost, is taken out.

The cells and the names of the columns come from documents: data, always escaped by the prompts.
"""

import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final

from app.agents.mission.context import Handed, NamedCalculation
from app.agents.rag.citations import VerifiedAnswer, candidates, number_marker, short_id
from app.agents.rag.zones import read_zones
from app.calculation.process import ColumnView, RowsView
from app.calculation.values import Column
from app.schemas.calculations import (
    MAX_CALCULATIONS,
    MAX_KEPT_BYTES,
    Calculation,
    KeptCalculation,
    TableSource,
)
from app.services.outside import is_outside

SHOWN_TO_WRITE: Final = 60  # rows of a result, for the model that writes
_CELL: Final = 80  # characters of one, in what proposes a calculation
_MARKER: Final = re.compile(r"[ \t]*\[([^\[\]\r\n]{1,60})\]")
_ID: Final = re.compile(r"C[0-9]{1,2}", re.IGNORECASE)


@dataclass(frozen=True)
class RecipeInput:
    """`T1`, `T2`… : a table, or the result of another calculation."""

    name: str  # untrusted
    sample: RowsView

    @property
    def columns(self) -> list[Column]:
        return [Column(one.name, one.kind, one.unit) for one in self.sample.columns]


def inputs_of(given: Iterable[Handed]) -> tuple[list[RecipeInput], list[TableSource | Calculation]]:
    """What a calculation works on, as it is shown, then what gives it again."""
    shown: list[RecipeInput] = []
    sources: list[TableSource | Calculation] = []
    for handed in given:
        for table in handed.tables:
            if table.source not in sources:
                shown.append(RecipeInput(table.view.name, table.view.sample))
                sources.append(table.source)
        if handed.text is None:
            for one in handed.calculations:
                shown.append(RecipeInput(one.made.result.title, one.made.result.result))
                sources.append(one.made.calculation)
    return shown, sources


def column_line(column: ColumnView) -> str:
    """Its name last and alone: a model takes what follows a name for a part of it."""
    unit = f" in {column.unit}" if column.unit else ""
    return f"{column.kind}{unit}: {column.name}"


def sample_lines(sample: RowsView, rows: int) -> list[str]:
    return [" | ".join(cell[:_CELL] for cell in row) for row in sample.rows[:rows]]


def markdown(view: RowsView, rows: int | None = None) -> str:
    """The rows as a table, each unit in its cells."""

    def line(cells: Sequence[str]) -> str:
        return "| " + " | ".join(_in_a_cell(cell) for cell in cells) + " |"

    head = [c.name if not c.unit else f"{c.name} ({c.unit})" for c in view.columns]
    return "\n".join([line(head), line(["---"] * len(head)), *map(line, view.rows[:rows])])


def _in_a_cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "/")


def as_passage(one: NamedCalculation) -> str:
    """All that a number of a text may come from: the operations, then the result."""
    result = one.made.result
    told = [result.title]
    for step in result.steps:
        told += [step.sentence, *step.notes, f"{step.rows} lignes"]
    told += [f"{result.aside_total} lignes écartées", f"{result.rows_read} lignes lues"]
    return "\n".join([*told, "", markdown(result.result)])


# --- how a text cites them ---


def by_id(calculations: Iterable[NamedCalculation]) -> dict[str, NamedCalculation]:
    return {one.id: one for one in calculations}


def with_sources(text: str, known: Mapping[str, NamedCalculation]) -> str:
    """`text` with each `[C3]` alone in its brackets, those of `known` only, and beside the first
    one the short ids of its documents."""
    cited: set[str] = set()

    def write(marker: re.Match[str]) -> str:
        elements = [one.strip() for one in marker[1].split(",")]
        if not any(_ID.fullmatch(one) for one in elements):
            return marker[0]
        if not all(_ID.fullmatch(one) or candidates(one) for one in elements):
            return marker[0]
        found = []
        for element in elements:
            if not _ID.fullmatch(element):
                found.append(element)
                continue
            name = element.upper()
            if name in known:
                found.append(name)
                if name not in cited:
                    cited.add(name)
                    found += [short_id(p.chunk_id) for p in known[name].made.sources]
        blanks = marker[0][: marker[0].index("[")]
        return blanks + "".join(f"[{one}]" for one in found) if found else ""

    return _outside_of_codes(text, lambda part: _MARKER.sub(write, part))


@dataclass(frozen=True)
class Numbered:
    """An answer as it is shown: `calculations`, by their number, after those of the citations. The
    ones that the text does not cite come last."""

    answer: VerifiedAnswer
    calculations: dict[int, NamedCalculation]


def numbered(answer: VerifiedAnswer, given: Sequence[NamedCalculation]) -> Numbered:
    """`answer`, whose citations are checked, with a number for each `[C3]`. One whose documents
    are not all cited any more lost a right: its mark goes too."""
    readable = {citation.chunk_id for citation in answer.citations}
    known = by_id(given)
    first = len(answer.citations) + 1
    numbers: dict[str, int] = {}
    lost: set[str] = set()

    def write(marker: re.Match[str]) -> str:
        name = marker[1].strip().upper()
        if not _ID.fullmatch(name):
            return marker[0]
        one = known.get(name)
        if one is None or any(p.chunk_id not in readable for p in one.made.sources):
            lost.add(name)
            return ""
        n = numbers.setdefault(name, first + len(numbers))
        return marker[0][: marker[0].index("[")] + number_marker(n)

    text = _outside_of_codes(answer.answer, lambda part: _MARKER.sub(write, part))
    for name in known:
        if name not in numbers and name not in lost:
            numbers[name] = first + len(numbers)
    shown = {n: known[name] for name, n in numbers.items()}
    return Numbered(replace(answer, answer=text.strip()), shown)


def to_keep(
    calculations: Mapping[int, NamedCalculation], right: Collection[int]
) -> list[KeptCalculation]:
    """What gives them again, by their number: the ones that the text cites come first. Beyond what
    a Mission may keep, the last ones cannot be opened; the result is shown all the same. Those on
    the answer of an external tool are not kept: nothing would give it again (spec 044, Q9)."""
    kept: list[KeptCalculation] = []
    size = 0
    for n in sorted(calculations)[:MAX_CALCULATIONS]:
        one = calculations[n]
        if any(is_outside(table.knowledge_base_id) for table in one.made.calculation.tables):
            continue
        made = KeptCalculation(
            n=n, task=one.place, calculation=one.made.calculation, right=n in right
        )
        size += len(made.model_dump_json().encode())
        if size > MAX_KEPT_BYTES:
            break
        kept.append(made)
    return kept


def _outside_of_codes(text: str, change: Callable[[str], str]) -> str:
    written, at = "", 0
    for zone in read_zones(text):  # `C3` there is a cell, or anything else
        written += change(text[at : zone.start]) + text[zone.start : zone.end]
        at = zone.end
    return written + change(text[at:])
