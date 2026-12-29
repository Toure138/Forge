"""Personal conversation history (spec 014), with closed past-answer variants."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.agents import RagOutcome
from app.schemas.analyses import AnalysisLimit
from app.schemas.answer_blocks import AnswerBlocks
from app.schemas.models import ModelRef
from app.schemas.search import CitedSource
from app.services.conversation_titles import rename_title


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class HistoryCursor(ClosedModel):
    last_message_at: datetime
    id: UUID


class ConversationQuery(ClosedModel):
    words: str = Field(default="", max_length=100)
    after: HistoryCursor | None = None

    @field_validator("words")
    @classmethod
    def bounded_words(cls, value: str) -> str:
        if len(value.split()) > 10:
            raise ValueError("Too many search words.")
        return value


class AgentRef(ClosedModel):
    kind: Literal["assistant", "rag", "analyst", "configured"]
    name: str | None


class ConversationEntry(ClosedModel):
    id: UUID
    title: str = Field(min_length=1, max_length=100)
    agent: AgentRef
    last_message_at: datetime


class ConversationPage(ClosedModel):
    entries: list[ConversationEntry]
    next: HistoryCursor | None
    retention_days: int = Field(ge=30, le=730)
    deletable_count: int = Field(ge=0)


class ConversationBases(ClosedModel):
    readable: int = Field(ge=0)
    total: int = Field(ge=0)
    names: list[str] | None

    @model_validator(mode="after")
    def consistent_count(self) -> Self:
        if self.readable > self.total or (
            self.names is not None and len(self.names) != self.readable
        ):
            raise ValueError("Inconsistent base counts.")
        return self


class Continuation(ClosedModel):
    possible: bool
    reason: Literal["model_unavailable", "agent_unavailable"] | None

    @model_validator(mode="after")
    def consistent_reason(self) -> Self:
        if self.possible != (self.reason is None):
            raise ValueError("Inconsistent continuation.")
        return self


class ShownPastAnswer(ClosedModel):
    status: Literal["shown"] = "shown"
    text: str
    outcome: RagOutcome | None
    citations: list[CitedSource]
    message_id: UUID | None
    blocks: AnswerBlocks
    limits: list[AnalysisLimit]


class UnavailablePastAnswer(ClosedModel):
    status: Literal["hidden", "stopped", "none"]


PastAnswer = Annotated[ShownPastAnswer | UnavailablePastAnswer, Field(discriminator="status")]


class Exchange(ClosedModel):
    position: int = Field(ge=0)
    question: str
    answer: PastAnswer


class ExchangePage(ClosedModel):
    exchanges: list[Exchange]
    has_older: bool


class ConversationView(ConversationEntry):
    configured_agent_id: UUID | None = None
    model: ModelRef
    knowledge_bases: ConversationBases | None
    continuation: Continuation
    exchanges: list[Exchange]
    has_older: bool


class RenameInput(ClosedModel):
    title: str

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        return rename_title(value)


class DeletedConversations(ClosedModel):
    deleted: int = Field(ge=0)
