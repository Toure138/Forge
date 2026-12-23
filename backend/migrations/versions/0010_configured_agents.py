"""Configured agents, their knowledge bases and their named shares (spec 009).

Revision ID: 0010
Revises: 0009

Explicit SQL only (ADR-0003, ADR-0012).

- `configured_agents`: one organization each. The owner is a member of the organization (composite
  foreign key to `memberships`), or null (« ownerless », FR-19). No CASCADE from `memberships`: a
  departure releases the agents explicitly, with their audit entries; a forgotten release fails
  instead of passing silently. The name is NOT unique (FR-2: a refusal would reveal an invisible
  agent). `default_model_id` is a catalog id, checked by the service (the catalog is code).
- `configured_agent_knowledge_bases`: the bases plugged into an agent. Deleting the agent or the
  base unplugs it (CASCADE).
- `configured_agent_shares`: the people an agent is shared with by name. Deleting the agent deletes
  them (CASCADE); no CASCADE from `memberships`, as above. The scope of an agent is not stored: it
  follows from `shared_with_organization` and these rows.
- `conversations.configured_agent_id`: the agent of a conversation whose `agent_name` is
  `configured`, a reserved name. Deleting the agent sets this column alone to null: the
  conversation keeps its organization and its name, so no agent can ever continue it.

Every new table, in this same revision: `organization_id`, ENABLE + FORCE ROW LEVEL SECURITY, a
policy TO forge_app (USING and WITH CHECK) and its grants (plan « RLS et droits »). forge_app may
change only the listed columns of an agent: its `kind`, id, organization and creation date are
fixed in the database (FR-3). It still has no UPDATE on `conversations`. forge_worker,
forge_dispatcher and forge_self_reader have nothing here. Cascades run as the table owner.
"""

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

ORG_POLICY = "organization_id = app_current_org()"

# In creation order. The two foreign keys of `configured_agent_knowledge_bases` have a short name:
# the usual one would exceed the 63 characters of a Postgres identifier.
TABLES = {
    "configured_agents": """
        CREATE TABLE configured_agents (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            owner_user_id uuid,
            kind text NOT NULL,
            name text NOT NULL,
            description text NOT NULL,
            instructions text NOT NULL,
            default_model_id text,
            shared_with_organization boolean NOT NULL,
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL,
            CONSTRAINT pk_configured_agents PRIMARY KEY (id),
            CONSTRAINT uq_configured_agents_organization_id_id UNIQUE (organization_id, id),
            CONSTRAINT fk_configured_agents_organization_id_organizations
                FOREIGN KEY (organization_id) REFERENCES organizations (id),
            CONSTRAINT fk_configured_agents_organization_id_memberships
                FOREIGN KEY (organization_id, owner_user_id)
                REFERENCES memberships (organization_id, user_id),
            CONSTRAINT ck_configured_agents_kind CHECK (kind IN ('rag')),
            CONSTRAINT ck_configured_agents_name_length
                CHECK (char_length(name) BETWEEN 1 AND 80 AND btrim(name) <> ''),
            CONSTRAINT ck_configured_agents_description_length
                CHECK (char_length(description) <= 300),
            CONSTRAINT ck_configured_agents_instructions_length
                CHECK (char_length(instructions) <= 4000)
        )
    """,
    "configured_agent_knowledge_bases": """
        CREATE TABLE configured_agent_knowledge_bases (
            organization_id uuid NOT NULL,
            agent_id uuid NOT NULL,
            knowledge_base_id uuid NOT NULL,
            created_at timestamptz NOT NULL,
            CONSTRAINT pk_configured_agent_knowledge_bases
                PRIMARY KEY (agent_id, knowledge_base_id),
            CONSTRAINT fk_configured_agent_knowledge_bases_agent
                FOREIGN KEY (organization_id, agent_id)
                REFERENCES configured_agents (organization_id, id) ON DELETE CASCADE,
            CONSTRAINT fk_configured_agent_knowledge_bases_knowledge_base
                FOREIGN KEY (organization_id, knowledge_base_id)
                REFERENCES knowledge_bases (organization_id, id) ON DELETE CASCADE
        )
    """,
    "configured_agent_shares": """
        CREATE TABLE configured_agent_shares (
            organization_id uuid NOT NULL,
            agent_id uuid NOT NULL,
            user_id uuid NOT NULL,
            created_at timestamptz NOT NULL,
            CONSTRAINT pk_configured_agent_shares PRIMARY KEY (agent_id, user_id),
            CONSTRAINT fk_configured_agent_shares_organization_id_configured_agents
                FOREIGN KEY (organization_id, agent_id)
                REFERENCES configured_agents (organization_id, id) ON DELETE CASCADE,
            CONSTRAINT fk_configured_agent_shares_organization_id_memberships
                FOREIGN KEY (organization_id, user_id)
                REFERENCES memberships (organization_id, user_id)
        )
    """,
}
APP_GRANTS = {
    "configured_agents": (
        "SELECT, INSERT, DELETE, UPDATE (owner_user_id, name, description, instructions, "
        "default_model_id, shared_with_organization, updated_at)"
    ),
    "configured_agent_knowledge_bases": "SELECT, INSERT, DELETE",
    "configured_agent_shares": "SELECT, INSERT, DELETE",
}


def upgrade() -> None:
    for table, definition in TABLES.items():
        op.execute(definition)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY app_org_isolation ON {table} TO forge_app "
            f"USING ({ORG_POLICY}) WITH CHECK ({ORG_POLICY})"
        )
        op.execute(f"GRANT {APP_GRANTS[table]} ON {table} TO forge_app")
    # « Shared with me », and the shares to remove when a person leaves.
    op.execute(
        "CREATE INDEX ix_configured_agent_shares_organization_id_user_id "
        "ON configured_agent_shares (organization_id, user_id)"
    )
    op.execute(
        "ALTER TABLE conversations "
        "ADD COLUMN configured_agent_id uuid, "
        "ADD CONSTRAINT fk_conversations_organization_id_configured_agents "
        "FOREIGN KEY (organization_id, configured_agent_id) "
        "REFERENCES configured_agents (organization_id, id) "
        "ON DELETE SET NULL (configured_agent_id), "
        "ADD CONSTRAINT ck_conversations_configured_agent "
        "CHECK (configured_agent_id IS NULL OR agent_name = 'configured')"
    )
    op.execute(
        "CREATE INDEX ix_conversations_organization_id_configured_agent_id "
        "ON conversations (organization_id, configured_agent_id) "
        "WHERE configured_agent_id IS NOT NULL"
    )


def downgrade() -> None:
    # Its constraints and its index go with the column. The `configured` conversations stay, out of
    # reach of the previous code, which knows no agent of that name.
    op.execute("ALTER TABLE conversations DROP COLUMN configured_agent_id")
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table}")
