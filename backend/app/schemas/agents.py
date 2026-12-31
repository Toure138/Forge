"""Agents: API contract (spec 000, 003; spec 004 for the RAG agent, plan « Schémas Pydantic »).

`RagOutcome` mirrors `RAG_OUTCOME_VALUES` (`app/db/tables.py`) and the outcomes of the RAG graph
(`app/agents/rag/graph.py`): `tests/api/test_rag_agent.py` keeps them identical.
"""

from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.schemas.answer_blocks import AnswerBlocks
from app.schemas.calculations import CalculationFailure, CalculationRef
from app.schemas.drive import DriveNotice
from app.schemas.models import ModelId, ModelRef
from app.schemas.search import CitedSource

StreamErrorCode = Literal[
    "model_unavailable", "agent_error", "conversation_deleted", "organization_suspended"
]


class AttachmentsNotReady(BaseModel):
    code: Literal["attachments_not_ready"] = "attachments_not_ready"
    count: int = Field(gt=0)


class AttachmentsPartlyRead(BaseModel):
    """The files read at once do not fit whole beside the question (spec 047, FR-4): how many of
    their passages the model was given, out of all of them."""

    code: Literal["attachments_partly_read"] = "attachments_partly_read"
    read: int = Field(ge=0)
    total: int = Field(gt=0)


class CalculationFailed(BaseModel):
    """No exact calculation could be made on the attached sheets, and the question asked for one, or
    a number of the answer is in none of its sources (`doubtful`) (spec 048, FR-6)."""

    code: Literal["calculation_failed"] = "calculation_failed"
    cause: CalculationFailure
    doubtful: bool = False


# `unsourced` (spec 042, FR-11): written from the page shared with the browser copilot, without any
# citation: shown, and said to have no source; or a direct answer in a discussion with « Forge »
# (spec 040). `acted` (spec 043, FR-20): what the copilot did on a page, in numbers; no answer.
RagOutcome = Literal["answered", "not_found", "no_source", "no_documents", "unsourced", "acted"]

MAX_STOPPED_ANSWERS: Final = 50
StoppedAnswerIds = Annotated[
    list[UUID],
    Field(
        max_length=MAX_STOPPED_ANSWERS,
        description=(
            "Spec 025 (FR-29): the `answer_id` of the answers that the user stopped in this "
            "conversation (`rag` and configured agents; no effect elsewhere). If they were saved "
            "all the same, their exchanges are left out of what the model gets back. An id that "
            "is not one of this conversation changes nothing, and is not told."
        ),
    ),
]

# True or false only: neither a text nor a number.
AsTable = Annotated[
    StrictBool,
    Field(
        description=(
            "Spec 027 (FR-15): the user asked for a table, for this question only (`rag` and "
            "configured agents; no effect elsewhere). A fixed instruction is added to the request "
            "that writes the answer. It is neither shown nor kept."
        ),
    ),
]


class AgentInfo(BaseModel):
    name: str
    description: str


MAX_FORGE_MESSAGE: Final = 100_000

InDiscussion = Annotated[
    bool,
    Field(
        description=(
            "Spec 040: the message goes to a discussion with Forge, whose messages may each have "
            "their own agent and their own model. `thread_id` is then such a discussion; the "
            "knowledge bases sent, even none, become those of the discussion."
        )
    ),
]


class RunRequest(BaseModel):
    # AC-6 (FR-6): the generation settings are fixed by the platform; a request that joins any
    # (temperature, top_p, thinking, tool_choice...) or any other unknown field is a 422.
    model_config = ConfigDict(extra="forbid")

    # The RAG agent bounds its question like the direct search (1 to 2 000 characters once its
    # surrounding blanks are stripped, 422 of validation): checked by the route once the agent is
    # known, so that `assistant`'s contract is unchanged.
    message: str = Field(min_length=1)
    thread_id: UUID | None = Field(
        default=None,
        description=(
            "Id of one of the user's conversations with this agent, in the active organization, "
            "as returned by the server; omit to start a new conversation."
        ),
    )
    model_id: ModelId | None = Field(
        default=None,
        description=(
            "Model of a NEW conversation, among the usable models of the agent "
            "(`GET /agents/{name}/models`); omit it for the organization's default. For an "
            "existing conversation, omit it or give the conversation's own model (409 otherwise)."
        ),
    )
    knowledge_base_ids: list[UUID] | None = Field(
        default=None,
        description=(
            "Spec 004 (FR-46): the knowledge bases of a NEW conversation with an agent that uses "
            "them (`rag`): 1 to `RAG_MAX_KNOWLEDGE_BASES` distinct bases readable by the user "
            "(422 `knowledge_bases_required` otherwise), fixed for the whole conversation: for "
            "its next messages, omit it or give the same set (409 "
            "`conversation_knowledge_bases_fixed` otherwise). Refused for any other agent (422 "
            "`knowledge_bases_not_supported`)."
        ),
    )
    tool_server_id: UUID | None = None  # spec 024: fixed for an assistant conversation
    stopped_answer_ids: StoppedAnswerIds | None = None
    as_table: AsTable = False
    # Spec 038: Forge chose the model of this NEW conversation (`POST /choices`), and may use those
    # of the other ranks. Nothing for a conversation that exists: it keeps what it was created with.
    automatic: bool = False
    forge: InDiscussion = False
    # Spec 049 (FR-7): the card of the assistant that the person is making, as the page shows it.
    # Its instructions are tried on this question alone, asked to `rag` in a discussion with Forge.
    guide_revision: UUID | None = None

    @model_validator(mode="after")
    def _kept_message(self) -> Self:
        # Kept by Forge itself, unlike a message to `assistant` alone.
        if self.forge and ("\x00" in self.message or len(self.message) > MAX_FORGE_MESSAGE):
            raise ValueError("the message is too long, or has a NUL character")
        if self.guide_revision is not None and not self.forge:
            raise ValueError("guide_revision needs a discussion with Forge")
        if self.guide_revision is not None and self.knowledge_base_ids is not None:
            raise ValueError("a trial has the knowledge bases of its card")
        return self


class PartialAccess(BaseModel):
    """FR-47: the user can still read `readable` of the `total` bases of the conversation."""

    readable: int = Field(ge=0)
    total: int = Field(ge=1)


class RagResult(BaseModel):
    """The result of a RAG run (FR-44, FR-45, FR-47): its outcome, the verified citations (numbered
    in the order of the answer), the partial access if any, and the id of the answer's message
    (to open its citations, FR-49)."""

    outcome: RagOutcome
    citations: list[CitedSource]
    partial_access: PartialAccess | None
    message_id: UUID
    # Spec 006 (FR-43): why the Drive documents were left out for me, whatever the question;
    # never how many, nor which ones.
    drive_notice: DriveNotice | None
    # Spec 008 (FR-4): the text searched for this answer, when it is not the question as written.
    searched_question: str | None = None
    # Spec 013 (FR-13): the answer was cut, its maximum length being reached.
    truncated: bool = False
    blocks: AnswerBlocks = []  # spec 027 (FR-1)
    # Spec 048: what Forge calculated for this answer, or why it could not.
    calculations: list[CalculationRef] = []
    calculation_failed: CalculationFailed | None = None


# A spending limit was reached between two calls, or the maximum length of an answer.
IncompleteReason = Literal["spending_limit", "max_output"]


class RunResponse(BaseModel):
    thread_id: UUID  # serialized as a string: unchanged on the JSON side
    output: str
    model: ModelRef  # the conversation's model (FR-21)
    # The RAG agent's result (spec 004): its outcome, verified citations, partial access and the
    # id of the stored answer; null for `assistant`.
    rag: RagResult | None = None
    # Spec 013 (FR-12, FR-13): why the answer of `assistant` stops early; null when it is whole.
    incomplete: IncompleteReason | None = None


class NamedBase(BaseModel):
    id: UUID
    name: str


class RagFinal(BaseModel):
    """The data of the SSE `final` event of a streamed RAG run (FR-50, AC-60; plan « Événements
    SSE »): the VERIFIED answer, which always replaces the streamed text ("" for `no_source` and
    `no_documents`, without `[NOT_FOUND]` for `not_found`), its outcome, its citations and the id
    of the stored answer. The partial access comes earlier, in a `notice` event."""

    text: str
    outcome: RagOutcome
    citations: list[CitedSource]
    message_id: UUID
    searched_question: str | None = None  # spec 008 (FR-4): as in `RagResult`
    truncated: bool = False  # spec 013 (FR-13): as in `RagResult`
    blocks: AnswerBlocks = []  # spec 027 (FR-1)
    calculations: list[CalculationRef] = []  # spec 048: a failure comes in a `notice` event
    # Spec 040 (FR-7): in a discussion with « Forge », a base that the person may add.
    elsewhere: NamedBase | None = None
