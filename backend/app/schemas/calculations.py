"""Calculations of a Mission (spec 035, plan P8 and P9).

What is kept of a calculation: which tables, which operations (they name columns, and the values
that they look for) and the fingerprint of the result. Never a row: the rest is calculated again
each time, with the rights of the moment.
"""

from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.calculation.process import AsideView, Asked, RowsView, StepView

MAX_CALCULATIONS: Final = 8  # of one Mission
MAX_KEPT_BYTES: Final = 100_000  # of all of them, written in JSON

# Why a task that reads tables or calculates gave nothing.
CalculationFailure = Literal["table_too_large", "no_table", "not_calculable"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TableSource(_Strict):
    """A sheet of a document, by its place."""

    document_id: UUID
    knowledge_base_id: UUID
    sheet: int = Field(ge=0)


class Calculation(_Strict):
    """The last one of `asked` gives the result; those before it, what it works on. `inputs`
    counts the `tables` first, then the results in their order."""

    tables: Annotated[tuple[TableSource, ...], Field(min_length=1)]
    asked: Annotated[tuple[Asked, ...], Field(min_length=1)]
    digest: str = ""

    @property
    def title(self) -> str:
        return self.asked[-1].recipe.title


class KeptCalculation(_Strict):
    """A calculation of a result. `n`: the number that its text cites it with, after those of the
    citations; `task`: its place among those of the Mission; `right`: every number that a table of
    the text takes from it is in it, so that a chart may be made of them without calculating."""

    n: int = Field(ge=1)
    task: int = Field(ge=0)
    calculation: Calculation
    right: bool = False


# --- what is shown ---


class CalculationRef(BaseModel):
    """`n`: a number between brackets in the text, or of none when the text does not cite it."""

    n: int
    title: str


class CalculationDocument(BaseModel):
    document_id: UUID
    name: str


class CalculationView(BaseModel):
    """A calculation, made again. `aside`: the first of the `aside_total` rows that did not count;
    `result`: its first rows. The names and the cells come from documents: untrusted."""

    n: int
    title: str
    documents: list[CalculationDocument]
    rows_read: int
    steps: list[StepView]
    aside: list[AsideView]
    aside_total: int
    result: RowsView
    rounding: str | None


class RowsOfTable(BaseModel):
    table: str
    rows: RowsView


class CalculationRows(BaseModel):
    """The rows of the files behind one row of a result, table by table."""

    tables: list[RowsOfTable]
