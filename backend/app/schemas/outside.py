"""What a Mission takes from outside Forge: API contract (spec 044, plan P11; ADR-0033).

GET /api/missions/{id}/sources/{n} -> `OutsideSourceView`: the email or the event that the result
                                      cites, read again at Google now, with the rights of the moment

Nothing of an email or of an event is kept but an encrypted reference: its subject or its title is
only given with the result itself, never in the history. Of an external tool, the extract that is
cited is kept, with the server, the tool and the hour. All of it is untrusted, and shown as text.
"""

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.calendar import ApprovalEvent, EventPassage
from app.schemas.mail import ApprovalEmail, EmailPassage

PersonalKind = Literal["mail", "calendar"]
Service = Literal["mail", "calendar", "tool"]
# What a plan may do without: a service, or the emails that it would have prepared (spec 041).
Closable = Literal["mail", "calendar", "tool", "emails"]
# Why a plan cannot use a service: the usual reasons of the specs 023, 024 and 029, and nothing of
# what an administrator set. « services_confidential »: something here is confidential (Q8).
ServiceReason = Literal[
    "mail_disabled",
    "mail_not_authorized",
    "calendar_disabled",
    "calendar_not_authorized",
    "tools_unavailable",
    "mail_sending_disabled",
    "services_confidential",
]


class OutsideItem(BaseModel):
    """An email or an event that a result cites. What it is, only with the result itself. `item_id`:
    the same for all that is cited of it, and of this Mission only: nothing of Google's."""

    n: int = Field(ge=1)
    source: PersonalKind
    item_id: UUID
    email: ApprovalEmail | None = None
    event: ApprovalEvent | None = None


class ToolSource(BaseModel):
    """What an external tool answered, and the result cites."""

    n: int = Field(ge=1)
    server: str
    tool: str
    called_at: datetime
    extract: str
    cut: bool = False  # the answer went on


class OutsideUse(BaseModel):
    """`not_sent`: the calls that the person, their silence or a confidential source held back."""

    items: list[OutsideItem] = []
    tools: list[ToolSource] = []
    not_sent: int = Field(default=0, ge=0)


class KeptItem(BaseModel):
    """What opens again the item that a result cites, for its author only."""

    model_config = ConfigDict(extra="forbid")

    n: int = Field(ge=1)
    source: PersonalKind
    item_id: UUID
    chunk_id: UUID
    ref: str = Field(repr=False)


class KeptOutside(BaseModel):
    """`missions.outside`. `services`: all those that the Mission used, cited or not: a deposit is
    refused once one of them is confidential."""

    model_config = ConfigDict(extra="forbid")

    items: list[KeptItem] = []
    tools: list[ToolSource] = []
    not_sent: int = Field(default=0, ge=0)
    services: list[Service] = []


class OutsideSourceView(BaseModel):
    status: Literal["available", "unavailable"]
    email: EmailPassage | None = None
    event: EventPassage | None = None

    @model_validator(mode="after")
    def _one_source_when_available(self) -> Self:
        if (self.status == "available") != ((self.email is None) != (self.event is None)):
            raise ValueError("one source exactly when available")
        return self
