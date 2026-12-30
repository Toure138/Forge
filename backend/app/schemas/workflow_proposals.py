"""Workflow proposals: API contract (spec 021, plan « Contrat API »).

GET  /api/workflow-proposals/options -> `ProposalOptions` (`workflows:use`)
POST /api/workflow-proposals         -> body `ProposalRequest`, SSE stream (`workflows:use`): the
                                        `final` event carries a `ProposalFinal`

A person describes a need, a model answers with one of three outcomes. A proposal is the content of
a workflow, under the rules of any workflow (`WorkflowContent`, `broken_rule`), with explanations.
It names neither base nor model, and is nothing until the person saves it.

The need is written by a person, every other text by a model: all untrusted, shown as text. None of
them is stored nor logged (FR-27, FR-28).
"""

from itertools import pairwise
from typing import Annotated, Final, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.schemas.models import ModelId, ModelRef
from app.schemas.workflows import PERSONAL_MODES, SearchStep, WorkflowContent, broken_rule

MAX_NEED_LENGTH: Final = 4_000
MAX_SENTENCE_LENGTH: Final = 300
MAX_SENTENCES: Final = 5
MAX_PRECISIONS: Final = 3

# `code` of the SSE `error` event.
ProposalErrorCode = Literal[
    "proposal_rejected",
    "model_unavailable",
    "agent_error",
    "access_lost",
    "model_not_allowed",
    "organization_suspended",  # spec 030
]


def _no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("the NUL character is not allowed")
    return value


Sentence = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_SENTENCE_LENGTH),
    AfterValidator(_no_nul),
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- before (FR-3, FR-4) ---


class ProposalModel(BaseModel):
    """A model that can write a proposal, and the most one request can cost with it: two calls
    (FR-15), whatever the need."""

    model: ModelRef  # with the provider that will receive the need
    max_cost_usd: float = Field(ge=0, allow_inf_nan=False)


class ProposalOptions(BaseModel):
    models: list[ProposalModel]
    default_model_id: str | None  # the organization's default if usable here, else null

    @model_validator(mode="after")
    def _default_is_offered(self) -> Self:
        offered = {offer.model.id for offer in self.models}
        if self.default_model_id is not None and self.default_model_id not in offered:
            raise ValueError("the default model is one of those offered")
        return self


class ProposalRequest(_Strict):
    """Body of `POST /workflow-proposals`: the need, with the model and the maximum that were
    shown. A maximum that went up since is refused (409 `proposal_cost_changed`)."""

    need: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_NEED_LENGTH),
        AfterValidator(_no_nul),
    ]
    model_id: ModelId
    max_cost_usd: float = Field(ge=0, allow_inf_nan=False)


# --- the answer: one of three outcomes (FR-10) ---


class Proposal(WorkflowContent):
    """What the editor opens with (FR-5, FR-6). `why` has one sentence per step, null for the
    « Faire valider » that Forge added before « Lire » (FR-16)."""

    outcome: Literal["proposal"]
    why: list[Sentence | None]
    suited_base: Sentence  # the kind of base, never the name of one
    to_check: list[Sentence] = Field(default=[], max_length=MAX_SENTENCES)
    not_done: list[Sentence] = Field(default=[], max_length=MAX_SENTENCES)

    @model_validator(mode="after")
    def _steps_can_follow_each_other(self) -> Self:
        if any(isinstance(step, SearchStep) and step.mode in PERSONAL_MODES for step in self.steps):
            raise ValueError("a proposal cannot search a personal source")
        if refusal := broken_rule(self.steps):
            raise ValueError(f"rule broken: {refusal.rule}")
        return self

    @model_validator(mode="after")
    def _each_step_is_explained(self) -> Self:
        if len(self.why) != len(self.steps):
            raise ValueError("one reason per step")
        blocks = [step.block for step in self.steps]
        added = {i for i, pair in enumerate(pairwise(blocks)) if pair == ("approve", "read")}
        if any(why is None and index not in added for index, why in enumerate(self.why)):
            raise ValueError("only a step added by Forge has no reason")
        return self


class Precisions(_Strict):
    """The need is too vague to choose steps: what to add to it."""

    outcome: Literal["precisions"]
    precisions: list[Sentence] = Field(min_length=1, max_length=MAX_PRECISIONS)


class Impossible(_Strict):
    outcome: Literal["impossible"]
    reason: Sentence


ProposalFinal = Annotated[Proposal | Precisions | Impossible, Field(discriminator="outcome")]
