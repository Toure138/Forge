"""The support access (spec 031): API contract.

An organization: `/api/organization/support` (the open accesses), `/requests` (the code and the
last requests), `/code`, `/requests/{id}/accept|refuse|stop`. An operator:
`/api/support/requests`, `/api/support/requests/{id}/sheet/{part}`.

The sheet is a closed list (FR-9): every model refuses a field it does not name, so that a value
added in Postgres fails here instead of being shown. The reason of a request is untrusted text:
shown as plain text only (AC-12).
"""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.calendar import CalendarAccessMode
from app.schemas.common import Role
from app.schemas.copilot import CopilotAccess
from app.schemas.emails import MailSendingMode
from app.schemas.mail import MailAccessMode

SupportStatus = Literal["pending", "open", "refused", "ended"]
SupportEndReason = Literal[
    "stopped",
    "expired",
    "unanswered",
    "became_member",
    "organization_suspended",
    "operator_removed",
]
SupportHours = Literal[1, 24, 72]
SheetPart = Literal["organization", "settings", "documents", "drive", "errors", "spending"]


def _no_control(value: str) -> str:
    if any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise ValueError("a reason holds no control character")
    return value


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SupportAsk(_Closed):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    reason: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=10, max_length=300),
        AfterValidator(_no_control),
    ]
    hours: SupportHours = 24


class SupportRequest(_Closed):
    """A request, for the operator who made it: nothing tells whether its code leads anywhere.
    `expires_at`: the end of the wait, then of the access."""

    id: UUID
    reason: str
    hours: SupportHours
    status: SupportStatus
    created_at: datetime
    expires_at: datetime
    end_reason: SupportEndReason | None


class ReceivedSupportRequest(SupportRequest):
    """The same, for an Owner of the organization."""

    operator_email: str
    decided_at: datetime | None
    ended_at: datetime | None


class SupportCode(_Closed):
    code: str


class SupportRequests(SupportCode):
    """The fifty last ones, newest first."""

    requests: list[ReceivedSupportRequest]


class OpenSupportAccess(_Closed):
    id: UUID
    expires_at: datetime


class OpenSupportAccesses(_Closed):
    open: list[OpenSupportAccess]


class OrganizationSheet(_Closed):
    part: Literal["organization"]
    name: str
    created_at: datetime
    members: dict[Role, int]


class SettingsSheet(_Closed):
    part: Literal["settings"]
    allowed_model_ids: list[str]
    default_model_id: str
    confidential_model_ids: list[str]
    organization_limit_micros: int | None
    member_limit_micros: int | None
    guest_limit_micros: int | None
    result_export_enabled: bool
    result_files_enabled: bool
    mail_access: MailAccessMode
    calendar_access: CalendarAccessMode
    mail_sending: MailSendingMode  # spec 041: neither its domain nor its limits
    copilot_access: CopilotAccess
    copilot_acts: bool  # spec 043: not the sites
    web_enabled: bool


class SheetBase(_Closed):
    number: int
    statuses: dict[str, int]
    reasons: dict[str, int]


class DocumentsSheet(_Closed):
    part: Literal["documents"]
    bases: list[SheetBase]


class SheetFolder(_Closed):
    number: int
    state: str
    last_success_at: datetime | None
    reason: str | None


class DriveSheet(_Closed):
    part: Literal["drive"]
    folders: list[SheetFolder]


class SheetError(_Closed):
    occurred_at: datetime
    agent: Literal[
        "assistant", "rag", "analyst", "mission", "configured", "workflow", "workflow_proposal"
    ]
    model_id: str | None
    reason: str | None


class ErrorsSheet(_Closed):
    part: Literal["errors"]
    errors: list[SheetError]


class SpendingSheet(_Closed):
    part: Literal["spending"]
    month: date
    used_micros: int


Sheet = Annotated[
    OrganizationSheet | SettingsSheet | DocumentsSheet | DriveSheet | ErrorsSheet | SpendingSheet,
    Field(discriminator="part"),
]
