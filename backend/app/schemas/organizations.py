"""Organizations: API contract (`/api/organizations`, `/api/organization`)."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.schemas.calendar import CalendarAccessMode
from app.schemas.common import Permission, Role
from app.schemas.copilot import CopilotAccess
from app.schemas.emails import MailSendingMode
from app.schemas.mail import MailAccessMode

# Leading and trailing spaces are removed BEFORE the length check: a blank name is refused.
OrganizationName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class OrganizationCreate(BaseModel):
    name: OrganizationName


class OrganizationRename(OrganizationCreate):
    pass


class _Organization(BaseModel):
    id: UUID
    name: str
    role: Role


class OrganizationDeletion(BaseModel):
    """A deletion that is asked (spec 030): nothing is usable until `due_at`, then all is erased.
    `can_cancel`: whether this person may still take it back (FR-8)."""

    due_at: datetime
    can_cancel: bool


class OrganizationSummary(_Organization):
    """An organization the user is a member of, with their role in it."""

    deletion: OrganizationDeletion | None = None


class DeletionPreview(BaseModel):
    """What a deletion asked now would erase, in numbers only (spec 030, FR-2)."""

    due_at: datetime
    members: int
    knowledge_bases: int
    documents: int


class DeletionRequest(BaseModel):
    """The exact name of the organization (FR-2): compared as it is, by the server."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(max_length=100)]


class ActiveOrganization(_Organization):
    """The active organization (`X-Organization-Id`) and what the user may do in it.
    `result_export_enabled` (spec 022, FR-14): may its results be sent to Google."""

    permissions: list[Permission]
    result_export_enabled: bool
    public_data: bool  # spec 051 (FR-10): both the operator and the organization allow it
    result_files_enabled: bool  # spec 036 (FR-15): may its results be downloaded as files
    mail_access: MailAccessMode
    calendar_access: CalendarAccessMode  # spec 029
    mail_sending: MailSendingMode  # spec 041
    copilot_access: CopilotAccess
    support_available: bool  # spec 031: the interface asks for the open accesses
    forge_home: bool  # spec 040: the chat opens with « Forge » (`FORGE_HOME`)
