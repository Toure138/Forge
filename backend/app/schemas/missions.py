"""Missions: API contract (spec 033, plan P2, P3, P5 and P6; spec 034, plan P6, P7, P9 and P12;
ADR-0026).

POST /api/agents/mission/stream      -> a request, or an answer, or a correction; SSE: `mission`
GET  /api/missions/preparation-costs -> the most a preparation can cost, for each model
GET  /api/missions/{id}              -> `MissionView`, with the offer of the moment
POST /api/missions/{id}/approve      -> body `ApproveMission`; SSE: `step`, `revision`, then `final`
POST /api/missions/{id}/refuse, /stop

The literals mirror the CHECK constraints of migrations 0028 and 0029 (`app/db/tables.py`). A plan
is written by a model from what a person wrote: untrusted, shown as text. Nothing here says that a
document was left out, nor why one is not read. A task is designated by its position, from 0.
"""

from datetime import datetime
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

from app.schemas.agents import RagOutcome
from app.schemas.analyses import DocumentReading
from app.schemas.answer_blocks import AnswerBlocks
from app.schemas.calculations import CalculationRef
from app.schemas.calendar import ApprovalEvent, CalendarPeriod
from app.schemas.common import MissionCapability as MissionCapability
from app.schemas.emails import NoEmails
from app.schemas.mail import ApprovalEmail
from app.schemas.models import ModelRef
from app.schemas.outside import OutsideUse, ServiceReason
from app.schemas.regular_tasks import Rhythm, Schedule
from app.schemas.result_exports import ResultExportKind
from app.schemas.search import CitedSource
from app.schemas.tool_servers import ExternalArgument, Fingerprint, ToolKind
from app.schemas.web import WebUse
from app.schemas.workflows import MAX_WORKFLOW_COST_USD, MAX_WORKFLOW_DOCUMENTS

MAX_MISSION_MESSAGE: Final = 2_000  # one message
MAX_FULL_REQUEST: Final = 8_000  # the request, with the answers and the corrections
MIN_TASKS: Final = 2
MAX_TASKS: Final = 8
MAX_QUESTIONS: Final = 3
MAX_SENTENCES: Final = 5
MAX_ITEMS: Final = 8  # expected in the result
MAX_REVISIONS: Final = 2
MAX_ADDED_TASKS: Final = 4  # by one revision
MAX_RUN_TASKS: Final = MAX_TASKS + MAX_REVISIONS * MAX_ADDED_TASKS

MAX_TASK_NAME: Final = 80
MAX_INSTRUCTIONS: Final = 1_500
MAX_SENTENCE: Final = 300
# Of a task that reads outside Forge (spec 044): the emails or the events, and the calls of a tool.
MAX_OUTSIDE_ITEMS: Final = 20
MAX_TOOL_CALLS: Final = 20
MAX_CALLS_LENGTH: Final = 20_000  # characters of all the calls of a task, once written

MissionStatus = Literal[
    "asking",  # waits for the answers to its questions
    "pending",  # waits for the approval of its plan
    "simple",
    "impossible",
    "refused",
    "abandoned",
    "running",
    "completed",
    "interrupted",
    "failed",
]
# « avoided »: the result was already there without it.
TaskState = Literal["waiting", "running", "done", "failed", "skipped", "avoided"]
MissionLimit = Literal["documents", "volume", "duration", "cost"]
RecentDays = Literal[7, 30, 90]
ItemForm = Literal["text", "table", "list"]
Language = Literal["fr", "en", "es", "de", "it", "pt"]
# Of the plan of a Mission launched from a method (spec 039): one that is the person's, or one that
# somebody shared with them.
MissionOrigin = Literal["own", "received"]
MissionEnding = Literal["complete", "incomplete", "failed"]
# What is wrong with an expected item. « not_found » also stands for a right that was lost: nothing
# tells them apart.
MissionCause = Literal[
    "not_found",
    "no_source",
    "wrong_number",
    "form",
    "not_read",
    "task_failed",
    "limit",
    "language",
    "doubt",
    # Spec 035: a table that cannot be read whole, none at all, or a calculation that gives nothing.
    "table_too_large",
    "no_table",
    "not_calculable",
    "no_web",  # spec 037: refused, not available, or no page that could be read
    "no_service",  # spec 044: the mail, the calendar or the tool, refused or not available
]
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
    "unknown_address",
    "unknown_tool",  # these three: spec 044
    "several_servers",
    "wrong_call",
    "too_many_documents",
    "empty_text",
    "wrong_items",
    "too_costly",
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
    "mission_table_too_large",
    "mission_no_table",
    "mission_not_calculable",
    "mission_no_web",
    "mission_no_service",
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


class ExpectedItem(_Strict):
    """Something that the result must hold (spec 034, FR-7)."""

    text: Sentence
    form: ItemForm = "text"


class Finding(_Strict):
    """What a check found: about an item, by its position, or about the whole result."""

    item: int | None = Field(default=None, ge=0, lt=MAX_ITEMS)
    cause: MissionCause


class MissionRevision(_Strict):
    """A change of the plan while it runs: the items it is for, why, and the capabilities of the
    tasks added, after all the others. Their texts may owe something to a document: never told."""

    items: tuple[int, ...]
    causes: tuple[MissionCause, ...]
    added: Annotated[tuple[MissionCapability, ...], Field(min_length=1, max_length=MAX_ADDED_TASKS)]


class MissionTool(_Strict):
    """The external tool that a task calls (spec 044, FR-3), as it was when the plan was made: one
    that changed since is not called. `calls`: the arguments of each call, a JSON object in its
    canonical form; empty: they are written while the Mission runs, from what the task receives."""

    server_id: UUID
    server: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    host: Annotated[str, StringConstraints(min_length=1, max_length=253)]
    name: Annotated[str, StringConstraints(min_length=1, max_length=60)]
    kind: ToolKind
    fingerprint: Fingerprint
    calls: Annotated[tuple[str, ...], Field(max_length=MAX_TOOL_CALLS)] = ()


class MissionTask(_Strict):
    """One task; `after`: the positions of those whose results it receives, all before it. The
    bases are of « Chercher » only. Of « Lire une page » (spec 037): how many pages, in
    `max_documents`, and the `addresses` that the person wrote, instead of links. Of the mail and of
    the calendar (spec 044): the `words` to look for, none for everything, the days or the `period`,
    and how many items; of an external tool, `tool`, and how many calls."""

    name: Annotated[str, StringConstraints(min_length=1, max_length=MAX_TASK_NAME)]
    capability: MissionCapability
    instructions: Annotated[str, StringConstraints(min_length=1, max_length=MAX_INSTRUCTIONS)]
    expected: Sentence
    after: tuple[int, ...] = ()
    knowledge_base_ids: tuple[UUID, ...] = ()
    max_documents: int | None = Field(default=None, ge=1, le=MAX_WORKFLOW_DOCUMENTS)
    recent_days: RecentDays | None = None
    addresses: Annotated[tuple[str, ...], Field(max_length=5)] = ()
    words: Annotated[str | None, StringConstraints(max_length=MAX_SENTENCE)] = None
    period: CalendarPeriod | None = None
    tool: MissionTool | None = None


class MissionPlan(_Strict):
    """What the preparation gave, checked (`agents/mission/plan.py`). `tasks`, in the order they
    run, the last one giving the result: none unless there is a plan to approve. `expected_items`:
    what the result must hold; `language`: the one it is written in, if it is known; `slides`: it is
    a presentation (spec 036); `deposit`: the person wants it in Google Docs or Sheets, which they
    confirm once they have it (spec 044, Q6); `emails`: they want emails, that Forge prepares from
    the result and that they send themselves (spec 041); `closed`: why the plan does without a
    service that the request needs; `assistant`: the person wants one to be made (spec 060);
    `regular`: they want it done again at regular dates, which Forge reads in their request (spec
    063)."""

    understanding: Understanding
    questions: Annotated[tuple[Sentence, ...], Field(max_length=MAX_QUESTIONS)] = ()
    tasks: Annotated[tuple[MissionTask, ...], Field(max_length=MAX_TASKS)] = ()
    not_possible: Sentences = ()
    expected_items: Annotated[tuple[ExpectedItem, ...], Field(max_length=MAX_ITEMS)] = ()
    language: Language | None = None
    slides: bool = False
    deposit: ResultExportKind | None = None
    emails: bool = False
    closed: tuple[ServiceReason, ...] = ()
    assistant: bool = False
    regular: bool = False

    @model_validator(mode="after")
    def _each_task_waits_for_those_before(self) -> Self:
        if any(not 0 <= n < place for place, task in enumerate(self.tasks) for n in task.after):
            raise ValueError("a task receives the results of earlier tasks only")
        return self


class TaskModels(_Strict):
    """What `missions.models` keeps of an automatic Mission (spec 038, FR-7): the model of each task
    of the plan as it was approved (None: a task that asks nothing of one), and the positions of
    those done again. The history does not depend on the ranks of the day."""

    tasks: Annotated[tuple[ModelRef | None, ...], Field(max_length=MAX_TASKS)]
    redone: Annotated[tuple[int, ...], Field(max_length=MAX_RUN_TASKS)] = ()


# --- what is shown before the approval (FR-11) ---


class MissionBase(BaseModel):
    id: UUID
    name: str  # untrusted


class MissionOffer(BaseModel):
    """What an approval agrees to, computed at the moment. `fingerprint` stands for all of it: an
    approval that names another one is refused (FR-13)."""

    fingerprint: str
    knowledge_bases: list[MissionBase]  # empty: a plan on the web alone (spec 037)
    model: ModelRef  # with the provider that will receive the texts
    models: list[ModelRef]  # all those that may: another one too, in automatic (spec 038)
    max_documents: int = Field(ge=1, le=MAX_WORKFLOW_DOCUMENTS)
    max_minutes: int = Field(ge=1)
    max_cost_usd: float = Field(ge=0, le=MAX_WORKFLOW_COST_USD)


class MissionToolView(BaseModel):
    """`calls`: the arguments of each call, shown whole."""

    server: str  # untrusted, like all that follows
    host: str
    name: str
    kind: ToolKind
    calls: list[list[ExternalArgument]]


class MissionTaskView(BaseModel):
    """`model`: the one that does it, when the Mission may use several (spec 038); `redone`: it was
    done again by that of the rank above."""

    name: str
    capability: MissionCapability
    instructions: str
    expected: str
    after: list[int]
    knowledge_bases: list[str]  # the names of those that can still be read
    max_documents: int | None
    recent_days: RecentDays | None
    addresses: list[str]
    words: str | None = None
    period: CalendarPeriod | None = None
    tool: MissionToolView | None = None
    state: TaskState
    model: ModelRef | None = None
    redone: bool = False


class MissionView(BaseModel):
    """The data of the SSE `mission` event. `offer`: only while the plan waits, if it can still be
    approved. `from_method`: launched from a method (spec 039); « received » from somebody else, the
    `instructions` and `expected` of its tasks are empty, but for the words of a web search.
    `tasks`: those of the plan; `added`: those of its revisions, in their order. `ending`: of a
    Mission that gave a result. `closed`: why the plan could not use, or can no longer use, a
    service (spec 044, FR-2). `assistant`: no plan, the person wants one to be made (spec 060).
    `regular`: the rhythm that the request says, when it asks for one; `can_be_regular`: whether
    the plan may be done again by itself (spec 063, FR-5); `is_regular`: a regular task comes from
    it, or made it."""

    mission_id: UUID
    status: MissionStatus
    understanding: Understanding | None
    questions: list[str]
    tasks: list[MissionTaskView]
    not_possible: list[str]
    expected_items: list[ExpectedItem]
    slides: bool
    deposit: ResultExportKind | None = None
    emails: bool = False
    revisions: list[MissionRevision]
    added: list[TaskState]
    ending: MissionEnding | None
    findings: list[Finding]
    offer: MissionOffer | None
    expires_at: datetime
    from_method: MissionOrigin | None = None
    closed: list[ServiceReason] = []
    assistant: bool = False
    regular: Rhythm | None = None
    can_be_regular: bool = False
    is_regular: bool = False


class MissionAtWork(BaseModel):
    """`asks`: it waits for an agreement that no page of its person shows."""

    mission_id: UUID
    conversation_id: UUID
    request: str
    asks: bool


class MissionOver(BaseModel):
    mission_id: UUID
    conversation_id: UUID
    request: str
    completed: bool  # it gave a result


class MyMissions(BaseModel):
    """What the current person is told of their Missions outside of their conversations (spec 059):
    the one at work, and those that ended without them."""

    running: MissionAtWork | None
    unseen: list[MissionOver]


class ApproveMission(BaseModel):
    """Body of the approval: the offer that was shown, and nothing else. `regular`: the same plan is
    then done again at these dates (spec 063)."""

    model_config = ConfigDict(extra="forbid")

    offer: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    regular: Schedule | None = None


class PreparationCost(BaseModel):
    model_id: str
    max_cost_usd: float = Field(ge=0)
    automatic: bool
    """It prepares when Forge chooses the models (spec 038): the « strong » one."""


# --- the run ---


class MissionProgress(BaseModel):
    """The data of the SSE `step` event. While preparing, `task` is null. The documents read, out of
    those found, while a task « Lire » works. `redone`: it is done once again, by the model of the
    rank above (spec 038)."""

    task: int | None = Field(default=None, ge=0, lt=MAX_RUN_TASKS)
    state: TaskState = "running"
    documents_read: int | None = Field(default=None, ge=0)
    documents_total: int | None = Field(default=None, ge=0)
    redone: bool | None = None


class MissionSending(BaseModel):
    """The data of the SSE `sending` event (spec 037, FR-7): the exact texts that would leave for
    the web, from private documents. The Mission waits for `AnswerSending`, `seconds` at most, then
    does without. Only the words of a search may be corrected.

    Also what the person approves line by line (spec 044, FR-4, FR-9): the `emails` or the `events`
    found, before anything of them is read, or the `calls` of `tool`, with all their arguments."""

    sending_id: UUID
    kind: Literal["search", "pages", "mail", "calendar", "calls"]
    texts: list[str] = []
    emails: list[ApprovalEmail] = []
    events: list[ApprovalEvent] = []
    tool: MissionToolView | None = None
    seconds: int = Field(ge=1)

    @model_validator(mode="after")
    def _something_to_approve(self) -> Self:
        given = {
            "mail": self.emails,
            "calendar": self.events,
            "calls": self.tool.calls if self.tool is not None else [],
        }
        if not given.get(self.kind, self.texts):
            raise ValueError("nothing is asked")
        return self


def _on_one_line(words: str) -> str:
    if not words.isprintable():
        raise ValueError("these are not the words of a search")
    return words


class AnswerSending(BaseModel):
    """`words`: those that leave instead, written by the person; of a search only. `kept`: the
    positions of the lines agreed to, from 0, of a list; None: all of them."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    sending_id: UUID
    agreed: bool
    words: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
        AfterValidator(lambda words: None if words is None else _on_one_line(words)),
    ] = None
    kept: Annotated[
        list[Annotated[int, Field(ge=0, lt=MAX_OUTSIDE_ITEMS, strict=True)]] | None,
        Field(min_length=1, max_length=MAX_OUTSIDE_ITEMS),
    ] = None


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
    states: list[TaskState]  # of each task, those of the revisions last
    ending: MissionEnding
    findings: list[Finding]
    readings: list[MissionReading]
    limits: list[MissionLimit]
    incomplete: bool
    truncated: bool  # the text itself was cut
    blocks: AnswerBlocks = []
    calculations: list[CalculationRef] = []  # those it was written from (spec 035)
    web: WebUse | None = None  # what left and the pages cited (spec 037)
    outside: OutsideUse | None = None  # what came from the mail, the calendar, a tool (spec 044)
    # Of a plan that wants emails (spec 041): why there is none; null when they wait at
    # `GET /missions/{id}/emails`.
    no_emails: NoEmails | None = None

    @model_validator(mode="after")
    def _a_partial_result_says_so(self) -> Self:
        if self.incomplete != (self.ending != "complete"):
            raise ValueError("a result is incomplete unless it is complete")
        if self.ending == "complete" and (self.limits or self.findings):
            raise ValueError("a limit or a finding makes the result incomplete")
        return self
