"""Missions: API contract (spec 033, plan P2, P3, P5 and P6; ADR-0026).

POST /api/agents/mission/stream      -> a request, or an answer, or a correction; SSE: `mission`
GET  /api/missions/preparation-costs -> the most a preparation can cost, for each model
GET  /api/missions/{id}              -> `MissionView`, with the offer of the moment
POST /api/missions/{id}/approve      -> body `ApproveMission`; SSE: `step`, then `final`
POST /api/missions/{id}/refuse, /stop

The literals mirror the CHECK constraints of migration 0028 (`app/db/tables.py`). A plan is written
by a model from what a person wrote: untrusted, shown as text. Nothing here says that a document
was left out, nor why one is not read. A task is designated by its position, from 0.
"""

from datetime import datetime
from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.agents import RagOutcome
from app.schemas.analyses import DocumentReading
from app.schemas.answer_blocks import AnswerBlocks
from app.schemas.models import ModelRef
from app.schemas.search import CitedSource
from app.schemas.workflows import MAX_WORKFLOW_COST_USD, MAX_WORKFLOW_DOCUMENTS

MAX_MISSION_MESSAGE: Final = 2_000  # one message
MAX_FULL_REQUEST: Final = 8_000  # the request, with the answers and the corrections
MIN_TASKS: Final = 2
MAX_TASKS: Final = 8
MAX_QUESTIONS: Final = 3
MAX_SENTENCES: Final = 5

MAX_TASK_NAME: Final = 80
MAX_INSTRUCTIONS: Final = 1_500
MAX_SENTENCE: Final = 300

MissionStatus = Literal[
    "asking",  # waits for the answers to its questions
    "pending",  # waits for the approval of its plan
    "simple",
    "impossible",
    "rejected",  # the model gave no plan that can be used
    "refused",
    "abandoned",
    "running",
    "completed",
    "interrupted",
    "failed",
]
MissionCapability = Literal["search", "read", "write"]
TaskState = Literal["waiting", "running", "done", "failed", "skipped"]
MissionLimit = Literal["documents", "volume", "duration", "cost"]
RecentDays = Literal[7, 30, 90]
# Why a plan was refused: our words, for the model that tries again and for the person.
MissionProblem = Literal[
    "unreadable_answer",
    "already_asked",
    "too_few_tasks",
    "too_many_tasks",
    "duplicate_task",
    "unknown_capability",
    "unknown_dependency",
    "cycle",
    "wrong_input",
    "useless_task",
    "several_results",
    "no_result",
    "unknown_knowledge_base",
    "too_many_documents",
    "empty_text",
]
MissionErrorCode = Literal[
    "model_unavailable",
    "agent_error",
    "conversation_deleted",
    "organization_suspended",
    "mission_not_planned",
    "mission_access_lost",
    "mission_model_not_allowed",
    "mission_stopped",
    "spending_limit_reached",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Sentence = Annotated[str, StringConstraints(min_length=1, max_length=MAX_SENTENCE)]
Sentences = Annotated[tuple[Sentence, ...], Field(max_length=MAX_SENTENCES)]


# --- the plan, as it is kept: nobody changes it once it is shown ---


class Understanding(_Strict):
    """What Forge understood, in separate parts (FR-6)."""

    goal: Sentence
    deliverable: Sentence
    constraints: Sentences = ()
    assumptions: Sentences = ()
    missing: Sentences = ()


class MissionTask(_Strict):
    """One task; `after`: the positions of those whose results it receives, all before it. The last
    three are of « Chercher » only."""

    name: Annotated[str, StringConstraints(min_length=1, max_length=MAX_TASK_NAME)]
    capability: MissionCapability
    instructions: Annotated[str, StringConstraints(min_length=1, max_length=MAX_INSTRUCTIONS)]
    expected: Sentence
    after: tuple[int, ...] = ()
    knowledge_base_ids: tuple[UUID, ...] = ()
    max_documents: int | None = Field(default=None, ge=1, le=MAX_WORKFLOW_DOCUMENTS)
    recent_days: RecentDays | None = None


class MissionPlan(_Strict):
    """What the preparation gave, checked (`agents/mission/plan.py`). `tasks`, in the order they
    run, the last one giving the result: none unless there is a plan to approve."""

    understanding: Understanding
    questions: Annotated[tuple[Sentence, ...], Field(max_length=MAX_QUESTIONS)] = ()
    tasks: Annotated[tuple[MissionTask, ...], Field(max_length=MAX_TASKS)] = ()
    not_possible: Sentences = ()

    @model_validator(mode="after")
    def _each_task_waits_for_those_before(self) -> Self:
        if any(not 0 <= n < place for place, task in enumerate(self.tasks) for n in task.after):
            raise ValueError("a task receives the results of earlier tasks only")
        return self


# --- what is shown before the approval (FR-11) ---


class MissionBase(BaseModel):
    id: UUID
    name: str  # untrusted


class MissionOffer(BaseModel):
    """What an approval agrees to, computed at the moment. `fingerprint` stands for all of it: an
    approval that names another one is refused (FR-13)."""

    fingerprint: str
    knowledge_bases: list[MissionBase] = Field(min_length=1)
    model: ModelRef  # with the provider that will receive the texts
    max_documents: int = Field(ge=1, le=MAX_WORKFLOW_DOCUMENTS)
    max_minutes: int = Field(ge=1)
    max_cost_usd: float = Field(ge=0, le=MAX_WORKFLOW_COST_USD)


class MissionTaskView(BaseModel):
    name: str
    capability: MissionCapability
    instructions: str
    expected: str
    after: list[int]
    knowledge_bases: list[str]  # the names of those that can still be read
    max_documents: int | None
    recent_days: RecentDays | None
    state: TaskState


class MissionView(BaseModel):
    """The data of the SSE `mission` event. `offer`: only while the plan waits, if it can still be
    approved."""

    mission_id: UUID
    status: MissionStatus
    understanding: Understanding | None
    questions: list[str]
    tasks: list[MissionTaskView]
    not_possible: list[str]
    offer: MissionOffer | None
    expires_at: datetime


class ApproveMission(BaseModel):
    """Body of the approval: the offer that was shown, and nothing else."""

    model_config = ConfigDict(extra="forbid")

    offer: Annotated[str, StringConstraints(min_length=1, max_length=64)]


class PreparationCost(BaseModel):
    model_id: str
    max_cost_usd: float = Field(ge=0)


# --- the run ---


class MissionProgress(BaseModel):
    """The data of the SSE `step` event. While preparing, `task` is null. The documents read, out of
    those found, while a task « Lire » works."""

    task: int | None = Field(default=None, ge=0, lt=MAX_TASKS)
    state: TaskState = "running"
    documents_read: int | None = Field(default=None, ge=0)
    documents_total: int | None = Field(default=None, ge=0)


class MissionReading(BaseModel):
    """How a document was read, never why."""

    document_id: UUID
    name: str
    reading: DocumentReading


class MissionFinal(BaseModel):
    """The data of `final`, once the exchange is recorded: the verified result, or the last text
    finished before the result failed."""

    text: str
    outcome: RagOutcome
    citations: list[CitedSource]
    message_id: UUID
    states: list[TaskState]  # of each task
    readings: list[MissionReading]
    limits: list[MissionLimit]
    incomplete: bool
    truncated: bool  # the text itself was cut
    blocks: AnswerBlocks = []

    @model_validator(mode="after")
    def _a_partial_result_says_so(self) -> Self:
        missing = self.limits or any(state != "done" for state in self.states)
        if missing and not self.incomplete:
            raise ValueError("a limit or a task not done makes the result incomplete")
        return self
