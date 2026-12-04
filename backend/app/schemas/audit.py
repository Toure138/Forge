"""Organization audit log: API contract (`GET /api/organization/audit`).

The literals below are also the closed lists the audit service accepts (`app/services/audit.py`).
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

AuditAction = Literal[
    "organization.created",
    "organization.renamed",
    "invitation.created",
    "invitation.accepted",
    "invitation.declined",
    "invitation.revoked",
    "invitation.expired_on_use",
    "member.role_changed",
    "member.removed",
    "member.left",
    "permission.denied",
    # spec 003: rules changed (before / after), and one entry per agent run (usage log, FR-29)
    "models.rules_updated",
    "agent.run",
    # spec 004 (FR-66, plan « Journaux »): an entry about a document carries its id, type and size,
    # never its name nor its content
    "knowledge_base.created",
    "knowledge_base.renamed",
    "knowledge_base.level_changed",
    "knowledge_base.deleted",
    "knowledge_base.admin_access",
    "knowledge_base.owner_designated",
    "knowledge_base.ownerless",
    "knowledge_base.access_denied",
    "knowledge_base.search",
    "kb_member.added",
    "kb_member.removed",
    "kb_member.role_changed",
    "kb_member.lost",
    "document.uploaded",
    "document.upload_rejected",
    "document.rejected_dangerous",
    "document.deleted",
]
# Mirror the CHECK constraints of `audit_events` (migrations 0003 and 0004, `app/db/tables.py`).
AuditTargetType = Literal[
    "organization", "member", "invitation", "agent", "knowledge_base", "document"
]
AuditOutcome = Literal["success", "denied", "error"]
AuditDetailValue = str | int | bool | None


class AuditActor(BaseModel):
    """Who acted (null when unknown)."""

    user_id: UUID | None
    name: str | None


class AuditEvent(BaseModel):
    id: int
    occurred_at: datetime
    actor: AuditActor
    action: AuditAction
    target_type: AuditTargetType | None
    target_id: str | None
    outcome: AuditOutcome
    details: dict[str, AuditDetailValue]


class AuditPage(BaseModel):
    """Newest first. `next_before_id`: pass it as `before_id` for the next (older) page; null on
    the last page."""

    items: list[AuditEvent]
    next_before_id: int | None
