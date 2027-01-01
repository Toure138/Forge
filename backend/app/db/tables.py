"""SQLAlchemy Core tables (no ORM, ADR-0003).

The schema itself is created by the Alembic migrations (`migrations/versions/`), which also hold
RLS, policies and grants. These objects are what the code queries with; a test checks that they
match the migrated schema.

Scopes (constitution X): `users`, `sessions`, `login_requests` and `platform_spending` (spec 013,
ADR-0015: a month and an amount, that no login role reads) are global;
`drive_connections`, `drive_authorization_requests`, `drive_export_connections` (spec 022) and
`gmail_connections` (spec 023) are personal (spec 006, ADR-0007: RLS on the current user,
no organization); every other table
belongs to an organization (`organization_id`, or `id` for `organizations`) and is protected by
RLS (migration 0002 for spec 001, and the migration that creates each later table).

No timestamp has a server default: dates come from the injected clock (`now` passed by services),
so that expirations are testable and never decided by the database's `now()`.
"""

from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    PrimaryKeyConstraint,
    SmallInteger,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR

metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

# Values allowed by the CHECK constraints. Role names mirror the authorization model
# (`app/core/authz.py`), which remains the only place that gives them meaning; the test
# `tests/test_authz.py::test_schema_literals_match_authz` keeps them identical. Not imported from
# `authz.py`: `authz` will depend on the request context (`app/db/context.py`), which queries these
# tables, so importing it here would create an import cycle.
ROLE_VALUES = ("owner", "admin", "member", "guest")
INVITATION_STATUS_VALUES = ("pending", "accepted", "declined", "revoked", "expired")
AUDIT_OUTCOME_VALUES = ("success", "denied", "error")
AUDIT_TARGET_TYPE_VALUES = (
    "organization",
    "member",
    "invitation",
    "agent",
    "knowledge_base",
    "document",
    "drive_mount",  # spec 006 (migration 0006)
    "workflow",  # spec 018 (migration 0013)
    "tool_server",  # spec 024 (migration 0020)
    "data_source",  # spec 052 (migration 0046)
)
# Knowledge bases (spec 004). The base roles mirror `authz.KnowledgeBaseRole` (same rule as
# `ROLE_VALUES`, checked by `tests/test_authz.py` from T019 on).
KNOWLEDGE_BASE_LEVEL_VALUES = ("standard", "confidential")
KNOWLEDGE_BASE_ROLE_VALUES = ("owner", "editor", "reader")
# Documents (spec 004): mirror the literals of `app/schemas/documents.py` (T012).
MEDIA_TYPE_VALUES = (
    "pdf",
    "docx",
    "pptx",
    "xlsx",
    "png",
    "jpeg",
    "tiff",
    "txt",
    "md",
    "csv",
    "html",
)
DOCUMENT_STATUS_VALUES = ("pending", "processing", "indexed", "error")
DOCUMENT_ERROR_REASON_VALUES = (
    "password_protected",
    "unreadable",
    "no_text",
    "too_long",
    "dangerous_content",
    "timeout",
    "internal_error",
)
# Passages (spec 004): where a passage is in its document (mirror of `schemas/search.py`,
# `LocationKind`, T012), and the dimension of the vectors (bge-m3, plan P9).
LOCATION_KIND_VALUES = ("page", "slide", "sheet", "none")
PREVIEW_KIND_VALUES = ("page", "thumbnail")  # spec 028 (migration 0023)
EMBEDDING_DIMENSION = 1024
# RAG conversation messages (spec 004): mirror of `schemas/agents.py` (`RagResult.outcome`, T012).
MESSAGE_ROLE_VALUES = ("user", "assistant")
# Spec 040: what gave an answer in a discussion with « Forge », or the action that was opened.
MESSAGE_MODE_VALUES = ("direct", "question", "analysis", "mission", "agent", "action")
# `unsourced`: a draft written from a shared page without any citation (spec 042, migration 0025).
# `acted`: what the copilot did on a page, in numbers (spec 043, migration 0039).
RAG_OUTCOME_VALUES = (
    *("answered", "not_found", "no_source", "no_documents", "unsourced", "acted"),
)

# Drive connector (spec 006, migration 0006): mirrors of the literals of `app/schemas/drive.py`.
# Every identifier that comes from Drive has the `DriveId` form (plan P13, ADR-0007).
DRIVE_ID_PATTERN = "^[A-Za-z0-9_-]{10,128}$"
DRIVE_MOUNT_STATE_VALUES = ("active", "suspended")
DRIVE_SUSPENSION_REASON_VALUES = (
    "holder_connection_unusable",
    "holder_not_editor",
    "holder_left_organization",
    "holder_lost_folder_access",
)
DRIVE_LIMIT_VALUES = ("files", "depth")
DRIVE_ITEM_KIND_VALUES = ("folder", "file")
DRIVE_SKIP_REASON_VALUES = (
    "unsupported_format",
    "file_type_mismatch",
    "file_too_large",
    "export_failed",
)
DRIVE_CONNECTION_STATUS_VALUES = ("connected", "reconnect_required")
# Spec 022 (migration 0018): what an authorization in progress is for (plan P2). Spec 023
# (migration 0019): reading one's mail. Spec 029 (migration 0036): reading one's calendar.
# Spec 041 (migration 0038): sending an email.
DRIVE_AUTHORIZATION_PURPOSE_VALUES = ("read", "export", "mail", "calendar", "send")

# The emails that a Mission prepared (spec 041, migration 0038): mirrors of the literals of
# `app/schemas/emails.py`.
MAIL_SENDING_VALUES = ("off", "domain", "any")
EMAIL_BATCH_STATUS_VALUES = ("draft", "sending", "finished", "stopped", "expired")
EMAIL_BATCH_REASON_VALUES = (
    "person",
    "uncertain",
    "day_limit",
    "google_limit",
    "not_authorized",
    "disabled",
    "access_lost",
    "unreachable",
    "abandoned",
    "rule_off",  # spec 045 (migration 0040)
    "rule_suspended",
)
# Rules that send by themselves (spec 045, migration 0040): mirrors of `app/schemas/email_rules.py`.
EMAIL_RULE_SUSPENDED_VALUES = (
    "numbers",
    "refused",
    "uncertain",
    "table",
    "method",
    "authorization",
)
EMAIL_RULE_ENDED_VALUES = (
    "person",
    "administrator",
    "date",
    "replaced",
    "left",
    "guest",
    "authorization",
)
EMAIL_STATE_VALUES = ("ready", "removed", "sending", "sent", "refused", "uncertain", "not_sent")

# Configured agents (spec 009, migration 0010): the kinds open to creation (FR-3), and the name
# that marks a conversation with a configured agent (reserved: no agent of the registry has it).
CONFIGURED_AGENT_KIND_VALUES = ("rag",)
CONFIGURED_AGENT_NAME = "configured"

# Analyses (spec 012, migration 0011): mirrors of the literals of `app/schemas/analyses.py`
# (`tests/test_analysis_schemas.py::test_literals_mirror_the_database`).
ANALYSIS_STATUS_VALUES = (
    "pending",
    "running",
    "refused",
    "abandoned",
    "empty",
    "completed",
    "interrupted",
    "failed",
)
ANALYSIS_LIMIT_VALUES = ("documents", "volume", "searches", "duration", "cost")
ANALYSIS_READING_VALUES = ("planned", "removed", "full", "partial", "unread")

# Missions (spec 033, migration 0028): mirrors of the literals of `app/schemas/missions.py`, and of
# the labels of `app/agents/capabilities/labels.py`.
MISSION_WAITING_VALUES = ("asking", "pending")
MISSION_STATUS_VALUES = (
    *MISSION_WAITING_VALUES,
    "simple",
    "impossible",
    "refused",
    "abandoned",
    "running",
    "completed",
    "interrupted",
    "failed",
)
MISSION_TASK_STATE_VALUES = ("waiting", "running", "done", "failed", "skipped", "avoided")
MISSION_ENDING_VALUES = ("complete", "incomplete", "failed")
MISSION_LIMIT_VALUES = ("documents", "volume", "duration", "cost")
MISSION_LABEL_VALUES = ("public", "private_standard", "private_confidential")
MISSION_METHOD_VALUES = ("own", "received")  # spec 039

# Workflows (spec 018, migration 0013): mirrors of the literals of `app/schemas/workflows.py`.
WORKFLOW_BLOCK_VALUES = ("ask", "search", "read", "write", "approve")
WORKFLOW_RUN_ACTIVE_VALUES = ("running", "waiting")
WORKFLOW_RUN_STATUS_VALUES = (
    *WORKFLOW_RUN_ACTIVE_VALUES,
    "completed",
    "empty",
    "refused",
    "stopped",
    "expired",
    "failed",
    "interrupted",
)
WORKFLOW_ENDED_REASON_VALUES = (
    "model_unavailable",
    "agent_error",
    "access_lost",
    "model_not_allowed",
    "member_left",
    # Spec 023 (migration 0019, plan P8): the mail cut by the organization, the authorization
    # missing or refused, Google out of reach while searching.
    "mail_disabled",
    "mail_not_authorized",
    "mail_unreachable",
    # Spec 029 (migration 0036): the same for the calendar.
    "calendar_disabled",
    "calendar_not_authorized",
    "calendar_unreachable",
)
WORKFLOW_LIMIT_VALUES = ("documents", "volume", "duration", "cost")

# Sending a result to Google (spec 022, migration 0018): mirrors of the literals of
# `app/schemas/result_exports.py` (`tests/test_result_export_schemas.py`).
RESULT_EXPORT_KIND_VALUES = ("document", "spreadsheet")
RESULT_EXPORT_OUTCOME_VALUES = ("created", "refused", "unreachable", "uncertain")

# Reading one's mail (spec 023, migration 0019): mirrors of the literals of `app/schemas/mail.py`
# and `app/schemas/workflows.py`.
MAIL_ACCESS_VALUES = ("off", "standard", "confidential")
WORKFLOW_RUN_SOURCE_VALUES = ("bases", "mail", "calendar")  # `calendar`: spec 029

# The browser copilot (spec 042, migration 0025): mirrors of the literals of
# `app/schemas/copilot.py`. A site: a host name, never an address.
COPILOT_ACCESS_VALUES = ("off", "standard", "confidential")
SUPPORT_STATUS_VALUES = ("pending", "open", "refused", "ended")
SUPPORT_END_REASON_VALUES = (
    "stopped",
    "expired",
    "unanswered",
    "became_member",
    "organization_suspended",
    "operator_removed",
)
PAGE_LEVEL_VALUES = ("standard", "confidential")
MAX_SITE_LENGTH = 253

# Model rules of an organization (spec 003, FR-10): 1 to 50 allowed models, the default among them.
MAX_ALLOWED_MODELS = 50


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _site(column: str) -> str:
    return f"char_length({column}) BETWEEN 1 AND {MAX_SITE_LENGTH} AND {column} !~ '[^a-z0-9.:-]'"


def _ts(name: str, *, nullable: bool = False) -> Column[object]:
    return Column(name, DateTime(timezone=True), nullable=nullable)


def _drive_id(column: str, *, nullable: bool = False) -> str:
    check = f"{column} ~ '{DRIVE_ID_PATTERN}'"
    return f"{column} IS NULL OR {check}" if nullable else check


users = Table(
    "users",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("google_sub", Text, nullable=False, unique=True),
    Column("email", Text, nullable=False),
    Column("email_normalized", Text, nullable=False, index=True),
    Column("name", Text, nullable=False),
    Column("picture_url", Text),
    _ts("created_at"),
    _ts("last_login_at"),
)

sessions = Table(
    "sessions",
    metadata,
    Column("token_hash", LargeBinary, primary_key=True),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False, index=True),
    Column("csrf_token", Text, nullable=False),
    _ts("created_at"),
    _ts("last_seen_at"),
    _ts("revoked_at", nullable=True),
)

login_requests = Table(
    "login_requests",
    metadata,
    Column("token_hash", LargeBinary, primary_key=True),
    Column("state", Text, nullable=False),
    Column("nonce", Text, nullable=False),
    Column("code_verifier", Text, nullable=False),
    _ts("created_at"),
    _ts("expires_at"),
    _ts("consumed_at", nullable=True),
)

# A browser linked to a person (spec 042, ADR-0027, migration 0025). Global like `sessions`: the
# token is looked up before the person is known. It opens the routes of the copilot only, in any
# organization of the person: no right is written here. forge_app may change `token_hash`,
# `claimed_at`, `last_used_at` and `revoked_at` only.
copilot_links = Table(
    "copilot_links",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False, index=True),
    Column("name", Text, nullable=False),
    Column("challenge", LargeBinary, nullable=False),
    Column("code_hash", LargeBinary, nullable=False, unique=True),
    _ts("code_expires_at"),
    Column("token_hash", LargeBinary, unique=True),  # null until the extension claims it
    _ts("created_at"),
    _ts("claimed_at", nullable=True),
    _ts("last_used_at", nullable=True),
    _ts("revoked_at", nullable=True),
    # Spec 043 (FR-19, migration 0039): said when it is linked, never changed after.
    Column("may_act", Boolean, nullable=False, server_default=text("false")),
    CheckConstraint("char_length(name) BETWEEN 1 AND 60 AND btrim(name) <> ''", name="name"),
    CheckConstraint(
        "(token_hash IS NULL) = (claimed_at IS NULL) "
        "AND (token_hash IS NULL) = (last_used_at IS NULL)",
        name="claimed",
    ),
)

organizations = Table(
    "organizations",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("name", Text, nullable=False),
    _ts("created_at"),
    # Model rules (spec 003, migration 0003). Model ids are catalog ids, checked by the service
    # against the catalog (which is code, not a table): no foreign key.
    # No server default: the rules of a new organization are written by `services.organizations`
    # (FR-9); those of the organizations older than spec 003 were filled by migration 0003.
    Column("allowed_model_ids", ARRAY(Text), nullable=False),
    Column("default_model_id", Text, nullable=False),
    # Models permitted for confidential bases (spec 004, FR-53, migration 0004), a subset of the
    # allowed ones. No server default: written by `services.organizations` at creation (the
    # platform default if its data stay on the platform); existing rows filled by 0004.
    Column("confidential_model_ids", ARRAY(Text), nullable=False),
    # Monthly spending limits, in millionths of a dollar (spec 013, FR-1, migration 0012). No
    # server default: written by `services.organizations` at creation.
    Column("organization_limit_micros", BigInteger, nullable=False),
    Column("member_limit_micros", BigInteger, nullable=False),
    Column("guest_limit_micros", BigInteger, nullable=False),
    # Names are NOT unique: a unique constraint would reveal that an organization exists (FR-16).
    CheckConstraint(
        "char_length(name) BETWEEN 1 AND 100 AND btrim(name) <> ''", name="name_length"
    ),
    CheckConstraint(
        f"cardinality(allowed_model_ids) BETWEEN 1 AND {MAX_ALLOWED_MODELS} "
        "AND default_model_id = ANY (allowed_model_ids)",
        name="model_rules",
    ),
    CheckConstraint("confidential_model_ids <@ allowed_model_ids", name="confidential_models"),
    CheckConstraint(
        "organization_limit_micros >= 0 AND member_limit_micros >= 0 AND guest_limit_micros >= 0",
        name="spending_limits",
    ),
    # Sending a result to Google (spec 022, FR-14, migration 0018): allowed by default (Q6).
    Column("result_export_enabled", Boolean, nullable=False, server_default=text("true")),
    # Reading the mail of the people (spec 023, FR-22, migration 0019): cut by default (Q7).
    Column("mail_access", Text, nullable=False, server_default=text("'off'")),
    CheckConstraint(_in("mail_access", MAIL_ACCESS_VALUES), name="mail_access"),
    # Reading the calendar of the people (spec 029, FR-14, migration 0036): a setting apart.
    Column("calendar_access", Text, nullable=False, server_default=text("'off'")),
    CheckConstraint(_in("calendar_access", MAIL_ACCESS_VALUES), name="calendar_access"),
    # Sending emails (spec 041, FR-15, FR-18, migration 0038): off by default; the limits only go
    # down, from what the CHECK allows.
    Column("mail_sending", Text, nullable=False, server_default=text("'off'")),
    Column("mail_sending_domain", Text),
    Column("mail_batch_limit", Integer, nullable=False, server_default=text("30")),
    Column("mail_person_limit", Integer, nullable=False, server_default=text("50")),
    Column("mail_organization_limit", Integer, nullable=False, server_default=text("200")),
    CheckConstraint(
        f"{_in('mail_sending', MAIL_SENDING_VALUES)} "
        "AND (mail_sending <> 'domain' OR mail_sending_domain IS NOT NULL) "
        "AND (mail_sending_domain IS NULL OR (char_length(mail_sending_domain) BETWEEN 3 AND 253 "
        "AND mail_sending_domain !~ '[^a-z0-9.-]'))",
        name="mail_sending",
    ),
    CheckConstraint(
        "mail_batch_limit BETWEEN 1 AND 30 AND mail_person_limit BETWEEN 1 AND 50 "
        "AND mail_organization_limit BETWEEN 1 AND 200",
        name="mail_limits",
    ),
    # The browser copilot (spec 042, FR-20, migration 0025): cut by default (Q4).
    Column("copilot_access", Text, nullable=False, server_default=text("'off'")),
    CheckConstraint(_in("copilot_access", COPILOT_ACCESS_VALUES), name="copilot_access"),
    # Whether it may act on a page (spec 043, FR-1, migration 0039): off by default.
    Column("copilot_acts", Boolean, nullable=False, server_default=text("false")),
    # Spec 045 (migration 0040): emails may leave by a rule that their person activated.
    Column("mail_rules", Boolean, nullable=False, server_default=text("false")),
    # The files made from a result (spec 036, FR-15, migration 0031): allowed by default.
    Column("result_files_enabled", Boolean, nullable=False, server_default=text("true")),
    # The web (spec 037, FR-14, migration 0032): off by default. The sites are refused or, with
    # `web_only_listed`, the only ones.
    Column("web_enabled", Boolean, nullable=False, server_default=text("false")),
    Column("web_only_listed", Boolean, nullable=False, server_default=text("false")),
    Column("web_sites", ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")),
    # The public data of data.gouv.fr (spec 051, migration 0045): on by default.
    Column("public_data", Boolean, nullable=False, server_default=text("true")),
    CheckConstraint(
        "cardinality(web_sites) <= 200 AND array_position(web_sites, NULL) IS NULL "
        "AND array_to_string(web_sites, ' ') !~ '[^a-z0-9. -]'",
        name="web_sites",
    ),
    # The strength of its allowed models (spec 038, FR-6, migration 0033); null: the default one.
    Column("fast_model_id", Text),
    Column("balanced_model_id", Text),
    Column("strong_model_id", Text),
    CheckConstraint(
        "(fast_model_id IS NULL OR fast_model_id = ANY (allowed_model_ids)) "
        "AND (balanced_model_id IS NULL OR balanced_model_id = ANY (allowed_model_ids)) "
        "AND (strong_model_id IS NULL OR strong_model_id = ANY (allowed_model_ids))",
        name="model_ranks",
    ),
    # Its deletion (spec 030, migration 0026): asked, then due fourteen days later. Suspended in
    # between. `deletion_started_at` belongs to the erasure: the API cannot write it.
    Column("deletion_requested_by", Uuid, ForeignKey("users.id"), nullable=True),
    _ts("deletion_requested_at", nullable=True),
    _ts("deletion_due_at", nullable=True),
    _ts("deletion_started_at", nullable=True),
    CheckConstraint(
        "num_nonnulls(deletion_requested_by, deletion_requested_at, deletion_due_at) IN (0, 3) "
        "AND (deletion_due_at IS NULL OR deletion_due_at > deletion_requested_at) "
        "AND (deletion_started_at IS NULL OR deletion_due_at IS NOT NULL)",
        name="deletion",
    ),
    Index(
        "ix_organizations_deletion_due_at",
        "deletion_due_at",
        postgresql_where=text("deletion_due_at IS NOT NULL"),
    ),
)

# The proof of an erasure (spec 030, FR-15), for 365 days: of no organization any more, and out of
# reach of the API and of the worker.
erased_organizations = Table(
    "erased_organizations",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("requested_by", Uuid, nullable=False),
    _ts("requested_at"),
    _ts("erased_at"),
)

# The sites whose pages the organization refuses (spec 042, FR-21), beside the list of Forge.
copilot_forbidden_sites = Table(
    "copilot_forbidden_sites",
    metadata,
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    Column("site", Text, nullable=False),
    PrimaryKeyConstraint("organization_id", "site"),
    CheckConstraint(_site("site"), name="site"),
)

# The only sites where the copilot may act (spec 043, FR-1, migration 0039).
copilot_action_sites = Table(
    "copilot_action_sites",
    metadata,
    Column(
        "organization_id",
        Uuid,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("site", Text, nullable=False),
    PrimaryKeyConstraint("organization_id", "site"),
    CheckConstraint(_site("site"), name="site"),
)

# What an Owner gives to an operator of the platform, who may then ask for an access (spec 031,
# FR-5, migration 0027). Kept as it is: an Owner reads it again, and alone it opens nothing.
support_codes = Table(
    "support_codes",
    metadata,
    Column("organization_id", Uuid, ForeignKey("organizations.id"), primary_key=True),
    Column("code", Text, nullable=False, unique=True),
    _ts("created_at"),
    CheckConstraint("code ~ '^[0-9A-Z]{26}$'", name="code"),
)

# A request for a support access (spec 031), written by `app_request_support` only. Without an
# organization when its code led nowhere: no policy of forge_app ever shows such a row.
support_requests = Table(
    "support_requests",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, ForeignKey("organizations.id")),
    Column("operator_user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("operator_email", Text, nullable=False),
    Column("code_hash", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("hours", Integer, nullable=False),
    Column("status", Text, nullable=False),
    _ts("created_at"),
    _ts("expires_at"),  # of the request, then of the access
    _ts("decided_at", nullable=True),
    Column("decided_by", Uuid, ForeignKey("users.id")),
    _ts("ended_at", nullable=True),
    Column("ended_by", Uuid, ForeignKey("users.id")),
    Column("end_reason", Text),
    CheckConstraint("char_length(reason) BETWEEN 10 AND 300", name="reason_length"),
    CheckConstraint("hours IN (1, 24, 72)", name="hours"),
    CheckConstraint("code_hash ~ '^[0-9a-f]{64}$'", name="code_hash"),
    CheckConstraint(
        f"{_in('status', SUPPORT_STATUS_VALUES)} "
        "AND (status <> 'pending' OR decided_at IS NULL) "
        "AND (status NOT IN ('open', 'refused') OR decided_at IS NOT NULL) "
        "AND (organization_id IS NOT NULL OR decided_at IS NULL) "
        "AND (decided_at IS NULL) = (decided_by IS NULL) "
        "AND (status = 'ended') = (ended_at IS NOT NULL) "
        "AND (status = 'ended') = (end_reason IS NOT NULL)",
        name="status",
    ),
    CheckConstraint(
        f"end_reason IS NULL OR {_in('end_reason', SUPPORT_END_REASON_VALUES)}", name="end_reason"
    ),
    Index(
        "uq_support_requests_live",
        "organization_id",
        "operator_user_id",
        unique=True,
        postgresql_where=text("status IN ('pending', 'open')"),
    ),
    Index("ix_support_requests_operator_user_id_created_at", "operator_user_id", "created_at"),
)

memberships = Table(
    "memberships",
    metadata,
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False, index=True),
    Column("role", Text, nullable=False),
    _ts("created_at"),
    _ts("updated_at"),
    # The person's particular monthly limit (spec 013, FR-4); null: the limit of her role.
    Column("spending_limit_micros", BigInteger),
    PrimaryKeyConstraint("organization_id", "user_id"),
    CheckConstraint(_in("role", ROLE_VALUES), name="role"),
    CheckConstraint("spending_limit_micros >= 0", name="spending_limit"),
)

invitations = Table(
    "invitations",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    Column("email_normalized", Text, nullable=False, index=True),
    Column("role", Text, nullable=False),
    Column("invited_by", Uuid, ForeignKey("users.id"), nullable=False),
    _ts("created_at"),
    _ts("expires_at"),
    Column("status", Text, nullable=False),
    _ts("decided_at", nullable=True),
    Column("decided_by", Uuid, ForeignKey("users.id")),
    CheckConstraint(_in("role", ROLE_VALUES), name="role"),
    CheckConstraint(_in("status", INVITATION_STATUS_VALUES), name="status"),
    # At most one pending invitation per (organization, email); decided ones are history.
    Index(
        "uq_invitations_pending_email",
        "organization_id",
        "email_normalized",
        unique=True,
        postgresql_where=text("status = 'pending'"),
    ),
)

conversations = Table(
    "conversations",
    metadata,
    Column("id", Uuid, primary_key=True),  # = LangGraph thread_id
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("agent_name", Text, nullable=False),
    _ts("created_at"),
    # Fixed at creation (FR-18): only the title and last message timestamp may be updated.
    Column("model_id", Text, nullable=False),
    # Spec 009 (migration 0010): the configured agent of the conversation, whose `agent_name` is
    # then `configured`. Null for a built-in agent, and once the configured agent is deleted.
    Column("configured_agent_id", Uuid),
    # Spec 015 (migration 0024): the trial of the draft of this agent, deleted with the draft; its
    # `configured_agent_id` is null, so no one finds it as a conversation with the agent.
    Column("trial_agent_id", Uuid, unique=True),
    Column("tool_server_id", Uuid),
    Column("had_tool_server", Boolean, nullable=False, server_default=text("false")),
    Column("title", Text),
    Column("title_key", Text),
    _ts("last_message_at"),
    _ts("unasked_until", nullable=True),
    # Spec 042 (migration 0025): started by the browser copilot, the only ones its link continues.
    Column("from_copilot", Boolean, nullable=False, server_default=text("false")),
    # Spec 038 (migration 0033): the strengths of the organization choose the model of its tasks.
    Column("automatic", Boolean, nullable=False, server_default=text("false")),
    # Spec 040 (migration 0035): something confidential was read in this discussion with « Forge »;
    # a trigger keeps it so.
    Column("confidential", Boolean, nullable=False, server_default=text("false")),
    CheckConstraint("title IS NULL OR char_length(title) BETWEEN 1 AND 100", name="title_length"),
    CheckConstraint("(title IS NULL) = (title_key IS NULL)", name="title_pair"),
    Index(
        "ix_conversations_history",
        "organization_id",
        "user_id",
        text("last_message_at DESC"),
        text("id DESC"),
    ),
    Index("ix_conversations_last_message_at", "last_message_at"),
    Index("ix_conversations_organization_id_user_id", "organization_id", "user_id"),
    Index(
        "ix_conversations_organization_id_configured_agent_id",
        "organization_id",
        "configured_agent_id",
        postgresql_where=text("configured_agent_id IS NOT NULL"),
    ),
    ForeignKeyConstraint(
        ["organization_id", "configured_agent_id"],
        ["configured_agents.organization_id", "configured_agents.id"],
        ondelete="SET NULL (configured_agent_id)",
    ),
    CheckConstraint(
        f"configured_agent_id IS NULL OR agent_name = '{CONFIGURED_AGENT_NAME}'",
        name="configured_agent",
    ),
    ForeignKeyConstraint(
        ["organization_id", "trial_agent_id"],
        ["configured_agent_drafts.organization_id", "configured_agent_drafts.agent_id"],
        ondelete="CASCADE",
        name="fk_conversations_trial",
    ),
    CheckConstraint(
        f"trial_agent_id IS NULL OR (agent_name = '{CONFIGURED_AGENT_NAME}' "
        "AND configured_agent_id IS NULL)",
        name="trial",
    ),
    ForeignKeyConstraint(
        ["organization_id", "tool_server_id"],
        ["tool_servers.organization_id", "tool_servers.id"],
        ondelete="SET NULL (tool_server_id)",
    ),
    CheckConstraint(
        "tool_server_id IS NULL OR (agent_name = 'assistant' AND had_tool_server)",
        name="tool_server",
    ),
    # Target of the composite foreign keys of the conversation tables (spec 004, migration 0005):
    # a row of a conversation carries its organization and its owner.
    UniqueConstraint("organization_id", "user_id", "id"),
)

audit_events = Table(
    "audit_events",
    metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    _ts("occurred_at"),
    Column("actor_user_id", Uuid, ForeignKey("users.id")),
    Column("action", Text, nullable=False),
    Column("target_type", Text),
    Column("target_id", Text),
    Column("outcome", Text, nullable=False),
    Column("details", JSONB, nullable=False),
    CheckConstraint(_in("outcome", AUDIT_OUTCOME_VALUES), name="outcome"),
    CheckConstraint(
        f"target_type IS NULL OR {_in('target_type', AUDIT_TARGET_TYPE_VALUES)}",
        name="target_type",
    ),
    # Newest-first pagination within an organization (`before_id`).
    Index("ix_audit_events_organization_id_id", "organization_id", "id"),
    # The failures shown by the support sheet (spec 031, migration 0027).
    Index(
        "ix_audit_events_errors",
        "organization_id",
        "id",
        postgresql_where=text("outcome = 'error'"),
    ),
    # The launches of a method by one person (spec 039, migration 0034).
    Index(
        "ix_audit_events_methods",
        "organization_id",
        "actor_user_id",
        postgresql_where=text("details ? 'method_id'"),
    ),
)

# --- Knowledge bases (spec 004, migration 0004) ----------------------------------------------

knowledge_bases = Table(
    "knowledge_bases",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    Column("name", Text, nullable=False),
    Column("level", Text, nullable=False),
    Column("created_by", Uuid, ForeignKey("users.id"), nullable=False),
    _ts("created_at"),
    _ts("updated_at"),
    # Target of the composite foreign keys: a row that points at a base carries its organization.
    UniqueConstraint("organization_id", "id"),
    # Names are NOT unique (FR-1, AC-3).
    CheckConstraint(
        "char_length(name) BETWEEN 1 AND 100 AND btrim(name) <> ''", name="name_length"
    ),
    CheckConstraint(_in("level", KNOWLEDGE_BASE_LEVEL_VALUES), name="level"),
)

knowledge_base_members = Table(
    "knowledge_base_members",
    metadata,
    Column("organization_id", Uuid, nullable=False),
    Column("knowledge_base_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("role", Text, nullable=False),
    # Set when an organization Owner or Admin added themselves (FR-12); shown to every member.
    _ts("added_as_admin_at", nullable=True),
    _ts("created_at"),
    _ts("updated_at"),
    PrimaryKeyConstraint("knowledge_base_id", "user_id"),
    ForeignKeyConstraint(
        ["organization_id", "knowledge_base_id"],
        ["knowledge_bases.organization_id", "knowledge_bases.id"],
        ondelete="CASCADE",
    ),
    # A member of a base is a member of its organization (FR-6). No CASCADE: leaving the
    # organization revokes the base memberships explicitly, with their audit entries.
    ForeignKeyConstraint(
        ["organization_id", "user_id"],
        ["memberships.organization_id", "memberships.user_id"],
    ),
    CheckConstraint(_in("role", KNOWLEDGE_BASE_ROLE_VALUES), name="role"),
    Index("ix_knowledge_base_members_organization_id_user_id", "organization_id", "user_id"),
)

documents = Table(
    "documents",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("knowledge_base_id", Uuid),
    Column("conversation_id", Uuid),
    Column("attachment_level", Text),
    # The name as given (FR-19): data, never a path; `name_key` = lower(NFC(name)), by the code.
    Column("name", Text, nullable=False),
    Column("name_key", Text, nullable=False),
    Column("media_type", Text, nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("sha256", Text, nullable=False),  # lowercase hexadecimal
    Column("status", Text, nullable=False),
    Column("error_reason", Text),
    Column("page_count", Integer),
    # Who uploaded it: a user (not a membership), so the document stays when they leave. None
    # for a Drive document (spec 006), which has its Drive item instead.
    Column("uploaded_by", Uuid, ForeignKey("users.id")),
    _ts("created_at"),
    _ts("updated_at"),
    _ts("indexed_at", nullable=True),
    # Spec 006 (migration 0006): the Drive file a document comes from; one document per file.
    Column("drive_item_id", Uuid, unique=True),
    # Spec 011: the policy of the vectors currently published, separate from the next refresh.
    Column("embedding_input_policy", Text, nullable=False, server_default=text("'raw-v1'")),
    Column("embedding_context_stale", Boolean, nullable=False, server_default=text("false")),
    # Spec 028 (migration 0023): what its previews weigh, and when they were last made, whatever
    # came out of it (None: never tried).
    Column("preview_bytes", BigInteger, nullable=False, server_default=text("0")),
    _ts("previews_made_at", nullable=True),
    # Spec 047 (migration 0041): a file read at once, without a job nor a vector, and its end.
    Column("reading", Text, nullable=False, server_default=text("'indexed'")),
    _ts("expires_at", nullable=True),
    # Migration 0045: `schemas.origins.Origin`, never for a file of the person (specs 051, 052).
    Column("origin", JSONB(none_as_null=True)),
    CheckConstraint(
        "origin IS NULL OR (drive_item_id IS NULL AND jsonb_typeof(origin) = 'object' "
        "AND pg_column_size(origin) <= 8000)",
        name="origin",
    ),
    CheckConstraint(
        "reading IN ('immediate', 'indexed') "
        "AND (reading = 'immediate') = (expires_at IS NOT NULL) "
        "AND (reading = 'indexed' OR conversation_id IS NOT NULL)",
        name="reading",
    ),
    # Targets of the composite foreign keys: a row that points at a document carries the
    # document's organization (jobs), and its base too (chunks).
    UniqueConstraint("organization_id", "id"),
    UniqueConstraint("organization_id", "knowledge_base_id", "id"),
    UniqueConstraint(
        "organization_id", "uploaded_by", "conversation_id", "id", name="uq_documents_attachment"
    ),
    ForeignKeyConstraint(
        ["organization_id", "uploaded_by", "conversation_id"],
        ["conversations.organization_id", "conversations.user_id", "conversations.id"],
        ondelete="CASCADE",
        name="fk_documents_conversations",
    ),
    CheckConstraint(
        "(knowledge_base_id IS NULL) <> (conversation_id IS NULL)", name="base_or_conversation"
    ),
    CheckConstraint(
        "(conversation_id IS NULL) = (attachment_level IS NULL) "
        "AND attachment_level IN ('standard', 'confidential') "
        "AND (conversation_id IS NULL OR (uploaded_by IS NOT NULL AND drive_item_id IS NULL))",
        name="attachment",
    ),
    ForeignKeyConstraint(
        ["organization_id", "knowledge_base_id"],
        ["knowledge_bases.organization_id", "knowledge_bases.id"],
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["organization_id", "drive_item_id"],
        ["drive_items.organization_id", "drive_items.id"],
        ondelete="CASCADE",
    ),
    # Uploaded (an uploader) or from Drive (an item), never both nor neither.
    CheckConstraint(
        "(drive_item_id IS NULL) = (uploaded_by IS NOT NULL)", name="uploaded_by_or_drive_item"
    ),
    CheckConstraint("char_length(name) BETWEEN 1 AND 255", name="name_length"),
    CheckConstraint(_in("media_type", MEDIA_TYPE_VALUES), name="media_type"),
    CheckConstraint(_in("status", DOCUMENT_STATUS_VALUES), name="status"),
    CheckConstraint(
        "embedding_input_policy IN ('raw-v1', 'context-v1')", name="embedding_input_policy"
    ),
    # A closed reason (FR-28), given exactly when the document is in error.
    CheckConstraint(
        f"(status = 'error') = (error_reason IS NOT NULL) "
        f"AND (error_reason IS NULL OR {_in('error_reason', DOCUMENT_ERROR_REASON_VALUES)})",
        name="error_reason",
    ),
    CheckConstraint("size_bytes >= 0", name="size_bytes"),
    CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256"),
    CheckConstraint("page_count IS NULL OR page_count >= 0", name="page_count"),
    CheckConstraint(
        "preview_bytes >= 0 AND (drive_item_id IS NULL OR preview_bytes = 0)",
        name="preview_bytes",
    ),
)
Index(
    "ix_documents_expires_at",
    documents.c.expires_at,
    postgresql_where=documents.c.expires_at.is_not(None),
)
# Attachment names and content are unique only within their conversation.
Index(
    "uq_documents_conversation_name_key",
    documents.c.conversation_id,
    documents.c.name_key,
    unique=True,
    postgresql_where=documents.c.conversation_id.is_not(None),
)
Index(
    "uq_documents_conversation_sha256",
    documents.c.conversation_id,
    documents.c.sha256,
    unique=True,
    postgresql_where=documents.c.conversation_id.is_not(None),
)
Index(
    "ix_documents_attachments",
    documents.c.organization_id,
    documents.c.uploaded_by,
    postgresql_where=documents.c.conversation_id.is_not(None),
)
# The documents of a base, newest first (pagination `before`).
Index(
    "ix_documents_knowledge_base_id_created_at_id",
    documents.c.knowledge_base_id,
    documents.c.created_at.desc(),
    documents.c.id,
)
# FR-21, AC-28: duplicates are refused within a base, never across bases; for uploaded
# documents only (spec 006, FR-29: two Drive files of one folder may share a name or a content).
Index(
    "uq_documents_knowledge_base_id_name_key",
    documents.c.knowledge_base_id,
    documents.c.name_key,
    unique=True,
    postgresql_where=documents.c.drive_item_id.is_(None),
)
Index(
    "uq_documents_knowledge_base_id_sha256",
    documents.c.knowledge_base_id,
    documents.c.sha256,
    unique=True,
    postgresql_where=documents.c.drive_item_id.is_(None),
)

# Ingestion queue (plan P1): one job per document, created in the upload's transaction. Reserved
# by the worker through `app_claim_ingestion_job` only (migration 0004, owner forge_dispatcher).
ingestion_jobs = Table(
    "ingestion_jobs",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("document_id", Uuid, nullable=False, unique=True),
    Column("attempts", Integer, nullable=False),
    Column("lease_token", Uuid),
    _ts("lease_expires_at", nullable=True),
    _ts("created_at"),
    # Spec 006 (plan P8): a deferred job waits until `available_at` (None: available now), and
    # counts its deferrals (a failure of Google consumes no attempt).
    _ts("available_at", nullable=True),
    Column("deferrals", Integer, nullable=False, server_default=text("0")),
    Column("kind", Text, nullable=False, server_default=text("'content'")),
    Column("for_attachment", Boolean, nullable=False, server_default=text("false")),
    ForeignKeyConstraint(
        ["organization_id", "document_id"],
        ["documents.organization_id", "documents.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint("attempts >= 0", name="attempts"),
    CheckConstraint("(lease_token IS NULL) = (lease_expires_at IS NULL)", name="lease"),
    CheckConstraint("deferrals >= 0", name="deferrals"),
    CheckConstraint("kind IN ('content', 'context', 'previews')", name="kind"),
    # Jobs never reserved, oldest first (an expired lease is found by the same query); a
    # deferred job is skipped until `available_at`.
    Index(
        "ix_ingestion_jobs_created_at_id_available_at",
        "created_at",
        "id",
        "available_at",
        postgresql_where=text("lease_expires_at IS NULL"),
    ),
)

# Passages of the indexed documents (plan P9), written by the worker only (all at once), read by
# the search. Deleting a document or a base deletes them (CASCADE).
# Spec 028 (migration 0023, ADR-0023): JPEGs made again by the reading child, never the original
# nor its metadata. Read by whoever may read the document (policy), deleted with it.
document_previews = Table(
    "document_previews",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("document_id", Uuid, nullable=False),
    Column("page", Integer, nullable=False),
    Column("kind", Text, nullable=False),
    Column("media_type", Text, nullable=False),
    Column("width", Integer, nullable=False),
    Column("height", Integer, nullable=False),
    Column("content", LargeBinary, nullable=False),
    Column(
        "size_bytes", Integer, Computed("octet_length(content)", persisted=True), nullable=False
    ),
    _ts("created_at"),
    UniqueConstraint(
        "organization_id", "document_id", "kind", "page", name="uq_document_previews_page"
    ),
    ForeignKeyConstraint(
        ["organization_id", "document_id"],
        ["documents.organization_id", "documents.id"],
        ondelete="CASCADE",
        name="fk_document_previews_documents",
    ),
    CheckConstraint("page >= 1", name="page"),
    CheckConstraint(_in("kind", PREVIEW_KIND_VALUES), name="kind"),
    CheckConstraint("media_type = 'image/jpeg'", name="media_type"),
    CheckConstraint("octet_length(content) BETWEEN 4 AND 1048576", name="size"),
    CheckConstraint("substring(content FROM 1 FOR 3) = '\\xffd8ff'::bytea", name="jpeg"),
    CheckConstraint(
        "width >= 1 AND height >= 1 "
        "AND greatest(width, height) <= CASE kind WHEN 'page' THEN 1600 ELSE 320 END",
        name="dimensions",
    ),
)

chunks = Table(
    "chunks",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("knowledge_base_id", Uuid),
    Column("conversation_id", Uuid),
    Column("user_id", Uuid),
    Column("document_id", Uuid, nullable=False),
    Column("ordinal", Integer, nullable=False),  # 0, 1, 2… in the document
    Column("text", Text, nullable=False),  # source text for citations and embedding input
    Column("heading_path", ARRAY(Text), nullable=False),
    Column("page_start", Integer),
    Column("page_end", Integer),
    Column("location_kind", Text, nullable=False),
    Column("token_count", Integer, nullable=False),
    # Both missing for a passage of a file read at once (spec 047), and for it only.
    Column("embedding", Vector(EMBEDDING_DIMENSION)),
    Column("embedding_model", Text),  # name@revision (FR-32)
    _ts("created_at"),
    # Spec 007 (migration 0008, ADR-0008): the exact words of the passage, its document's name and
    # its headings, computed by the SQL function `app_search_vector` only. NULL only for a passage
    # written before 0008 and not yet backfilled.
    Column("search_vector", TSVECTOR),
    UniqueConstraint("document_id", "ordinal"),
    CheckConstraint(
        "(knowledge_base_id IS NULL) <> (conversation_id IS NULL)", name="base_or_conversation"
    ),
    CheckConstraint("(conversation_id IS NULL) = (user_id IS NULL)", name="attachment"),
    CheckConstraint(
        "(embedding IS NULL) = (embedding_model IS NULL) "
        "AND (embedding IS NOT NULL OR conversation_id IS NOT NULL)",
        name="vector",
    ),
    ForeignKeyConstraint(
        ["organization_id", "user_id", "conversation_id", "document_id"],
        [
            "documents.organization_id",
            "documents.uploaded_by",
            "documents.conversation_id",
            "documents.id",
        ],
        ondelete="CASCADE",
        name="fk_chunks_attachments",
    ),
    Index(
        "ix_chunks_conversation",
        "organization_id",
        "conversation_id",
        postgresql_where=text("conversation_id IS NOT NULL"),
    ),
    # In its document's base and organization (the search filters on the passage's base).
    ForeignKeyConstraint(
        ["organization_id", "knowledge_base_id", "document_id"],
        ["documents.organization_id", "documents.knowledge_base_id", "documents.id"],
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["organization_id", "knowledge_base_id"],
        ["knowledge_bases.organization_id", "knowledge_bases.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint(_in("location_kind", LOCATION_KIND_VALUES), name="location_kind"),
    CheckConstraint(
        "(page_start IS NULL) = (page_end IS NULL) "
        "AND (page_start IS NULL OR (page_start >= 1 AND page_end >= page_start))",
        name="pages",
    ),
    CheckConstraint("ordinal >= 0", name="ordinal"),
    CheckConstraint("token_count >= 0", name="token_count"),
    CheckConstraint("char_length(text) > 0", name="text"),
    # NOT VALID in the database (migration 0008): enforced on every new or updated passage, the
    # passages written before 0008 allowed without terms until the backfill.
    CheckConstraint("search_vector IS NOT NULL", name="search_vector"),
    # Nearest passages by cosine distance (`<=>`); filtered exact scan by organization and base.
    Index(
        "ix_chunks_embedding",
        "embedding",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    ),
    Index("ix_chunks_organization_id_knowledge_base_id", "organization_id", "knowledge_base_id"),
    # Spec 007: the search by the exact words, and the passages still to backfill.
    Index("ix_chunks_search_vector", "search_vector", postgresql_using="gin"),
    Index(
        "ix_chunks_search_pending",
        "organization_id",
        postgresql_where=text("search_vector IS NULL"),
    ),
)

# The state of the backfill of the search terms (spec 007, migration 0008, plan P9): one row per
# organization that had passages at the migration, filled by the migration only; read and updated
# by the worker (its counter and its end), read across organizations through
# `app_search_backfill_status` (owner forge_dispatcher). Never shown to an organization (forge_app
# has no right on it, FR-20). Identifiers and counters only.
search_backfill = Table(
    "search_backfill",
    metadata,
    Column(
        "organization_id",
        Uuid,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("remaining", Integer, nullable=False),
    _ts("completed_at", nullable=True),  # the injected clock of the worker, once none is left
    CheckConstraint("remaining >= 0", name="remaining"),
    CheckConstraint("completed_at IS NULL OR remaining = 0", name="completed"),
)

# --- Drive connector (spec 006, migration 0006) ------------------------------------------------

# A Drive folder mounted on a knowledge base (plan P5): its schedule, its lease (taken through
# `app_claim_drive_mount` only), its holder and its state. A reason, a suspension date and a
# purge date are given if and only if it is suspended.
drive_mounts = Table(
    "drive_mounts",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("knowledge_base_id", Uuid, nullable=False),
    Column("folder_id", Text, nullable=False),
    Column("drive_id", Text),  # the shared drive of the folder, if any
    Column("folder_name", Text, nullable=False),
    Column("ancestor_ids", ARRAY(Text), nullable=False),
    # A user, not a membership: a holder who leaves the organization suspends the mount (FR-17).
    Column("holder_user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("created_by", Uuid, ForeignKey("users.id"), nullable=False),
    _ts("created_at"),
    Column("state", Text, nullable=False),
    Column("suspension_reason", Text),
    _ts("suspended_at", nullable=True),
    _ts("purge_at", nullable=True),
    Column("page_token", Text),  # where the changes journal of Drive resumes
    Column("reconcile_pending", Boolean, nullable=False),
    Column("reconcile_generation", Integer, nullable=False),
    _ts("last_success_at", nullable=True),
    _ts("next_sync_at"),
    _ts("sync_requested_at", nullable=True),
    _ts("last_manual_request_at", nullable=True),
    _ts("delayed_until", nullable=True),
    Column("delay_count", Integer, nullable=False),
    Column("limit_reached", Text),
    Column("sync_lease_token", Uuid),
    _ts("sync_lease_expires_at", nullable=True),
    # Target of the composite foreign keys: a row that points at a mount carries its organization.
    UniqueConstraint("organization_id", "id"),
    UniqueConstraint("knowledge_base_id", "folder_id"),
    ForeignKeyConstraint(
        ["organization_id", "knowledge_base_id"],
        ["knowledge_bases.organization_id", "knowledge_bases.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint(_drive_id("folder_id"), name="folder_id"),
    CheckConstraint(_drive_id("drive_id", nullable=True), name="drive_id"),
    CheckConstraint("char_length(folder_name) <= 255", name="folder_name"),
    CheckConstraint(
        f"{_in('state', DRIVE_MOUNT_STATE_VALUES)} "
        "AND (state = 'suspended') = (suspension_reason IS NOT NULL) "
        "AND (state = 'suspended') = (suspended_at IS NOT NULL) "
        "AND (state = 'suspended') = (purge_at IS NOT NULL) "
        "AND (suspension_reason IS NULL OR "
        f"{_in('suspension_reason', DRIVE_SUSPENSION_REASON_VALUES)})",
        name="state",
    ),
    CheckConstraint("(sync_lease_token IS NULL) = (sync_lease_expires_at IS NULL)", name="lease"),
    CheckConstraint(
        f"limit_reached IS NULL OR {_in('limit_reached', DRIVE_LIMIT_VALUES)}",
        name="limit_reached",
    ),
    CheckConstraint("reconcile_generation >= 0 AND delay_count >= 0", name="counters"),
    # The worker's policy on the Drive connections: the mounts a user holds in an organization.
    Index("ix_drive_mounts_organization_id_holder_user_id", "organization_id", "holder_user_id"),
)

# The mirror of a mounted folder (plan P6): one row per folder and per file of its scope, with
# the copied permissions and the closed reason of an ignored file. Written by the worker only.
drive_items = Table(
    "drive_items",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("mount_id", Uuid, nullable=False),
    Column("file_id", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("parent_file_id", Text),
    Column("depth", Integer, nullable=False),
    Column("name", Text, nullable=False),  # data from Drive, never shown as anything but text
    Column("path", ARRAY(Text), nullable=False),
    Column("mime_type", Text, nullable=False),
    Column("size_bytes", BigInteger),
    Column("remote_version", Text),
    Column("indexed_version", Text),
    Column("content_fingerprint", Text),
    Column("acl_emails", ARRAY(Text), nullable=False),
    Column("acl_uncertain", Boolean, nullable=False),
    Column("skip_reason", Text),
    Column("listed", Boolean, nullable=False),  # folders: their content has been listed
    Column("seen_generation", Integer, nullable=False),
    _ts("updated_at"),
    UniqueConstraint("organization_id", "id"),
    # FR-22: a Drive file never gives two documents of a mount.
    UniqueConstraint("mount_id", "file_id"),
    ForeignKeyConstraint(
        ["organization_id", "mount_id"],
        ["drive_mounts.organization_id", "drive_mounts.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint(_drive_id("file_id"), name="file_id"),
    CheckConstraint(_drive_id("parent_file_id", nullable=True), name="parent_file_id"),
    CheckConstraint(_in("kind", DRIVE_ITEM_KIND_VALUES), name="kind"),
    CheckConstraint(
        "skip_reason IS NULL OR "
        f"(kind = 'file' AND {_in('skip_reason', DRIVE_SKIP_REASON_VALUES)})",
        name="skip_reason",
    ),
    CheckConstraint(
        "depth >= 0 AND seen_generation >= 0 AND (size_bytes IS NULL OR size_bytes >= 0)",
        name="counters",
    ),
    Index("ix_drive_items_mount_id_parent_file_id", "mount_id", "parent_file_id"),
    Index("ix_drive_items_mount_id_path", "mount_id", "path"),
)

# The decision of a live check of a reader's access to a Drive file (plan P12), kept
# `DRIVE_ACCESS_CACHE_SECONDS` for the same connection generation; organization AND user.
drive_access_checks = Table(
    "drive_access_checks",
    metadata,
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("connection_id", Uuid, nullable=False),
    Column("file_id", Text, nullable=False),
    Column("allowed", Boolean, nullable=False),
    _ts("checked_at"),
    PrimaryKeyConstraint("organization_id", "user_id", "file_id"),
    CheckConstraint(_drive_id("file_id"), name="file_id"),
)

# Personal tables (spec 006, ADR-0007 decision 4): a third scope, besides the global and the
# organization tables. A row belongs to a person, not to an organization (no `organization_id`);
# RLS is forced and the policy of forge_app is `user_id = app_current_user()`.

# The Drive connection of a person (FR-7): one per person; `connection_id` names its generation.
# The refresh token is stored encrypted only (Fernet, plan P3); access tokens are never written.
drive_connections = Table(
    "drive_connections",
    metadata,
    Column("user_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("connection_id", Uuid, nullable=False, unique=True),
    Column("google_sub", Text, nullable=False),
    Column("google_email", Text, nullable=False),
    Column("refresh_token_ciphertext", LargeBinary, nullable=False),
    Column("status", Text, nullable=False),
    _ts("granted_at"),
    _ts("updated_at"),
    CheckConstraint(_in("status", DRIVE_CONNECTION_STATUS_VALUES), name="status"),
)

# An authorization in progress (plan P2): bound to the person and her session (hashes only),
# single use, 10 minutes. Spec 022 (migration 0018): for the Drive connection (`read`) or for
# the authorization to send (`export`).
drive_authorization_requests = Table(
    "drive_authorization_requests",
    metadata,
    Column("token_hash", LargeBinary, primary_key=True),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False, index=True),
    Column("session_token_hash", LargeBinary, nullable=False),
    Column("state", Text, nullable=False),
    Column("nonce", Text, nullable=False),
    Column("code_verifier", Text, nullable=False),
    _ts("created_at"),
    _ts("expires_at"),
    Column("purpose", Text, nullable=False, server_default=text("'read'")),
    CheckConstraint(_in("purpose", DRIVE_AUTHORIZATION_PURPOSE_VALUES), name="purpose"),
)

# The authorization to send of a person (spec 022, ADR-0018): `drive.file` only, a copy of
# `drive_connections` and never mixed with it (FR-19). forge_worker has no right on it.
drive_export_connections = Table(
    "drive_export_connections",
    metadata,
    Column("user_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("connection_id", Uuid, nullable=False, unique=True),
    Column("google_sub", Text, nullable=False),
    Column("google_email", Text, nullable=False),
    Column("refresh_token_ciphertext", LargeBinary, nullable=False),
    Column("status", Text, nullable=False),
    _ts("granted_at"),
    _ts("updated_at"),
    CheckConstraint(_in("status", DRIVE_CONNECTION_STATUS_VALUES), name="status"),
)

# The authorization to read the mail of a person (spec 023, ADR-0019): `gmail.readonly` only, the
# same columns, never mixed with the two others (FR-4). forge_worker and forge_expiry have no right
# on it.
gmail_connections = Table(
    "gmail_connections",
    metadata,
    Column("user_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("connection_id", Uuid, nullable=False, unique=True),
    Column("google_sub", Text, nullable=False),
    Column("google_email", Text, nullable=False),
    Column("refresh_token_ciphertext", LargeBinary, nullable=False),
    Column("status", Text, nullable=False),
    _ts("granted_at"),
    _ts("updated_at"),
    CheckConstraint(_in("status", DRIVE_CONNECTION_STATUS_VALUES), name="status"),
)

# The authorization to read the calendar of a person (spec 029, ADR-0032, migration 0036): the same
# columns and the same rules.
calendar_connections = Table(
    "calendar_connections",
    metadata,
    Column("user_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("connection_id", Uuid, nullable=False, unique=True),
    Column("google_sub", Text, nullable=False),
    Column("google_email", Text, nullable=False),
    Column("refresh_token_ciphertext", LargeBinary, nullable=False),
    Column("status", Text, nullable=False),
    _ts("granted_at"),
    _ts("updated_at"),
    CheckConstraint(_in("status", DRIVE_CONNECTION_STATUS_VALUES), name="status"),
)

# The authorization to send an email in the name of a person (spec 041, ADR-0034, migration 0038):
# `gmail.send` only, the same columns and the same rules.
gmail_send_connections = Table(
    "gmail_send_connections",
    metadata,
    Column("user_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("connection_id", Uuid, nullable=False, unique=True),
    Column("google_sub", Text, nullable=False),
    Column("google_email", Text, nullable=False),
    Column("refresh_token_ciphertext", LargeBinary, nullable=False),
    Column("status", Text, nullable=False),
    _ts("granted_at"),
    _ts("updated_at"),
    CheckConstraint(_in("status", DRIVE_CONNECTION_STATUS_VALUES), name="status"),
)

# --- Configured agents (spec 009, migration 0010, ADR-0012) -------------------------------------

# A configured agent: a row run by the `rag` graph with the rights of the person who asks, never
# its owner's. forge_app may change neither its kind, its id, its organization nor `created_at`.
configured_agents = Table(
    "configured_agents",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    Column("owner_user_id", Uuid),  # None: « ownerless » (FR-19)
    Column("kind", Text, nullable=False),
    Column("name", Text, nullable=False),  # NOT unique (FR-2)
    Column("description", Text, nullable=False),  # "" if none
    Column("instructions", Text, nullable=False),  # untrusted; "" if none
    Column("default_model_id", Text),  # a catalog id, checked by the service
    Column("shared_with_organization", Boolean, nullable=False),
    # Spec 015: this row IS the published version; its number, and its suggested questions.
    Column("version", Integer, nullable=False, server_default=text("1")),
    Column("suggested_questions", ARRAY(Text), nullable=False, server_default=text("'{}'")),
    _ts("created_at"),
    _ts("updated_at"),
    UniqueConstraint("organization_id", "id"),
    # No CASCADE: a departure releases the agents explicitly, with their audit entries.
    ForeignKeyConstraint(
        ["organization_id", "owner_user_id"],
        ["memberships.organization_id", "memberships.user_id"],
    ),
    CheckConstraint(_in("kind", CONFIGURED_AGENT_KIND_VALUES), name="kind"),
    CheckConstraint("char_length(name) BETWEEN 1 AND 80 AND btrim(name) <> ''", name="name_length"),
    CheckConstraint("char_length(description) <= 300", name="description_length"),
    CheckConstraint("char_length(instructions) <= 4000", name="instructions_length"),
)

# The bases plugged into an agent. It gives nobody any right on them (FR-8).
configured_agent_knowledge_bases = Table(
    "configured_agent_knowledge_bases",
    metadata,
    Column("organization_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("knowledge_base_id", Uuid, nullable=False),
    _ts("created_at"),
    PrimaryKeyConstraint("agent_id", "knowledge_base_id"),
    # Named: the usual names would exceed the 63 characters of a Postgres identifier.
    ForeignKeyConstraint(
        ["organization_id", "agent_id"],
        ["configured_agents.organization_id", "configured_agents.id"],
        ondelete="CASCADE",
        name="fk_configured_agent_knowledge_bases_agent",
    ),
    ForeignKeyConstraint(
        ["organization_id", "knowledge_base_id"],
        ["knowledge_bases.organization_id", "knowledge_bases.id"],
        ondelete="CASCADE",
        name="fk_configured_agent_knowledge_bases_knowledge_base",
    ),
)

# The people an agent is shared with by name (a Guest is always one of them, never « the
# organization »). No CASCADE from `memberships`, as for the owner.
configured_agent_shares = Table(
    "configured_agent_shares",
    metadata,
    Column("organization_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    _ts("created_at"),
    PrimaryKeyConstraint("agent_id", "user_id"),
    ForeignKeyConstraint(
        ["organization_id", "agent_id"],
        ["configured_agents.organization_id", "configured_agents.id"],
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["organization_id", "user_id"],
        ["memberships.organization_id", "memberships.user_id"],
    ),
    Index("ix_configured_agent_shares_organization_id_user_id", "organization_id", "user_id"),
)


def _agent_content() -> list[Column[Any]]:
    """What a version of a configured agent holds (spec 015, Q1), a draft too."""
    return [
        Column("name", Text, nullable=False),
        Column("description", Text, nullable=False),
        Column("instructions", Text, nullable=False),
        Column("default_model_id", Text),
        # No foreign key: a base deleted since stays recognizable.
        Column("knowledge_base_ids", ARRAY(Uuid), nullable=False),
        Column("suggested_questions", ARRAY(Text), nullable=False),
    ]


def _agent_fk(table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["organization_id", "agent_id"],
        ["configured_agents.organization_id", "configured_agents.id"],
        ondelete="CASCADE",
        name=f"fk_{table}_agent",
    )


# The versions kept of an agent, the published one included (spec 015, migration 0024). forge_app
# never changes one.
configured_agent_versions = Table(
    "configured_agent_versions",
    metadata,
    Column("organization_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("number", Integer, nullable=False),
    *_agent_content(),
    Column("changed_fields", ARRAY(Text), nullable=False),
    _ts("published_at"),
    PrimaryKeyConstraint("agent_id", "number"),
    _agent_fk("configured_agent_versions"),
)

# The draft of an agent: its owner's only, which the routes check. `revision` changes at each save.
configured_agent_drafts = Table(
    "configured_agent_drafts",
    metadata,
    Column("organization_id", Uuid, nullable=False),
    Column("agent_id", Uuid, primary_key=True),
    Column("revision", Uuid, nullable=False),
    *_agent_content(),
    _ts("updated_at"),
    UniqueConstraint("organization_id", "agent_id"),
    _agent_fk("configured_agent_drafts"),
)

# --- Conversation persistence (spec 004, migration 0005) --------------------------------------
# Visible to their owner only, like `conversations` (RLS « organization AND user »). The CHECKs
# that keep citations to references only are in the migration (not repeated here).


def _conversation_fk() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["organization_id", "user_id", "conversation_id"],
        ["conversations.organization_id", "conversations.user_id", "conversations.id"],
        ondelete="CASCADE",
    )


# The bases chosen when a RAG conversation started (FR-46). No foreign key to `knowledge_bases`:
# a deleted base still counts in « N of M bases » (AC-43).
conversation_knowledge_bases = Table(
    "conversation_knowledge_bases",
    metadata,
    Column("organization_id", Uuid, nullable=False),
    Column("conversation_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("knowledge_base_id", Uuid, nullable=False),
    # Spec 040 (migration 0035): false once taken out of a discussion with « Forge ».
    Column("active", Boolean, nullable=False, server_default=text("true")),
    PrimaryKeyConstraint("conversation_id", "knowledge_base_id"),
    _conversation_fk(),
)

# The memory of a RAG conversation (FR-61, FR-62): questions and displayed answers, citations as
# references only ({n, chunk_id, document_id, knowledge_base_id, address}), never a passage text.
# Spec 042 (migration 0025): the site and the level of the page shared with a question, never its
# title nor its text; a citation of the page is `{n, page: true}`.
conversation_messages = Table(
    "conversation_messages",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("conversation_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("seq", Integer, nullable=False),
    Column("role", Text, nullable=False),
    Column("content", Text, nullable=False),
    Column("outcome", Text),  # assistant messages only
    Column("citations", JSONB, nullable=False),
    Column("partial_access", JSONB),
    Column("discarded", Boolean, nullable=False, server_default=text("false")),
    _ts("created_at"),
    Column("page_site", Text),
    Column("page_level", Text),
    # Spec 040 (migration 0035), on an answer of a discussion with « Forge ».
    Column("mode", Text),
    Column("model_id", Text),
    Column("configured_agent_id", Uuid),
    Column("action", JSONB),
    # Spec 048 (migration 0042): as those of a Mission.
    Column("calculations", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    UniqueConstraint("conversation_id", "seq"),
    CheckConstraint(
        "jsonb_typeof(calculations) = 'array' AND jsonb_array_length(calculations) <= 8 "
        "AND pg_column_size(calculations) <= 200000 "
        "AND (role = 'assistant' OR calculations = '[]'::jsonb)",
        name="calculations",
    ),
    _conversation_fk(),
    CheckConstraint(_in("role", MESSAGE_ROLE_VALUES), name="role"),
    CheckConstraint(
        "(role = 'assistant') = (outcome IS NOT NULL) "
        f"AND (outcome IS NULL OR {_in('outcome', RAG_OUTCOME_VALUES)})",
        name="outcome",
    ),
    CheckConstraint("seq >= 0", name="seq"),
    CheckConstraint(
        f"(mode IS NULL OR (role = 'assistant' AND {_in('mode', MESSAGE_MODE_VALUES)})) "
        "AND (model_id IS NULL OR mode IS NOT NULL) "
        "AND (configured_agent_id IS NULL OR mode = 'agent')",
        name="mode",
    ),
    CheckConstraint(
        "(mode IS NOT DISTINCT FROM 'action') = (action IS NOT NULL) AND (action IS NULL "
        "OR (jsonb_typeof(action) = 'object' AND pg_column_size(action) <= 1000))",
        name="action",
    ),
    ForeignKeyConstraint(
        ["organization_id", "configured_agent_id"],
        ["configured_agents.organization_id", "configured_agents.id"],
        ondelete="SET NULL (configured_agent_id)",
        name="fk_conversation_messages_configured_agent",
    ),
    Index(
        "ix_conversation_messages_configured_agent",
        "organization_id",
        "configured_agent_id",
        postgresql_where=text("configured_agent_id IS NOT NULL"),
    ),
    CheckConstraint(
        "(page_site IS NULL) = (page_level IS NULL) AND (page_site IS NULL OR (role = 'user' "
        f"AND {_in('page_level', PAGE_LEVEL_VALUES)} AND {_site('page_site')}))",
        name="page",
    ),
)

# --- Analyses of the Analyst (spec 012, migration 0011, ADR-0014) -------------------------------

# A request to the Analyst and its plan, visible to its person only. The approval is the move from
# `pending` to `running`, once. forge_app may change only `status`, `limits`, `lease_expires_at`,
# `finished_at` and `message_id`: never what was shown. No document name nor text (FR-22).
analyses = Table(
    "analyses",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("conversation_id", Uuid, nullable=False),
    Column("request", Text, nullable=False),
    Column("understanding", Text, nullable=False),  # written before any document is read
    Column("status", Text, nullable=False),
    Column("searches_used", Integer, nullable=False),
    Column("spent_micros", BigInteger, nullable=False),  # spent while preparing
    Column("max_cost_micros", BigInteger, nullable=False),  # announced
    Column("limits", ARRAY(Text), nullable=False),
    Column("truncated", Boolean, nullable=False, server_default=text("false")),  # its text was cut
    _ts("created_at"),
    _ts("expires_at"),
    _ts("lease_expires_at", nullable=True),  # set while running, and only then
    _ts("finished_at", nullable=True),
    Column("message_id", Uuid),  # the recorded answer; no foreign key
    # Spec 040 (migration 0035): of this plan; null, those of its conversation.
    Column("model_id", Text),
    Column("automatic", Boolean),
    CheckConstraint("(model_id IS NULL) = (automatic IS NULL)", name="model"),
    UniqueConstraint("organization_id", "user_id", "id"),
    _conversation_fk(),
    CheckConstraint("char_length(request) BETWEEN 1 AND 2000", name="request_length"),
    CheckConstraint("char_length(understanding) <= 1000", name="understanding_length"),
    CheckConstraint(_in("status", ANALYSIS_STATUS_VALUES), name="status"),
    CheckConstraint("(lease_expires_at IS NOT NULL) = (status = 'running')", name="lease"),
    CheckConstraint("searches_used BETWEEN 0 AND 20", name="searches_used"),
    CheckConstraint("spent_micros >= 0 AND max_cost_micros >= 0", name="costs"),
    CheckConstraint(
        f"limits <@ ARRAY[{', '.join(repr(v) for v in ANALYSIS_LIMIT_VALUES)}]::text[]",
        name="limits",
    ),
    Index("ix_analyses_conversation_id", "conversation_id"),
    # One running analysis per person and organization (FR-13).
    Index(
        "uq_analyses_running",
        "organization_id",
        "user_id",
        unique=True,
        postgresql_where=text("status = 'running'"),
    ),
    # One plan waiting per conversation: only the last one shown may be approved (FR-5).
    Index(
        "uq_analyses_pending",
        "conversation_id",
        unique=True,
        postgresql_where=text("status = 'pending'"),
    ),
)

# The documents of a plan, by identifier. No foreign key to `documents`, as for
# `conversation_knowledge_bases`. forge_app may change only `reading`.
analysis_documents = Table(
    "analysis_documents",
    metadata,
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("analysis_id", Uuid, nullable=False),
    Column("document_id", Uuid, nullable=False),
    Column("knowledge_base_id", Uuid, nullable=False),
    Column("position", Integer, nullable=False),
    Column("planned_characters", Integer, nullable=False),
    Column("total_characters", Integer, nullable=False),
    Column("reading", Text, nullable=False),
    PrimaryKeyConstraint("analysis_id", "document_id"),
    ForeignKeyConstraint(
        ["organization_id", "user_id", "analysis_id"],
        ["analyses.organization_id", "analyses.user_id", "analyses.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint(
        "position >= 0 AND planned_characters >= 0 AND total_characters >= 0", name="counters"
    ),
    CheckConstraint(_in("reading", ANALYSIS_READING_VALUES), name="reading"),
)

# One request to the Missions (spec 033, migration 0028). forge_app may change its state only, never
# what was asked nor the plan shown. Neither a note nor a text of a task is ever stored.
missions = Table(
    "missions",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("conversation_id", Uuid, nullable=False, index=True),
    Column("request", Text, nullable=False),  # this message
    Column("full_request", Text, nullable=False),  # with those it answers or corrects
    Column("asked", Boolean, nullable=False),  # a question was asked, here or before it
    Column("plan", JSONB, nullable=False),  # `schemas.missions.MissionPlan`
    Column("status", Text, nullable=False),
    Column("task_states", ARRAY(Text), nullable=False),
    Column("readings", JSONB, nullable=False),  # of the documents, by identifier
    Column("limits", ARRAY(Text), nullable=False),
    # How the result was judged (spec 034): positions and closed words, never a text.
    Column("ending", Text),
    Column("findings", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("revisions", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    # Spec 035: what gives each calculation again (`schemas.calculations.KeptCalculation`).
    Column("calculations", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    # Spec 037 (migration 0032): what left for the web and the pages cited, with the result; and,
    # while it runs, the answer of its person to what is about to leave, erased once read.
    Column("web", JSONB),
    Column("sending", JSONB),
    # Spec 044 (migration 0037): the emails, the events and the answers of a tool that the result
    # cites (`schemas.outside.KeptOutside`): of the first two, encrypted references only.
    Column("outside", JSONB),
    # Spec 038 (migration 0033): the models agreed to, by task (`services.missions.TaskModels`).
    Column("models", JSONB),
    # Spec 039 (migration 0034): the plan that gave a complete result, when it is not `plan`; the
    # method that it comes from (null once deleted), and whether that one was received.
    Column("executed", JSONB),
    Column("method_id", Uuid),
    Column("from_method", Text),
    Column("label", Text),  # of the result
    _ts("created_at"),
    _ts("expires_at"),
    _ts("lease_expires_at", nullable=True),  # set while running, and only then
    _ts("finished_at", nullable=True),
    Column("message_id", Uuid),  # the recorded answer; no foreign key
    # Spec 040 (migration 0035): of this plan; null, those of its conversation.
    Column("model_id", Text),
    Column("automatic", Boolean),
    # Spec 059 (migration 0050): it ended while no page of its person followed it.
    Column("unseen", Boolean, nullable=False, server_default=text("false")),
    # Spec 063 (migration 0052): made by this regular task; null once that one is deleted.
    Column("regular_task_id", Uuid),
    CheckConstraint("(model_id IS NULL) = (automatic IS NULL)", name="model"),
    _conversation_fk(),
    CheckConstraint(
        "char_length(request) BETWEEN 1 AND 2000 AND char_length(full_request) BETWEEN 1 AND 8000",
        name="requests",
    ),
    CheckConstraint(
        "jsonb_typeof(plan) = 'object' AND pg_column_size(plan) <= 100000", name="plan"
    ),
    CheckConstraint(_in("status", MISSION_STATUS_VALUES), name="status"),
    CheckConstraint("(lease_expires_at IS NOT NULL) = (status = 'running')", name="lease"),
    CheckConstraint(
        "cardinality(task_states) <= 16 AND task_states <@ "
        f"ARRAY[{', '.join(repr(v) for v in MISSION_TASK_STATE_VALUES)}]::text[]",
        name="task_states",
    ),
    CheckConstraint("jsonb_typeof(readings) = 'array'", name="readings"),
    CheckConstraint(
        f"limits <@ ARRAY[{', '.join(repr(v) for v in MISSION_LIMIT_VALUES)}]::text[]",
        name="limits",
    ),
    CheckConstraint(f"ending IS NULL OR {_in('ending', MISSION_ENDING_VALUES)}", name="ending"),
    CheckConstraint(
        "jsonb_typeof(findings) = 'array' AND jsonb_array_length(findings) <= 20", name="findings"
    ),
    CheckConstraint(
        "jsonb_typeof(revisions) = 'array' AND jsonb_array_length(revisions) <= 2",
        name="revisions",
    ),
    CheckConstraint(
        "jsonb_typeof(calculations) = 'array' AND jsonb_array_length(calculations) <= 8 "
        "AND pg_column_size(calculations) <= 200000",
        name="calculations",
    ),
    CheckConstraint(
        "web IS NULL OR (jsonb_typeof(web) = 'object' AND pg_column_size(web) <= 200000)",
        name="web",
    ),
    CheckConstraint(
        "outside IS NULL "
        "OR (jsonb_typeof(outside) = 'object' AND pg_column_size(outside) <= 200000)",
        name="outside",
    ),
    UniqueConstraint("organization_id", "id"),  # the target of `result_exports` (0037)
    CheckConstraint(
        "sending IS NULL OR (status = 'running' AND jsonb_typeof(sending) = 'object' "
        "AND pg_column_size(sending) <= 4000)",
        name="sending",
    ),
    CheckConstraint(
        "models IS NULL OR (jsonb_typeof(models) = 'object' AND pg_column_size(models) <= 8000)",
        name="models",
    ),
    CheckConstraint(
        "executed IS NULL "
        "OR (jsonb_typeof(executed) = 'object' AND pg_column_size(executed) <= 100000)",
        name="executed",
    ),
    CheckConstraint(
        f"(from_method IS NULL OR {_in('from_method', MISSION_METHOD_VALUES)}) "
        "AND (method_id IS NULL OR from_method IS NOT NULL)",
        name="from_method",
    ),
    ForeignKeyConstraint(
        ["organization_id", "method_id"],
        ["workflows.organization_id", "workflows.id"],
        ondelete="SET NULL (method_id)",
        name="fk_missions_method",
    ),
    Index(
        "ix_missions_method",
        "organization_id",
        "method_id",
        postgresql_where=text("method_id IS NOT NULL"),
    ),
    ForeignKeyConstraint(
        ["organization_id", "regular_task_id"],
        ["regular_tasks.organization_id", "regular_tasks.id"],
        ondelete="SET NULL (regular_task_id)",
        name="fk_missions_regular_task",
    ),
    Index(
        "ix_missions_regular_task",
        "organization_id",
        "regular_task_id",
        postgresql_where=text("regular_task_id IS NOT NULL"),
    ),
    CheckConstraint(f"label IS NULL OR {_in('label', MISSION_LABEL_VALUES)}", name="label"),
    Index(
        "uq_missions_running",
        "organization_id",
        "user_id",
        unique=True,
        postgresql_where=text("status = 'running'"),
    ),
    Index(
        "uq_missions_waiting",
        "conversation_id",
        unique=True,
        postgresql_where=text(_in("status", MISSION_WAITING_VALUES)),
    ),
)

# The emails that a Mission prepared (spec 041, plan P7, migration 0038), its person's only. The
# content is encrypted and exists only as long as it may still leave; the states stay. forge_app
# never deletes a batch: it goes with its Mission.
email_batches = Table(
    "email_batches",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("mission_id", Uuid, nullable=False),
    # Spec 045 (migration 0040): of a batch that leaves by this rule. No foreign key: a rule that is
    # deleted never makes an ordinary batch of it.
    Column("rule_id", Uuid),
    Column("status", Text, nullable=False),
    Column("reason", Text),  # why it was stopped, and only then
    Column("version", Integer, nullable=False),  # what the person has on screen
    Column("content", LargeBinary),
    Column("states", ARRAY(Text), nullable=False),  # one per message
    Column("set_aside", Integer, nullable=False),
    Column("copy_to_me", Boolean, nullable=False),
    Column("current", Integer),  # the message that is leaving, from 1
    _ts("claimed_at", nullable=True),
    Column("stop_requested", Boolean, nullable=False),
    _ts("created_at"),
    _ts("expires_at"),
    _ts("confirmed_at", nullable=True),
    _ts("active_at"),
    _ts("ended_at", nullable=True),
    ForeignKeyConstraint(
        ["organization_id", "mission_id"],
        ["missions.organization_id", "missions.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint(_in("status", EMAIL_BATCH_STATUS_VALUES), name="status"),
    CheckConstraint(
        "(reason IS NOT NULL) = (status = 'stopped') "
        f"AND (reason IS NULL OR {_in('reason', EMAIL_BATCH_REASON_VALUES)})",
        name="reason",
    ),
    CheckConstraint(
        "(content IS NOT NULL) = (status IN ('draft', 'sending')) "
        "AND (content IS NULL OR octet_length(content) <= 1000000)",
        name="content",
    ),
    CheckConstraint(
        "cardinality(states) BETWEEN 1 AND 30 AND array_position(states, NULL) IS NULL "
        f"AND states <@ ARRAY[{', '.join(repr(v) for v in EMAIL_STATE_VALUES)}]::text[]",
        name="states",
    ),
    CheckConstraint("version >= 1 AND set_aside >= 0", name="counters"),
    CheckConstraint(
        "(current IS NULL) = (claimed_at IS NULL) AND (current IS NULL "
        "OR (status = 'sending' AND current BETWEEN 1 AND cardinality(states)))",
        name="current",
    ),
    CheckConstraint(
        "(ended_at IS NOT NULL) = (status IN ('finished', 'stopped', 'expired')) "
        "AND (confirmed_at IS NOT NULL) = (status IN ('sending', 'finished', 'stopped'))",
        name="times",
    ),
    Index(
        "uq_email_batches_mission_id",
        "mission_id",
        unique=True,
        postgresql_where=text("rule_id IS NULL"),
    ),
    Index(
        "uq_email_batches_mission_id_by_rule",
        "mission_id",
        unique=True,
        postgresql_where=text("rule_id IS NOT NULL"),
    ),
    Index(
        "ix_email_batches_active_at",
        "active_at",
        postgresql_where=text("status IN ('draft', 'sending')"),
    ),
)

# One line per email that left, or may have (spec 041, FR-15): for the limits of 24 hours and the
# doubles of seven days. `digest` is keyed: neither the address nor the text can be found from it.
# Counted by the organization, written by its person only; no link to the batch.
email_sendings = Table(
    "email_sendings",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column(
        "organization_id", Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    ),
    Column("user_id", Uuid, nullable=False),
    _ts("sent_at"),
    Column("digest", LargeBinary, nullable=False),
    # Spec 045 (migration 0040): the rule it left by; the keyed digest of the method and of the
    # address, for how often a rule may write to somebody.
    Column("rule_id", Uuid),
    Column("recipient", LargeBinary),
    CheckConstraint("octet_length(digest) = 32", name="digest"),
    CheckConstraint("recipient IS NULL OR octet_length(recipient) = 32", name="recipient"),
    Index("ix_email_sendings_organization_id_sent_at", "organization_id", "sent_at"),
    Index("ix_email_sendings_sent_at", "sent_at"),
)

# Spec 045 (migration 0040): emails that leave without a click, by a rule that their person
# activated. Read by the organization, whose administrators count and end them; what a rule says is
# in `email_rule_contents`, encrypted, for its person only.
email_rules = Table(
    "email_rules",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("workflow_id", Uuid, nullable=False),  # the method
    Column("method_revision", Uuid, nullable=False),  # `workflows.revision` when it was activated
    Column("connection_id", Uuid, nullable=False),  # the authorization to send, likewise
    Column("status", Text, nullable=False),
    Column("reason", Text),
    Column("per_sending", Integer, nullable=False),
    Column("per_day", Integer, nullable=False),
    Column("every_days", Integer, nullable=False),  # at most one email to an address
    _ts("created_at"),
    _ts("ends_at"),
    _ts("ended_at", nullable=True),
    Column("last_counts", ARRAY(Integer), nullable=False),  # emails sent, the last three times
    Column("sent_total", Integer, nullable=False),
    _ts("last_sent_at", nullable=True),
    UniqueConstraint("organization_id", "id"),
    ForeignKeyConstraint(
        ["organization_id", "workflow_id"],
        ["workflows.organization_id", "workflows.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint(
        "(reason IS NOT NULL) = (status <> 'active') "
        "AND (ended_at IS NOT NULL) = (status <> 'active') "
        "AND CASE status WHEN 'active' THEN true "
        f"WHEN 'suspended' THEN {_in('reason', EMAIL_RULE_SUSPENDED_VALUES)} "
        f"WHEN 'ended' THEN {_in('reason', EMAIL_RULE_ENDED_VALUES)} ELSE false END",
        name="status",
    ),
    CheckConstraint(
        "per_sending BETWEEN 1 AND 30 AND per_day BETWEEN 1 AND 30 AND every_days IN (7, 14, 30) "
        "AND ends_at > created_at AND ends_at <= created_at + interval '90 days'",
        name="limits",
    ),
    CheckConstraint(
        "sent_total >= 0 AND cardinality(last_counts) BETWEEN 1 AND 3 "
        "AND array_position(last_counts, NULL) IS NULL AND 0 < ALL (last_counts)",
        name="counters",
    ),
    Index(
        "uq_email_rules_active",
        "workflow_id",
        "user_id",
        unique=True,
        postgresql_where=text("status = 'active'"),
    ),
    Index("ix_email_rules_organization_id_user_id", "organization_id", "user_id"),
)

email_rule_contents = Table(
    "email_rule_contents",
    metadata,
    Column("rule_id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("content", LargeBinary, nullable=False),
    ForeignKeyConstraint(
        ["organization_id", "rule_id"],
        ["email_rules.organization_id", "email_rules.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint("octet_length(content) <= 200000", name="content"),
)

# Spec 063 (migration 0052): a plan approved once, done again at fixed dates; its person's only.
# `request`: the whole of it, corrections included; `plan`: `schemas.missions.MissionPlan`.
# `terms`, `max_cost_micros`: what was agreed to. `claimed_until`: a server looks at it now.
regular_tasks = Table(
    "regular_tasks",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("first_mission_id", Uuid, nullable=False),
    Column("conversation_id", Uuid),  # no foreign key: it may be gone
    Column("request", Text, nullable=False),
    Column("plan", JSONB, nullable=False),
    Column("model_id", Text, nullable=False),
    Column("automatic", Boolean, nullable=False),
    Column("terms", Text, nullable=False),
    Column("max_cost_micros", BigInteger, nullable=False),
    Column("cadence", Text, nullable=False),
    Column("weekday", SmallInteger),
    Column("month_day", SmallInteger),
    Column("at_minute", SmallInteger, nullable=False),
    Column("timezone", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("reason", Text),
    _ts("next_at"),
    _ts("last_at", nullable=True),
    _ts("claimed_until", nullable=True),
    _ts("created_at"),
    UniqueConstraint("organization_id", "id"),
    UniqueConstraint("organization_id", "first_mission_id"),
    ForeignKeyConstraint(
        ["organization_id", "user_id"],
        ["memberships.organization_id", "memberships.user_id"],
        ondelete="CASCADE",
    ),
    CheckConstraint("char_length(request) BETWEEN 1 AND 8000", name="request"),
    CheckConstraint(
        "jsonb_typeof(plan) = 'object' AND pg_column_size(plan) <= 100000", name="plan"
    ),
    CheckConstraint("terms ~ '^[0-9a-f]{64}$'", name="terms"),
    CheckConstraint("max_cost_micros >= 0", name="max_cost_micros"),
    CheckConstraint(
        "cadence IN ('daily', 'weekdays', 'weekly', 'monthly') "
        "AND (weekday IS NOT NULL) = (cadence = 'weekly') "
        "AND (weekday IS NULL OR weekday BETWEEN 0 AND 6) "
        "AND (month_day IS NOT NULL) = (cadence = 'monthly') "
        "AND (month_day IS NULL OR month_day BETWEEN 1 AND 31) "
        "AND at_minute BETWEEN 0 AND 1439 "
        "AND char_length(timezone) BETWEEN 1 AND 64",
        name="rhythm",
    ),
    CheckConstraint(
        "status IN ('active', 'paused') "
        "AND (reason IS NOT NULL) = (status = 'paused') "
        "AND (reason IS NULL OR reason IN "
        "('person', 'unread', 'bases', 'rights', 'model', 'changed'))",
        name="status",
    ),
    Index("ix_regular_tasks_next_at", "next_at", postgresql_where=text("status = 'active'")),
    Index("ix_regular_tasks_organization_id_user_id", "organization_id", "user_id"),
)

# Spec 049 (migration 0043): an assistant being made in a conversation, its person's only, until its
# end. `turns` and `draft`: `app/schemas/agent_guides.py`. `agent_id`: made from it, once.
agent_guides = Table(
    "agent_guides",
    metadata,
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("id", Uuid, nullable=False),
    Column("revision", Uuid, nullable=False),
    Column("confidential", Boolean, nullable=False),
    Column("turns", JSONB, nullable=False),
    Column("draft", JSONB(none_as_null=True)),
    Column(
        "knowledge_base_ids", ARRAY(Uuid), nullable=False, server_default="{}"
    ),  # migration 0051
    Column("agent_id", Uuid),
    _ts("created_at"),
    _ts("expires_at"),
    PrimaryKeyConstraint("organization_id", "user_id"),
    ForeignKeyConstraint(
        ["organization_id", "user_id"],
        ["memberships.organization_id", "memberships.user_id"],
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["organization_id", "agent_id"],
        ["configured_agents.organization_id", "configured_agents.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint(
        "jsonb_typeof(turns) = 'array' AND jsonb_array_length(turns) <= 8 "
        "AND octet_length(turns::text) <= 60000",
        name="turns",
    ),
    CheckConstraint(
        "draft IS NULL OR (jsonb_typeof(draft) = 'object' AND octet_length(draft::text) <= 60000)",
        name="draft",
    ),
    CheckConstraint("agent_id IS NULL OR draft IS NOT NULL", name="agent"),
    CheckConstraint("expires_at > created_at", name="end"),
    Index("ix_agent_guides_expires_at", "expires_at"),
)

# The assistants that a person keeps at hand (spec 050, migration 0044). RLS « organization AND
# person ». It gives no right.
agent_favorites = Table(
    "agent_favorites",
    metadata,
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    _ts("created_at"),
    PrimaryKeyConstraint("organization_id", "user_id", "agent_id"),
    ForeignKeyConstraint(
        ["organization_id", "user_id"],
        ["memberships.organization_id", "memberships.user_id"],
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["organization_id", "agent_id"],
        ["configured_agents.organization_id", "configured_agents.id"],
        ondelete="CASCADE",
    ),
    Index("ix_agent_favorites_agent", "organization_id", "agent_id"),
)

# --- Spending (spec 013, migration 0012) ------------------------------------------------------
# Amounts in millionths of a dollar. `month` is the first day of the month, in Paris time.


def _month() -> CheckConstraint:
    return CheckConstraint("EXTRACT(DAY FROM month) = 1", name="month")


# What a person used in an organization in a month, reservations included. The total of the
# organization is the sum of its rows. No foreign key to `memberships`: the spending of a person
# who left still counts. forge_app may change only `used_micros`, of the current user.
person_spending = Table(
    "person_spending",
    metadata,
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("month", Date, nullable=False),
    Column("used_micros", BigInteger, nullable=False),
    PrimaryKeyConstraint("organization_id", "user_id", "month"),
    _month(),
    CheckConstraint("used_micros >= 0", name="used"),
)

# An amount set aside before a paid call or a whole launch, then settled at its real cost, once.
# `expires_at` only tells how to show it: past it, an unsettled reservation is shown as spent.
# forge_app may change only `spent_micros` and `settled_at`.
spending_reservations = Table(
    "spending_reservations",
    metadata,
    Column("id", Uuid, nullable=False),
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("month", Date, nullable=False),
    Column("amount_micros", BigInteger, nullable=False),
    Column("spent_micros", BigInteger),
    _ts("created_at"),
    _ts("expires_at"),
    _ts("settled_at", nullable=True),
    PrimaryKeyConstraint("organization_id", "user_id", "id"),
    ForeignKeyConstraint(
        ["organization_id", "user_id", "month"],
        ["person_spending.organization_id", "person_spending.user_id", "person_spending.month"],
    ),
    _month(),
    CheckConstraint(
        "amount_micros >= 0 AND (spent_micros IS NULL OR spent_micros >= 0)", name="amounts"
    ),
    CheckConstraint("(spent_micros IS NULL) = (settled_at IS NULL)", name="settled"),
)

# The total of the platform. forge_app has no right on it: only `app_count_platform_spending`
# moves it (ADR-0015). Declared here for the schema; no query of the code names it.
platform_spending = Table(
    "platform_spending",
    metadata,
    Column("month", Date, primary_key=True),
    Column("used_micros", BigInteger, nullable=False),
    _month(),
    CheckConstraint("used_micros >= 0", name="used"),
)

# --- Workflows (spec 018, migration 0013, ADR-0013, ADR-0016) ------------------------------------
# Visible to their person only (RLS « organization AND person »), administrators excluded.


def _array(values: tuple[str, ...]) -> str:
    return f"ARRAY[{', '.join(repr(v) for v in values)}]::text[]"


_STEPS = (
    "CASE WHEN jsonb_typeof(steps) = 'array' "
    "THEN jsonb_array_length(steps) BETWEEN 2 AND 6 ELSE false END"
)


_ACTIVE = _in("status", WORKFLOW_RUN_ACTIVE_VALUES)

# Written by one person. The owner points at `users`, not at `memberships`: a workflow survives a
# departure (FR-8). Read by the whole organization since spec 020: who may see what of it is
# `authz.workflow_actions`. forge_app changes neither its id, nor its organization, nor its date.
workflows = Table(
    "workflows",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    Column("owner_user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("name", Text, nullable=False),
    Column("description", Text, nullable=False),  # "" if none
    Column("default_model_id", Text),  # a catalog id, checked by the service
    Column("steps", JSONB, nullable=False),  # untrusted texts; checked by the schemas
    # Spec 039 (migration 0034): a method, whose frozen plan takes the place of the steps
    # (`schemas.methods.Method`), then empty.
    Column("method", JSONB(none_as_null=True)),
    Column("shared_with_organization", Boolean, nullable=False),
    # Random, renewed when the steps change: stands for them in what a launch announces.
    Column("revision", Uuid, nullable=False),
    _ts("created_at"),
    _ts("updated_at"),
    UniqueConstraint("organization_id", "owner_user_id", "id"),  # and the index of « mine »
    UniqueConstraint("organization_id", "id"),
    CheckConstraint("char_length(name) BETWEEN 1 AND 80 AND btrim(name) <> ''", name="name_length"),
    CheckConstraint("char_length(description) <= 300", name="description_length"),
    CheckConstraint(
        f"CASE WHEN method IS NULL THEN {_STEPS} "
        "ELSE steps = '[]'::jsonb AND jsonb_typeof(method) = 'object' "
        "AND pg_column_size(method) <= 100000 END",
        name="steps",
    ),
)

# The bases plugged into a workflow. It gives nobody any right on them (FR-26).
workflow_knowledge_bases = Table(
    "workflow_knowledge_bases",
    metadata,
    Column("organization_id", Uuid, nullable=False),
    Column("workflow_id", Uuid, nullable=False),
    Column("knowledge_base_id", Uuid, nullable=False),
    _ts("created_at"),
    PrimaryKeyConstraint("workflow_id", "knowledge_base_id"),
    ForeignKeyConstraint(
        ["organization_id", "workflow_id"],
        ["workflows.organization_id", "workflows.id"],
        ondelete="CASCADE",
        name="fk_workflow_knowledge_bases_workflow",
    ),
    ForeignKeyConstraint(
        ["organization_id", "knowledge_base_id"],
        ["knowledge_bases.organization_id", "knowledge_bases.id"],
        ondelete="CASCADE",
        name="fk_workflow_knowledge_bases_knowledge_base",
    ),
)

# The people a workflow is shared with by name (spec 020). No CASCADE from `memberships`: a
# departure takes them back explicitly, or fails.
workflow_shares = Table(
    "workflow_shares",
    metadata,
    Column("organization_id", Uuid, nullable=False),
    Column("workflow_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    _ts("created_at"),
    PrimaryKeyConstraint("workflow_id", "user_id"),
    ForeignKeyConstraint(
        ["organization_id", "workflow_id"],
        ["workflows.organization_id", "workflows.id"],
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["organization_id", "user_id"],
        ["memberships.organization_id", "memberships.user_id"],
    ),
    Index("ix_workflow_shares_organization_id_user_id", "organization_id", "user_id"),
)

# One launch, by its person only, of their own workflow or of one shared with them. At work while
# it has a lease, waiting while it has a time limit and something
# pending; `answers` and `pending` are null (SQL, never a JSON null) once it is over. An ended run
# without `finished_at` was stopped while at work: its stream still has to tell what it used, and
# it keeps its lease until then (0016). If its workflow was deleted meanwhile, it is detached from
# it (`deleted_workflow_id`), and goes once its end is written.
# forge_app changes neither what was launched (steps, blocks, model, bases, maximum) nor whose it
# is. The CHECK that keeps `citations` to references only is in the migration.
workflow_runs = Table(
    "workflow_runs",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("workflow_id", Uuid),
    Column("model_id", Text, nullable=False),
    Column("steps", JSONB, nullable=False),
    Column("blocks", ARRAY(Text), nullable=False),  # those of `steps`, for the journal
    Column("knowledge_base_ids", ARRAY(Uuid), nullable=False),  # at the launch; no foreign key
    Column("max_cost_micros", BigInteger, nullable=False),  # announced
    Column("status", Text, nullable=False),
    Column("ended_reason", Text),
    Column("step_index", Integer, nullable=False),
    Column("answers", JSONB(none_as_null=True)),
    # Identifiers, and the text to approve if there is one: never a passage nor a note (FR-34).
    Column("pending", JSONB(none_as_null=True)),
    Column("citations", JSONB, nullable=False),  # references only
    Column("spent_micros", BigInteger, nullable=False),  # by the segments that are over
    Column("reservation_id", Uuid, nullable=False),  # the one in progress; no foreign key
    Column("worked_seconds", Integer, nullable=False),  # the waits are not in it
    Column("approvals", Integer, nullable=False),
    Column("model_calls", Integer),  # these three: None if unknown
    Column("input_tokens", BigInteger),
    Column("output_tokens", BigInteger),
    Column("limits", ARRAY(Text), nullable=False),
    _ts("lease_expires_at", nullable=True),
    _ts("deadline", nullable=True),
    _ts("created_at"),
    _ts("finished_at", nullable=True),
    Column("deleted_workflow_id", Uuid),
    # Spec 023 (migration 0019): where Chercher looked, written at the launch; how many emails it
    # found, then how many the person kept (numbers only; none for a run on bases). Of a run on the
    # calendar (spec 029, plan P8): its events.
    Column("source", Text, nullable=False, server_default=text("'bases'")),
    Column("emails_found", Integer),
    Column("emails_kept", Integer),
    ForeignKeyConstraint(
        ["organization_id", "workflow_id"],
        ["workflows.organization_id", "workflows.id"],
        ondelete="CASCADE",
    ),
    UniqueConstraint("organization_id", "id"),  # the target of `result_exports` (0018)
    CheckConstraint(_STEPS, name="steps"),
    CheckConstraint(
        f"cardinality(blocks) BETWEEN 2 AND 6 AND blocks <@ {_array(WORKFLOW_BLOCK_VALUES)}",
        name="blocks",
    ),
    # A run on the mail has no base, a run on bases 1 to 10 (spec 023, plan P3).
    CheckConstraint(
        "cardinality(knowledge_base_ids) BETWEEN 0 AND 10 "
        "AND array_position(knowledge_base_ids, NULL) IS NULL "
        "AND (source = 'bases') = (cardinality(knowledge_base_ids) >= 1)",
        name="knowledge_bases",
    ),
    CheckConstraint(_in("source", WORKFLOW_RUN_SOURCE_VALUES), name="source"),
    CheckConstraint(
        "(source <> 'bases' OR (emails_found IS NULL AND emails_kept IS NULL)) "
        "AND (emails_found IS NULL OR emails_found >= 0) "
        "AND (emails_kept IS NULL OR (emails_found IS NOT NULL "
        "AND emails_kept BETWEEN 0 AND emails_found))",
        name="emails",
    ),
    CheckConstraint(_in("status", WORKFLOW_RUN_STATUS_VALUES), name="status"),
    CheckConstraint(
        f"ended_reason IS NULL OR (NOT {_ACTIVE} "
        f"AND {_in('ended_reason', WORKFLOW_ENDED_REASON_VALUES)})",
        name="ended_reason",
    ),
    CheckConstraint(
        "(lease_expires_at IS NOT NULL) = "
        "(status = 'running' OR (status = 'stopped' AND finished_at IS NULL))",
        name="lease",
    ),
    CheckConstraint(
        "num_nonnulls(workflow_id, deleted_workflow_id) = 1 "
        "AND (deleted_workflow_id IS NULL OR status = 'stopped')",
        name="workflow",
    ),
    CheckConstraint("(deadline IS NOT NULL) = (status = 'waiting')", name="deadline"),
    CheckConstraint(
        "(pending IS NOT NULL) = (status = 'waiting') "
        "AND (pending IS NULL OR jsonb_typeof(pending) = 'object')",
        name="pending",
    ),
    CheckConstraint(
        f"(answers IS NOT NULL) = ({_ACTIVE}) "
        "AND (answers IS NULL OR jsonb_typeof(answers) = 'array')",
        name="answers",
    ),
    CheckConstraint(f"finished_at IS NULL OR NOT {_ACTIVE}", name="finished"),
    CheckConstraint("step_index BETWEEN 0 AND 5", name="step_index"),
    CheckConstraint("spent_micros >= 0 AND max_cost_micros >= 0", name="costs"),
    CheckConstraint(
        "worked_seconds >= 0 AND approvals >= 0 "
        "AND (model_calls IS NULL OR model_calls >= 0) "
        "AND (input_tokens IS NULL OR input_tokens >= 0) "
        "AND (output_tokens IS NULL OR output_tokens >= 0)",
        name="counters",
    ),
    CheckConstraint(f"limits <@ {_array(WORKFLOW_LIMIT_VALUES)}", name="limits"),
    # One run at work per person and organization (FR-14).
    Index(
        "uq_workflow_runs_running",
        "organization_id",
        "user_id",
        unique=True,
        postgresql_where=text("status = 'running'"),
    ),
    Index("ix_workflow_runs_deadline", "deadline", postgresql_where=text("status = 'waiting'")),
    Index(
        "ix_workflow_runs_lease_expires_at",
        "lease_expires_at",
        postgresql_where=text("lease_expires_at IS NOT NULL"),
    ),
    Index(
        "ix_workflow_runs_organization_id_user_id_workflow_id",
        "organization_id",
        "user_id",
        "workflow_id",
    ),
    Index("ix_workflow_runs_organization_id_workflow_id", "organization_id", "workflow_id"),
)

# One sending of a result to Google (spec 022, plan P3), from its confirmation to its outcome
# (none while it runs). `confirmation_id` is unique: one file per confirmation (FR-6). Never a
# title, a text, nor the identifier or the link of the file (FR-26). forge_app writes the outcome
# and its date only; a deleted run takes its sendings with it.
result_exports = Table(
    "result_exports",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("run_id", Uuid),  # of a workflow, or
    Column("mission_id", Uuid),  # of a Mission (spec 044, migration 0037)
    Column("confirmation_id", Uuid, nullable=False, unique=True),
    Column("kind", Text, nullable=False),
    Column("outcome", Text),
    _ts("started_at"),
    _ts("finished_at", nullable=True),
    ForeignKeyConstraint(
        ["organization_id", "run_id"],
        ["workflow_runs.organization_id", "workflow_runs.id"],
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["organization_id", "mission_id"],
        ["missions.organization_id", "missions.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint("(run_id IS NULL) <> (mission_id IS NULL)", name="origin"),
    CheckConstraint(_in("kind", RESULT_EXPORT_KIND_VALUES), name="kind"),
    CheckConstraint(
        f"outcome IS NULL OR {_in('outcome', RESULT_EXPORT_OUTCOME_VALUES)}", name="outcome"
    ),
    CheckConstraint(
        "(outcome IS NULL) = (finished_at IS NULL) "
        "AND (finished_at IS NULL OR finished_at >= started_at)",
        name="finished",
    ),
    Index("ix_result_exports_organization_id_run_id", "organization_id", "run_id"),
    Index(
        "ix_result_exports_organization_id_mission_id",
        "organization_id",
        "mission_id",
        postgresql_where=text("mission_id IS NOT NULL"),
    ),
)

# Checkpoints of `assistant` (AsyncPostgresSaver, langgraph-checkpoint-postgres 3.2.1): the
# library's tables, plus `organization_id` and `user_id` generated from the thread key
# `org/user/conversation` (whose canonical form a CHECK of the migration enforces).


def _thread_owner_columns() -> tuple[Column[object], Column[object], Column[object]]:
    return (
        Column(
            "organization_id",
            Uuid,
            Computed("(split_part(thread_id, '/', 1))::uuid", persisted=True),
            nullable=False,
        ),
        Column(
            "user_id",
            Uuid,
            Computed("(split_part(thread_id, '/', 2))::uuid", persisted=True),
            nullable=False,
        ),
        Column(
            "conversation_id",
            Uuid,
            Computed("(split_part(thread_id, '/', 3))::uuid", persisted=True),
            nullable=False,
        ),
    )


checkpoints = Table(
    "checkpoints",
    metadata,
    Column("thread_id", Text, nullable=False),
    Column("checkpoint_ns", Text, nullable=False, server_default=text("''")),
    Column("checkpoint_id", Text, nullable=False),
    Column("parent_checkpoint_id", Text),
    Column("type", Text),
    Column("checkpoint", JSONB, nullable=False),
    Column("metadata", JSONB, nullable=False, server_default=text("'{}'")),
    *_thread_owner_columns(),
    PrimaryKeyConstraint("thread_id", "checkpoint_ns", "checkpoint_id", name="checkpoints_pkey"),
    Index("checkpoints_thread_id_idx", "thread_id"),
    Index("ix_checkpoints_conversation", "organization_id", "user_id", "conversation_id"),
    ForeignKeyConstraint(
        ["organization_id", "user_id", "conversation_id"],
        ["conversations.organization_id", "conversations.user_id", "conversations.id"],
        name="fk_checkpoints_conversations",
        ondelete="CASCADE",
    ),
)

checkpoint_blobs = Table(
    "checkpoint_blobs",
    metadata,
    Column("thread_id", Text, nullable=False),
    Column("checkpoint_ns", Text, nullable=False, server_default=text("''")),
    Column("channel", Text, nullable=False),
    Column("version", Text, nullable=False),
    Column("type", Text, nullable=False),
    Column("blob", LargeBinary),
    *_thread_owner_columns(),
    PrimaryKeyConstraint(
        "thread_id", "checkpoint_ns", "channel", "version", name="checkpoint_blobs_pkey"
    ),
    Index("checkpoint_blobs_thread_id_idx", "thread_id"),
    Index("ix_checkpoint_blobs_conversation", "organization_id", "user_id", "conversation_id"),
    ForeignKeyConstraint(
        ["organization_id", "user_id", "conversation_id"],
        ["conversations.organization_id", "conversations.user_id", "conversations.id"],
        name="fk_checkpoint_blobs_conversations",
        ondelete="CASCADE",
    ),
)

checkpoint_writes = Table(
    "checkpoint_writes",
    metadata,
    Column("thread_id", Text, nullable=False),
    Column("checkpoint_ns", Text, nullable=False, server_default=text("''")),
    Column("checkpoint_id", Text, nullable=False),
    Column("task_id", Text, nullable=False),
    Column("idx", Integer, nullable=False),
    Column("channel", Text, nullable=False),
    Column("type", Text),
    Column("blob", LargeBinary, nullable=False),
    Column("task_path", Text, nullable=False, server_default=text("''")),
    *_thread_owner_columns(),
    PrimaryKeyConstraint(
        "thread_id",
        "checkpoint_ns",
        "checkpoint_id",
        "task_id",
        "idx",
        name="checkpoint_writes_pkey",
    ),
    Index("checkpoint_writes_thread_id_idx", "thread_id"),
    Index("ix_checkpoint_writes_conversation", "organization_id", "user_id", "conversation_id"),
    ForeignKeyConstraint(
        ["organization_id", "user_id", "conversation_id"],
        ["conversations.organization_id", "conversations.user_id", "conversations.id"],
        name="fk_checkpoint_writes_conversations",
        ondelete="CASCADE",
    ),
)


# Spec 024: organization MCP catalog and private action confirmations.
TOOL_UNUSABLE_REASONS = (
    "name_invalid",
    "name_reserved",
    "description_too_long",
    "schema_too_long",
    "schema_unsupported",
)
TOOL_CONFIRMATION_STATUSES = (
    "pending",
    "approved",
    "refused",
    "expired",
    "superseded",
    "withdrawn",
)

tool_servers = Table(
    "tool_servers",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    Column("name", Text, nullable=False),
    Column("url", Text, nullable=False),
    Column("host", Text, nullable=False),
    Column("level", Text, nullable=False),
    Column("secret_ciphertext", LargeBinary),
    _ts("created_at"),
    _ts("updated_at"),
    # Spec 054 (migration 0048): its last real test, and where it was found.
    Column("disabled", Boolean, nullable=False, server_default=text("false")),
    _ts("tested_at", nullable=True),
    Column("test_outcome", Text),
    Column("resource_count", Integer),
    Column("prompt_count", Integer),
    Column("registry_name", Text),
    Column("registry_version", Text),
    # Spec 056 (migration 0049): one key for everyone, or the account of each person.
    Column("sign_in", Text, nullable=False, server_default=text("'shared'")),
    UniqueConstraint("organization_id", "id"),
    CheckConstraint(_in("sign_in", ("shared", "person")), name="sign_in"),
    CheckConstraint("sign_in = 'shared' OR secret_ciphertext IS NULL", name="one_way"),
    CheckConstraint(_in("level", ("standard", "confidential")), name="level"),
    CheckConstraint(
        _in("test_outcome", ("connected", "unauthorized", "unreachable", "incompatible")),
        name="test_outcome",
    ),
)

# Spec 056 (migration 0049, ADR-0044): what the publisher said of its connection, and Forge as it
# knows it; the tokens of each person, readable by them only; a connection in progress.
tool_server_logins = Table(
    "tool_server_logins",
    metadata,
    Column("organization_id", Uuid, primary_key=True),
    Column("server_id", Uuid, primary_key=True),
    Column("issuer", Text, nullable=False),
    Column("resource", Text, nullable=False),
    Column("authorization_url", Text, nullable=False),
    Column("token_url", Text, nullable=False),
    Column("revocation_url", Text),
    Column("scopes", Text, nullable=False),
    Column("says_issuer", Boolean, nullable=False),
    Column("client_id", Text, nullable=False),
    Column("client_secret_ciphertext", LargeBinary),
    Column("auth_method", Text, nullable=False),
    _ts("created_at"),
    ForeignKeyConstraint(
        ["organization_id", "server_id"],
        ["tool_servers.organization_id", "tool_servers.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint(
        _in("auth_method", ("none", "client_secret_post", "client_secret_basic")),
        name="auth_method",
    ),
    CheckConstraint("(auth_method = 'none') = (client_secret_ciphertext IS NULL)", name="secret"),
)

tool_server_connections = Table(
    "tool_server_connections",
    metadata,
    Column("organization_id", Uuid, primary_key=True),
    Column("server_id", Uuid, primary_key=True),
    Column("user_id", Uuid, primary_key=True),
    Column("connection_id", Uuid, nullable=False, unique=True),
    Column("tokens_ciphertext", LargeBinary, nullable=False),
    Column("status", Text, nullable=False),
    _ts("lease_until", nullable=True),
    _ts("granted_at"),
    _ts("updated_at"),
    ForeignKeyConstraint(
        ["organization_id", "server_id"],
        ["tool_servers.organization_id", "tool_servers.id"],
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["organization_id", "user_id"],
        ["memberships.organization_id", "memberships.user_id"],
        ondelete="CASCADE",
    ),
    CheckConstraint(_in("status", ("connected", "reconnect_required")), name="status"),
)
Index(
    "ix_tool_server_connections_user_id",
    tool_server_connections.c.organization_id,
    tool_server_connections.c.user_id,
)

tool_server_authorizations = Table(
    "tool_server_authorizations",
    metadata,
    Column("token_hash", LargeBinary, primary_key=True),
    Column("user_id", Uuid, nullable=False, index=True),
    Column("organization_id", Uuid, nullable=False),
    Column("server_id", Uuid, nullable=False),
    Column("session_token_hash", LargeBinary, nullable=False),
    Column("state", Text, nullable=False),
    Column("code_verifier", Text, nullable=False),
    _ts("created_at"),
    _ts("expires_at"),
    ForeignKeyConstraint(
        ["organization_id", "server_id"],
        ["tool_servers.organization_id", "tool_servers.id"],
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["organization_id", "user_id"],
        ["memberships.organization_id", "memberships.user_id"],
        ondelete="CASCADE",
    ),
)

# The official MCP registry, copied (spec 054, migration 0048): public, of no organization. The
# worker alone writes it; the API may only ask for an update.
registry_servers = Table(
    "registry_servers",
    metadata,
    Column("name", Text, primary_key=True),
    Column("title", Text, nullable=False),
    Column("description", Text, nullable=False),
    Column("version", Text, nullable=False),
    Column("url", Text, nullable=False),
    Column("host", Text, nullable=False),
    Column("needs_secret", Boolean, nullable=False),
    Column("status", Text, nullable=False),
    _ts("published_at"),
    _ts("updated_at"),
    CheckConstraint(_in("status", ("active", "deprecated", "deleted")), name="status"),
)
Index("ix_registry_servers_url", registry_servers.c.url)

registry_state = Table(
    "registry_state",
    metadata,
    Column("id", Boolean, primary_key=True, server_default=text("true")),
    _ts("requested_at", nullable=True),
    _ts("started_at", nullable=True),
    _ts("succeeded_at", nullable=True),
    _ts("whole_at", nullable=True),
    _ts("failed_at", nullable=True),
    Column("problem", Text),
    Column("left_out", Integer, nullable=False, server_default=text("0")),
    CheckConstraint("id", name="one_row"),
    CheckConstraint(_in("problem", ("unreachable", "unreadable", "too_large")), name="problem"),
)

tool_server_tools = Table(
    "tool_server_tools",
    metadata,
    Column("organization_id", Uuid, primary_key=True),
    Column("server_id", Uuid, primary_key=True),
    Column("name", Text, primary_key=True),
    Column("description", Text, nullable=False),
    Column("input_schema_text", Text, nullable=False),
    Column("declares_read_only", Boolean),
    Column("fingerprint", Text, nullable=False),
    Column("present", Boolean, nullable=False, server_default=text("true")),
    Column("unusable_reason", Text),
    Column("open", Boolean, nullable=False, server_default=text("false")),
    Column("kind", Text, nullable=False, server_default=text("'action'")),
    Column("approved_description", Text),
    Column("approved_input_schema_text", Text),
    Column("approved_fingerprint", Text),
    Column("changed", Boolean, nullable=False, server_default=text("false")),
    Column("changed_fingerprint", Text),
    _ts("read_at"),
    ForeignKeyConstraint(
        ["organization_id", "server_id"],
        ["tool_servers.organization_id", "tool_servers.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint(_in("kind", ("read", "action")), name="kind"),
    CheckConstraint(
        f"unusable_reason IS NULL OR {_in('unusable_reason', TOOL_UNUSABLE_REASONS)}",
        name="unusable_reason",
    ),
    CheckConstraint(
        "NOT open OR (unusable_reason IS NULL AND present AND approved_fingerprint IS NOT NULL "
        "AND approved_fingerprint = fingerprint AND NOT changed)",
        name="open",
    ),
)

# The databases of the organization, read only (spec 052, migration 0046).
data_sources = Table(
    "data_sources",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column(
        "organization_id",
        Uuid,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("name", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("host", Text, nullable=False),
    Column("port", Integer, nullable=False),
    Column("database", Text, nullable=False),
    Column("username", Text, nullable=False),
    Column("password_ciphertext", LargeBinary, nullable=False),
    Column("certificate", Text),
    Column("level", Text, nullable=False),
    Column("audience", Text, nullable=False),
    _ts("created_at"),
    _ts("updated_at"),
    UniqueConstraint("organization_id", "id"),
    CheckConstraint(_in("kind", ("postgresql", "supabase")), name="kind"),
    CheckConstraint(_in("level", ("standard", "confidential")), name="level"),
    CheckConstraint(_in("audience", ("admins", "members", "chosen")), name="audience"),
    CheckConstraint("port BETWEEN 1 AND 65535", name="port"),
    CheckConstraint(
        "octet_length(password_ciphertext) BETWEEN 1 AND 20000", name="password_ciphertext"
    ),
)

data_source_people = Table(
    "data_source_people",
    metadata,
    Column("organization_id", Uuid, primary_key=True),
    Column("source_id", Uuid, primary_key=True),
    Column("user_id", Uuid, primary_key=True),
    ForeignKeyConstraint(
        ["organization_id", "source_id"],
        ["data_sources.organization_id", "data_sources.id"],
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["organization_id", "user_id"],
        ["memberships.organization_id", "memberships.user_id"],
        ondelete="CASCADE",
    ),
)

data_source_tables = Table(
    "data_source_tables",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("source_id", Uuid, nullable=False),
    Column("schema_name", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("label", Text, nullable=False),
    Column("columns", JSONB, nullable=False),
    UniqueConstraint(
        "organization_id",
        "source_id",
        "schema_name",
        "name",
        name="uq_data_source_tables_name",
    ),
    ForeignKeyConstraint(
        ["organization_id", "source_id"],
        ["data_sources.organization_id", "data_sources.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint(
        "jsonb_typeof(columns) = 'array' AND jsonb_array_length(columns) BETWEEN 1 AND 40",
        name="columns",
    ),
)

tool_confirmations = Table(
    "tool_confirmations",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("conversation_id", Uuid, nullable=False),
    Column("server_id", Uuid),
    Column("tool_name", Text, nullable=False),
    Column("tool_call_id", Text, nullable=False),
    Column("fingerprint", Text, nullable=False),
    Column("arguments_digest", Text, nullable=False),
    Column("status", Text, nullable=False),
    _ts("created_at"),
    _ts("expires_at"),
    Column("decided_at", DateTime(timezone=True)),
    ForeignKeyConstraint(
        ["organization_id", "user_id", "conversation_id"],
        ["conversations.organization_id", "conversations.user_id", "conversations.id"],
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["organization_id", "server_id"],
        ["tool_servers.organization_id", "tool_servers.id"],
        ondelete="SET NULL (server_id)",
    ),
    CheckConstraint(_in("status", TOOL_CONFIRMATION_STATUSES), name="status"),
    Index(
        "ix_tool_confirmations_pending",
        "conversation_id",
        unique=True,
        postgresql_where=text("status = 'pending'"),
    ),
)
