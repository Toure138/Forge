"""Personal mail authorization and mail workflow views (spec 023, plan P1, P2, P9 and P10).

Mail headers and passages are untrusted text. Only opaque email IDs are sent to the browser.
"""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

MailConnectionStatus = Literal["none", "active", "reconnect_required"]
MailAccessMode = Literal["off", "standard", "confidential"]


class MailConnection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: MailConnectionStatus
    google_email: str | None
    can_connect: StrictBool
    available: StrictBool

    @model_validator(mode="after")
    def _an_address_when_given(self) -> Self:
        if (self.status == "none") != (self.google_email is None):
            raise ValueError("an address exactly when the authorization is given")
        return self


class MailAccessSetting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: MailAccessMode


class MailLaunch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: Literal[7, 30, 90]
    words: str = Field(max_length=300)
    question_indexes: list[Annotated[int, Field(ge=0, strict=True)]] = Field(max_length=5)
    max_emails: int = Field(ge=1, le=20, strict=True)
    level: Literal["standard", "confidential"]
    authorization: MailConnectionStatus


class ApprovalEmail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email_id: UUID
    sender: str
    subject: str
    date: datetime


class EmailSource(ApprovalEmail):
    n: int = Field(ge=1, strict=True)


class EmailPassage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sender: str
    subject: str
    date: datetime
    text: str


class EmailSourceView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["available", "unavailable"]
    source: EmailPassage | None

    @model_validator(mode="after")
    def _source_when_available(self) -> Self:
        if (self.status == "available") != (self.source is not None):
            raise ValueError("a source exactly when available")
        return self
