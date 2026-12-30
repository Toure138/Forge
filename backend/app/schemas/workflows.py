"""Workflows and their runs: API contract (specs 018 and 020, plans « Contrat API »).

A workflow is data: a list of steps, each one of five blocks with a closed list of settings. Every
request refuses an unknown field, so it holds neither code nor tool (FR-3). The literals mirror the
CHECK constraints of migration 0013 (`app/db/tables.py`): `tests/test_workflow_schemas.py` keeps
them identical.

The names, instructions, questions and answers are written by people, the document names and texts
come from documents: all untrusted, shown as text. Nothing here says that a document was left out,
nor why one is not read (FR-29). A step is designated by its position, from 0.

A shared workflow (spec 020) has one schema for each reader: whoever may launch it, its owner, the
administrators. The bodies that name a person are those of a configured agent
(`ConfiguredAgentShareAdd`, `ConfiguredAgentOwnerUpdate`).
"""

from collections.abc import Sequence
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
from app.schemas.answer_blocks import AnswerCharts
from app.schemas.calendar import ApprovalEvent, CalendarLaunch, CalendarPeriod, EventSource
from app.schemas.common import MissionCapability
from app.schemas.configured_agents import (
    ConfiguredAgentScope,
    ConfiguredAgentShare,
    ConfiguredAgentShareAdd,
)
from app.schemas.drive import DriveNotice
from app.schemas.invitations import UserRef
from app.schemas.mail import ApprovalEmail, EmailSource, MailLaunch
from app.schemas.models import ModelId, ModelRef
from app.schemas.search import CitedSource

MIN_STEPS: Final = 2
MAX_STEPS: Final = 6
# A list above `MAX_STEPS` gets the message of FR-5, up to this size: beyond, no editor sent it.
MAX_STEPS_RECEIVED: Final = 50
MAX_KNOWLEDGE_BASES: Final = 10
MAX_QUESTIONS: Final = 5
MAX_WORKFLOW_DOCUMENTS: Final = 20
MAX_WORKFLOW_COST_USD: Final = 5.0

MAX_NAME_LENGTH: Final = 80
MAX_DESCRIPTION_LENGTH: Final = 300
MAX_APPROVAL_MESSAGE_LENGTH: Final = 300
MAX_INSTRUCTIONS_LENGTH: Final = 4_000
MAX_SEARCH_TEXT_LENGTH: Final = 300
MAX_QUESTION_LENGTH: Final = 200
MAX_SHORT_ANSWER_LENGTH: Final = 200  # checked with the questions of the run (`invalid_answers`)
MAX_LONG_ANSWER_LENGTH: Final = 4_000

WorkflowBlock = Literal["ask", "search", "read", "write", "approve"]
WorkflowRunStatus = Literal[
    "running",
    "waiting",
    "completed",
    "empty",
    "refused",
    "stopped",
    "expired",
    "failed",
    "interrupted",
]
WorkflowEndedReason = Literal[
    "model_unavailable",
    "agent_error",
    "access_lost",
    "model_not_allowed",
    "member_left",
    "mail_disabled",
    "mail_not_authorized",
    "mail_unreachable",
    "calendar_disabled",
    "calendar_not_authorized",
    "calendar_unreachable",
]
# The limits a result names. The one on attempts is never named (FR-23).
# Where Chercher looks: the bases, or one source of the person who launches (specs 023 and 029).
WorkflowSource = Literal["bases", "mail", "calendar"]
PERSONAL_MODES: Final = ("mail", "calendar")
WorkflowLimit = Literal["documents", "volume", "duration", "cost"]
# The rules of FR-5, in the order of its table: the interface has one message for each.
WorkflowRule = Literal[
    "step_count",
    "ask_first",
    "search_once",
    "read_after_search",
    "approve_before_step",
    "write_last",
    "mail_alone",
    "mail_approval",
    "calendar_alone",  # spec 029
    "calendar_approval",
]
# `code` of the SSE `error` event.
WorkflowErrorCode = Literal[
    "model_unavailable",
    "agent_error",
    "access_lost",
    "model_not_allowed",
    "run_stopped",
    "mail_disabled",
    "mail_not_authorized",
    "mail_unreachable",
    "calendar_disabled",
    "calendar_not_authorized",
    "calendar_unreachable",
    "organization_suspended",  # spec 030
]


def _no_nul(value: str) -> str:
    if "\x00" in value:  # Postgres cannot store it: refused here (422), not a failure later
        raise ValueError("the NUL character is not allowed")
    return value


def _distinct[T](values: list[T]) -> list[T]:
    if len(set(values)) != len(values):
        raise ValueError("the values are distinct")
    return values


# Blanks are removed at both ends BEFORE the length check: a blank text is refused where one is
# required.
Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_NAME_LENGTH),
    AfterValidator(_no_nul),
]
Instructions = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_INSTRUCTIONS_LENGTH),
    AfterValidator(_no_nul),
]
StepIndex = Annotated[int, Field(ge=0, le=MAX_STEPS - 1, strict=True)]


# --- the steps (FR-3) ---


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Question(_Strict):
    text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_LENGTH),
        AfterValidator(_no_nul),
    ]
    kind: Literal["short", "long"]
    required: bool = True


class AskStep(_Strict):
    """Questions put before the launch. Free."""

    block: Literal["ask"]
    name: Name
    questions: list[Question] = Field(min_length=1, max_length=MAX_QUESTIONS)


class SearchStep(_Strict):
    """Documents of the bases of the workflow, by topic or by date. Free: no model. Each mode has
    its settings and ignores those of the other, which stay as they were typed."""

    block: Literal["search"]
    name: Name
    mode: Literal["topic", "recent", "mail", "calendar"]
    # By topic: this text, then the short answers to these questions (their positions).
    text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=MAX_SEARCH_TEXT_LENGTH),
        AfterValidator(_no_nul),
    ] = ""
    question_indexes: Annotated[
        list[Annotated[int, Field(ge=0, strict=True)]],
        Field(max_length=MAX_QUESTIONS),
        AfterValidator(_distinct),
    ] = []
    recent_days: Literal[7, 30, 90] = 30  # since they were added to the base
    period: CalendarPeriod | None = None  # in the calendar (spec 029, FR-3)
    max_documents: int = Field(ge=1, le=MAX_WORKFLOW_DOCUMENTS, strict=True)

    @model_validator(mode="after")
    def _something_to_search(self) -> Self:
        if self.mode == "topic" and not self.text:
            raise ValueError("a search by topic has a text to search")
        if self.mode == "mail" and "recent_days" not in self.model_fields_set:
            raise ValueError("a search in mail requires an explicit period")
        if self.mode == "calendar" and self.period is None:
            raise ValueError("a search in a calendar requires a period")
        return self


class ReadStep(_Strict):
    """Reads each document found; its instructions say what to note. Paid."""

    block: Literal["read"]
    name: Name
    instructions: Instructions


class WriteStep(_Strict):
    """Writes a text with its sources. Paid."""

    block: Literal["write"]
    name: Name
    instructions: Instructions


class ApproveStep(_Strict):
    """Stops the run until the person approves what precedes. Free."""

    block: Literal["approve"]
    name: Name
    message: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=MAX_APPROVAL_MESSAGE_LENGTH),
        AfterValidator(_no_nul),
    ] = ""


WorkflowStep = Annotated[
    AskStep | SearchStep | ReadStep | WriteStep | ApproveStep, Field(discriminator="block")
]


class WorkflowContent(_Strict):
    """What a workflow says, whoever writes it: a person, or a model (spec 021, FR-13). The order
    of the steps is checked apart (`broken_rule`), to name the rule and the step (FR-5)."""

    name: Name
    description: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=MAX_DESCRIPTION_LENGTH),
        AfterValidator(_no_nul),
    ] = ""
    steps: list[WorkflowStep] = Field(max_length=MAX_STEPS_RECEIVED)

    @model_validator(mode="after")
    def _only_short_answers_are_searched(self) -> Self:
        questions = next((s.questions for s in self.steps if isinstance(s, AskStep)), [])
        short = {index for index, question in enumerate(questions) if question.kind == "short"}
        for step in self.steps:
            if isinstance(step, SearchStep) and not short.issuperset(step.question_indexes):
                raise ValueError("only short answers to a question of the workflow are searched")
        return self


class WorkflowInput(WorkflowContent):
    """Body of `POST /workflows` and `PUT /workflows/{workflow_id}`: the whole workflow, with the
    bases and the model that only its owner chooses."""

    default_model_id: ModelId | None = None  # null: the organization's default (FR-13)
    knowledge_base_ids: Annotated[
        list[UUID],
        Field(max_length=MAX_KNOWLEDGE_BASES),
        AfterValidator(_distinct),
    ]

    @model_validator(mode="after")
    def _bases_for_document_search(self) -> Self:
        if not self.knowledge_base_ids and not any(
            isinstance(step, SearchStep) and step.mode in PERSONAL_MODES for step in self.steps
        ):
            raise ValueError("a search on bases requires at least one knowledge base")
        return self


class WorkflowRefusal(BaseModel):
    """`workflow` of a refusal `invalid_workflow` (`ErrorBody`): the rule of FR-5 broken, and the
    step to change (from 0), null when it is the number of steps."""

    rule: WorkflowRule
    step_index: int | None = Field(default=None, ge=0)


def broken_rule(
    steps: list[WorkflowStep], knowledge_base_ids: Sequence[UUID] = ()
) -> WorkflowRefusal | None:
    """The first rule of FR-5 that `steps` break, in the order of its table; None if none."""
    blocks = [step.block for step in steps]
    if not MIN_STEPS <= len(blocks) <= MAX_STEPS:
        return WorkflowRefusal(rule="step_count")

    def at(rule: WorkflowRule, index: int) -> WorkflowRefusal:
        return WorkflowRefusal(rule=rule, step_index=index)

    for index, block in enumerate(blocks):
        if block == "ask" and index > 0:
            return at("ask_first", index)
    search = 1 if blocks[0] == "ask" else 0
    if blocks[search] != "search":
        return at("search_once", search)  # the step that needs documents
    for index, block in enumerate(blocks):
        if block == "search" and index != search:
            return at("search_once", index)
    # Two approvals in a row are refused below: here, nothing but approvals may come between.
    for index, block in enumerate(blocks):
        if block == "read" and any(b != "approve" for b in blocks[search + 1 : index]):
            return at("read_after_search", index)
    last = len(blocks) - 1
    for index, block in enumerate(blocks):
        if block == "approve" and (index == last or blocks[index - 1] not in ("search", "write")):
            return at("approve_before_step", index)
    if blocks[last] != "write":
        return at("write_last", last)
    search_step = steps[search]
    if isinstance(search_step, SearchStep) and search_step.mode in PERSONAL_MODES:
        mail = search_step.mode == "mail"
        if knowledge_base_ids:
            return at("mail_alone" if mail else "calendar_alone", search)
        for index, block in ((search + 1, "approve"), (search + 2, "read")):
            if blocks[index] != block:
                return at("mail_approval" if mail else "calendar_approval", index)
    return None


# --- my workflows ---


class WaitingRun(BaseModel):
    """A run that waits for my approval, until `deadline` (FR-18)."""

    run_id: UUID
    step_index: int = Field(ge=0)
    deadline: datetime


class RunStep(BaseModel):
    """What the list and the screens of a run show of a step: never its instructions."""

    block: WorkflowBlock
    name: str


class MethodStep(BaseModel):
    """What anyone who may launch a method sees of a task: never its instructions (spec 039,
    FR-12)."""

    name: str
    capability: MissionCapability


class MethodUse(BaseModel):
    """The launches of a method by its owner alone (spec 039, FR-15): the number of other people
    stays unknown. `average_cost_usd`: null before any."""

    launches: int = Field(ge=0)
    complete: int = Field(ge=0)
    average_cost_usd: float | None = Field(default=None, ge=0)


class MethodSummary(BaseModel):
    """What the list says of a method besides what it says of a workflow. `use`: for its owner."""

    steps: list[MethodStep]
    use: MethodUse | None


class WorkflowSummary(BaseModel):
    """A workflow I may launch, mine or shared with me (spec 020, FR-5): none of its other texts,
    nor who else has it. The bases I cannot read are counted, never named."""

    id: UUID
    name: str
    description: str
    is_owner: bool
    owner_name: str | None  # null: no owner left (FR-17), whose name is not told
    steps: list[RunStep]
    questions: list[Question]
    readable_knowledge_bases: int = Field(ge=0)
    total_knowledge_bases: int = Field(ge=0)
    # Not "bases": it has none, and reads that source of whoever launches it.
    source: WorkflowSource = "bases"
    waiting_runs: list[WaitingRun]  # mine; the first to expire first
    # For its owner only; null for anyone else, whom it would tell that others were named.
    scope: ConfiguredAgentScope | None
    # Of a method (spec 039), whose `steps` are empty.
    method: MethodSummary | None = None


class WorkflowKnowledgeBase(BaseModel):
    """A plugged base, as the editor shows it. `name` is null when I can no longer read the base: I
    may still unplug it (FR-27)."""

    id: UUID
    name: str | None


class WorkflowDetail(BaseModel):
    """The whole workflow, for its owner only (FR-6). Apart from `WorkflowSummary`, so that a field
    added to one never reaches the readers of the other."""

    id: UUID
    name: str
    description: str
    waiting_runs: list[WaitingRun]  # mine; the first to expire first
    default_model_id: str | None
    knowledge_bases: list[WorkflowKnowledgeBase]
    steps: list[WorkflowStep]
    shared_with_organization: bool
    shares: list[ConfiguredAgentShare]  # by name, in alphabetical order


# --- sharing and administration (spec 020) ---


# Needed to share a method that comes from a confidential base (spec 039, FR-13): its owner read all
# its texts again.
ReadAgain = Annotated[bool, Field(strict=True)]


class WorkflowSharingUpdate(_Strict):
    """Body of `PUT /workflows/{workflow_id}/sharing`: with the whole organization, but for its
    Guests, or not. The shares by name stay as they are (FR-1)."""

    shared_with_organization: bool = Field(strict=True)
    read_again: ReadAgain = False


class WorkflowShareAdd(ConfiguredAgentShareAdd):
    """Body of `POST /workflows/{workflow_id}/shares`."""

    read_again: ReadAgain = False


class WorkflowAdminItem(BaseModel):
    """The administration view of a workflow (FR-14): these facts, nothing else. No
    description, step, instruction, base nor run."""

    id: UUID
    name: str
    owner: UserRef | None  # null: no owner left (FR-17)
    scope: ConfiguredAgentScope
    created_at: datetime
    is_method: bool  # spec 039


# --- launch (FR-9 to FR-13) ---


class ReadableKnowledgeBase(BaseModel):
    id: UUID
    name: str


class LaunchPreview(BaseModel):
    """What the person agrees to. `knowledge_bases`: those they can read, out of
    `total_knowledge_bases`; the others are counted, never named (FR-27). The maximum depends on no
    document. `fingerprint` goes back with the agreement (FR-12)."""

    workflow_id: UUID
    name: str
    steps: list[RunStep]
    questions: list[Question]
    knowledge_bases: list[ReadableKnowledgeBase]
    total_knowledge_bases: int = Field(ge=0)
    mail: MailLaunch | None = None
    calendar: CalendarLaunch | None = None  # spec 029
    max_documents: int = Field(ge=1, le=MAX_WORKFLOW_DOCUMENTS)
    model: ModelRef  # with the provider that will receive the texts
    max_cost_usd: float = Field(ge=0, le=MAX_WORKFLOW_COST_USD)
    reads_without_approval: bool  # FR-10
    drive_notice: DriveNotice | None
    fingerprint: str

    @model_validator(mode="after")
    def _bases_are_counted(self) -> Self:
        if self.mail is not None or self.calendar is not None:
            if self.knowledge_bases or self.total_knowledge_bases or self.reads_without_approval:
                raise ValueError("a personal source has no bases and is approved before reading")
        elif not self.knowledge_bases:
            raise ValueError("a launch on bases has at least one readable base")
        if len(self.knowledge_bases) > self.total_knowledge_bases:
            raise ValueError("no more readable bases than plugged ones")
        return self


class LaunchRequest(_Strict):
    """Body of `POST /workflows/{workflow_id}/runs`: the model and the launch that were shown, and
    one answer per question, in order ("" for none). An answer missing or too long for its question
    is refused by the launch (422 `invalid_answers`)."""

    model_id: ModelId
    fingerprint: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    answers: list[
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, max_length=MAX_LONG_ANSWER_LENGTH),
            AfterValidator(_no_nul),
        ]
    ] = Field(default=[], max_length=MAX_QUESTIONS)


# --- a run ---


class ApprovalDocument(BaseModel):
    document_id: UUID
    name: str
    pages: int = Field(ge=1)  # an estimate


class WorkflowApproval(BaseModel):
    """What waits for the person, read again with their rights of the moment. A document they can no
    longer read is absent, without a word; a text that relies on one is null (FR-28)."""

    kind: Literal["documents", "text", "emails", "events"]
    message: str  # of the step; "" if none
    deadline: datetime
    documents: list[ApprovalDocument]
    emails: list[ApprovalEmail] = []
    events: list[ApprovalEvent] = []  # spec 029
    text: str | None
    citations: list[CitedSource]
    spent_usd: float = Field(ge=0)
    reserved_usd: float = Field(ge=0)  # set aside until the answer, or the deadline (FR-19)
    may_stop_early: bool  # the budget may not be enough to read everything
    blocks: AnswerCharts = []  # spec 027 (FR-1): made again each time

    @model_validator(mode="after")
    def _a_list_or_a_text(self) -> Self:
        if self.kind != "text" and self.text is not None:
            raise ValueError("a list has no text")
        if self.kind != "documents" and self.documents:
            raise ValueError("documents belong only to a document list")
        if self.kind != "emails" and self.emails:
            raise ValueError("emails belong only to an email list")
        if self.kind != "events" and self.events:
            raise ValueError("events belong only to a list of events")
        if self.text is None and (self.citations or self.blocks):
            raise ValueError("the sources and the blocks go with the text")
        return self


class WorkflowRun(BaseModel):
    """`GET /workflow-runs/{run_id}`, and the data of the SSE `approval` event."""

    run_id: UUID
    workflow_id: UUID
    status: WorkflowRunStatus
    ended_reason: WorkflowEndedReason | None
    steps: list[RunStep]
    step_index: int = Field(ge=0)
    model: ModelRef
    approval: WorkflowApproval | None

    @model_validator(mode="after")
    def _approval_only_while_waiting(self) -> Self:
        if (self.status == "waiting") != (self.approval is not None):
            raise ValueError("approval is given for the status 'waiting', and only for it")
        return self


class ApprovalRequest(_Strict):
    """Body of `POST /workflow-runs/{run_id}/approve`: the step that was shown and, for a list, the
    documents kept, all of the list (422 `documents_not_in_list`). It serves once (FR-17)."""

    step_index: StepIndex
    document_ids: (
        Annotated[
            list[UUID],
            Field(min_length=1, max_length=MAX_WORKFLOW_DOCUMENTS),
            AfterValidator(_distinct),
        ]
        | None
    ) = None


# --- SSE events of a run (docs/architecture.md) ---


class WorkflowRunStarted(BaseModel):
    """The data of `metadata`, first event of a launch and of an approval."""

    run_id: UUID
    steps: list[RunStep]
    model: ModelRef


class WorkflowProgress(BaseModel):
    """The data of `step`, sent when a step begins (FR-15), then for each document read. An
    approval has its own event."""

    step_index: int = Field(ge=0)
    block: Literal["search", "read", "write"]
    documents_read: int | None = Field(default=None, ge=0)
    documents_total: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _counted_while_reading(self) -> Self:
        read, total = self.documents_read, self.documents_total
        if self.block != "read":
            if read is not None or total is not None:
                raise ValueError("only the block 'read' counts documents")
        elif read is None or total is None or read > total:
            raise ValueError("the block 'read' counts the documents read out of the total")
        return self


class WorkflowReading(BaseModel):
    """How a document was read, never why (FR-29)."""

    document_id: UUID
    name: str  # "": an email or an event that Google no longer gives
    reading: DocumentReading


class WorkflowFinal(BaseModel):
    """The data of `final`: the verified result, the last finished text after a failure
    (`failed_step`, FR-24), or `no_documents` when nothing was found (FR-25). It is not kept."""

    text: str
    outcome: RagOutcome
    citations: list[CitedSource]
    source: WorkflowSource = "bases"
    email_sources: list[EmailSource] = []
    event_sources: list[EventSource] = []  # spec 029
    readings: list[WorkflowReading]
    limits: list[WorkflowLimit]
    incomplete: bool
    truncated: bool  # the text itself was cut
    failed_step: int | None = Field(ge=0)
    cost_usd: float = Field(ge=0)  # of the whole run
    blocks: AnswerCharts = []  # spec 027 (FR-1)
    # Spec 022 (plan P1): Forge's seal of this result, for this run, person and organization; null
    # when sending to Google is unavailable on this installation. Never logged.
    seal: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def _a_partial_result_says_so(self) -> Self:
        if self.source != "bases" and self.citations:
            raise ValueError("a personal source has no knowledge base citations")
        if self.source != "mail" and self.email_sources:
            raise ValueError("email sources belong only to mail results")
        if self.source != "calendar" and self.event_sources:
            raise ValueError("event sources belong only to calendar results")
        if (self.limits or self.failed_step is not None) and not self.incomplete:
            raise ValueError("a limit or a failure makes the result incomplete")
        return self


class WorkflowError(BaseModel):
    """The data of `error`: the run is over, without any result. `step_index`: the step at work."""

    code: WorkflowErrorCode
    message: str
    step_index: int | None = Field(default=None, ge=0)
