"""The automatic choice of the mode and of the model: API contract (spec 038, plan P3).

POST /api/choices  -> body `ChoiceRequest`, answer `ChoiceView` (`agents:use`)

Nothing is started: the interface then sends the request to the agent of the mode, as if the person
had chosen it. Nothing here explains with a text: closed words, that the interface says.
"""

from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.forge import ForgeAction
from app.schemas.models import ModelId, ModelRef

MAX_CHOICE_MESSAGE: Final = 100_000  # of the assistant; the other agents have their own maximum

Mode = Literal["direct", "question", "analysis", "mission"]
# Why this mode: the line of the rule that applied.
ChoiceRule = Literal[
    "person",  # chosen by the person: nothing was asked of a model
    "no_document",
    "one_answer",
    "several_documents",
    "several_steps",
    "regular",  # to do again at regular dates (spec 063)
    "unclear",
    "mission_not_offered",  # several steps, and no Mission here
    "mission_waiting",  # the message goes on with the Mission that waits (spec 040)
    "fallback",  # no fact, or facts that contradict each other
]
ChosenBy = Literal["automatic", "person"]


class ChoiceRequest(BaseModel):
    """`mode`, `model_id`: what the person chose themselves; omitted, chosen for them. `forge`: the
    message goes to a discussion with « Forge » (spec 040), `thread_id` once it exists; without
    `knowledge_base_ids`, those of the discussion."""

    model_config = ConfigDict(extra="forbid")

    message: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CHOICE_MESSAGE),
    ]
    knowledge_base_ids: list[UUID] | None = None
    forge: bool = False
    thread_id: UUID | None = None
    mode: Mode | None = None
    model_id: ModelId | None = None

    @model_validator(mode="after")
    def _of_a_discussion(self) -> Self:
        if self.thread_id is not None and not self.forge:
            raise ValueError("only a discussion with Forge is given")
        return self


class ChoiceView(BaseModel):
    """`agent`: the one that carries this mode out. `max_cost_usd`: null for a model of the
    platform, which costs nothing. `cost_of`: what it is the maximum of, « call » when the number
    of calls is not known in advance. `suggested`: a mode that goes further, for an unclear request.
    `needs_bases`: the person has to choose some first. `action`: what they may open instead (spec
    040); the mode is then the one that answers if they would rather have an answer."""

    mode: Mode
    agent: str
    rule: ChoiceRule
    mode_by: ChosenBy
    model: ModelRef
    model_by: ChosenBy
    max_cost_usd: float | None = Field(ge=0)
    cost_of: Literal["answer", "call", "preparation"]
    suggested: Mode | None
    needs_bases: bool
    action: ForgeAction | None = None
