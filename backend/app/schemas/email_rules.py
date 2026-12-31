"""Emails that leave by a rule that their person approved in advance (spec 045, ADR-0035).

A rule belongs to one person and to one method of theirs. It fixes the whole text, the calculation
that gives the recipients, how many, how often and until when. No model writes nor chooses anything
of what leaves by it. Every text, name and address is untrusted, shown as text.
"""

from datetime import datetime
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.emails import BatchProblem, SuspendedReason

MAX_RULE_SENDING: Final = 30  # also of a day (FR-2)
MAX_RULE_DAYS: Final = 90
MAX_RULE_SUBJECT: Final = 200
MAX_RULE_TEXT: Final = 5_000
MAX_PLACES: Final = 20

# What may fill a place of the text, and nothing else (FR-2).
PlaceKind = Literal["name", "date", "number", "reference"]
EveryDays = Literal[7, 14, 30]
EmailRuleStatus = Literal["active", "suspended", "ended"]
EndedReason = Literal[
    "person", "administrator", "date", "replaced", "left", "guest", "authorization"
]
# Why a rule cannot be made of the emails on the screen.
RuleProblem = (
    BatchProblem
    | Literal[
        "kinds",  # not one kind for each place of the text
        "nothing",  # none of the emails would leave
        "over_limit",
    ]
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RulePlace(_Strict):
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    kind: PlaceKind


class RuleTerms(_Strict):
    """What the person writes and chooses, from the emails that wait on their screen (`mission_id`,
    `version`)."""

    mission_id: UUID
    version: int = Field(ge=1, strict=True)
    subject: Annotated[str, StringConstraints(max_length=MAX_RULE_SUBJECT)]
    text: Annotated[str, StringConstraints(max_length=MAX_RULE_TEXT)]
    places: Annotated[list[RulePlace], Field(max_length=MAX_PLACES)]
    per_sending: int = Field(ge=1, le=MAX_RULE_SENDING, strict=True)
    per_day: int = Field(ge=1, le=MAX_RULE_SENDING, strict=True)
    every_days: EveryDays
    days: int = Field(ge=1, le=MAX_RULE_DAYS, strict=True)


class ActivateRule(RuleTerms):
    """`digest`: of the trial that is on the screen."""

    digest: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class RuleSource(BaseModel):
    """`knowledge_base`: null when the person cannot read it any more."""

    name: str
    knowledge_base: str | None


class RuleDraft(BaseModel):
    """GET /api/email-rules/draft: what a rule would start from. `columns`: what a place may be;
    `steps`: the calculation that gives the recipients, in sentences; `recipients`: the list that
    the person wrote, without a table. `most`: emails at once that this organization allows."""

    method: str
    subject: str
    text: str
    places: list[RulePlace]
    columns: list[str]
    recipients: list[str]
    sources: list[RuleSource]
    steps: list[str]
    most: int
    replaces: bool  # a rule of this method is active


class RuleEmail(BaseModel):
    to: str
    subject: str
    text: str


class RuleTrial(BaseModel):
    """POST /api/email-rules/trial: what the rule would have sent today. Nothing leaves. `waiting`:
    those that would wait for a click; `soon`: how many were written to too recently; `set_aside`:
    the rows that give no email."""

    emails: list[RuleEmail]
    waiting: list[RuleEmail]
    soon: int
    set_aside: int
    digest: str


class EmailRule(BaseModel):
    """A rule, for its person. `left`: how many emails may still leave by it today. What it says is
    gone once it is over."""

    id: UUID
    method_id: UUID
    method: str
    status: EmailRuleStatus
    reason: SuspendedReason | EndedReason | None
    per_sending: int
    per_day: int
    every_days: EveryDays
    created_at: datetime
    ends_at: datetime
    ended_at: datetime | None
    sent_total: int
    last_sent_at: datetime | None
    left: int
    subject: str | None = None
    text: str | None = None
    recipients: list[str] = []
    sources: list[RuleSource] = []
    steps: list[str] = []


class EmailRules(BaseModel):
    """GET /api/email-rules. `allowed`: the organization lets rules send."""

    allowed: bool
    rules: list[EmailRule]


class MailRulesSetting(_Strict):
    allowed: bool = Field(strict=True)


class OrganizationRule(BaseModel):
    """A rule, for an administrator: neither its text, its method nor an address (FR-12)."""

    id: UUID
    author: str
    status: EmailRuleStatus
    reason: SuspendedReason | EndedReason | None
    created_at: datetime
    ends_at: datetime
    ended_at: datetime | None
    sent_total: int
    last_sent_at: datetime | None


class OrganizationRules(BaseModel):
    """GET /api/organization/mail-rules, and the answer of each change."""

    allowed: bool
    rules: list[OrganizationRule]
