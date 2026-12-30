"""Calculations of a Mission (spec 035, plan P8 and P9).

What is kept of a calculation: which tables, which operations, and the fingerprint of the result.
Neither a column of a file nor a value of it: the rest is calculated again each time, with the
rights of the moment.
"""

from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.calculation.process import Asked

MAX_CALCULATIONS: Final = 8  # of one Mission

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
