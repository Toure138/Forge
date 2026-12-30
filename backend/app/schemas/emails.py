"""Sending emails from one's own Gmail (spec 041, ADR-0034): the authorization and what an
organization allows. An address, a subject and a text are untrusted data."""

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
