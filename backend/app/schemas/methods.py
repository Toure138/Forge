"""Methods (spec 039): a Mission that worked, kept as a frozen plan with questions in it.

GET  /api/methods/draft?mission_id=…  -> what a Mission of mine would give, private details removed
POST /api/methods/variables           -> 0 to 5 variables proposed by a model; nothing is kept
POST /api/methods                     -> create one from a Mission, once all its texts were read
GET, PUT /api/methods/{workflow_id}   -> the whole method, for its owner
GET, POST /api/methods/{workflow_id}/launch -> its questions; the answers give a Mission to approve

A method is a row of `workflows`: it is listed, shared, administered and deleted there
(`schemas/workflows.py`). No body has a field for a capability, a link between tasks nor a number of
documents: those are of the Mission, and an unknown field is refused (FR-6). A variable is written
`{{its name}}` in the texts. Every text is untrusted, shown as text.
"""

import json
from collections.abc import Callable, Iterable
from typing import Annotated, Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.calendar import CalendarPeriod
from app.schemas.configured_agents import ConfiguredAgentShare
from app.schemas.missions import (
    MAX_CALLS_LENGTH,
    MAX_INSTRUCTIONS,
    MAX_ITEMS,
    MAX_SENTENCE,
    MAX_SENTENCES,
    MAX_TASK_NAME,
    MAX_TASKS,
    MAX_TOOL_CALLS,
    MIN_TASKS,
    ExpectedItem,
    MissionBase,
    MissionCapability,
    MissionPlan,
    MissionProblem,
    RecentDays,
    Sentence,
)
from app.schemas.models import ModelId, ModelRef, UsableModels
from app.schemas.tool_servers import ToolKind
from app.schemas.workflows import (
    MAX_DESCRIPTION_LENGTH,
    MAX_KNOWLEDGE_BASES,
    MAX_NAME_LENGTH,
    MAX_QUESTION_LENGTH,
    MethodStep,
)

MAX_VARIABLES: Final = 5
MAX_VARIABLE_NAME: Final = 30
MAX_ANSWER: Final = 200  # one line
MAX_ADDRESSES_ANSWER: Final = 2_000  # one or several addresses

VariableKind = Literal["text", "addresses"]
# What is wrong with a method: the interface has one message for each.
MethodRule = Literal[
    "duplicate_variable",
    "unknown_variable",  # used in a text, without a question
    "unused_variable",
    "address_in_text",
    # Not as many as in its plan, bases for a task that searches nothing, words for one that looks
    # for none, or a call that has not the arguments of its plan.
    "tasks_changed",
    "too_many_bases",
    "wrong_plan",  # see `problems`
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


VariableName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_VARIABLE_NAME,
        pattern=r"^[^\W_]+(?:[ '\u2019-][^\W_]+)*$",
    ),
]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Variable(_Strict):
    """What changes from one launch to the next. `addresses`: the pages that a task « Lire une
    page » reads, decided by its plan and not by its owner."""

    name: VariableName
    question: Annotated[Text, Field(max_length=MAX_QUESTION_LENGTH)]
    kind: VariableKind = "text"


class Method(_Strict):
    """`workflows.method`. `confidential`: the Mission that it comes from could read a confidential
    base (FR-13)."""

    plan: MissionPlan
    variables: Annotated[tuple[Variable, ...], Field(max_length=MAX_VARIABLES)] = ()
    confidential: bool


# --- what its owner writes ---


class TaskTexts(_Strict):
    """`words`: of a task on the mail or on the calendar, empty for everything; `calls`: those that
    its plan makes to an external tool, JSON objects whose texts alone may change (spec 044)."""

    name: Annotated[Text, Field(max_length=MAX_TASK_NAME)]
    instructions: Annotated[Text, Field(max_length=MAX_INSTRUCTIONS)]
    expected: Sentence
    knowledge_base_ids: Annotated[tuple[UUID, ...], Field(max_length=MAX_KNOWLEDGE_BASES)] = ()
    words: Annotated[str | None, StringConstraints(max_length=MAX_SENTENCE)] = None
    calls: Annotated[
        tuple[Annotated[str, StringConstraints(max_length=MAX_CALLS_LENGTH)], ...],
        Field(max_length=MAX_TOOL_CALLS),
    ] = ()


class VariableTexts(_Strict):
    name: VariableName
    question: Annotated[Text, Field(max_length=MAX_QUESTION_LENGTH)]


class MethodTexts(_Strict):
    """Body of `PUT /methods/{workflow_id}`: all that may change, the tasks in their order."""

    name: Annotated[Text, Field(max_length=MAX_NAME_LENGTH)]
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=MAX_DESCRIPTION_LENGTH)
    ] = ""
    goal: Sentence
    deliverable: Sentence
    constraints: Annotated[tuple[Sentence, ...], Field(max_length=MAX_SENTENCES)] = ()
    tasks: Annotated[tuple[TaskTexts, ...], Field(min_length=MIN_TASKS, max_length=MAX_TASKS)]
    expected_items: Annotated[tuple[ExpectedItem, ...], Field(min_length=1, max_length=MAX_ITEMS)]
    variables: Annotated[tuple[VariableTexts, ...], Field(max_length=MAX_VARIABLES)] = ()


class MethodCreate(MethodTexts):
    """Body of `POST /methods`. `confirmed`: the person read all these texts (FR-4)."""

    mission_id: UUID
    confirmed: Literal[True]


class MethodRefusal(BaseModel):
    """`method` of a refusal `invalid_method` (`ErrorBody`)."""

    rule: MethodRule
    problems: list[MissionProblem] = []


# --- what is shown ---


class MethodBase(BaseModel):
    """`name`: null when the owner cannot read it any more."""

    id: UUID
    name: str | None


class MethodTool(BaseModel):
    """The external tool that a task calls; `calls`: the arguments of each call, a JSON object.
    Empty: they are written while the Mission runs."""

    server: str  # untrusted, like all that follows
    host: str
    name: str
    kind: ToolKind
    calls: list[str]


class MethodTaskView(BaseModel):
    name: str
    capability: MissionCapability
    instructions: str
    expected: str
    after: list[int]
    knowledge_bases: list[MethodBase]
    max_documents: int | None
    recent_days: RecentDays | None
    words: str | None = None
    period: CalendarPeriod | None = None
    tool: MethodTool | None = None


class _WholeMethod(BaseModel):
    goal: str
    deliverable: str
    constraints: list[str]
    tasks: list[MethodTaskView]
    expected_items: list[ExpectedItem]


class DraftVariable(BaseModel):
    """`question`: empty, to be written, for the addresses of the Mission."""

    name: str
    question: str
    kind: VariableKind


class VariablesCost(BaseModel):
    """What asks a model for the variables, and the most that it can cost."""

    model: ModelRef
    max_cost_usd: float = Field(ge=0)


class MethodDraft(_WholeMethod):
    """`removed`: how many private details were recognized, each now `[…]` in the texts. `help`:
    null when the model of the Mission may not be asked."""

    variables: list[DraftVariable]
    removed: int = Field(ge=0)
    help: VariablesCost | None


class VariablesRequest(_Strict):
    mission_id: UUID


class ProposedVariable(BaseModel):
    """`value`: what it takes the place of in the texts of the draft, word for word."""

    value: str
    name: str
    question: str


class ProposedVariables(BaseModel):
    variables: list[ProposedVariable]


class MethodDetail(_WholeMethod):
    """The whole method, for its owner only."""

    id: UUID
    name: str
    description: str
    variables: list[Variable]
    confidential: bool
    shared_with_organization: bool
    shares: list[ConfiguredAgentShare]


# --- launch ---


class MethodQuestion(BaseModel):
    text: str
    kind: VariableKind


class MethodLaunch(BaseModel):
    """What stands before a launch. It is possible only with all the bases of the plan
    (`knowledge_bases`: those that the person can read, out of `total_knowledge_bases`; the others
    are counted, never named) and without `missing_capabilities` (FR-10; `emails`: the
    plan prepares some, and this person may not send any, spec 041)."""

    id: UUID
    name: str
    description: str
    steps: list[MethodStep]
    questions: list[MethodQuestion]
    knowledge_bases: list[MissionBase]
    total_knowledge_bases: int = Field(ge=0)
    missing_capabilities: list[MissionCapability | Literal["emails"]]
    models: UsableModels


class MethodLaunchRequest(_Strict):
    """One answer per question, in their order. `model_id`: null for the organization's."""

    answers: Annotated[
        tuple[Annotated[str, StringConstraints(max_length=MAX_ADDRESSES_ANSWER)], ...],
        Field(max_length=MAX_VARIABLES),
    ] = ()
    model_id: ModelId | None = None


class MethodLaunched(BaseModel):
    """The Mission waits for the approval of its plan, in a new conversation."""

    conversation_id: UUID
    mission_id: UUID


def on_texts(value: Any, change: Callable[[str], str]) -> Any:
    """A value of JSON, `change` applied to each of its texts; the names stay as they are."""
    if isinstance(value, str):
        return change(value)
    if isinstance(value, list):
        return [on_texts(one, change) for one in value]
    if isinstance(value, dict):
        return {name: on_texts(one, change) for name, one in value.items()}
    return value


def texts_of_calls(plan: MissionPlan) -> list[str]:
    """Every text of the arguments that the plan gives to external tools."""
    found: list[str] = []

    def seen(text: str) -> str:
        found.append(text)
        return text

    for task in plan.tasks:
        for call in () if task.tool is None else task.tool.calls:
            on_texts(json.loads(call), seen)
    return found


def texts_of(plan: MissionPlan) -> Iterable[str]:
    """Everything that a person or a model wrote in it, but the calls (`texts_of_calls`)."""
    yield plan.understanding.goal
    yield plan.understanding.deliverable
    yield from plan.understanding.constraints
    for task in plan.tasks:
        yield task.name
        yield task.instructions
        yield task.expected
        if task.words:
            yield task.words
    yield from (item.text for item in plan.expected_items)
