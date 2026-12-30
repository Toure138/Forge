"""One discussion, a mode for each message (spec 040, plan P2; ADR-0031).

Revision ID: 0035
Revises: 0034

- `conversations.confidential`: something confidential was read in this discussion with « Forge ».
  It never goes back, even for the API: a trigger refuses it.
- `conversation_knowledge_bases.active`: a base taken out is no longer searched, but what was said
  from it still depends on it.
- `conversation_messages`: on an answer, the mode, the model and the shared agent that gave it; or
  the action that was opened, by identifiers and closed words, never a text.
- `analyses`, `missions`: the model that prepared this plan, and whether Forge chose it. Null: those
  of the conversation, for all that existed before.
"""

from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

MODES = "'direct', 'question', 'analysis', 'mission', 'agent', 'action'"
PLANS = ("analyses", "missions")


def upgrade() -> None:
    op.execute("ALTER TABLE conversations ADD COLUMN confidential boolean NOT NULL DEFAULT false")
    op.execute("GRANT UPDATE (confidential) ON conversations TO forge_app")
    op.execute("""
        CREATE FUNCTION app_keep_confidential() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            RAISE EXCEPTION 'a confidential discussion stays confidential'
                USING ERRCODE = 'check_violation';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER keep_confidential BEFORE UPDATE OF confidential ON conversations
        FOR EACH ROW WHEN (OLD.confidential AND NOT NEW.confidential)
        EXECUTE FUNCTION app_keep_confidential()
    """)
    op.execute(
        "ALTER TABLE conversation_knowledge_bases ADD COLUMN active boolean NOT NULL DEFAULT true"
    )
    op.execute("GRANT UPDATE (active) ON conversation_knowledge_bases TO forge_app")
    op.execute(f"""
        ALTER TABLE conversation_messages
            ADD COLUMN mode text,
            ADD COLUMN model_id text,
            ADD COLUMN configured_agent_id uuid,
            ADD COLUMN action jsonb,
            ADD CONSTRAINT ck_conversation_messages_mode CHECK (
                (mode IS NULL OR (role = 'assistant' AND mode IN ({MODES})))
                AND (model_id IS NULL OR mode IS NOT NULL)
                AND (configured_agent_id IS NULL OR mode = 'agent')),
            ADD CONSTRAINT ck_conversation_messages_action CHECK (
                (mode IS NOT DISTINCT FROM 'action') = (action IS NOT NULL)
                AND (action IS NULL
                     OR (jsonb_typeof(action) = 'object' AND pg_column_size(action) <= 1000))),
            ADD CONSTRAINT fk_conversation_messages_configured_agent
                FOREIGN KEY (organization_id, configured_agent_id)
                REFERENCES configured_agents (organization_id, id)
                ON DELETE SET NULL (configured_agent_id)
    """)
    op.execute(
        "CREATE INDEX ix_conversation_messages_configured_agent "
        "ON conversation_messages (organization_id, configured_agent_id) "
        "WHERE configured_agent_id IS NOT NULL"
    )
    for plan in PLANS:
        op.execute(
            f"ALTER TABLE {plan} ADD COLUMN model_id text, ADD COLUMN automatic boolean, "
            f"ADD CONSTRAINT ck_{plan}_model CHECK ((model_id IS NULL) = (automatic IS NULL))"
        )


def downgrade() -> None:
    for plan in PLANS:
        op.execute(f"ALTER TABLE {plan} DROP COLUMN automatic, DROP COLUMN model_id")
    # Before the columns go: an older version does not know this agent. forge_owner has no policy
    # on them: under FORCE it would delete no row.
    op.execute("ALTER TABLE conversations NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM conversations WHERE agent_name = 'forge'")
    op.execute("ALTER TABLE conversations FORCE ROW LEVEL SECURITY")
    op.execute(
        "ALTER TABLE conversation_messages DROP COLUMN action, DROP COLUMN configured_agent_id, "
        "DROP COLUMN model_id, DROP COLUMN mode"
    )
    op.execute("ALTER TABLE conversation_knowledge_bases DROP COLUMN active")
    op.execute("DROP TRIGGER keep_confidential ON conversations")
    op.execute("DROP FUNCTION app_keep_confidential()")
    op.execute("ALTER TABLE conversations DROP COLUMN confidential")
