"""The databases of an organization, read only (spec 052, plan P3; ADR-0041).

Revision ID: 0046
Revises: 0045

- `data_sources`: how to reach one, its level and who may use it. The password is encrypted by the
  application; an address never changes without it.
- `data_source_people`: the people of the audience « chosen »; gone with their membership.
- `data_source_tables`: what is opened of it: a table, a name to read, its columns and their kind.
- RLS « organization » forced on the three. They go with the organization, as 0039 did.
- `audit_events.target_type`: `data_source`.

Downgrade: the three tables go; the taken files stay until their end.
"""

from alembic import op

revision: str = "0046"
down_revision: str | None = "0045"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

ORG = "organization_id = app_current_org()"
TARGETS_0020 = (
    "'organization', 'member', 'invitation', 'agent', 'knowledge_base', "
    "'document', 'drive_mount', 'workflow', 'tool_server'"
)
SOURCES = """
    CREATE TABLE data_sources (
        id uuid NOT NULL,
        organization_id uuid NOT NULL,
        name text NOT NULL,
        kind text NOT NULL,
        host text NOT NULL,
        port integer NOT NULL,
        database text NOT NULL,
        username text NOT NULL,
        password_ciphertext bytea NOT NULL,
        certificate text,
        level text NOT NULL,
        audience text NOT NULL,
        created_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL,
        CONSTRAINT pk_data_sources PRIMARY KEY (id),
        CONSTRAINT uq_data_sources_organization_id_id UNIQUE (organization_id, id),
        CONSTRAINT fk_data_sources_organization_id_organizations
            FOREIGN KEY (organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
        CONSTRAINT ck_data_sources_kind CHECK (kind IN ('postgresql', 'supabase')),
        CONSTRAINT ck_data_sources_level CHECK (level IN ('standard', 'confidential')),
        CONSTRAINT ck_data_sources_audience CHECK (audience IN ('admins', 'members', 'chosen')),
        CONSTRAINT ck_data_sources_port CHECK (port BETWEEN 1 AND 65535),
        CONSTRAINT ck_data_sources_password_ciphertext
            CHECK (octet_length(password_ciphertext) BETWEEN 1 AND 20000)
    )
"""
PEOPLE = """
    CREATE TABLE data_source_people (
        organization_id uuid NOT NULL,
        source_id uuid NOT NULL,
        user_id uuid NOT NULL,
        CONSTRAINT pk_data_source_people PRIMARY KEY (organization_id, source_id, user_id),
        CONSTRAINT fk_data_source_people_organization_id_data_sources
            FOREIGN KEY (organization_id, source_id)
            REFERENCES data_sources (organization_id, id) ON DELETE CASCADE,
        CONSTRAINT fk_data_source_people_organization_id_memberships
            FOREIGN KEY (organization_id, user_id)
            REFERENCES memberships (organization_id, user_id) ON DELETE CASCADE
    )
"""
TABLES = """
    CREATE TABLE data_source_tables (
        id uuid NOT NULL,
        organization_id uuid NOT NULL,
        source_id uuid NOT NULL,
        schema_name text NOT NULL,
        name text NOT NULL,
        label text NOT NULL,
        columns jsonb NOT NULL,
        CONSTRAINT pk_data_source_tables PRIMARY KEY (id),
        CONSTRAINT uq_data_source_tables_name
            UNIQUE (organization_id, source_id, schema_name, name),
        CONSTRAINT fk_data_source_tables_organization_id_data_sources
            FOREIGN KEY (organization_id, source_id)
            REFERENCES data_sources (organization_id, id) ON DELETE CASCADE,
        CONSTRAINT ck_data_source_tables_columns CHECK (
            jsonb_typeof(columns) = 'array' AND jsonb_array_length(columns) BETWEEN 1 AND 40)
    )
"""
CHANGED = (
    "name, kind, host, port, database, username, password_ciphertext, certificate, level, "
    "audience, updated_at"
)


def _audit_targets(values: str, *, not_valid: bool = False) -> None:
    op.execute("ALTER TABLE audit_events DROP CONSTRAINT ck_audit_events_target_type")
    suffix = " NOT VALID" if not_valid else ""
    op.execute(
        "ALTER TABLE audit_events ADD CONSTRAINT ck_audit_events_target_type "
        f"CHECK (target_type IS NULL OR target_type IN ({values})){suffix}"
    )


def upgrade() -> None:
    for table, definition in (
        ("data_sources", SOURCES),
        ("data_source_people", PEOPLE),
        ("data_source_tables", TABLES),
    ):
        op.execute(definition)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY app_org_isolation ON {table} TO forge_app "
            f"USING ({ORG}) WITH CHECK ({ORG})"
        )
        op.execute(f"GRANT SELECT, INSERT, DELETE ON {table} TO forge_app")
    op.execute(f"GRANT UPDATE ({CHANGED}) ON data_sources TO forge_app")
    op.execute("GRANT UPDATE (label, columns) ON data_source_tables TO forge_app")
    _audit_targets(f"{TARGETS_0020}, 'data_source'")


def downgrade() -> None:
    for table in ("data_source_tables", "data_source_people", "data_sources"):
        op.execute(f"DROP TABLE {table}")
    _audit_targets(TARGETS_0020, not_valid=True)
