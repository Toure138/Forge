"""Analyses of the Analyst: API contract (spec 012, plan « Contrat API »).

The literals mirror the CHECK constraints of migration 0011 (`app/db/tables.py`):
`tests/test_analysis_schemas.py` keeps them identical. A document name and the text of a result
are untrusted: the interface shows them as text. Nothing here ever says why a document is not
read, nor that one was left out (FR-9, FR-17).
"""

from datetime import datetime
from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.schemas.agents import RagOutcome
from app.schemas.answer_blocks import AnswerBlocks
from app.schemas.models import ModelRef
from app.schemas.search import CitedSource

MAX_REQUEST_CHARACTERS: Final = 2_000
MAX_UNDERSTANDING_CHARACTERS: Final = 1_000
# The platform's limits (Q4), which the `ANALYST_*` settings can only lower.
MAX_ANALYSIS_DOCUMENTS: Final = 20
MAX_ANALYSIS_COST_USD: Final = 5.0

AnalysisStatus = Literal[
    "pending",
    "running",
    "refused",
    "abandoned",
    "empty",
    "completed",
    "interrupted",
    "failed",
]
# The limits a plan or a result names. The one on attempts is never named (FR-12).
AnalysisLimit = Literal["documents", "volume", "searches", "duration", "cost"]
AnalysisReading = Literal["planned", "removed", "full", "partial", "unread"]
# How a document of the approved plan was read, once the analysis is over.
DocumentReading = Literal["full", "partial", "unread"]
AnalysisStep = Literal["understand", "search", "select", "read", "write", "verify"]
# `code` of the SSE `error` event: the two of every agent, then why an analysis stopped. Spec 013:
# `spending_limit_reached` while preparing a plan, with `spending` (`SpendingRefusal`).
AnalysisErrorCode = Literal[
    "model_unavailable",
    "agent_error",
    "conversation_deleted",
    "organization_suspended",  # spec 030
    "analysis_access_lost",
    "analysis_model_not_allowed",
    "analysis_stopped",
    "spending_limit_reached",
]


class PlannedDocument(BaseModel):
    """A document of the plan. Pages are an estimate (3 000 characters each)."""

    document_id: UUID
    name: str  # untrusted (FR-20)
    pages: int = Field(ge=1)
    planned_pages: int = Field(ge=1)
    partial: bool  # announced before the approval (FR-3)

    @model_validator(mode="after")
    def _never_more_than_the_document(self) -> Self:
        if self.planned_pages > self.pages:
            raise ValueError("planned_pages cannot exceed pages")
        return self


class AnalysisPlan(BaseModel):
    """The data of the SSE `plan` event (FR-3): what the person approves, or refuses. The database
    holds the identifiers, the shares and the maximum, and lets nobody change them."""

    analysis_id: UUID
    understanding: str = Field(max_length=MAX_UNDERSTANDING_CHARACTERS)
    documents: list[PlannedDocument] = Field(min_length=1, max_length=MAX_ANALYSIS_DOCUMENTS)
    model: ModelRef  # with the provider that will receive the texts
    max_cost_usd: float = Field(ge=0, le=MAX_ANALYSIS_COST_USD)
    limits: list[AnalysisLimit]  # already reached while preparing
    may_stop_early: bool  # the maximum may be reached before the last document
    listing_incomplete: bool  # counted among the documents this person may read
    expires_at: datetime


def _distinct(document_ids: list[UUID]) -> list[UUID]:
    if len(set(document_ids)) != len(document_ids):
        raise ValueError("duplicate document id")
    return document_ids


class ApproveRequest(BaseModel):
    """Body of `POST /analyses/{analysis_id}/approve`: the documents kept, all of the plan (422
    `documents_not_in_plan` otherwise). Nothing else can be asked: neither limit, nor model."""

    model_config = ConfigDict(extra="forbid")

    document_ids: Annotated[
        list[UUID],
        Field(min_length=1, max_length=MAX_ANALYSIS_DOCUMENTS),
        AfterValidator(_distinct),
    ]


class AnalysisProgress(BaseModel):
    """The data of the SSE `step` event of the Analyst, sent before each step (FR-14); the
    documents read, out of those of the approved plan, for `read` only."""

    step: AnalysisStep
    documents_read: int | None = Field(default=None, ge=0)
    documents_total: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _counted_while_reading(self) -> Self:
        read, total = self.documents_read, self.documents_total
        if self.step != "read":
            if read is not None or total is not None:
                raise ValueError("only the step 'read' counts documents")
        elif read is None or total is None or read > total:
            raise ValueError("the step 'read' counts the documents read out of the total")
        return self


class DocumentReadingResult(BaseModel):
    document_id: UUID
    reading: DocumentReading


class AnalysisFinal(BaseModel):
    """The data of the SSE `final` event of the Analyst, sent once the exchange is recorded: the
    verified result, or the outcome without any document (FR-6). `incomplete`: a limit was
    reached, or a document was not read (FR-9, FR-12); `truncated`: the text itself was cut."""

    text: str
    outcome: RagOutcome
    citations: list[CitedSource]
    message_id: UUID
    readings: list[DocumentReadingResult]
    limits: list[AnalysisLimit]
    incomplete: bool
    truncated: bool
    blocks: AnswerBlocks = []  # spec 027 (FR-1)
