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

from collections.abc import Iterable
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.configured_agents import ConfiguredAgentShare
from app.schemas.missions import (
    MAX_INSTRUCTIONS,
    MAX_ITEMS,
    MAX_SENTENCES,
    MAX_TASK_NAME,
    MAX_TASKS,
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
from app.schemas.workflows import (
    MAX_DESCRIPTION_LENGTH,
    MAX_KNOWLEDGE_BASES,
    MAX_NAME_LENGTH,
    MAX_QUESTION_LENGTH,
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
    "tasks_changed",  # not as many as in its plan, or bases for a task that searches nothing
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
    name: Annotated[Text, Field(max_length=MAX_TASK_NAME)]
    instructions: Annotated[Text, Field(max_length=MAX_INSTRUCTIONS)]
    expected: Sentence
    knowledge_base_ids: Annotated[tuple[UUID, ...], Field(max_length=MAX_KNOWLEDGE_BASES)] = ()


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


class MethodStep(BaseModel):
    """What anyone who may launch it sees of a task: never its instructions (FR-12)."""

    name: str
    capability: MissionCapability


class MethodBase(BaseModel):
    """`name`: null when the owner cannot read it any more."""

    id: UUID
    name: str | None


class MethodTaskView(BaseModel):
    name: str
    capability: MissionCapability
    instructions: str
    expected: str
    after: list[int]
    knowledge_bases: list[MethodBase]
    max_documents: int | None
    recent_days: RecentDays | None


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


class MethodUse(BaseModel):
    """The launches of its owner alone (FR-15): the number of other people stays unknown.
    `average_cost_usd`: null before any."""

    launches: int = Field(ge=0)
    complete: int = Field(ge=0)
    average_cost_usd: float | None = Field(default=None, ge=0)


class MethodDetail(_WholeMethod):
    """The whole method, for its owner only."""

    id: UUID
    name: str
    description: str
    variables: list[Variable]
    confidential: bool
    shared_with_organization: bool
    shares: list[ConfiguredAgentShare]


class MethodSummary(BaseModel):
    """What the list says of a method besides what it says of a workflow. `use`: for its owner."""

    steps: list[MethodStep]
    use: MethodUse | None


# --- launch ---


class MethodQuestion(BaseModel):
    text: str
    kind: VariableKind


class MethodLaunch(BaseModel):
    """What stands before a launch. It is possible only with all the bases of the plan
    (`knowledge_bases`: those that the person can read, out of `total_knowledge_bases`; the others
    are counted, never named) and without `missing_capabilities` (FR-10)."""

    id: UUID
    name: str
    description: str
    steps: list[MethodStep]
    questions: list[MethodQuestion]
    knowledge_bases: list[MissionBase]
    total_knowledge_bases: int = Field(ge=0)
    missing_capabilities: list[MissionCapability]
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


def texts_of(plan: MissionPlan) -> Iterable[str]:
    """Everything that a person or a model wrote in it."""
    yield plan.understanding.goal
    yield plan.understanding.deliverable
    yield from plan.understanding.constraints
    for task in plan.tasks:
        yield task.name
        yield task.instructions
        yield task.expected
    yield from (item.text for item in plan.expected_items)
