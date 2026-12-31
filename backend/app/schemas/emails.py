"""Sending emails from one's own Gmail (spec 041, ADR-0034): the authorization and what an
organization allows. An address, a subject and a text are untrusted data."""

from datetime import datetime
from typing import Annotated, Final, Literal, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.schemas.mail import MailConnection

# `domain`: to the addresses of the domain of the organization only (FR-18).
MailSendingMode = Literal["off", "domain", "any"]
# What Forge itself refuses to exceed (FR-15): an organization can only go down.
MAX_BATCH: Final = 30
MAX_PERSON_DAY: Final = 50
MAX_ORGANIZATION_DAY: Final = 200

# Spec 045: why a rule stopped by itself, and why the emails of a launch all wait for the person:
# the first two of `RuleHold` are nothing unusual.
SuspendedReason = Literal["numbers", "refused", "uncertain", "table", "method", "authorization"]
RuleHold = Literal["other_answers", "over_limit"] | SuspendedReason

DOMAIN_PATTERN: Final = r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]"


def _bare(value: object) -> object:
    """« @Acme.fr » is « acme.fr »."""
    return value.strip().lower().removeprefix("@") if isinstance(value, str) else value


MailDomain = Annotated[
    str,
    StringConstraints(max_length=253, pattern=rf"^{DOMAIN_PATTERN}$"),
    BeforeValidator(_bare),
]


class MailSendingConnection(MailConnection):
    """The authorization to send, which neither of the two readings depends on."""


class MailSendingSetting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: MailSendingMode
    domain: MailDomain | None
    batch_limit: int = Field(ge=1, le=MAX_BATCH, strict=True)
    person_limit: int = Field(ge=1, le=MAX_PERSON_DAY, strict=True)
    organization_limit: int = Field(ge=1, le=MAX_ORGANIZATION_DAY, strict=True)

    @model_validator(mode="after")
    def _a_domain_when_it_decides(self) -> Self:
        if self.mode == "domain" and self.domain is None:
            raise ValueError("this mode requires the domain of the organization")
        return self


# --- the emails that a Mission prepared ---

MAX_SUBJECT: Final = 250
MAX_TEXT: Final = 6_000

EmailOrigin = Literal["person", "table", "document"]  # of an address (FR-5)
AsideReason = Literal[
    "no_address",
    "invalid_address",
    "unknown_address",  # neither written by the person nor in a source
    "ambiguous",  # two people of the same name
    "unsafe_value",  # a link, several lines or hidden characters in a cell
    "too_soon",  # a rule wrote to this address too recently (spec 045)
]
# What is told of an email before it leaves (FR-9, FR-15). The first two prevent the sending.
EmailFlag = Literal[
    "forbidden",
    "missing",
    "outside",
    "twice",
    "number",
    "identical",
    "sent_recently",
    "odd",  # a value is not of the kind that the rule expects (spec 045)
]
# Why a Mission that had to prepare emails prepared none.
NoEmails = Literal[
    "confidential",
    "closed",
    "too_many",
    "no_recipient",
    "not_written",
    "too_soon",  # a rule already wrote to everybody (spec 045)
]
# Why the text of a model gives no email. The model is told, once.
BatchProblem = Literal[
    "unreadable",
    "hidden",
    "html",
    "link",
    "unknown_column",
    "unknown_table",
    "row_value",
    "two_lists",
    "no_recipient",
    "too_many",
]
EmailState = Literal["ready", "removed", "sending", "sent", "refused", "uncertain", "not_sent"]
EmailBatchStatus = Literal["draft", "sending", "finished", "stopped", "expired"]
# Why a batch stopped before its end.
EmailBatchReason = Literal[
    "person",
    "uncertain",
    "day_limit",
    "google_limit",
    "not_authorized",
    "disabled",
    "access_lost",
    "unreachable",
    "abandoned",
    "rule_off",  # the rule it left by is over (spec 045)
    "rule_suspended",
]


class PreparedEmail(BaseModel):
    """`n`: its place, from 1. Once the batch is over, only `state` is left (FR-21). All of it is
    plain text, to be shown as such."""

    n: int = Field(ge=1)
    state: EmailState
    to: str | None = None
    origin: EmailOrigin | None = None
    subject: str | None = None
    text: str | None = None
    flags: list[EmailFlag] = []


class EmailAside(BaseModel):
    named: str  # untrusted
    reason: AsideReason


class EmailBatchView(BaseModel):
    """GET /api/missions/{id}/emails, and the answer of every change. `version`: what the person has
    on screen, which each change and the confirmation name. `sender`: the address that sends, once
    the authorization is given; `allowed`: the organization and the role still allow it. `left`: how
    many emails may still leave today. Spec 045: `by_rule`: these leave by a rule, without a click;
    `held`: why those of a rule all wait for one; `can_automate`: a rule can be made of them;
    `also_by_rule`: others of the same Mission left by a rule."""

    version: int
    status: EmailBatchStatus
    reason: EmailBatchReason | None
    emails: list[PreparedEmail]
    aside: list[EmailAside]
    set_aside: int
    copy_to_me: bool
    allowed: bool
    sender: str | None
    batch_limit: int
    left: int
    expires_at: datetime
    by_rule: bool = False
    held: RuleHold | None = None
    can_automate: bool = False
    also_by_rule: bool = False


class CorrectEmail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1, strict=True)
    to: Annotated[str, StringConstraints(max_length=320)]
    subject: Annotated[str, StringConstraints(max_length=MAX_SUBJECT)]
    text: Annotated[str, StringConstraints(max_length=MAX_TEXT)]


class ConfirmEmails(BaseModel):
    """The click on « Envoyer N messages »: for what this version shows, and nothing else."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1, strict=True)
    copy_to_me: bool = Field(default=False, strict=True)
