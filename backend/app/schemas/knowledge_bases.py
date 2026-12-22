"""Knowledge bases and their members: API contract (spec 004, plan « Schémas Pydantic »).

GET    /api/knowledge-bases                          -> list[KnowledgeBaseSummary] (my bases)
POST   /api/knowledge-bases                          -> body `KnowledgeBaseCreate`, 201 Detail
GET    /api/knowledge-bases/administration           -> list[KnowledgeBaseAdminItem] (FR-10)
GET    /api/knowledge-bases/{kb_id}                  -> KnowledgeBaseDetail
PATCH  /api/knowledge-bases/{kb_id}                  -> body `KnowledgeBaseRename`
PUT    /api/knowledge-bases/{kb_id}/level            -> body `KnowledgeBaseLevelUpdate`
GET    /api/knowledge-bases/{kb_id}/members          -> list[KnowledgeBaseMember]
POST   /api/knowledge-bases/{kb_id}/members          -> body `KnowledgeBaseMemberAdd`
PUT    /api/knowledge-bases/{kb_id}/members/{user}   -> body `KnowledgeBaseMemberUpdate`

The base roles and permissions mirror `app/core/authz.py` (the only place that gives them a
meaning), and the levels and roles the CHECK constraints of `app/db/tables.py`;
`tests/test_kb_schemas.py` keeps them identical.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.drive import DriveMountsSummary

KnowledgeBaseLevel = Literal["standard", "confidential"]
KnowledgeBaseRoleName = Literal["owner", "editor", "reader"]  # mirror of authz.KnowledgeBaseRole
KnowledgeBasePermission = Literal["kb:read", "kb:write", "kb:manage"]

# Blanks removed at both ends BEFORE the length check: a blank name is refused (FR-1).
KnowledgeBaseName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class KnowledgeBaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: KnowledgeBaseName
    level: KnowledgeBaseLevel  # no default: chosen by the creator (FR-55, AC-1)


class KnowledgeBaseSummary(BaseModel):
    """A base I am a member of (FR-4), with my role, its level and its number of documents."""

    id: UUID
    name: str
    level: KnowledgeBaseLevel
    my_role: KnowledgeBaseRoleName
    document_count: int = Field(ge=0)


class KnowledgeBaseDetail(KnowledgeBaseSummary):
    created_at: datetime
    permissions: list[KnowledgeBasePermission]  # mine in this base, sorted


class KnowledgeBaseMember(BaseModel):
    user_id: UUID
    name: str
    email: str
    role: KnowledgeBaseRoleName
    # FR-12: set when an organization Owner or Admin added themselves; shown to every member
    # while the membership lasts (R12).
    added_as_admin_at: datetime | None


class KnowledgeBaseAdminItem(BaseModel):
    """The administration view of a base (FR-10): metadata only, no document name, no passage,
    no excerpt."""

    id: UUID
    name: str
    level: KnowledgeBaseLevel
    members: list[KnowledgeBaseMember]
    document_count: int = Field(ge=0)
    size_bytes: int = Field(ge=0)
    created_at: datetime
    ownerless: bool  # FR-9: no base Owner left
    drive_mounts: DriveMountsSummary  # spec 006, FR-16


class KnowledgeBaseRename(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: KnowledgeBaseName


class KnowledgeBaseLevelUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: KnowledgeBaseLevel


class KnowledgeBaseMemberAdd(BaseModel):
    """Add a member by email (FR-6): a minimal pattern, not `EmailStr` (same rule as
    `InvitationCreate`)."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: KnowledgeBaseRoleName


class KnowledgeBaseMemberUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: KnowledgeBaseRoleName
