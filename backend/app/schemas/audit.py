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
    "organization.deletion_scheduled",  # spec 030 (FR-16)
    "organization.deletion_cancelled",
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
    # spec 006 (FR-56, plan « Journaux »): a mount and its files by identifiers, never by name
    "drive_mount.created",
    "drive_mount.deleted",
    "drive_mount.suspended",
    "drive_mount.resumed",
    "drive_mount.sync_completed",
    "drive_mount.sync_delayed",
    "drive_mount.purged",
    "drive_mount.sync_requested",
    "drive_mount.taken_over",
    "drive_document.deleted",
    # spec 009 (FR-22, plan « Audit et usage »): a configured agent by its id, never by its name;
    # the names of the changed fields, never their values
    "agent.created",
    "agent.updated",  # before spec 015: a change is now a publication
    "agent.published",  # spec 015 (FR-28): the version and the names of the changed fields
    "agent.duplicated",  # spec 015: the ids of the original and of its copy
    "agent.shared",
    "agent.unshared",
    "agent.owner_changed",
    "agent.admin_access",
    "agent.ownerless",
    "agent.deleted",
    # spec 012 (FR-24): the plan of an analysis approved, refused or abandoned; numbers and
    # identifiers only, never the request nor a document name
    "agent.plan_decided",
    # spec 063 (FR-13): a plan to do again at regular dates; the id of the task, its rhythm and a
    # closed reason, never the request
    "agent.regular_created",
    "agent.regular_paused",
    "agent.regular_ended",
    # spec 038 (FR-15): the mode and the model chosen, by whom and by which rule; closed words and
    # identifiers, never the request
    "agent.mode_chosen",
    # spec 040 (FR-21): the person opened the screen of an action that Forge proposed; closed words
    # and the id of what is opened, never the request
    "agent.action_opened",
    # spec 013 (FR-22): old and new values, in millionths of a dollar
    "spending.limits_updated",
    "spending.member_limit_updated",
    # spec 018 (FR-35, plan « Journal »): a workflow by its id and its steps by their number, never
    # by their name; the names of the changed fields; one `workflow.run` per launch
    "workflow.created",
    "workflow.updated",
    "workflow.deleted",
    "workflow.run",
    # spec 020 (FR-20, plan « Journal »): scopes, identifiers and closed values
    "workflow.shared",
    "workflow.unshared",
    "workflow.owner_changed",
    "workflow.admin_access",
    "workflow.ownerless",
    # spec 021 (FR-28): one per request for a proposal; the model, closed values and numbers, never
    # the need nor a text of the model
    "workflow.proposed",
    # spec 022 (FR-25, plan P7): one per sending or refusal, by the run's workflow; the kind, the
    # outcome, closed reasons and numbers, never a title, a text, a document nor the file
    "workflow_run.result_exported",
    # spec 022 (FR-14): sending to Google allowed or stopped for the organization
    "organization.result_export_changed",
    # spec 036 (FR-16): one per file or refusal; the kind, closed reasons and numbers, never a title
    # nor a text
    "result.file_made",
    "organization.result_files_changed",
    "organization.mail_access_changed",  # spec 023 (FR-22)
    "organization.calendar_access_changed",  # spec 029 (FR-14)
    "organization.mail_sending_changed",  # spec 041 (FR-22): the mode and the limits, no domain
    # spec 041 (FR-22): one per batch of emails; a closed reason and numbers, never an address, a
    # subject nor a text
    "mail.batch_ended",
    # spec 045 (FR-13): a rule that sends without a click; its limits, numbers and closed reasons,
    # never an address, a text nor the name of a method
    "mail.rule_activated",
    "mail.rule_suspended",
    "mail.rule_ended",
    "organization.mail_rules_changed",
    "organization.copilot_access_changed",  # spec 042 (FR-20)
    "organization.copilot_sites_changed",  # spec 042 (FR-21): how many, never which ones
    # spec 043 (FR-21): on or off, and how many sites, never which ones; one per proposal that was
    # followed: numbers and a closed ending, never a page, a value nor a site
    "organization.copilot_actions_changed",
    "copilot.acted",
    "organization.public_data_changed",  # spec 051 (FR-10)
    "organization.web_changed",  # spec 037 (FR-18): how many sites, never which ones
    "tool_server.created",
    "tool_server.updated",
    "tool_server.deleted",
    "tool_server.secret_replaced",
    "tool_server.secret_cleared",
    "tool_server.tool_opened",
    "tool_server.tool_closed",
    "tool_server.tool_kind_changed",
    "tool_server.tool_changed",
    # spec 052 (FR-18): a database by its id; closed words and numbers, never an address, a table, a
    # filter nor a value
    "data_source.created",
    "data_source.updated",
    "data_source.reconnected",
    "data_source.deleted",
    "data_source.tables_changed",
    "data_source.taken",
    # spec 031 (FR-13): the duration, the part looked at, a closed reason; never the text of the
    # request
    "support.requested",
    "support.accepted",
    "support.refused",
    "support.stopped",
    "support.ended",
    "support.viewed",
    "support.code_replaced",
]
# Mirror the CHECK constraints of `audit_events` (last changed by migration 0046,
# `app/db/tables.py`).
AuditTargetType = Literal[
    "organization",
    "member",
    "invitation",
    "agent",
    "knowledge_base",
    "document",
    "drive_mount",  # spec 006
    "workflow",  # spec 018
    "tool_server",  # spec 024
    "data_source",  # spec 052
]
AuditOutcome = Literal["success", "denied", "error"]
# Spec 014: an agent.run stopped by real conversation deletion carries the closed
# reason "conversation_deleted", without a title, message or search text. Spec 030:
# "organization_suspended".
AuditDetailValue = str | int | bool | None


class AuditActor(BaseModel):
    """A person of an entry: who acted (`actor`), or whom it is about (`subject`). `name` is null
    when the log cannot name them (an account that no longer exists; for `subject`, also anyone
    who is neither a member of the organization nor an author of its log)."""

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
    # Spec 004, T087: the person the entry is about, named like `actor`: the `user_id` of
    # `details` (base members, Owners, `kb_member.lost`, `knowledge_base.ownerless`...), else the
    # target of a `member` entry; null when the entry designates no one (a document entry, for
    # one: FR-66). Additive: absent from older answers.
    subject: AuditActor | None = None


class AuditPage(BaseModel):
    """Newest first. `next_before_id`: pass it as `before_id` for the next (older) page; null on
    the last page."""

    items: list[AuditEvent]
    next_before_id: int | None
