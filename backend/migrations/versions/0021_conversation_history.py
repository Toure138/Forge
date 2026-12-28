"""Personal conversation history and removal of checkpoint memory (spec 014)."""

from collections.abc import Sequence

from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECKPOINTS = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")
BACKFILL_TABLES = ("conversations", "conversation_messages", "analyses", *CHECKPOINTS)


def upgrade() -> None:
    op.execute("""
        ALTER TABLE conversations
            ADD COLUMN title text,
            ADD COLUMN title_key text,
            ADD COLUMN last_message_at timestamptz,
            ADD CONSTRAINT ck_conversations_title_length
                CHECK (title IS NULL OR char_length(title) BETWEEN 1 AND 100),
            ADD CONSTRAINT ck_conversations_title_pair
                CHECK ((title IS NULL) = (title_key IS NULL))
    """)
    # The migration transaction holds the exclusive locks until the policies are forced again.
    for table in BACKFILL_TABLES:
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    op.execute("""
        UPDATE conversations AS c SET last_message_at = COALESCE(
            CASE WHEN c.agent_name IN ('rag', 'configured') THEN (
                SELECT max(m.created_at) FROM conversation_messages AS m
                WHERE m.conversation_id = c.id
            ) WHEN c.agent_name = 'analyst' THEN (
                SELECT max(a.created_at) FROM analyses AS a WHERE a.conversation_id = c.id
            ) END,
            now()
        )
    """)
    op.execute("ALTER TABLE conversations ALTER COLUMN last_message_at SET NOT NULL")
    op.execute("""
        CREATE INDEX ix_conversations_history
            ON conversations (organization_id, user_id, last_message_at DESC, id DESC)
    """)
    op.execute("CREATE INDEX ix_conversations_last_message_at ON conversations (last_message_at)")
    op.execute("CREATE INDEX ix_analyses_conversation_id ON analyses (conversation_id)")
    op.execute(
        "ALTER TABLE conversation_messages ADD COLUMN discarded boolean NOT NULL DEFAULT false"
    )
    for table in CHECKPOINTS:
        op.execute(f"""
            ALTER TABLE {table} ADD COLUMN conversation_id uuid
                GENERATED ALWAYS AS (split_part(thread_id, '/', 3)::uuid) STORED NOT NULL
        """)
        op.execute(f"""
            DELETE FROM {table} AS checkpoint
            WHERE NOT EXISTS (
                SELECT 1 FROM conversations AS c
                WHERE (c.organization_id, c.user_id, c.id) =
                    (checkpoint.organization_id, checkpoint.user_id, checkpoint.conversation_id)
            )
        """)
        op.execute(f"""
            ALTER TABLE {table} ADD CONSTRAINT fk_{table}_conversations
                FOREIGN KEY (organization_id, user_id, conversation_id)
                REFERENCES conversations (organization_id, user_id, id) ON DELETE CASCADE
        """)
        op.execute(f"""
            CREATE INDEX ix_{table}_conversation
                ON {table} (organization_id, user_id, conversation_id)
        """)
    for table in BACKFILL_TABLES:
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        "GRANT UPDATE (title, title_key, last_message_at), DELETE ON conversations TO forge_app"
    )
    op.execute("GRANT UPDATE (discarded) ON conversation_messages TO forge_app")

    _add_expiry_functions()


EXPIRY_FUNCTIONS = {
    "app_expire_conversations(timestamptz, integer)": (
        """
        CREATE FUNCTION app_expire_conversations(p_cutoff timestamptz, p_limit integer)
        RETURNS integer LANGUAGE sql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            WITH deleted AS (
                DELETE FROM public.conversations AS c
                WHERE c.last_message_at <= p_cutoff AND c.id IN (
                    SELECT candidate.id FROM public.conversations AS candidate
                    WHERE candidate.last_message_at <= p_cutoff
                    ORDER BY candidate.last_message_at, candidate.id
                    LIMIT LEAST(500, GREATEST(0, COALESCE(p_limit, 0)))
                )
                RETURNING c.id
            ) SELECT count(*)::integer FROM deleted
        $$
        """,
        "forge_worker",
    ),
    "app_delete_member_conversations(uuid)": (
        """
        CREATE FUNCTION app_delete_member_conversations(p_user_id uuid)
        RETURNS integer LANGUAGE sql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            WITH deleted AS (
                DELETE FROM public.conversations AS c
                WHERE c.organization_id = public.app_current_org()
                  AND c.user_id = p_user_id
                  AND NOT EXISTS (
                      SELECT 1 FROM public.memberships AS m
                      WHERE m.organization_id = c.organization_id AND m.user_id = p_user_id
                  )
                RETURNING c.id
            ) SELECT count(*)::integer FROM deleted
        $$
        """,
        "forge_app",
    ),
}


def _add_expiry_functions() -> None:
    op.execute(
        "CREATE POLICY conversations_expiry_read ON conversations FOR SELECT "
        "TO forge_expiry USING (true)"
    )
    op.execute(
        "CREATE POLICY conversations_expiry_delete ON conversations FOR DELETE "
        "TO forge_expiry USING (true)"
    )
    op.execute(
        "CREATE POLICY memberships_expiry_read ON memberships FOR SELECT "
        "TO forge_expiry USING (true)"
    )
    op.execute(
        "GRANT SELECT (id, organization_id, user_id, last_message_at), DELETE "
        "ON conversations TO forge_expiry"
    )
    op.execute("GRANT SELECT (organization_id, user_id) ON memberships TO forge_expiry")
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    for signature, (definition, role) in EXPIRY_FUNCTIONS.items():
        op.execute(definition)
        op.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {role}")
        op.execute(f"ALTER FUNCTION {signature} OWNER TO forge_expiry")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")


def downgrade() -> None:
    for signature in EXPIRY_FUNCTIONS:
        op.execute(f"DROP FUNCTION {signature}")
    op.execute("REVOKE SELECT (organization_id, user_id) ON memberships FROM forge_expiry")
    op.execute(
        "REVOKE SELECT (id, organization_id, user_id, last_message_at), DELETE "
        "ON conversations FROM forge_expiry"
    )
    op.execute("DROP POLICY memberships_expiry_read ON memberships")
    op.execute("DROP POLICY conversations_expiry_delete ON conversations")
    op.execute("DROP POLICY conversations_expiry_read ON conversations")
    op.execute("REVOKE UPDATE (discarded) ON conversation_messages FROM forge_app")
    op.execute(
        "REVOKE UPDATE (title, title_key, last_message_at), DELETE ON conversations FROM forge_app"
    )
    for table in CHECKPOINTS:
        op.execute(f"DROP INDEX ix_{table}_conversation")
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT fk_{table}_conversations")
        op.execute(f"ALTER TABLE {table} DROP COLUMN conversation_id")
    op.execute("DROP INDEX ix_analyses_conversation_id")
    op.execute("DROP INDEX ix_conversations_history")
    op.execute("DROP INDEX ix_conversations_last_message_at")
    op.execute("ALTER TABLE conversation_messages DROP COLUMN discarded")
    op.execute("""
        ALTER TABLE conversations
            DROP CONSTRAINT ck_conversations_title_pair,
            DROP CONSTRAINT ck_conversations_title_length,
            DROP COLUMN last_message_at,
            DROP COLUMN title_key,
            DROP COLUMN title
    """)
