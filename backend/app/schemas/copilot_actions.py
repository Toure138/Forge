"""The copilot acts on the page: API contract (spec 043, plan « Contrat API »; ADR-0036).

The elements and the page are untrusted, written by someone else; nothing of them is kept. An
element comes without what is already typed in it. A proposal only has numbers, closed kinds and
values: never an address to open, a selector nor a code. The extension checks it again, and alone
decides of what is forbidden and of what engages.
"""

from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import Field, StrictBool, StringConstraints, model_validator

from app.schemas.copilot import MAX_COPILOT_BASES, ClosedModel, PageInput
from app.schemas.models import ModelId, ModelRef

MAX_ELEMENTS: Final = 150
MAX_ACTIONS: Final = 10
MAX_OPTIONS: Final = 50
MAX_OPTIONS_LENGTH: Final = 20_000  # of all the elements
MAX_VALUE: Final = 200
MAX_LONG_VALUE: Final = 5_000

ElementKind = Literal["text", "long_text", "number", "date", "choice", "check", "button"]
ActionKind = Literal["fill", "choose", "check", "uncheck", "click", "scroll"]
# Where a value comes from: the request, the page, a document of a base, or written by the model.
Origin = Literal["person", "page", "document", "written"]
ElementNumber = Annotated[int, Field(ge=1, le=MAX_ELEMENTS, strict=True)]
Option = Annotated[str, StringConstraints(max_length=100)]


class PageElement(ClosedModel):
    n: ElementNumber
    kind: ElementKind
    label: str = Field(max_length=200)
    options: Annotated[list[Option], Field(max_length=MAX_OPTIONS, default_factory=list)]
    filled: StrictBool = False  # or checked
    blocked: StrictBool = False  # by a rule of the extension: only the person may use it


class CopilotActionsRequest(ClosedModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000)
    ]
    page: PageInput
    elements: Annotated[list[PageElement], Field(min_length=1, max_length=MAX_ELEMENTS)]
    knowledge_base_ids: Annotated[
        list[UUID], Field(max_length=MAX_COPILOT_BASES, default_factory=list)
    ]
    model_id: ModelId | None = None

    @model_validator(mode="after")
    def _once(self) -> Self:
        if len({element.n for element in self.elements}) != len(self.elements):
            raise ValueError("an element is there twice")
        if len(set(self.knowledge_base_ids)) != len(self.knowledge_base_ids):
            raise ValueError("a knowledge base is named twice")
        size = sum(len(option) for element in self.elements for option in element.options)
        if size > MAX_OPTIONS_LENGTH:
            raise ValueError("too many options")
        return self


class ActionSource(ClosedModel):
    """The passage that a value comes from, sent once and never kept."""

    document_name: str  # untrusted
    text: str  # untrusted


class ProposedAction(ClosedModel):
    element: ElementNumber
    kind: ActionKind
    value: str = Field(default="", max_length=MAX_LONG_VALUE)  # untrusted
    origin: Origin | None  # None: a click or a scroll, that write nothing
    source: ActionSource | None = None
    flagged: StrictBool = False  # to look at: no visible link with what was asked (FR-16)


class CopilotActionsProposal(ClosedModel):
    actions: Annotated[list[ProposedAction], Field(max_length=MAX_ACTIONS)]
    # What was asked of an element that only the person may use.
    by_hand: list[ElementNumber]
    model: ModelRef


Count = Annotated[int, Field(ge=0, le=MAX_ACTIONS, strict=True)]
ActedEnding = Literal["done", "stopped", "changed", "declined"]


class CopilotActed(ClosedModel):
    """What was done, in numbers: neither a page, a value nor a site (FR-20, FR-21)."""

    filled: Count
    chosen: Count
    checked: Count
    clicked: Count
    confirmed: Count  # clicks that engage, each after its own agreement
    refused: Count
    uncertain: Count
    undone: StrictBool = False
    ending: ActedEnding
    model_id: ModelId  # of the proposal

    @model_validator(mode="after")
    def _possible(self) -> Self:
        if self.confirmed > self.clicked + self.uncertain:
            raise ValueError("more agreements than clicks")
        if self.filled + self.chosen + self.checked + self.clicked > MAX_ACTIONS:
            raise ValueError("more actions than a proposal has")
        return self
