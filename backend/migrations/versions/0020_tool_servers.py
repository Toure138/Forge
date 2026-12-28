"""Organization MCP servers and personal action confirmations (spec 024)."""

from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

ORG = "organization_id = app_current_org()"
OWNER = f"{ORG} AND user_id = app_current_user()"
OLD_TARGETS = (
    "'organization', 'member', 'invitation', 'agent', 'knowledge_base', "
    "'document', 'drive_mount', 'workflow'"
)
REASONS = (
    "'name_invalid', 'name_reserved', 'description_too_long', "
    "'schema_too_long', 'schema_unsupported'"
)
STATUSES = "'pending', 'approved', 'refused', 'expired', 'superseded', 'withdrawn'"


def _rls(table: str, condition: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY app_org_isolation ON {table} TO forge_app "
        f"USING ({condition}) WITH CHECK ({condition})"
    )


def _audit_targets(values: str, *, not_valid: bool = False) -> None:
    op.execute("ALTER TABLE audit_events DROP CONSTRAINT ck_audit_events_target_type")
    suffix = " NOT VALID" if not_valid else ""
    op.execute(
        f"ALTER TABLE audit_events ADD CONSTRAINT ck_audit_events_target_type "
        f"CHECK (target_type IS NULL OR target_type IN ({values})){suffix}"
    )


def upgrade() -> None:
    op.execute("""
        CREATE TABLE tool_servers (
            id uuid NOT NULL CONSTRAINT pk_tool_servers PRIMARY KEY,
            organization_id uuid NOT NULL
                CONSTRAINT fk_tool_servers_organization_id_organizations
                REFERENCES organizations (id),
            name text NOT NULL,
            url text NOT NULL,
            host text NOT NULL,
            level text NOT NULL,
            secret_ciphertext bytea,
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL,
            CONSTRAINT uq_tool_servers_organization_id_id UNIQUE (organization_id, id),
            CONSTRAINT ck_tool_servers_level CHECK (level IN ('standard', 'confidential'))
        )
    """)
    op.execute(f"""
        CREATE TABLE tool_server_tools (
            organization_id uuid NOT NULL,
            server_id uuid NOT NULL,
            name text NOT NULL,
            description text NOT NULL,
            input_schema_text text NOT NULL,
            declares_read_only boolean,
            fingerprint text NOT NULL,
            present boolean NOT NULL DEFAULT true,
            unusable_reason text,
            open boolean NOT NULL DEFAULT false,
            kind text NOT NULL DEFAULT 'action',
            approved_description text,
            approved_input_schema_text text,
            approved_fingerprint text,
            changed boolean NOT NULL DEFAULT false,
            changed_fingerprint text,
            read_at timestamptz NOT NULL,
            CONSTRAINT pk_tool_server_tools PRIMARY KEY (organization_id, server_id, name),
            CONSTRAINT fk_tool_server_tools_organization_id_tool_servers
                FOREIGN KEY (organization_id, server_id)
                REFERENCES tool_servers (organization_id, id) ON DELETE CASCADE,
            CONSTRAINT ck_tool_server_tools_kind CHECK (kind IN ('read', 'action')),
            CONSTRAINT ck_tool_server_tools_unusable_reason
                CHECK (unusable_reason IS NULL OR unusable_reason IN ({REASONS})),
            CONSTRAINT ck_tool_server_tools_open CHECK (
                NOT open OR (unusable_reason IS NULL AND present
                             AND approved_fingerprint IS NOT NULL
                             AND approved_fingerprint = fingerprint AND NOT changed)
            )
        )
    """)
    op.execute(f"""
        CREATE TABLE tool_confirmations (
            id uuid NOT NULL CONSTRAINT pk_tool_confirmations PRIMARY KEY,
            organization_id uuid NOT NULL,
            user_id uuid NOT NULL,
            conversation_id uuid NOT NULL,
            server_id uuid,
            tool_name text NOT NULL,
            tool_call_id text NOT NULL,
            fingerprint text NOT NULL,
            arguments_digest text NOT NULL,
            status text NOT NULL,
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            decided_at timestamptz,
            CONSTRAINT fk_tool_confirmations_organization_id_conversations
                FOREIGN KEY (organization_id, user_id, conversation_id)
                REFERENCES conversations (organization_id, user_id, id) ON DELETE CASCADE,
            CONSTRAINT fk_tool_confirmations_organization_id_tool_servers
                FOREIGN KEY (organization_id, server_id)
                REFERENCES tool_servers (organization_id, id)
                ON DELETE SET NULL (server_id),
            CONSTRAINT ck_tool_confirmations_status CHECK (status IN ({STATUSES}))
        )
    """)
    op.execute(
        "CREATE UNIQUE INDEX ix_tool_confirmations_pending ON tool_confirmations "
        "(conversation_id) WHERE status = 'pending'"
    )
    op.execute("""
        ALTER TABLE conversations
        ADD COLUMN tool_server_id uuid,
        ADD COLUMN had_tool_server boolean NOT NULL DEFAULT false,
        ADD CONSTRAINT fk_conversations_organization_id_tool_servers
            FOREIGN KEY (organization_id, tool_server_id)
            REFERENCES tool_servers (organization_id, id)
            ON DELETE SET NULL (tool_server_id),
        ADD CONSTRAINT ck_conversations_tool_server
            CHECK (tool_server_id IS NULL OR (agent_name = 'assistant' AND had_tool_server))
    """)
    _rls("tool_servers", ORG)
    _rls("tool_server_tools", ORG)
    _rls("tool_confirmations", OWNER)
    op.execute("GRANT SELECT, INSERT, DELETE ON tool_servers TO forge_app")
    op.execute(
        "GRANT UPDATE (name, url, host, level, secret_ciphertext, updated_at) "
        "ON tool_servers TO forge_app"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON tool_server_tools TO forge_app")
    op.execute("GRANT SELECT, INSERT ON tool_confirmations TO forge_app")
    op.execute("GRANT UPDATE (status, decided_at) ON tool_confirmations TO forge_app")
    _audit_targets(f"{OLD_TARGETS}, 'tool_server'")


def downgrade() -> None:
    op.execute("ALTER TABLE conversations DROP COLUMN tool_server_id, DROP COLUMN had_tool_server")
    op.execute("DROP TABLE tool_confirmations")
    op.execute("DROP TABLE tool_server_tools")
    op.execute("DROP TABLE tool_servers")
    _audit_targets(OLD_TARGETS, not_valid=True)
