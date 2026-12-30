"""Personal conversation history (spec 014), with closed past-answer variants."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.agents import RagOutcome
from app.schemas.analyses import AnalysisLimit
from app.schemas.answer_blocks import AnswerBlocks
from app.schemas.calculations import CalculationRef
from app.schemas.forge import ActionKind, Screen
from app.schemas.missions import MissionView
from app.schemas.models import ModelRef
from app.schemas.outside import OutsideUse
from app.schemas.search import CitedSource
from app.schemas.web import WebUse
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
    kind: Literal["assistant", "rag", "analyst", "mission", "configured", "forge"]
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
    # Spec 040: those that a discussion with « Forge » searches now, and may change.
    ids: list[UUID] | None = None

    @model_validator(mode="after")
    def consistent_count(self) -> Self:
        if self.readable > self.total or (
            self.names is not None and len(self.names) != self.readable
        ):
            raise ValueError("Inconsistent base counts.")
        return self


class Continuation(ClosedModel):
    possible: bool
    # `page_only` (spec 042): about the pages of a browser, which are not kept, on no base.
    reason: Literal["model_unavailable", "agent_unavailable", "page_only"] | None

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
    # Spec 042 (FR-23): the numbers that cite the page shared with the question, not kept.
    page_sources: list[int] = []
    calculations: list[CalculationRef] = []  # of a Mission (spec 035)
    web: WebUse | None = None  # of a Mission: what left and the pages cited (spec 037)
    # Spec 044: what it cites of the mail and the calendar, without saying which ones, and of an
    # external tool.
    outside: OutsideUse | None = None


class UnavailablePastAnswer(ClosedModel):
    status: Literal["hidden", "stopped", "none"]


PastAnswer = Annotated[ShownPastAnswer | UnavailablePastAnswer, Field(discriminator="status")]


# Spec 040: how a message of a discussion with « Forge » was answered.
MessageMode = Literal["direct", "question", "analysis", "mission", "agent", "action"]


class AskedAgent(ClosedModel):
    """The shared agent that answered. `id`, `name`: null once the person may not use it."""

    id: UUID | None
    name: str | None


class PastAction(ClosedModel):
    """The screen that the person opened (spec 040). What then happened there is not known here."""

    kind: ActionKind
    screen: Screen | None


class Exchange(ClosedModel):
    position: int = Field(ge=0)
    question: str
    answer: PastAnswer
    page_site: str | None = None  # spec 042: of the page shared with this question; untrusted
    mission: MissionView | None = None  # spec 033: what it prepared, without its offer
    # Spec 040, of a discussion with « Forge » only.
    mode: MessageMode | None = None
    model: ModelRef | None = None
    agent: AskedAgent | None = None
    action: PastAction | None = None  # its answer is then `none`


class ExchangePage(ClosedModel):
    exchanges: list[Exchange]
    has_older: bool


class ConversationView(ConversationEntry):
    configured_agent_id: UUID | None = None
    model: ModelRef
    automatic: bool
    """Forge chose the model: the tasks of a Mission use the ranks of the organization (038)."""
    knowledge_bases: ConversationBases | None
    # Spec 040: something confidential was read in this discussion with « Forge ».
    confidential: bool = False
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
