"""What the server adds beside a verified answer (spec 027, plan P5; FR-1, FR-22).

One block per table of the answer, at most: where the table is, the cells whose number was found in
their sources, and the views they allow. It holds no name, no header, no passage and no address: the
interface takes the names from its own table, and draws only if both agree cell by cell.

`line` counts from 1; `row` and `column` from 0, without the header. The mirror of these rules is
`frontend/src/lib/api.ts` and `features/answer/chartOf.ts`: never change one of them alone.
"""

from collections.abc import Sequence
from datetime import date
from itertools import pairwise
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_BLOCKS: Final = 10
MAX_ROWS: Final = 30
MAX_SERIES: Final = 4
MAX_COLUMNS: Final = 20
MAX_INDICATORS: Final = 6
MAX_NUMBER_LENGTH: Final = 60

View = Literal["curve", "bars", "indicators"]
Index = Annotated[int, Field(ge=0)]
CellText = Annotated[str, Field(min_length=1, max_length=MAX_NUMBER_LENGTH)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChartCell(_Strict):
    """A number as the answer writes it, and its value; both null if the answer gives none."""

    row: Index
    text: CellText | None
    value: Annotated[str, Field(pattern=r"^-?[0-9]{1,15}(\.[0-9]{1,15})?$")] | None

    @model_validator(mode="after")
    def _both_or_none(self) -> Self:
        if (self.text is None) != (self.value is None):
            raise ValueError("text and value are both given or both null")
        return self


class ChartColumn(_Strict):
    column: int = Field(ge=1)  # the first one holds the names
    # Those where a number of this column was found.
    sources: list[Annotated[int, Field(ge=1)]] = Field(min_length=1)
    cells: list[ChartCell] = Field(min_length=1, max_length=MAX_ROWS)

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        if not _ascending(self.sources) or not _ascending([cell.row for cell in self.cells]):
            raise ValueError("sources and rows go up, without repeats")
        if all(cell.value is None for cell in self.cells):
            raise ValueError("a column without any number is not drawn")
        return self


class Chart(_Strict):
    """Columns of the same unit, seen in one of these views, the first one by default."""

    views: list[View] = Field(min_length=1)
    columns: list[ChartColumn] = Field(min_length=1, max_length=MAX_SERIES)

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        if len(set(self.views)) != len(self.views):
            raise ValueError("duplicate view")
        if not _ascending([column.column for column in self.columns]):
            raise ValueError("columns go up, without repeats")
        return self


class ChartDay(_Strict):
    """The date that the first cell of a row gives, to place it at its true distance."""

    row: Index
    text: CellText
    day: date


class AnswerBlock(_Strict):
    version: Literal[1] = 1
    id: str
    kind: Literal["chart"] = "chart"
    state: Literal["ready", "impossible"]
    line: int = Field(ge=1)  # of the header of the table, in the text of the answer
    rows: int = Field(ge=0)
    columns: int = Field(ge=2)
    charts: list[Chart]
    days: list[ChartDay] | None = None
    left_out: list[Index] = []  # the rows of a total: neither drawn nor checked
    not_found: list[Index] = []  # the columns where a number is not in its source
    too_large: bool = False

    @model_validator(mode="after")
    def _coherent(self) -> Self:
        if self.id != f"table-{self.line}":
            raise ValueError("the id is the one of the line")
        if (self.state == "ready") != bool(self.charts):
            raise ValueError("a block is ready when it has something to draw, and only then")
        if not self.charts and not self.not_found and not self.too_large:
            raise ValueError("a block says something")
        if not _within(self.left_out, 0, self.rows) or not _within(self.not_found, 1, self.columns):
            raise ValueError("rows and columns are those of the table, in order")
        if self.charts:
            self._check_charts()
        elif self.days is not None:
            raise ValueError("no date without a chart")
        return self

    def _check_charts(self) -> None:
        if self.columns > MAX_COLUMNS or self.rows > MAX_ROWS + len(self.left_out):
            raise ValueError("a table this large is not drawn")
        drawn = [column for chart in self.charts for column in chart.columns]
        places = [column.column for column in drawn]
        if not _within(sorted(places), 1, self.columns) or set(places) & set(self.not_found):
            raise ValueError("a column is drawn once, and never if it was refused")
        rows = [row for row in range(self.rows) if row not in self.left_out]
        if any([cell.row for cell in column.cells] != rows for column in drawn):
            raise ValueError("a column has every row, but those of a total")
        views = {view for chart in self.charts for view in chart.views}
        if ("curve" in views) != (self.days is not None):
            raise ValueError("a curve needs its dates")
        if self.days is not None and (
            [day.row for day in self.days] != rows or len({d.day for d in self.days}) != len(rows)
        ):
            raise ValueError("every row has its own date")
        if "indicators" in views and (self.columns != 2 or len(rows) > MAX_INDICATORS):
            raise ValueError("indicators are for one column and a few rows")


AnswerBlocks = Annotated[list[AnswerBlock], Field(max_length=MAX_BLOCKS)]


def _ascending(places: Sequence[int]) -> bool:
    return all(a < b for a, b in pairwise(places))


def _within(places: Sequence[int], start: int, end: int) -> bool:
    return _ascending(places) and all(start <= place < end for place in places)
