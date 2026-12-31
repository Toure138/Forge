"""Tables and calculations for one person, with their rights of the moment (spec 035, plan P1, P4
and P6; FR-1, FR-4, FR-9).

Each call opens the documents again through `Originals` (`DocumentAccess.original` or, for the files
of a conversation, `AttachedOriginals`), hands their paths to the
child that reads and calculates (`calculation.process`), and forgets everything. So a right that was
lost, a document that is gone or another content is always noticed: `OutOfReach`, without a reason.
"""

from collections.abc import AsyncIterator, Collection, Iterable, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Protocol, cast
from uuid import UUID

from app.calculation.process import (
    Answer,
    Asked,
    CalculationFailed,
    CalculationResult,
    Calculator,
    Limits,
    Request,
    SourceFile,
    TableView,
)
from app.calculation.recipe import Recipe
from app.calculation.sheet_reader import TableMediaType
from app.calculation.values import MAX_TABLES, key_of
from app.core.config import Settings
from app.core.errors import ApiError
from app.schemas.calculations import (
    Calculation,
    CalculationDocument,
    CalculationFailure,
    CalculationRef,
    CalculationRows,
    CalculationView,
    KeptCalculation,
    RowsOfTable,
    TableSource,
)
from app.services.document_access import Original
from app.services.search import TABLE_MEDIA, Passage

TABLES: Final = TABLE_MEDIA


class NotCalculable(Exception):
    """A table that cannot be read whole, or operations that give nothing. Closed words only."""

    def __init__(self, cause: CalculationFailure) -> None:
        super().__init__(cause)
        self.cause: CalculationFailure = cause


class OutOfReach(Exception):
    """A document can no longer be read, or no longer holds the same thing."""


def calculation_unavailable() -> ApiError:
    return ApiError(
        409,
        "calculation_unavailable",
        "This calculation cannot be made again: a document changed or is out of reach.",
    )


class FoundDocument(Protocol):
    @property
    def document_id(self) -> UUID: ...
    @property
    def knowledge_base_id(self) -> UUID | None: ...


class Originals(Protocol):
    """What one person may read now, by its identifier."""

    def original(
        self, document_id: UUID, *, media: Collection[str]
    ) -> AbstractAsyncContextManager[Original | None]: ...


@dataclass(frozen=True)
class OpenedTable:
    """A table that a person may read. `first`: the first passage of its document, that stands for
    it in the citations and in the checks of rights."""

    source: TableSource
    view: TableView = field(repr=False)
    first: Passage = field(repr=False)


@dataclass(frozen=True)
class Calculated:
    """A result, what gives it again, and the first passage of each of its documents."""

    calculation: Calculation
    result: CalculationResult = field(repr=False)
    sources: tuple[Passage, ...] = field(repr=False)


class Calculations:
    def __init__(self, calculator: Calculator, settings: Settings) -> None:
        self._calculator = calculator
        self._limits = Limits(
            max_pages=settings.read_max_pages,
            max_uncompressed_bytes=settings.read_max_uncompressed_bytes,
            max_archive_entries=settings.read_max_archive_entries,
        )

    async def tables(
        self, access: Originals, documents: Sequence[FoundDocument], *, named: str
    ) -> list[OpenedTable]:
        """The tables of `documents`, in their order; the others than tables are left aside.
        `named`: the words of what is asked, that choose among too many of them. `NotCalculable`:
        none, or too much; no part is ever given instead."""
        async with AsyncExitStack() as stack:
            opened: list[tuple[FoundDocument, Original]] = []
            for document in documents:
                original = await stack.enter_async_context(
                    access.original(document.document_id, media=TABLES)
                )
                if original is not None:
                    opened.append((document, original))
            if len(opened) > MAX_TABLES:
                asked = str(key_of(named))
                kept = [one for one in opened if _stem(one[1].first.document_name) in asked]
                opened = kept or opened
            if not opened:
                raise NotCalculable("no_table")
            if len(opened) > MAX_TABLES:
                raise NotCalculable("table_too_large")
            files = tuple(_file(original) for _, original in opened)
            answer = await self._run(Request(files=files, limits=self._limits, named=named))
        return [
            OpenedTable(
                TableSource(
                    document_id=opened[view.file][0].document_id,
                    knowledge_base_id=opened[view.file][0].knowledge_base_id,
                    sheet=view.sheet,
                ),
                view,
                opened[view.file][1].first,
            )
            for view in answer.tables
        ]

    async def calculate(
        self,
        access: Originals,
        recipe: Recipe,
        inputs: Sequence[TableSource | Calculation],
    ) -> Calculated:
        """The result of a checked recipe on tables, or on the results of others."""
        calculation = combined(recipe, inputs)
        async with self._opened(access, calculation) as (files, sources):
            answer = await self._run(
                Request(
                    files=files,
                    limits=self._limits,
                    kind="calculate",
                    calculations=calculation.asked,
                )
            )
        result = answer.calculations[-1]
        return Calculated(
            calculation.model_copy(update={"digest": result.digest}), result, tuple(sources)
        )

    async def again(
        self,
        access: Originals,
        calculation: Calculation,
        *,
        row: int | None = None,
        left_out: bool = False,
    ) -> tuple[Answer, list[Passage]]:
        """What a kept calculation gave, or the rows behind `row`, or those that are `left_out`;
        `OutOfReach` when it is not the same result any more."""
        async with self._opened(access, calculation) as (files, sources):
            place = len(calculation.asked) - 1
            request = Request(
                files=files, limits=self._limits, kind="calculate", calculations=calculation.asked
            )
            more: dict[str, Any] = {"kind": "left_out"} if left_out else {}
            if row is not None:
                more = {"kind": "origin", "origin": (place, row)}
            asked = request.model_copy(update=more)
            answer = await self._told_again(asked)
        if not answer.calculations or answer.calculations[-1].digest != calculation.digest:
            raise OutOfReach
        return answer, sources

    async def workbook(
        self, access: Originals, calculations: Sequence[Calculation], *, now: datetime
    ) -> bytes:
        """One file for all of them, checked; `OutOfReach` unless each gives the same result."""
        merged, places = together(calculations)
        async with self._opened(access, merged) as (files, _):
            answer = await self._told_again(
                Request(
                    files=files,
                    limits=self._limits,
                    kind="workbook",
                    calculations=merged.asked,
                    shown=tuple(places),
                    now=now,
                )
            )
        if answer.file is None or any(
            answer.calculations[place].digest != calculation.digest
            for place, calculation in zip(places, calculations, strict=True)
        ):
            raise OutOfReach
        return answer.file

    @asynccontextmanager
    async def _opened(
        self, access: Originals, calculation: Calculation
    ) -> AsyncIterator[tuple[tuple[SourceFile, ...], list[Passage]]]:
        """The files of its tables, in their order, and the first passage of each."""
        sheets: dict[UUID, list[int]] = {}
        for table in calculation.tables:
            sheets.setdefault(table.document_id, []).append(table.sheet)
        async with AsyncExitStack() as stack:
            files, sources = [], []
            for document_id, places in sheets.items():
                original = await stack.enter_async_context(
                    access.original(document_id, media=TABLES)
                )
                if original is None:
                    raise OutOfReach
                files.append(_file(original, tuple(places)))
                sources.append(original.first)
            yield tuple(files), sources

    async def _run(self, request: Request) -> Answer:
        try:
            answer = await self._calculator.run(request)
        except CalculationFailed:
            raise NotCalculable("not_calculable") from None
        if answer.refused is not None:
            too_large = answer.refused in ("too_large", "too_many_tables")
            raise NotCalculable("table_too_large" if too_large else "no_table")
        if answer.problem is not None:
            raise NotCalculable("not_calculable")
        return answer

    async def _told_again(self, request: Request) -> Answer:
        try:
            return await self._run(request)
        except NotCalculable:
            raise OutOfReach from None


# --- what is shown ---


def refs_of(kept: Iterable[KeptCalculation]) -> list[CalculationRef]:
    return [
        CalculationRef(n=one.n, title=one.calculation.title, doubtful=one.doubtful) for one in kept
    ]


def view_of(n: int, answer: Answer, sources: Sequence[Passage]) -> CalculationView:
    result = answer.calculations[-1]
    return CalculationView(
        n=n,
        title=result.title,
        documents=[
            CalculationDocument(document_id=one.document_id, name=one.document_name)
            for one in sources
        ],
        rows_read=result.rows_read,
        steps=list(result.steps),
        aside=list(result.aside),
        aside_total=result.aside_total,
        left_out=result.left_out,
        result=result.result,
        rounding=result.rounding,
    )


def rows_of(answer: Answer) -> CalculationRows:
    return CalculationRows(
        tables=[RowsOfTable(table=table, rows=rows) for table, rows in answer.origin]
    )


def _file(original: Original, sheets: tuple[int, ...] | None = None) -> SourceFile:
    return SourceFile(
        path=str(original.path),
        media_type=cast(TableMediaType, original.media_type),
        name=original.first.document_name,
        sheets=sheets,
    )


def _stem(name: str) -> str:
    stem, dot, _ = name.rpartition(".")
    return str(key_of(stem if dot else name))


class _Merged:
    """Several calculations as one request: a table, or a result that several use, is there once.
    The tables of a document follow one another, in the order they are read."""

    def __init__(self, tables: Iterable[TableSource]) -> None:
        seen = list(dict.fromkeys(tables))
        documents = list(dict.fromkeys(table.document_id for table in seen))
        self.tables = sorted(seen, key=lambda t: (documents.index(t.document_id), t.sheet))
        self.asked: list[Asked] = []

    def add(self, one: TableSource | Calculation) -> int:
        """Where it is among the inputs: the tables, then the results."""
        if isinstance(one, TableSource):
            return self.tables.index(one)
        at = [self.tables.index(table) for table in one.tables]
        for each in one.asked:
            moved = Asked(recipe=each.recipe, inputs=tuple(at[n] for n in each.inputs))
            if moved not in self.asked:
                self.asked.append(moved)
            at.append(len(self.tables) + self.asked.index(moved))
        return at[-1]


def together(calculations: Sequence[Calculation]) -> tuple[Calculation, list[int]]:
    """All of them as one, and the place of the result of each among those it gives."""
    merged = _Merged(table for one in calculations for table in one.tables)
    places = [merged.add(one) - len(merged.tables) for one in calculations]
    return Calculation(tables=tuple(merged.tables), asked=tuple(merged.asked)), places


def combined(recipe: Recipe, inputs: Sequence[TableSource | Calculation]) -> Calculation:
    """`recipe` on `inputs`, in their order, with all that gives them."""
    merged = _Merged(
        table
        for one in inputs
        for table in (one.tables if isinstance(one, Calculation) else (one,))
    )
    last = Asked(recipe=recipe, inputs=tuple([merged.add(one) for one in inputs]))
    return Calculation(tables=tuple(merged.tables), asked=(*merged.asked, last))
