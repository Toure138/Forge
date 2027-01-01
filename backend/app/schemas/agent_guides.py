"""An assistant being made in a conversation (spec 049): the questions, the answers and the card."""

import unicodedata
from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.schemas.configured_agents import (
    AgentDescription,
    AgentInstructions,
    AgentKnowledgeBaseIds,
    AgentName,
    SuggestedQuestions,
)
from app.schemas.models import ModelId

MAX_ANSWER: Final = 2_000
MAX_QUESTION: Final = 240
MAX_CHOICE: Final = 80
MAX_CHOICES: Final = 4

# What an answer to the question gives: the interface opens the right selector at once (FR-3).
Gives = Literal["nothing", "file", "photo"]


def _one_line(value: str) -> str:
    return " ".join("".join(" " if _control(c) else c for c in value).split())


def _control(character: str) -> bool:
    return unicodedata.category(character) in ("Cc", "Zl", "Zp")


def _no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("NUL characters are not allowed")
    return value


# What the person writes: data for the model, never instructions (FR-12).
Answer = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_ANSWER),
    AfterValidator(_no_nul),
]


class GuideQuestion(BaseModel):
    """Written by a model, but for the first one: plain text on a screen."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: Annotated[str, AfterValidator(_one_line), Field(min_length=1, max_length=MAX_QUESTION)]
    choices: Annotated[
        list[Annotated[str, AfterValidator(_one_line), Field(min_length=1, max_length=MAX_CHOICE)]],
        Field(max_length=MAX_CHOICES),
    ]
    gives: Gives = "nothing"

    @model_validator(mode="after")
    def _answerable(self) -> Self:
        if len(set(self.choices)) != len(self.choices):
            raise ValueError("the choices are distinct")
        if self.gives == "nothing" and len(self.choices) < 2:
            raise ValueError("a question has 2 to 4 choices")
        return self


class GuideTurn(BaseModel):
    """`question` null: the request that the person started with. `answer` null: not answered."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    question: GuideQuestion | None
    answer: str | None


class GuideDraft(BaseModel):
    """The card (FR-5), checked like any agent. A model writes the first one, without any base: the
    person alone chooses them, among those they can read."""

    model_config = ConfigDict(extra="forbid")

    name: AgentName
    description: AgentDescription
    instructions: AgentInstructions
    source: Literal["file", "knowledge_bases"]
    knowledge_base_ids: AgentKnowledgeBaseIds = Field(default_factory=list)
    suggested_questions: SuggestedQuestions

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if self.source == "file" and self.knowledge_base_ids:
            raise ValueError("an assistant that works on a file has no knowledge base")
        return self


class AgentGuide(BaseModel):
    """`agent_id`: the assistant made from it; the guide is then over."""

    id: UUID
    revision: UUID
    turns: list[GuideTurn]
    can_go_back: bool
    draft: GuideDraft | None
    agent_id: UUID | None


class GuideState(BaseModel):
    guide: AgentGuide | None


class GuideStart(BaseModel):
    """Nothing: the first question, without any model. `message_id`: an answer of the discussion,
    of which the request alone is used (FR-10). `mission_id`: the Mission that asked for an
    assistant, whose bases are kept for it (spec 060, FR-5)."""

    model_config = ConfigDict(extra="forbid")

    request: Answer | None = None
    conversation_id: UUID | None = None
    message_id: UUID | None = None
    mission_id: UUID | None = None
    replace: bool = False  # false: 409 `guide_exists` when one is not over
    model_id: ModelId | None = None  # chosen after a failure; omitted, that of the organization

    @model_validator(mode="after")
    def _one_start(self) -> Self:
        if self.message_id is not None and (self.conversation_id is None or self.request):
            raise ValueError("message_id needs its conversation, and no request")
        return self


class GuideRevision(BaseModel):
    """What the page shows when it acts: another state since -> 409 `guide_changed`."""

    model_config = ConfigDict(extra="forbid")

    revision: UUID


class GuideAnswer(GuideRevision):
    answer: Answer
    conversation_id: UUID | None = None  # its files count, never their names nor contents
    model_id: ModelId | None = None  # as for the start


class GuideDraftSave(GuideRevision):
    draft: GuideDraft
