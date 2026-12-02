"""Knowledge bases (spec 004).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-02

Explicit SQL only (ADR-0003, ADR-0005). Written in four parts (tasks T005 to T008 of spec 004);
this revision is not applied to the developer's `forge` database before migration 0005 exists.

Part 1 (T005): knowledge bases and their members.

- `knowledge_bases`: one organization each; the name is NOT unique (FR-1: two bases of one
  organization may share a name, and a unique name would reveal another base, AC-3);
  `UNIQUE (organization_id, id)` is the target of the composite foreign keys, so that a row that
  points at a base always carries the base's own organization.
- `knowledge_base_members`: a member of a base is a member of the base's organization (composite
  foreign key to `memberships`, FR-6). No CASCADE from `memberships`: leaving the organization
  revokes the memberships of its bases explicitly, with their audit entries (spec 004, FR-9); a
  forgotten revocation fails instead of passing silently. Deleting a base deletes its members.
- `audit_events`: target types `knowledge_base` and `document`.

Every new table, in this same revision: `organization_id`, ENABLE + FORCE ROW LEVEL SECURITY, a
policy TO forge_app (USING and WITH CHECK) and its grants (plan « RLS et droits »). forge_worker
and forge_dispatcher have nothing on these two tables.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ORG_POLICY = "organization_id = app_current_org()"

# --- Part 1: knowledge bases and their members -------------------------------------------------

KNOWLEDGE_BASE_TABLES = {
    "knowledge_bases": """
        CREATE TABLE knowledge_bases (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            name text NOT NULL,
            level text NOT NULL,
            created_by uuid NOT NULL,
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL,
            CONSTRAINT pk_knowledge_bases PRIMARY KEY (id),
            CONSTRAINT uq_knowledge_bases_organization_id_id UNIQUE (organization_id, id),
            CONSTRAINT fk_knowledge_bases_organization_id_organizations
                FOREIGN KEY (organization_id) REFERENCES organizations (id),
            CONSTRAINT fk_knowledge_bases_created_by_users
                FOREIGN KEY (created_by) REFERENCES users (id),
            CONSTRAINT ck_knowledge_bases_name_length
                CHECK (char_length(name) BETWEEN 1 AND 100 AND btrim(name) <> ''),
            CONSTRAINT ck_knowledge_bases_level CHECK (level IN ('standard', 'confidential'))
        )
    """,
    "knowledge_base_members": """
        CREATE TABLE knowledge_base_members (
            organization_id uuid NOT NULL,
            knowledge_base_id uuid NOT NULL,
            user_id uuid NOT NULL,
            role text NOT NULL,
            added_as_admin_at timestamptz,
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL,
            CONSTRAINT pk_knowledge_base_members PRIMARY KEY (knowledge_base_id, user_id),
            CONSTRAINT fk_knowledge_base_members_organization_id_knowledge_bases
                FOREIGN KEY (organization_id, knowledge_base_id)
                REFERENCES knowledge_bases (organization_id, id) ON DELETE CASCADE,
            CONSTRAINT fk_knowledge_base_members_organization_id_memberships
                FOREIGN KEY (organization_id, user_id)
                REFERENCES memberships (organization_id, user_id),
            CONSTRAINT ck_knowledge_base_members_role
                CHECK (role IN ('owner', 'editor', 'reader'))
        )
    """,
}
KNOWLEDGE_BASE_INDEXES = (
    # « My bases » (the current user's memberships) and the foreign key to `memberships`.
    "CREATE INDEX ix_knowledge_base_members_organization_id_user_id "
    "ON knowledge_base_members (organization_id, user_id)",
)
# Plan « RLS et droits »: forge_app only.
KNOWLEDGE_BASE_APP_GRANTS = {
    "knowledge_bases": "SELECT, INSERT, UPDATE, DELETE",
    "knowledge_base_members": "SELECT, INSERT, UPDATE, DELETE",
}

# audit_events: the target types of 0003, then those of 0004 (`knowledge_base`, `document`).
AUDIT_TARGET_TYPE_CHECK = "ck_audit_events_target_type"
AUDIT_TARGET_TYPES_0003 = "'organization', 'member', 'invitation', 'agent'"
AUDIT_TARGET_TYPES_0004 = f"{AUDIT_TARGET_TYPES_0003}, 'knowledge_base', 'document'"


def _set_audit_target_types(values: str, *, not_valid: bool = False) -> None:
    suffix = " NOT VALID" if not_valid else ""
    op.execute(f"ALTER TABLE audit_events DROP CONSTRAINT {AUDIT_TARGET_TYPE_CHECK}")
    op.execute(
        f"ALTER TABLE audit_events ADD CONSTRAINT {AUDIT_TARGET_TYPE_CHECK} "
        f"CHECK (target_type IS NULL OR target_type IN ({values})){suffix}"
    )


def _protect(table: str, app_grants: str) -> None:
    """RLS enabled and forced, the organization policy TO forge_app, and its grants."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY app_org_isolation ON {table} TO forge_app "
        f"USING ({ORG_POLICY}) WITH CHECK ({ORG_POLICY})"
    )
    op.execute(f"GRANT {app_grants} ON {table} TO forge_app")


def upgrade() -> None:
    for ddl in KNOWLEDGE_BASE_TABLES.values():
        op.execute(ddl)
    for ddl in KNOWLEDGE_BASE_INDEXES:
        op.execute(ddl)
    for table, grants in KNOWLEDGE_BASE_APP_GRANTS.items():
        _protect(table, grants)
    _set_audit_target_types(AUDIT_TARGET_TYPES_0004)


def downgrade() -> None:
    # Rows written since 0004 (target `knowledge_base` or `document`) may exist: the constraint
    # of 0003 comes back NOT VALID, enforced on new rows only (as in 0003's downgrade).
    _set_audit_target_types(AUDIT_TARGET_TYPES_0003, not_valid=True)
    # Policies, grants and indexes go with their tables.
    for table in reversed(KNOWLEDGE_BASE_TABLES):
        op.execute(f"DROP TABLE {table}")
