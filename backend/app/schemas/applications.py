"""Applications: API contract (spec 051, plan P2).

GET /api/applications -> `Applications`, for the person who asks: what their role never allows is
not in it. The words of each one are in the interface; the server says its real state.
"""

from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, model_validator

ApplicationKey = Literal[
    "files",  # reading and calculating on a file of the person
    "result_files",  # Word, PowerPoint, Excel
    "public_data",
    "web",
    "google_drive",
    "google_docs",
    "gmail",
    "google_calendar",
    "gmail_send",
    "browser",
    "postgresql",  # one for each database open to the person (spec 052)
    "supabase",
    "tool_server",  # one for each external server of the organization
]
# `ask_admin`: a setting of the organization or of the installation is missing (FR-4).
ApplicationState = Literal["ready", "to_connect", "reconnect", "ask_admin"]
# Where an administrator settles it; `operator`: in the configuration of the installation.
ApplicationFix = Literal["organization", "databases", "operator"]
PlannedFamily = Literal["databases", "public_data", "files", "communication", "work", "business"]
# `next`: planned. `account`: an account or a license is needed. `to_study`: not looked at yet.
PlannedReason = Literal["next", "account", "to_study"]


class Application(BaseModel):
    """`account`: the connected one. `server_*`: of a `tool_server`, untrusted."""

    key: ApplicationKey
    state: ApplicationState
    account: str | None = None
    fix: ApplicationFix | None = None  # only for who may do it
    server_id: UUID | None = None
    server_name: str | None = None
    server_host: str | None = None
    # Of a database open to the person, whose name an administrator wrote.
    source_id: UUID | None = None
    source_name: str | None = None

    @model_validator(mode="after")
    def _whole(self) -> Self:
        if self.fix is not None and self.state != "ask_admin":
            raise ValueError("something to settle exactly when an administrator is needed")
        if (self.key == "tool_server") != (self.server_id is not None):
            raise ValueError("a server exactly for the key « tool_server »")
        if (self.key in ("postgresql", "supabase") and self.state == "ready") != (
            self.source_id is not None
        ):
            raise ValueError("a database exactly for one that is ready")
        return self


class PlannedApplication(BaseModel):
    name: str
    family: PlannedFamily
    reason: PlannedReason


class Applications(BaseModel):
    """`planned`: null for who does not manage the servers of the organization (FR-5)."""

    applications: list[Application]
    planned: list[PlannedApplication] | None
