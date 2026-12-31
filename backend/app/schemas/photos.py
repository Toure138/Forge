"""The reading of a photo as a table (spec 048, FR-9 to FR-13). Nothing of it is kept: the person
corrects the table, then attaches it like any file."""

from typing import Annotated, Final

from pydantic import BaseModel, Field

from app.schemas.models import ModelRef

MAX_COLUMNS: Final = 12
MAX_PHOTO_ROWS: Final = 100
MAX_CELL: Final = 200


class PhotoOffer(BaseModel):
    """What a reading would cost at most, and who would see the photo."""

    model: ModelRef
    max_cost_usd: float


class PhotoCell(BaseModel):
    """`doubtful`: hard to read, or unlike the rest of its column; the person has to look at it."""

    text: Annotated[str, Field(max_length=MAX_CELL)]
    doubtful: bool = False


class PhotoTable(BaseModel):
    """Every text comes from the photo, through a model: untrusted. `incomplete`: rows or columns
    beyond what is read at once were left out."""

    columns: list[str]
    rows: list[list[PhotoCell]]
    incomplete: bool = False
