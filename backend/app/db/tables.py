"""SQLAlchemy Core tables (no ORM, ADR-0003).

The schema itself is created by the Alembic migrations (`migrations/versions/`), which also hold
RLS, policies and grants. These objects are what the code queries with; a test checks that they
match the migrated schema.

Scopes (constitution X): `users`, `sessions` and `login_requests` are global; every other table
belongs to an organization (`organization_id`, or `id` for `organizations`) and is protected by
RLS (migration 0002 for spec 001, and the migration that creates each later table).

No timestamp has a server default: dates come from the injected clock (`now` passed by services),
so that expirations are testable and never decided by the database's `now()`.
"""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    LargeBinary,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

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
)
# Knowledge bases (spec 004). The base roles mirror `authz.KnowledgeBaseRole` (same rule as
# `ROLE_VALUES`, checked by `tests/test_authz.py` from T019 on).
KNOWLEDGE_BASE_LEVEL_VALUES = ("standard", "confidential")
KNOWLEDGE_BASE_ROLE_VALUES = ("owner", "editor", "reader")

# Model rules of an organization (spec 003, FR-10): 1 to 50 allowed models, the default among them.
MAX_ALLOWED_MODELS = 50


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _ts(name: str, *, nullable: bool = False) -> Column[object]:
    return Column(name, DateTime(timezone=True), nullable=nullable)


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
    # Names are NOT unique: a unique constraint would reveal that an organization exists (FR-16).
    CheckConstraint(
        "char_length(name) BETWEEN 1 AND 100 AND btrim(name) <> ''", name="name_length"
    ),
    CheckConstraint(
        f"cardinality(allowed_model_ids) BETWEEN 1 AND {MAX_ALLOWED_MODELS} "
        "AND default_model_id = ANY (allowed_model_ids)",
        name="model_rules",
    ),
)

memberships = Table(
    "memberships",
    metadata,
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False, index=True),
    Column("role", Text, nullable=False),
    _ts("created_at"),
    _ts("updated_at"),
    PrimaryKeyConstraint("organization_id", "user_id"),
    CheckConstraint(_in("role", ROLE_VALUES), name="role"),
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
    # Fixed at creation (FR-18): forge_app has no UPDATE on this table. No server default.
    Column("model_id", Text, nullable=False),
    Index("ix_conversations_organization_id_user_id", "organization_id", "user_id"),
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
