"""Public data of data.gouv.fr: API contract (spec 051, plan P2).

GET  /api/public-data/status                     -> `PublicDataStatus`
POST /api/public-data/search                     -> `PublicSearch` -> `PublicDatasets`
GET  /api/public-data/datasets/{dataset_id}      -> `PublicDatasetView`
GET  /api/public-data/files/{file_id}/preview    -> `PublicPreview`
POST …/attachments/public                        -> `PublicFileChoice` -> `AttachmentAdded`
GET, PUT /api/organization/public-data           -> `PublicDataSetting`

Everything the service says is untrusted: shown as text, never as an instruction.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

DatasetId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{24}$")]
FileId = Annotated[
    str,
    StringConstraints(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"),
]
Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
# Why Forge cannot take a file: it may still be opened on data.gouv.fr.
PublicFileProblem = Literal["format", "elsewhere", "too_large"]


class PublicDataSetting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class PublicDataStatus(BaseModel):
    answers: bool


class PublicSearch(BaseModel):
    """The words that will leave Forge, and nothing else (FR-9)."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    query: Words
    page: int = Field(default=1, ge=1, le=50)


class PublicDatasetHit(BaseModel):
    id: DatasetId
    title: str
    publisher: str | None


class PublicDatasets(BaseModel):
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    has_more: bool
    datasets: list[PublicDatasetHit]


class PublicFileView(BaseModel):
    """`size_bytes`: about, as the service rounds it."""

    id: FileId
    title: str
    format: str | None
    size_bytes: int | None = Field(ge=0)
    problem: PublicFileProblem | None


class PublicDatasetView(PublicDatasetHit):
    description: str
    updated_at: datetime | None
    license: str | None
    address: str | None  # on www.data.gouv.fr, checked
    files: list[PublicFileView]


class PublicPreview(BaseModel):
    """No column: the service has no table for this file, which may still be taken."""

    columns: list[str]
    rows: list[list[str]]
    total_rows: int | None = Field(ge=0)


class PublicFileChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    dataset_id: DatasetId
    file_id: FileId


class PublicOrigin(BaseModel):
    """Where a public file comes from, as Forge read it when it took the file (FR-8)."""

    source: Literal["data.gouv.fr"] = "data.gouv.fr"
    publisher: str | None
    dataset: str
    address: str | None
    updated_at: datetime | None
    license: str | None
    taken_at: datetime
    # What takes it again (spec 053); absent from what was taken before.
    dataset_id: str | None = None
    file_id: str | None = None
