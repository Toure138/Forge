"""Versions, draft, trial and suggested questions of a configured agent (spec 015, ADR-0024).

Revision ID: 0024
Revises: 0023

- `configured_agents` stays what everyone is served: the published version, with its number.
- `configured_agent_versions`: the versions kept, the published one included. Its bases are ids
  without a foreign key: a deleted base stays recognizable. Never changed: no UPDATE.
- `configured_agent_drafts`: at most one per agent; `revision` changes at each save.
- `conversations.trial_agent_id`: the conversation is the trial of that draft, one at most. Deleting
  the draft deletes it, whoever does it (a cascade runs as the owner of the table).
"""

from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

ORG_POLICY = "organization_id = app_current_org()"
CONTENT = """
            name text NOT NULL,
            description text NOT NULL,
            instructions text NOT NULL,
            default_model_id text,
            knowledge_base_ids uuid[] NOT NULL,
            suggested_questions text[] NOT NULL,
"""


def _questions(table: str) -> str:
    return (
        f"CONSTRAINT ck_{table}_suggested_questions CHECK ("
        "cardinality(suggested_questions) <= 4 "
        "AND array_position(suggested_questions, NULL) IS NULL "
        "AND char_length(array_to_string(suggested_questions, '')) <= 600)"
    )


def _content_checks(table: str) -> str:
    return f"""
            CONSTRAINT ck_{table}_name_length
                CHECK (char_length(name) BETWEEN 1 AND 80 AND btrim(name) <> ''),
            CONSTRAINT ck_{table}_description_length CHECK (char_length(description) <= 300),
            CONSTRAINT ck_{table}_instructions_length CHECK (char_length(instructions) <= 4000),
            CONSTRAINT ck_{table}_knowledge_base_ids CHECK (
                cardinality(knowledge_base_ids) <= 10
                AND array_position(knowledge_base_ids, NULL) IS NULL),
            {_questions(table)},
            CONSTRAINT fk_{table}_agent FOREIGN KEY (organization_id, agent_id)
                REFERENCES configured_agents (organization_id, id) ON DELETE CASCADE
"""


TABLES = {
    "configured_agent_versions": f"""
        CREATE TABLE configured_agent_versions (
            organization_id uuid NOT NULL,
            agent_id uuid NOT NULL,
            number integer NOT NULL,
            {CONTENT}
            changed_fields text[] NOT NULL,
            published_at timestamptz NOT NULL,
            CONSTRAINT pk_configured_agent_versions PRIMARY KEY (agent_id, number),
            CONSTRAINT ck_configured_agent_versions_number CHECK (number >= 1),
            {_content_checks("configured_agent_versions")}
        )
    """,
    "configured_agent_drafts": f"""
        CREATE TABLE configured_agent_drafts (
            organization_id uuid NOT NULL,
            agent_id uuid NOT NULL,
            revision uuid NOT NULL,
            {CONTENT}
            updated_at timestamptz NOT NULL,
            CONSTRAINT pk_configured_agent_drafts PRIMARY KEY (agent_id),
            CONSTRAINT uq_configured_agent_drafts_organization_id_agent_id
                UNIQUE (organization_id, agent_id),
            {_content_checks("configured_agent_drafts")}
        )
    """,
}
APP_GRANTS = {
    "configured_agent_versions": "SELECT, INSERT, DELETE",
    "configured_agent_drafts": (
        "SELECT, INSERT, DELETE, UPDATE (revision, name, description, instructions, "
        "default_model_id, knowledge_base_ids, suggested_questions, updated_at)"
    ),
}
COPIED = ("configured_agents", "configured_agent_knowledge_bases", "configured_agent_versions")


def upgrade() -> None:
    op.execute(f"""
        ALTER TABLE configured_agents
            ADD COLUMN version integer NOT NULL DEFAULT 1,
            ADD COLUMN suggested_questions text[] NOT NULL DEFAULT '{{}}',
            ADD CONSTRAINT ck_configured_agents_version CHECK (version >= 1),
            ADD {_questions("configured_agents")}
    """)
    op.execute("GRANT UPDATE (version, suggested_questions) ON configured_agents TO forge_app")
    for table, definition in TABLES.items():
        op.execute(definition)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY app_org_isolation ON {table} TO forge_app "
            f"USING ({ORG_POLICY}) WITH CHECK ({ORG_POLICY})"
        )
        op.execute(f"GRANT {APP_GRANTS[table]} ON {table} TO forge_app")

    # The agents of before are their version 1 (Q17). The transaction holds the exclusive locks
    # until the policies are forced again.
    for table in COPIED:
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    op.execute("""
        INSERT INTO configured_agent_versions
            (organization_id, agent_id, number, name, description, instructions,
             default_model_id, knowledge_base_ids, suggested_questions, changed_fields,
             published_at)
        SELECT a.organization_id, a.id, 1, a.name, a.description, a.instructions,
               a.default_model_id,
               ARRAY(SELECT b.knowledge_base_id FROM configured_agent_knowledge_bases AS b
                     WHERE b.agent_id = a.id ORDER BY b.knowledge_base_id),
               '{}', '{}', a.updated_at
        FROM configured_agents AS a
    """)
    for table in COPIED:
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    op.execute("""
        ALTER TABLE conversations
            ADD COLUMN trial_agent_id uuid,
            ADD CONSTRAINT uq_conversations_trial_agent_id UNIQUE (trial_agent_id),
            ADD CONSTRAINT fk_conversations_trial FOREIGN KEY (organization_id, trial_agent_id)
                REFERENCES configured_agent_drafts (organization_id, agent_id) ON DELETE CASCADE,
            ADD CONSTRAINT ck_conversations_trial CHECK (
                trial_agent_id IS NULL
                OR (agent_name = 'configured' AND configured_agent_id IS NULL))
    """)
    op.execute("GRANT SELECT (trial_agent_id) ON conversations TO forge_expiry")
    _replace_expiry(
        "last_message_at <= p_cutoff OR unasked_until <= p_now OR (trial_agent_id IS NOT NULL "
        "AND last_message_at <= p_now - interval '24 hours')"
    )


def _replace_expiry(expired: str) -> None:
    """The same function, owner and rights as 0022, with another condition."""
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    op.execute("SET ROLE forge_expiry")
    op.execute(f"""
        CREATE OR REPLACE FUNCTION app_expire_conversations(
            p_cutoff timestamptz, p_now timestamptz, p_limit integer)
        RETURNS integer LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            WITH deleted AS (
                DELETE FROM public.conversations WHERE ({expired}) AND id IN (
                    SELECT id FROM public.conversations WHERE ({expired})
                    ORDER BY last_message_at, id
                    LIMIT LEAST(500, GREATEST(0, COALESCE(p_limit, 0)))
                ) RETURNING id
            ) SELECT count(*)::integer FROM deleted
        $$
    """)
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")


def downgrade() -> None:
    _replace_expiry("last_message_at <= p_cutoff OR unasked_until <= p_now")
    op.execute("REVOKE SELECT (trial_agent_id) ON conversations FROM forge_expiry")
    # A trial would become an ordinary conversation: deleted, as its draft is.
    op.execute("ALTER TABLE conversations NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM conversations WHERE trial_agent_id IS NOT NULL")
    op.execute("ALTER TABLE conversations FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE conversations DROP COLUMN trial_agent_id")
    op.execute("DROP TABLE configured_agent_drafts")
    op.execute("DROP TABLE configured_agent_versions")
    op.execute("ALTER TABLE configured_agents DROP COLUMN version, DROP COLUMN suggested_questions")
