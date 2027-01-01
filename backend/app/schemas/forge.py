"""A discussion with « Forge »: API contract (spec 040, plans P4 and P5).

GET  /api/forge          -> `ForgeStart` (`agents:use`)
POST /api/forge/answers  -> body `AnswersRequest`, answer `PrefilledAnswers`: the answers to the
                            questions of a workflow that are already in a request
POST /api/forge/actions  -> body `OpenedAction`, answer `ActionKept`: the person opened the screen
                            of an action; nothing is launched nor saved by it

What an action finds (`ForgeAction`) comes with the choice of the mode (`schemas/choices.py`). The
names are written by people: untrusted, shown as text.
"""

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

from app.schemas.agents import NamedBase

MAX_CANDIDATES: Final = 3
MAX_ACTION_REQUEST: Final = 100_000

# Mirrored by `agents/capabilities/actions.py`, which gives each one its permission.
ActionKind = Literal["launch", "ask_agent", "make_workflow", "make_agent", "find", "open_screen"]
Screen = Literal[
    "history",
    "agents",
    "knowledge_bases",
    "drive",
    "browsers",
    "spending",
    "members",
    "tool_servers",
    "data_sources",
    "audit",
    "models",
    "organization",
    "regular_tasks",  # spec 063
]
FoundKind = Literal["workflow", "method", "agent", "document", "conversation"]


class ForgeStart(BaseModel):
    """What a new discussion starts with: the standard bases of the last one that the person can
    still read. A confidential base is never there: it is only added by hand (FR-6)."""

    knowledge_bases: list[NamedBase]


class Candidate(BaseModel):
    """Something of the person's, or shared with them, found by the words of their request.
    `detail`: its description, or the name of the base of a document. `accepted`: an agent that they
    already asked in this discussion."""

    kind: FoundKind
    id: UUID
    name: str
    detail: str
    knowledge_base_id: UUID | None = None  # of a document
    accepted: bool = False


class ForgeAction(BaseModel):
    """What the person may open instead of getting an answer. `allowed`: whether they may, by the
    rule of the screen itself. `candidates`: none when nothing was found; nothing says that there
    are others."""

    kind: ActionKind
    allowed: bool
    screen: Screen | None = None
    candidates: list[Candidate] = Field(default=[], max_length=MAX_CANDIDATES)


def _no_nul(value: str) -> str:
    if "\x00" in value:  # Postgres cannot store it: refused here (422), not a failure later
        raise ValueError("the NUL character is not allowed")
    return value


Request = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_ACTION_REQUEST),
    AfterValidator(_no_nul),
]


class AnswersRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_id: UUID
    message: Request
    thread_id: UUID | None = None


class PrefilledAnswers(BaseModel):
    """One for each question, in their order; null: not in the request. The person reads them again
    before the launch."""

    answers: list[str | None]


class OpenedAction(BaseModel):
    """`target_id`: of the candidate opened (`target`). An agent that is asked has no action: its
    answer says it."""

    model_config = ConfigDict(extra="forbid")

    message: Request
    kind: Literal["launch", "make_workflow", "make_agent", "find", "open_screen"]
    screen: Screen | None = None
    target: FoundKind | None = None
    target_id: UUID | None = None
    thread_id: UUID | None = None
    knowledge_base_ids: list[UUID] | None = None

    @model_validator(mode="after")
    def _says_what_is_opened(self) -> Self:
        targets: tuple[FoundKind | None, ...] = (None,)
        if self.kind == "launch":
            targets = ("workflow", "method")
        elif self.kind == "find":
            targets = ("workflow", "method", "agent", "document", "conversation")
        if (self.screen is not None) != (self.kind == "open_screen"):
            raise ValueError("a screen is named to be opened, and only then")
        if self.target not in targets or (self.target is None) != (self.target_id is None):
            raise ValueError("not what this action opens")
        return self


class ActionKept(BaseModel):
    """The discussion that holds the request."""

    thread_id: UUID
