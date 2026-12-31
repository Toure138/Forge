"""The calculations in a process of their own (spec 035, plan P6; same reasons as the reading child
of ADR-0005).

A table is an untrusted file, and 50,000 rows would hold the loop of the API: one child for each
request, without network, one at a time, killed after `SECONDS`. It is given paths and a checked
request, and answers in JSON: nothing that it sends is ever unpickled. Nothing of a table stays
anywhere once it has answered.

`perform` is the work itself, a plain function: `Calculator` runs it in the child, the tests of the
API in the same process (`InPlace`).
"""

import asyncio
import json
import multiprocessing
from base64 import b64decode, b64encode
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any, Final, Literal, Protocol

from pydantic import BaseModel, ConfigDict, ValidationError

from app.calculation import words
from app.calculation.engine import Result, Shared, TooManyRows, calculate
from app.calculation.recipe import Problem, Recipe, RecipeProblem, RecipeRefused, check
from app.calculation.sheet_reader import (
    Budget,
    RefusalReason,
    Sheet,
    TableMediaType,
    TableRefused,
    read_tables,
)
from app.calculation.values import (
    MAX_TABLES,
    Aside,
    Column,
    ColumnKind,
    Row,
    Table,
    key_of,
    table_and_line,
    written,
)
from app.calculation.workbook import Page, WorkbookRefused, is_exact, write
from app.ingestion.reader import ReadLimits

SECONDS: Final = 60.0
SAMPLE_ROWS: Final = 5  # all that a model sees of a table to write a recipe
SHOWN_ROWS: Final = 200  # of a result, or of the rows behind one of its rows
SHOWN_ASIDE: Final = 100
_ANSWER_BYTES: Final = 64 * 1024 * 1024
_CELL: Final = 500  # characters of one shown
_LONG_NUMBERS: Final = (
    "Les nombres de plus de 15 chiffres sont écrits en texte : Excel les changerait."
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- what is asked ---


class SourceFile(_Strict):
    """`sheets`: the places of those to read, None: all of them."""

    path: str
    media_type: TableMediaType
    name: str  # of the document, untrusted
    sheets: tuple[int, ...] | None = None


class Asked(_Strict):
    """A calculation on tables (`inputs`: positions among all those of the files, then of the
    results before it: `len(tables) + n`)."""

    recipe: Recipe
    inputs: tuple[int, ...]


class Limits(_Strict):
    max_pages: int
    max_uncompressed_bytes: int
    max_archive_entries: int


class Request(_Strict):
    """`describe`: what the tables are, without calculating. `calculate`: every calculation, in
    order; `origin`: a row of one result, by the positions of both, to have the rows behind it.
    `left_out`: the rows of the files behind no row of the last result (spec 048).
    `workbook`: the file of the results `shown`, all of them when empty."""

    files: tuple[SourceFile, ...]
    limits: Limits
    kind: Literal["describe", "calculate", "origin", "left_out", "workbook"] = "describe"
    calculations: tuple[Asked, ...] = ()
    origin: tuple[int, int] | None = None
    shown: tuple[int, ...] = ()
    named: str = ""  # the words of what is asked, for a file with too many sheets
    now: datetime | None = None


# --- what is answered ---


class ColumnView(_Strict):
    name: str
    kind: ColumnKind
    unit: str | None


class RowsView(_Strict):
    """Values as a person reads them; `total`: how many rows there are in all. `lines`: their place
    in the file, for rows of a source."""

    columns: tuple[ColumnView, ...]
    rows: tuple[tuple[str, ...], ...]
    total: int
    lines: tuple[int, ...] = ()


class TableView(_Strict):
    """A source table. `file` and `sheet`: where it is; `sample`: its first rows."""

    file: int
    sheet: int
    name: str
    document: str
    sample: RowsView
    notes: tuple[str, ...]


class StepView(_Strict):
    sentence: str
    rows: int
    notes: tuple[str, ...]


class AsideView(_Strict):
    """A row that did not count. `step`: from 0; None: it was not when the table was read."""

    step: int | None
    table: str
    line: int
    column: str | None
    written: str
    reason: str


class CalculationResult(_Strict):
    """`computed`: the numbers of the result, for the check of a text: one text holds them all."""

    title: str
    operations: tuple[str, ...]
    tables: tuple[int, ...]  # the source tables that it uses, even through another result
    rows_read: int
    steps: tuple[StepView, ...]
    aside: tuple[AsideView, ...]
    aside_total: int
    result: RowsView
    rounding: str | None
    digest: str
    # The cells that hold an address (row, column of `result`) with a value that also went to
    # someone else: a match had several rows for it, so nobody knows whose it is (spec 041).
    ambiguous: tuple[tuple[int, int], ...] = ()
    left_out: int = 0  # rows that were read, and are behind no row of the result


class Answer(_Strict):
    """One of these, by the kind of the request, or why there is none. `problem`: of the recipe of
    the calculation `failed`, by its operation."""

    refused: RefusalReason | None = None
    problem: RecipeProblem | None = None
    operation: int | None = None
    failed: int | None = None
    tables: tuple[TableView, ...] = ()
    calculations: tuple[CalculationResult, ...] = ()
    origin: tuple[tuple[str, RowsView], ...] = ()
    workbook: str | None = None  # base64

    @property
    def file(self) -> bytes | None:
        return None if self.workbook is None else b64decode(self.workbook)


# --- the work ---


def perform(request: Request) -> Answer:
    limits = ReadLimits(**request.limits.model_dump())
    sheets: list[tuple[int, Sheet]] = []
    budget = Budget()
    try:
        for place, file in enumerate(request.files):
            found = read_tables(
                Path(file.path),
                file.media_type,
                limits,
                first=len(sheets),
                only=file.sheets,
                named=request.named,
                budget=budget,
            )
            if file.sheets is not None and {sheet.place for sheet in found} != set(file.sheets):
                raise TableRefused("no_table")
            sheets += [(place, sheet) for sheet in found]
        if not sheets:
            raise TableRefused("no_table")
    except TableRefused as refused:
        return Answer(refused=refused.reason)
    if request.kind == "describe":
        return Answer(tables=tuple(_described(request, sheets)))
    return _calculated(request, sheets)


def _names(request: Request, sheets: Sequence[tuple[int, Sheet]]) -> list[str]:
    """« Échéances (dues.xlsx) »: the sheet, and its document."""
    return [
        f"{sheet.table.name} ({request.files[place].name})"
        if sheet.table.name
        else request.files[place].name
        for place, sheet in sheets
    ]


def _described(request: Request, sheets: Sequence[tuple[int, Sheet]]) -> list[TableView]:
    return [
        TableView(
            file=place,
            sheet=sheet.place,
            name=name,
            document=request.files[place].name,
            sample=_rows(sheet.table.columns, sheet.table.rows, SAMPLE_ROWS),
            notes=tuple(words.about(sheet)),
        )
        for (place, sheet), name in zip(sheets, _names(request, sheets), strict=True)
    ]


def _calculated(request: Request, sheets: Sequence[tuple[int, Sheet]]) -> Answer:
    names = _names(request, sheets)
    known = [
        Table(name, sheet.table.columns, sheet.table.rows)
        for (_, sheet), name in zip(sheets, names, strict=True)
    ]
    uses = [{place} for place in range(len(known))]
    shared: Shared = {}
    done: list[CalculationResult] = []
    results: list[tuple[Result, list[str]]] = []
    for place, asked in enumerate(request.calculations):
        try:
            if not asked.inputs or any(not 0 <= n < len(known) for n in asked.inputs):
                raise RecipeRefused(Problem("unknown_table"))
            given = [known[n] for n in asked.inputs]
            steps = check(asked.recipe, [table.columns for table in given])
            result = calculate(asked.recipe.title, steps, given)
        except RecipeRefused as refused:
            problem = refused.problem
            return Answer(problem=problem.kind, operation=problem.operation, failed=place)
        except TooManyRows:
            return Answer(refused="too_large", failed=place)
        used = set().union(*(uses[n] for n in asked.inputs))
        sentences = words.sentences(steps, [(table.name, table.columns) for table in given])
        for line, of in result.shared.items():
            shared.setdefault(line, set()).update(of)
        view = _view(asked, result, sentences, sorted(used), sheets, names)
        doubtful = _ambiguous(result.table, shared, sheets)
        out = sum(len(rows) for _, rows in _left_out(result, sorted(used), sheets))
        view = view.model_copy(update={"ambiguous": doubtful, "left_out": out})
        done.append(view)
        explained = _explained(view, [sheets[n] for n in sorted(used)], names)
        if any(
            isinstance(cell, Decimal) and not is_exact(cell)
            for row in result.table.rows
            for cell in row.cells
        ):
            explained.append(_LONG_NUMBERS)
        results.append((result, explained))
        known.append(Table(result.table.name, result.table.columns, result.table.rows))
        uses.append(used)
    if request.kind == "origin":
        origin = _origin(request, results, sheets, names)
        return Answer(calculations=tuple(done), origin=origin)
    if request.kind == "left_out" and results:
        out_of = _left_out(results[-1][0], done[-1].tables, sheets)
        shown = tuple((names[table], _numbered(sheets[table][1], rows)) for table, rows in out_of)
        return Answer(calculations=tuple(done), origin=shown)
    if request.kind == "workbook":
        pages = [
            Page(
                results[n][0].table.name,
                results[n][0].table,
                results[n][1],
                done[n].aside_total > 0,
            )
            for n in request.shown or range(len(done))
        ]
        try:
            data = write(pages, now=request.now or datetime(2000, 1, 1))
        except WorkbookRefused:
            return Answer(refused="unreadable")
        return Answer(calculations=tuple(done), workbook=b64encode(data).decode())
    return Answer(calculations=tuple(done))


def _ambiguous(
    table: Table, shared: Shared, sheets: Sequence[tuple[int, Sheet]]
) -> tuple[tuple[int, int], ...]:
    """`CalculationResult.ambiguous`, of the rows shown. The row of the file that holds the address
    says who it is; every other row behind this one must have been given to that one alone."""
    if not shared:
        return ()
    by_line: dict[int, dict[int, Row]] = {}
    found = []
    for n, row in enumerate(table.rows[:SHOWN_ROWS]):
        for column, cell in enumerate(row.cells):
            if not isinstance(cell, str) or "@" not in cell:
                continue
            theirs, others = set[int](), []
            for number in row.lines:
                origin, _ = table_and_line(number)
                if origin not in by_line:
                    rows = sheets[origin][1].table.rows
                    by_line[origin] = {one.lines[0]: one for one in rows}
                holder = by_line[origin].get(number)
                if holder is not None and any(key_of(c) == key_of(cell) for c in holder.cells):
                    theirs.add(origin)
                else:
                    others.append(number)
            if not theirs or any(shared.get(number, set()) & theirs for number in others):
                found.append((n, column))
    return tuple(found)


def _view(
    asked: Asked,
    result: Result,
    sentences: Sequence[str],
    used: Sequence[int],
    sheets: Sequence[tuple[int, Sheet]],
    names: Sequence[str],
) -> CalculationResult:
    from_reading = [one for n in used for one in sheets[n][1].table.aside]
    aside = [
        *((None, one) for one in from_reading),
        *((step, one) for step, one in result.aside),
    ]

    def told(step: int | None, one: Aside) -> AsideView:
        return AsideView(
            step=step,
            table=names[one.table],
            line=one.line,
            column=one.column,
            written=one.written[:_CELL],
            reason=words.REASONS[one.why],
        )

    return CalculationResult(
        title=result.table.name,
        operations=tuple(sorted({operation.op for operation in asked.recipe.operations})),
        tables=tuple(used),
        rows_read=sum(len(sheets[n][1].table.rows) for n in used),
        steps=tuple(
            StepView(sentence=said, rows=report.rows, notes=tuple(words.notes(report)))
            for said, report in zip(sentences, result.reports, strict=True)
        ),
        aside=tuple(told(*one) for one in aside[:SHOWN_ASIDE]),
        aside_total=len(aside),
        result=_rows(result.table.columns, result.table.rows, SHOWN_ROWS),
        rounding=words.rounding(result.table.columns),
        digest=result.digest,
    )


def _explained(
    view: CalculationResult, used: Sequence[tuple[int, Sheet]], names: Sequence[str]
) -> list[str]:
    """The lines of « Calculs et sources » (FR-13)."""
    lines = ["Sources :"]
    for n, (_, sheet) in zip(view.tables, used, strict=True):
        about = " ".join(words.about(sheet))
        lines.append(f"- {names[n]}{f' : {about}' if about else ''}")
    lines.append("Étapes :")
    for n, step in enumerate(view.steps, 1):
        notes = f" ({' ; '.join(step.notes)})" if step.notes else ""
        lines.append(f"{n}. {step.sentence} → {step.rows} lignes{notes}")
    if view.rounding:
        lines.append(view.rounding)
    if view.aside_total:
        lines.append(f"Lignes écartées : {view.aside_total}")
        lines += [
            f"- {one.table}, ligne {one.line}"
            f"{f', {one.column}' if one.column else ''}"
            f"{f' : « {one.written} »' if one.written else ''} {one.reason}"
            for one in view.aside
        ]
        if view.aside_total > len(view.aside):
            lines.append(f"- et {view.aside_total - len(view.aside)} autres")
    return lines


def _origin(
    request: Request,
    results: Sequence[tuple[Result, list[str]]],
    sheets: Sequence[tuple[int, Sheet]],
    names: Sequence[str],
) -> tuple[tuple[str, RowsView], ...]:
    """The rows of the files behind one row of a result, table by table."""
    calculation, place = request.origin or (0, 0)
    if not 0 <= calculation < len(results):
        return ()
    rows = results[calculation][0].table.rows
    if not 0 <= place < len(rows):
        return ()
    by_table: dict[int, set[int]] = {}
    for number in rows[place].lines:
        table, line = table_and_line(number)
        by_table.setdefault(table, set()).add(line)
    found = []
    for table, lines in sorted(by_table.items()):
        source = sheets[table][1].table
        kept = [row for row in source.rows if table_and_line(row.lines[0])[1] in lines]
        found.append((names[table], _numbered(sheets[table][1], kept)))
    return tuple(found)


def _left_out(
    result: Result, used: Sequence[int], sheets: Sequence[tuple[int, Sheet]]
) -> list[tuple[int, list[Row]]]:
    """The rows of the tables `used` that are behind no row of `result`, table by table."""
    counted = {number for row in result.table.rows for number in row.lines}
    found = [(n, [r for r in sheets[n][1].table.rows if r.lines[0] not in counted]) for n in used]
    return [(n, rows) for n, rows in found if rows]


def _numbered(sheet: Sheet, rows: Sequence[Row]) -> RowsView:
    return _rows(sheet.table.columns, rows, SHOWN_ROWS, numbered=True)


def _rows(
    columns: Sequence[Column], rows: Sequence[Row], most: int, *, numbered: bool = False
) -> RowsView:
    return RowsView(
        columns=tuple(ColumnView(name=c.name, kind=c.kind, unit=c.unit) for c in columns),
        rows=tuple(
            tuple(
                written(cell, column.unit)[:_CELL]
                for cell, column in zip(row.cells, columns, strict=True)
            )
            for row in rows[:most]
        ),
        total=len(rows),
        lines=tuple(table_and_line(row.lines[0])[1] for row in rows[:most]) if numbered else (),
    )


# --- where it runs ---


class CalculationFailed(Exception):
    """The child crashed, took too long, or did not answer what was expected. No detail: it may
    come from a table."""


class Calculator(Protocol):
    async def run(self, request: Request) -> Answer: ...


class InPlace:
    """In a thread of the same process, for the tests."""

    async def run(self, request: Request) -> Answer:
        return await asyncio.to_thread(perform, request)


def _child_main(connection: Connection) -> None:
    from app.ingestion.reader_process import install_network_guard

    install_network_guard()
    try:
        answer = perform(Request.model_validate_json(connection.recv_bytes()))
        connection.send_bytes(answer.model_dump_json().encode())
    finally:
        connection.close()


class CalculatorProcess:
    """One child at a time: a calculation may take a good part of the memory left."""

    def __init__(self, seconds: float = SECONDS) -> None:
        self._seconds = seconds
        self._place = asyncio.Semaphore(1)

    async def run(self, request: Request) -> Answer:
        async with self._place:
            here, there = multiprocessing.get_context("spawn").Pipe()
            child = multiprocessing.get_context("spawn").Process(
                target=_child_main, args=(there,), daemon=True
            )
            await asyncio.to_thread(child.start)
            there.close()
            work = asyncio.ensure_future(asyncio.to_thread(self._ask, here, request))
            try:
                data = await asyncio.shield(work)
                return Answer.model_validate(json.loads(data))
            except (EOFError, OSError, ValueError, ValidationError):
                raise CalculationFailed from None
            finally:  # cancelled as well: the person left
                await asyncio.shield(asyncio.to_thread(_end, child, here, work))

    def _ask(self, here: Any, request: Request) -> bytes:
        here.send_bytes(request.model_dump_json().encode())
        if not here.poll(self._seconds):
            raise EOFError
        data: bytes = here.recv_bytes(_ANSWER_BYTES)
        return data


def _end(child: Any, here: Any, work: Any) -> None:
    child.join(0.2)
    if child.is_alive():
        child.kill()  # its end of the pipe goes with it: a thread still waiting is told
    child.join(5)
    here.close() if work.done() else None
    child.close()


__all__ = ["MAX_TABLES", "Calculator", "CalculatorProcess", "InPlace", "perform"]
