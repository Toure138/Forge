"""Direct search and citations: API contract (spec 004, plan « Schémas Pydantic »).

POST /api/knowledge-bases/search -> body `SearchRequest`, `SearchResults` (FR-40)
GET  /api/conversations/{id}/messages/{message_id}/citations/{n} -> `CitationView` (FR-49)

`LocationKind` mirrors `LOCATION_KIND_VALUES` (`app/db/tables.py`), and `PassageAddress` the rule
of `ck_chunks_pages`; `tests/test_document_schemas.py` keeps them identical. The bounds of
`SearchRequest` are the platform defaults of `RAG_MAX_KNOWLEDGE_BASES` and `SEARCH_MAX_RESULTS`
(`app/core/config.py`); a lower value set by the operator is applied by the route.
"""

from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.schemas.drive import DriveNotice
from app.schemas.previews import SourcePreview
from app.schemas.public_data import PublicOrigin

# Where a passage is: a page (PDF, images), a slide (PPTX), a sheet (XLSX), or nothing (DOCX,
# text formats, HTML: no pages).
LocationKind = Literal["page", "slide", "sheet", "none"]

MAX_SEARCH_KNOWLEDGE_BASES: Final = 10
MAX_SEARCH_RESULTS: Final = 20
MAX_QUERY_LENGTH: Final = 2000

# A query of blanks only means nothing: refused like an empty one.
SearchQuery = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUERY_LENGTH)
]


class PassageAddress(BaseModel):
    location_kind: LocationKind
    page_start: int | None  # page, slide or sheet number, from 1; both or none
    page_end: int | None
    heading_path: list[str]  # titles from the top, untrusted (plain text)

    @model_validator(mode="after")
    def _pages(self) -> Self:
        if (self.page_start is None) != (self.page_end is None):
            raise ValueError("page_start and page_end are both given or both null")
        if (
            self.page_start is not None
            and self.page_end is not None
            and not 1 <= self.page_start <= self.page_end
        ):
            raise ValueError("pages go from 1, and page_end >= page_start")
        return self


class SearchRequest(BaseModel):
    """A POST body: the query never goes in a URL (nor in the access log)."""

    model_config = ConfigDict(extra="forbid")

    query: SearchQuery
    knowledge_base_ids: list[UUID] = Field(min_length=1, max_length=MAX_SEARCH_KNOWLEDGE_BASES)
    limit: int = Field(default=10, ge=1, le=MAX_SEARCH_RESULTS)

    @field_validator("knowledge_base_ids")
    @classmethod
    def _unique(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("knowledge_base_ids are distinct")
        return value


class SearchHit(BaseModel):
    rank: int = Field(ge=1)  # 1 = most relevant (spec 007: the order of the hybrid search)
    score: float = Field(
        description=(
            "Proximity by the sense (cosine similarity: 1 - cosine distance). The list follows "
            "the order of relevance of the hybrid search, not this score (spec 007, FR-10)."
        )
    )
    chunk_id: UUID
    document_id: UUID
    document_name: str  # untrusted (FR-19)
    knowledge_base_id: UUID
    address: PassageAddress
    text: str  # exactly the stored passage
    embedding_model: str  # "<name>@<revision>" (FR-32)
    # Of a Drive document (spec 006, FR-52): its path in the mounted folder, the name of the folder
    # included, untrusted (plain text); null for an uploaded document.
    drive_path: list[str] | None


class SearchResults(BaseModel):
    hits: list[SearchHit]  # by rank
    # Spec 006 (FR-43): why the Drive documents were left out for me, whatever the query; never
    # how many, nor which ones.
    drive_notice: DriveNotice | None


class CitedSource(BaseModel):
    """A passage cited by an answer (FR-44), numbered from 1 in the order of the answer, as it is
    sent with this answer: never its text, only read when it is opened (spec 026, FR-6)."""

    n: int = Field(ge=1)
    chunk_id: UUID
    document_id: UUID
    document_name: str  # untrusted (FR-19)
    knowledge_base_id: UUID | None
    attachment: bool = False
    # Untrusted. Read by `services/shown_sources.py` only, for a person who may know it: null for
    # anyone else, and wherever it was not asked for (spec 026, FR-5).
    knowledge_base_name: str | None = None
    address: PassageAddress
    drive_path: list[str] | None  # as in `SearchHit`
    # A public file of the discussion (spec 051, FR-8), read by `services/shown_sources.py` too.
    origin: PublicOrigin | None = None

    @model_validator(mode="after")
    def _attachment_scope(self) -> Self:
        if self.attachment != (self.knowledge_base_id is None):
            raise ValueError("attachment sources have no knowledge base")
        if self.attachment and self.knowledge_base_name is not None:
            raise ValueError("attachment sources have no knowledge base name")
        return self


class Citation(CitedSource):
    """The same with its passage: what the agents work on, and what an opening gives."""

    text: str


CitationStatus = Literal["available", "document_deleted", "access_removed"]


class CitationView(BaseModel):
    """FR-49: rights are checked again at every opening; `document_deleted` and `access_removed`
    carry nothing of the passage (no citation, so no text)."""

    status: CitationStatus
    citation: Citation | None
    # Spec 028 (FR-11): only for a person who may download the original, and never for Drive.
    preview: SourcePreview | None = None

    @model_validator(mode="after")
    def _citation_only_when_available(self) -> Self:
        if (self.status == "available") != (self.citation is not None):
            raise ValueError("citation is given for the status 'available', and only for it")
        if self.citation is None and self.preview is not None:
            raise ValueError("no preview without its passage")
        return self
