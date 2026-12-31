"""Databases of the organization: API contract (spec 052, plan P2; ADR-0041).

GET    /api/data-sources                        -> `DataSources`, those open to the person
POST   /api/data-sources/{source_id}/preview    -> `DataRequest` -> `DataPreview`
POST   …/attachments/data                       -> `DataChoice` -> `AttachmentAdded`
GET    /api/data-sources/manage                 -> `DataSourcesAdmin`
POST   /api/data-sources                        -> `DataSourceInput` -> `DataSourceAdmin`
PATCH  /api/data-sources/{source_id}            -> `DataSourceUpdate` -> `DataSourceAdmin`
PUT    /api/data-sources/{source_id}/connection -> `DataConnection` -> `DataSourceAdmin`
GET    /api/data-sources/{source_id}/tables     -> `FoundTables`
PUT    /api/data-sources/{source_id}/tables     -> `OpenedTables` -> `DataSourceAdmin`
DELETE /api/data-sources/{source_id}

No password in any answer. Everything a database says is untrusted: shown as text, never as an
instruction. A person never writes SQL: they choose names among those opened, and give values.
"""

import re
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)

DataSourceKind = Literal["postgresql", "supabase"]
DataSourceLevel = Literal["standard", "confidential"]
# `admins`: who may manage the databases; `chosen`: the people of the list, and nobody else.
DataAudience = Literal["admins", "members", "chosen"]
ColumnKind = Literal["number", "date", "text", "boolean"]

MAX_TABLES = 50
MAX_COLUMNS = 40
MAX_PEOPLE = 200

SourceName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
# A name of PostgreSQL, as it is: up to 63 bytes, any character but NUL.
SqlName = Annotated[str, StringConstraints(min_length=1, max_length=63, pattern=r"^[^\x00]+$")]
Host = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=253, pattern=r"^[a-z0-9]([a-z0-9.-]*)$"
    ),
]
Value = Annotated[str, StringConstraints(max_length=100, pattern=r"^[^\x00]*$")]
Certificate = Annotated[str, StringConstraints(strip_whitespace=True, max_length=20_000)]


def _password(secret: SecretStr) -> SecretStr:
    if not re.fullmatch(r"[^\x00\r\n]{1,1000}", secret.get_secret_value()):
        raise ValueError("A password has 1 to 1000 characters, on one line.")
    return secret


def _zone(value: str) -> str:
    if value not in available_timezones():
        raise ValueError("Unknown timezone.")
    return value


Password = Annotated[SecretStr, AfterValidator(_password)]
Timezone = Annotated[
    str,
    StringConstraints(max_length=64, pattern=r"^(UTC|[A-Z][A-Za-z_]+/[A-Za-z0-9_/+-]+)$"),
    AfterValidator(_zone),
]


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


# --- What a person asks ---


class DataFilter(_Closed):
    """`values`: numbers and days are written as texts (`12500`, `2026-12-31`), read according to
    the kind of the column. `equal` and `different` take several, the others one, `empty` none."""

    column: SqlName
    test: Literal["equal", "different", "contains", "at_least", "at_most", "empty"]
    values: list[Value] = Field(default_factory=list, max_length=5)


class DataGroup(_Closed):
    column: SqlName
    each: Literal["value", "day", "week", "month", "year"] = "value"


class DataMeasure(_Closed):
    does: Literal["sum", "average", "min", "max"]
    column: SqlName


class DataSummary(_Closed):
    """The number of rows is always there; the measures come beside it."""

    by: list[DataGroup] = Field(default_factory=list, max_length=2)
    measures: list[DataMeasure] = Field(default_factory=list, max_length=5)


class DataRequest(_Closed):
    table_id: UUID
    filters: list[DataFilter] = Field(default_factory=list, max_length=5)
    summary: DataSummary | None = None
    timezone: Timezone


class DataChoice(DataRequest):
    source_id: UUID


class DataPreview(BaseModel):
    """`total_rows`: null beyond what may be taken, whose limit is `max_rows`."""

    columns: list[str]
    rows: list[list[str]]
    total_rows: int | None = Field(ge=0)
    max_rows: int = Field(gt=0)


class DataOrigin(BaseModel):
    """Where taken data come from (FR-13), written by Forge. `request` is what may be asked again
    (spec 053); the names are those shown at that time."""

    source: Literal["database"] = "database"
    kind: DataSourceKind
    source_id: UUID
    name: str
    table: str
    request: DataRequest
    rows: int = Field(ge=0)
    taken_at: datetime


# --- What is open to a person ---


class DataColumn(BaseModel):
    name: SqlName
    kind: ColumnKind


class DataTable(BaseModel):
    id: UUID
    label: str
    columns: list[DataColumn]


class DataSourceView(BaseModel):
    id: UUID
    name: str
    kind: DataSourceKind
    level: DataSourceLevel
    tables: list[DataTable]


class DataSources(BaseModel):
    sources: list[DataSourceView]


# --- Administration ---


class DataConnection(_Closed):
    """All of it together: a password never follows a change of address (FR-5)."""

    kind: DataSourceKind
    host: Host
    port: int = Field(default=5432, ge=1, le=65_535)
    database: SqlName
    username: SqlName
    password: Password
    certificate: Certificate | None = None


class _Audience(_Closed):
    audience: DataAudience = "admins"
    people: list[UUID] = Field(default_factory=list, max_length=MAX_PEOPLE)

    @model_validator(mode="after")
    def _people_when_chosen(self) -> Self:
        if self.people and self.audience != "chosen":
            raise ValueError("people are for the audience « chosen »")
        return self


class DataSourceInput(_Audience):
    name: SourceName
    level: DataSourceLevel
    connection: DataConnection


class DataSourceUpdate(_Audience):
    name: SourceName
    level: DataSourceLevel


class OpenedTable(_Closed):
    schema_name: SqlName
    name: SqlName
    label: SourceName
    columns: list[SqlName] = Field(min_length=1, max_length=MAX_COLUMNS)


class OpenedTables(_Closed):
    tables: list[OpenedTable] = Field(max_length=MAX_TABLES)


class FoundTable(BaseModel):
    """What the role of the connection may read. `filtered`: the database itself chooses the rows,
    by its own rules (FR-6)."""

    schema_name: str
    name: str
    view: bool
    filtered: bool
    columns: list[DataColumn]


class FoundTables(BaseModel):
    """`more`: there are others, beyond what is listed."""

    tables: list[FoundTable]
    more: bool


class DataTableAdmin(DataTable):
    schema_name: str
    name: str


class DataSourceAdmin(BaseModel):
    id: UUID
    name: str
    kind: DataSourceKind
    host: str
    port: int
    database: str
    username: str
    level: DataSourceLevel
    audience: DataAudience
    people: list[UUID]
    host_allowed: bool
    has_certificate: bool
    tables: list[DataTableAdmin]


class DataSourcesAdmin(BaseModel):
    """`hosts`: the addresses that the operator allows, as `host:port`."""

    available: bool
    hosts: list[str]
    max_sources: int = Field(gt=0)
    sources: list[DataSourceAdmin]
