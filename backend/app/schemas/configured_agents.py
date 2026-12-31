"""Configured agents and their shares: API contract (spec 009, plan « Contrat API »).

GET    /api/configured-agents                        -> list[ConfiguredAgentSummary] (mine, shared)
POST   /api/configured-agents                        -> body `ConfiguredAgentCreate`, 201 Detail
GET    /api/configured-agents/administration         -> list[ConfiguredAgentAdminItem] (FR-16)
GET    /api/configured-agents/{agent_id}             -> ConfiguredAgentDetail (its owner)
PATCH  /api/configured-agents/{agent_id}             -> body `ConfiguredAgentUpdate`, Detail
PUT    /api/configured-agents/{agent_id}/draft       -> body `ConfiguredAgentDraftSave`, Detail
PUT    /api/configured-agents/{agent_id}/favorite    -> 204; DELETE too (spec 050)
POST   /api/configured-agents/{agent_id}/publish     -> body `ConfiguredAgentState`, Detail
POST   /api/configured-agents/{agent_id}/duplicate   -> 201 `ConfiguredAgentDuplicate`
GET    /api/configured-agents/{agent_id}/versions    -> list[ConfiguredAgentVersionItem]
GET    /api/configured-agents/{agent_id}/versions/{number} -> ConfiguredAgentVersion
POST   /api/configured-agents/{agent_id}/versions/{number}/restore
                                                     -> body `ConfiguredAgentState`, `...Restored`
PUT    /api/configured-agents/{agent_id}/owner       -> body `ConfiguredAgentOwnerUpdate`, AdminItem
POST   /api/configured-agents/{agent_id}/shares      -> body `ConfiguredAgentShareAdd`, 201 Share
POST   /api/configured-agents/{agent_id}/stream      -> body `ConfiguredRunRequest`, SSE

The kinds and the bounds of the texts mirror the CHECK constraints of `configured_agents`
(`app/db/tables.py`, migration 0010). Every request refuses an unknown field: a configuration holds
neither code nor tool (FR-3).
"""

import unicodedata
from datetime import datetime
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

from app.schemas.agents import AsTable, InDiscussion, StoppedAnswerIds
from app.schemas.invitations import UserRef
from app.schemas.models import ModelId
from app.schemas.search import SearchQuery

ConfiguredAgentKind = Literal["rag"]
# Who may use an agent, derived from its shares (plan « La portée n'est pas stockée »): nobody but
# its owner, the people it is shared with by name, or the organization without its Guests (FR-6).
ConfiguredAgentScope = Literal["private", "people", "organization"]

MAX_NAME_LENGTH: Final = 80
MAX_DESCRIPTION_LENGTH: Final = 300
MAX_INSTRUCTIONS_LENGTH: Final = 4000
MAX_KNOWLEDGE_BASES: Final = 10
MAX_SUGGESTED_QUESTIONS: Final = 4
MAX_SUGGESTED_QUESTION_LENGTH: Final = 150


def _no_nul(value: str) -> str:
    if "\x00" in value:  # Postgres cannot store it: refused here (422), not a failure later
        raise ValueError("the NUL character is not allowed")
    return value


def _one_line(value: str) -> str:
    if any(unicodedata.category(character) in ("Cc", "Zl", "Zp") for character in value):
        raise ValueError("a suggested question is one line, without control characters")
    return value


def _distinct_questions(value: list[str]) -> list[str]:
    if len(set(value)) != len(value):
        raise ValueError("suggested_questions are distinct")
    return value


def _distinct(value: list[UUID]) -> list[UUID]:
    if len(set(value)) != len(value):
        raise ValueError("knowledge_base_ids are distinct")
    return value


# Blanks are removed at both ends BEFORE the length check: a blank name is refused.
AgentName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_NAME_LENGTH),
    AfterValidator(_no_nul),
]
AgentDescription = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=MAX_DESCRIPTION_LENGTH),
    AfterValidator(_no_nul),
]
# Untrusted (FR-12): never in the system message, always escaped in its own zone.
AgentInstructions = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=MAX_INSTRUCTIONS_LENGTH),
    AfterValidator(_no_nul),
]
# None (spec 049, FR-9): the agent works on the files attached to its conversations.
AgentKnowledgeBaseIds = Annotated[
    list[UUID], Field(max_length=MAX_KNOWLEDGE_BASES), AfterValidator(_distinct)
]

# Untrusted (spec 015, FR-20): plain text on a screen, never given to a model.
SuggestedQuestion = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=MAX_SUGGESTED_QUESTION_LENGTH
    ),
    AfterValidator(_one_line),
]
SuggestedQuestions = Annotated[
    list[SuggestedQuestion],
    Field(max_length=MAX_SUGGESTED_QUESTIONS),
    AfterValidator(_distinct_questions),
]
# What a version holds (spec 015, Q1): the names a publication may say changed, never the values.
AgentField = Literal[
    "name",
    "description",
    "instructions",
    "default_model_id",
    "knowledge_base_ids",
    "suggested_questions",
]


class ConfiguredAgentCreate(BaseModel):
    """A new agent, private at first (FR-1): its version 1 is published (spec 015, FR-1)."""

    model_config = ConfigDict(extra="forbid")

    kind: ConfiguredAgentKind
    name: AgentName
    description: AgentDescription = ""
    instructions: AgentInstructions = ""
    default_model_id: ModelId | None = None  # null: the organization's default (FR-13)
    knowledge_base_ids: AgentKnowledgeBaseIds
    suggested_questions: SuggestedQuestions = Field(default_factory=list)


class ConfiguredAgentUpdate(BaseModel):
    """What acts at once: the share with the organization, which no version holds (spec 015, Q1).
    Every other field goes through the draft, then its publication."""

    model_config = ConfigDict(extra="forbid")

    shared_with_organization: bool


class ConfiguredAgentState(BaseModel):
    """What the page shows when it acts (spec 015, FR-6): the version published and the draft, null
    without one. Another state since -> 409 `draft_changed`, nothing changed."""

    model_config = ConfigDict(extra="forbid")

    version: Annotated[int, Field(ge=1, strict=True)]
    revision: UUID | None


class ConfiguredAgentDraftSave(ConfiguredAgentState):
    """The whole content of the draft (FR-4). A base of the published version may stay, even out of
    its owner's reach."""

    name: AgentName
    description: AgentDescription
    instructions: AgentInstructions
    default_model_id: ModelId | None
    knowledge_base_ids: AgentKnowledgeBaseIds
    suggested_questions: SuggestedQuestions


class ConfiguredAgentSummary(BaseModel):
    """An agent I may use. Partial access is two numbers, never an id nor a name (FR-11)."""

    id: UUID
    name: str
    description: str
    kind: ConfiguredAgentKind
    owner_name: str | None  # null: no owner left (FR-19)
    is_owner: bool
    readable_knowledge_bases: int = Field(ge=0)
    total_knowledge_bases: int = Field(ge=0)  # 0: it works on the files given to it
    suggested_questions: list[str]  # of the published version (spec 015, FR-18)
    has_draft: bool  # true for its owner only: nobody else is told (FR-3)
    is_favorite: bool  # of the person who asks (spec 050)


class ConfiguredAgentKnowledgeBase(BaseModel):
    """A plugged base, as its agent's owner sees it. `name` is null when they can no longer read
    the base: they may still unplug it (FR-19)."""

    id: UUID
    name: str | None


class ConfiguredAgentShare(BaseModel):
    user_id: UUID
    name: str
    email: str


class ConfiguredAgentContent(BaseModel):
    """What a version holds, as the agent's owner sees it (spec 015, Q1)."""

    name: str
    description: str
    instructions: str
    default_model_id: str | None
    knowledge_bases: list[ConfiguredAgentKnowledgeBase]
    suggested_questions: list[str]


class ConfiguredAgentDraft(ConfiguredAgentContent):
    revision: UUID  # a new one at each save
    updated_at: datetime


class ConfiguredAgentDetail(ConfiguredAgentContent):
    """The whole configuration, for the agent's owner only (FR-5): its published version, and its
    draft if there is one (spec 015)."""

    id: UUID
    kind: ConfiguredAgentKind
    version: int = Field(ge=1)
    draft: ConfiguredAgentDraft | None
    shared_with_organization: bool
    shares: list[ConfiguredAgentShare]


class ConfiguredAgentVersionItem(BaseModel):
    """A version kept, with the names of what changed since the one before (spec 015, FR-15)."""

    number: int = Field(ge=1)
    published_at: datetime
    changed_fields: list[AgentField]
    is_published: bool


class ConfiguredAgentVersionBase(ConfiguredAgentKnowledgeBase):
    """`name` null: out of its owner's reach, or `deleted`."""

    deleted: bool


class ConfiguredAgentVersion(ConfiguredAgentVersionItem):
    name: str
    description: str
    instructions: str
    default_model_id: str | None
    knowledge_bases: list[ConfiguredAgentVersionBase]
    suggested_questions: list[str]


class ConfiguredAgentRestored(BaseModel):
    """The draft made from an old version (FR-16): `left_out` bases were not taken back."""

    agent: ConfiguredAgentDetail
    left_out: int = Field(ge=0)


class ConfiguredAgentDuplicate(BaseModel):
    """The copy (FR-22): `left_out` bases that the person cannot read, and whether the default
    model, no longer allowed, was dropped."""

    agent: ConfiguredAgentDetail
    left_out: int = Field(ge=0)
    default_model_dropped: bool


class ConfiguredAgentAdminItem(BaseModel):
    """The administration view of an agent (FR-16): metadata only. No description, no
    instructions, no knowledge base."""

    id: UUID
    name: str
    kind: ConfiguredAgentKind
    owner: UserRef | None  # null: no owner left (FR-19)
    scope: ConfiguredAgentScope
    created_at: datetime


class ConfiguredAgentOwnerUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID


class ConfiguredAgentShareAdd(BaseModel):
    """Share by email (FR-7): a minimal pattern, not `EmailStr` (same rule as
    `InvitationCreate`)."""

    model_config = ConfigDict(extra="forbid")

    email: Annotated[
        str,
        Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
        AfterValidator(_no_nul),
    ]


class ConfiguredRunRequest(BaseModel):
    """A question to a configured agent. No knowledge base: they come from the agent. The question
    has the bounds of the `rag` agent's."""

    model_config = ConfigDict(extra="forbid")

    message: Annotated[SearchQuery, AfterValidator(_no_nul)]
    thread_id: UUID | None = None  # one of my conversations with this agent; omit to start one
    model_id: ModelId | None = None  # a new conversation only (FR-13)
    stopped_answer_ids: StoppedAnswerIds | None = None
    as_table: AsTable = False
    forge: InDiscussion = False
