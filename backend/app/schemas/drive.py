"""Google Drive connector: API contract (spec 006, plan « Contrat API », « Schémas Pydantic »).

GET    /api/drive/connection                                  -> DriveConnection (mine)
POST   /api/drive/authorizations                              -> 204 and a cookie
GET    /api/drive/authorize                                   -> 302 to Google
GET    /api/drive/callback                                    -> 302 to the app, `?drive=<result>`
DELETE /api/drive/connection                                  -> 204
GET    /api/drive/folders?location=&id=                       -> DriveFolderList (mine)
GET    /api/drive/files?location=&id=&name=                   -> DriveFiles (mine, spec 053)
POST   …/attachments/drive                                    -> `DriveFileChoice`
GET    /api/knowledge-bases/{kb_id}/drive-mounts              -> DriveMountList
POST   /api/knowledge-bases/{kb_id}/drive-mounts              -> body `DriveMountRequest`, 201
DELETE /api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}   -> 204
POST   /api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/sync      -> 202 DriveSyncRequest
POST   /api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/takeover  -> DriveMount
GET    /api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/files     -> DriveFilePage
GET    /api/knowledge-bases/{kb_id}/documents/{document_id}/drive-link -> DriveLinkView

Spec 022 (ADR-0018), the authorization to send a result to Google (`drive.file`), apart from the
Drive connection:

GET    /api/drive/export-connection                           -> DriveExportConnection (mine)
DELETE /api/drive/export-connection                           -> 204
POST   /api/drive/export-authorizations                       -> 204 and a cookie
GET    /api/drive/export-authorize                            -> 302 to Google

No schema carries a Google token, an authorization code nor the Drive status of someone else
(FR-4, FR-54). Names and paths come from Drive: untrusted data, shown as plain text only. The
closed lists mirror the CHECK constraints of `app/db/tables.py`; `tests/test_drive_schemas.py`
keeps them identical.
"""

from datetime import date, datetime
from typing import Annotated, Literal, Self, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.documents import DocumentErrorReason, DocumentStatus, MediaType

# An identifier of Drive: the only variable part of the « open in Drive » link (P13, ADR-0007),
# checked before it enters a URL, a `q=` or an answer. Mirror of `tables.DRIVE_ID_PATTERN`.
DriveId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{10,128}$")]

MAX_FOLDERS = 1_000
Count = Annotated[int, Field(ge=0)]

# --- my connection (personal) ---

DriveConnectionState = Literal["connected", "reconnect_required", "not_connected"]
# The value of `?drive=` after `/drive/callback`: nothing else ever reaches the interface.
DriveCallbackResult = Literal[
    "connected",
    "denied",  # the person refused
    "partial",  # Drive unticked, or no offline access given
    "wrong_account",  # FR-3
    "blocked",  # the Google Workspace administrator does not allow it
    "expired",  # request missing, replayed, forged, of another session or too old
    "error",
]


class DriveConnection(BaseModel):
    """My Drive connection (FR-8, FR-59). `email` is null exactly when not connected;
    `can_connect`: I hold `drive:connect` in at least one organization (FR-1);
    `drive_available`: Drive is configured on this installation (FR-6)."""

    state: DriveConnectionState
    email: str | None
    can_connect: bool
    drive_available: bool


# --- my authorization to send (spec 022, personal) ---

DriveExportConnectionStatus = Literal["none", "active", "reconnect_required"]


class DriveExportConnection(BaseModel):
    """My authorization to send a result to Google (FR-19, FR-20): independent of my Drive
    connection. `google_email` is null exactly when there is none."""

    status: DriveExportConnectionStatus
    google_email: str | None

    @model_validator(mode="after")
    def _an_address_when_given(self) -> Self:
        if (self.status == "none") != (self.google_email is None):
            raise ValueError("an address exactly when the authorization is given")
        return self


# --- my folders (the picker) ---

DriveFolderLocation = Literal["my_drive", "shared_with_me", "shared_drives", "folder"]


class DriveFolder(BaseModel):
    id: DriveId
    name: str
    kind: Literal["folder", "shared_drive"]


class DriveFolderList(BaseModel):
    """My own folders, read with my own token, sorted by name."""

    folders: Annotated[list[DriveFolder], Field(max_length=MAX_FOLDERS)]


# --- a file taken into a discussion (spec 053) ---

MAX_FILES = 200
DriveFileLocation = Literal[
    "recent", "my_drive", "shared_with_me", "shared_drives", "folder", "search"
]
DriveSearchedName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
# Why a file cannot be chosen.
DriveFileProblem = Literal["format", "too_large"]


class DriveFileView(BaseModel):
    """`media_type`: what it is read as, a native one once exported. `size_bytes`: unknown of a
    native file."""

    id: DriveId
    name: str
    media_type: MediaType | None
    size_bytes: int | None = Field(ge=0)
    modified_at: datetime | None
    problem: DriveFileProblem | None


class DriveFiles(BaseModel):
    """What I can open there, read with my own token. `more`: there are others, not listed."""

    folders: Annotated[list[DriveFolder], Field(max_length=MAX_FOLDERS)]
    files: Annotated[list[DriveFileView], Field(max_length=MAX_FILES)]
    more: bool


class DriveFileChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    file_id: DriveId
    level: Literal["standard", "confidential"]


class DriveOrigin(BaseModel):
    """Where a taken file comes from. `version` tells whether its content changed since."""

    source: Literal["google_drive"] = "google_drive"
    file_id: DriveId
    name: str
    version: str | None
    modified_at: datetime | None
    taken_at: datetime


# --- mounts of a base ---

DriveMountStatus = Literal["syncing", "up_to_date", "delayed", "suspended"]
DriveSuspensionReason = Literal[
    "holder_connection_unusable",  # disconnected or « to be renewed »: not told apart (FR-54)
    "holder_not_editor",
    "holder_left_organization",
    "holder_lost_folder_access",
]
DriveLimit = Literal["files", "depth"]
DriveSkipReason = Literal[
    "unsupported_format", "file_type_mismatch", "file_too_large", "export_failed"
]


class DriveMountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    folder_id: DriveId


class DriveMountHolder(BaseModel):
    """The holder of a mount: a name, never the address of their Drive account (FR-54)."""

    user_id: UUID
    name: str


class DriveMountCounts(BaseModel):
    indexed: Count
    pending: Count
    error: Count
    ignored: dict[DriveSkipReason, Count]


class DriveMount(BaseModel):
    id: UUID
    folder_name: str
    holder: DriveMountHolder
    status: DriveMountStatus
    suspension_reason: DriveSuspensionReason | None  # only when suspended
    purge_on: date | None  # only when suspended: the planned deletion (FR-17)
    last_success_at: datetime | None
    retry_at: datetime | None
    limit_reached: DriveLimit | None
    counts: DriveMountCounts
    created_at: datetime


class DriveMountsSummary(BaseModel):
    """The mounts of a base as the administrators see them (FR-16): how many, and how many in each
    state; never a name of a folder, of a file nor of a holder."""

    count: Count
    statuses: dict[DriveMountStatus, Count]

    @model_validator(mode="after")
    def _every_status_counted(self) -> Self:
        if set(self.statuses) != set(get_args(DriveMountStatus)):
            raise ValueError("statuses has one entry per status of a mount")
        if sum(self.statuses.values()) != self.count:
            raise ValueError("count is the sum of the statuses")
        return self


class DriveMountList(BaseModel):
    mounts: list[DriveMount]
    max_mounts: int = Field(gt=0)


DriveSyncRequestStatus = Literal["requested", "already_pending"]


class DriveSyncRequest(BaseModel):
    """Answer (202) to a manual synchronization request (FR-26)."""

    status: DriveSyncRequestStatus


# --- files of a mount, and the link « open in Drive » ---

# Why Drive documents are left out for me (FR-42, FR-43): never how many, nor which ones.
DriveNotice = Literal[
    "drive_not_connected",
    "drive_reconnect_required",
    "drive_unreachable",
    "drive_unavailable",
    "drive_not_permitted",  # my role in the active organization lacks `drive:connect` (spec 009)
]


class DriveFile(BaseModel):
    """A file of a mount that I can open in Drive."""

    item_id: UUID
    document_id: UUID | None  # none for an ignored file
    name: str
    path: list[str]
    status: DocumentStatus | Literal["ignored"]
    error_reason: DocumentErrorReason | None
    skip_reason: DriveSkipReason | None


class DriveFilePage(BaseModel):
    files: list[DriveFile]
    next_offset: int | None  # advances by the page read, never by a name
    drive_notice: DriveNotice | None


class DriveLinkView(BaseModel):
    """What the interface needs to build « open in Drive » (P13, ADR-0007): an identifier only,
    given if and only if I can open the file now; never an address."""

    status: Literal["available", "access_removed", "document_deleted"]
    file_id: DriveId | None

    @model_validator(mode="after")
    def _file_id_only_when_available(self) -> Self:
        if (self.status == "available") != (self.file_id is not None):
            raise ValueError("file_id is given if and only if the status is « available »")
        return self
