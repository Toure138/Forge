"""Private documents and passages belonging to a conversation (spec 017)."""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE documents
            ALTER COLUMN knowledge_base_id DROP NOT NULL,
            ADD COLUMN conversation_id uuid,
            ADD COLUMN attachment_level text,
            ADD CONSTRAINT ck_documents_base_or_conversation
                CHECK ((knowledge_base_id IS NULL) <> (conversation_id IS NULL)),
            ADD CONSTRAINT ck_documents_attachment CHECK (
                (conversation_id IS NULL) = (attachment_level IS NULL)
                AND attachment_level IN ('standard', 'confidential')
                AND (conversation_id IS NULL OR (uploaded_by IS NOT NULL AND drive_item_id IS NULL))
            ),
            ADD CONSTRAINT fk_documents_conversations
                FOREIGN KEY (organization_id, uploaded_by, conversation_id)
                REFERENCES conversations (organization_id, user_id, id) ON DELETE CASCADE,
            ADD CONSTRAINT uq_documents_attachment
                UNIQUE (organization_id, uploaded_by, conversation_id, id)
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_documents_conversation_name_key
            ON documents (conversation_id, name_key) WHERE conversation_id IS NOT NULL
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_documents_conversation_sha256
            ON documents (conversation_id, sha256) WHERE conversation_id IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX ix_documents_attachments ON documents (organization_id, uploaded_by)
            WHERE conversation_id IS NOT NULL
    """)
    op.execute("""
        ALTER TABLE chunks
            ALTER COLUMN knowledge_base_id DROP NOT NULL,
            ADD COLUMN conversation_id uuid,
            ADD COLUMN user_id uuid,
            ADD CONSTRAINT ck_chunks_base_or_conversation
                CHECK ((knowledge_base_id IS NULL) <> (conversation_id IS NULL)),
            ADD CONSTRAINT ck_chunks_attachment
                CHECK ((conversation_id IS NULL) = (user_id IS NULL)),
            ADD CONSTRAINT fk_chunks_attachments
                FOREIGN KEY (organization_id, user_id, conversation_id, document_id)
                REFERENCES documents (organization_id, uploaded_by, conversation_id, id)
                ON DELETE CASCADE
    """)
    op.execute("""
        CREATE INDEX ix_chunks_conversation ON chunks (organization_id, conversation_id)
            WHERE conversation_id IS NOT NULL
    """)
    for table, owner in (("documents", "uploaded_by"), ("chunks", "user_id")):
        condition = (
            "organization_id = app_current_org() AND "
            f"(conversation_id IS NULL OR {owner} = app_current_user())"
        )
        op.execute(
            f"ALTER POLICY app_org_isolation ON {table} USING ({condition}) "
            f"WITH CHECK ({condition})"
        )
    op.execute("ALTER TABLE conversations ADD COLUMN unasked_until timestamptz")
    op.execute("GRANT UPDATE (unasked_until) ON conversations TO forge_app")
    op.execute(
        "ALTER TABLE ingestion_jobs ADD COLUMN for_attachment boolean NOT NULL DEFAULT false"
    )
    _claim_priority(attachments=True)
    _replace_expiry(attachments=True)
    op.execute(
        "GRANT SELECT (organization_id, conversation_id, size_bytes) ON documents TO forge_expiry"
    )
    op.execute(
        "CREATE POLICY attachment_volume_read ON documents FOR SELECT TO forge_expiry "
        "USING (organization_id = app_current_org() AND conversation_id IS NOT NULL)"
    )
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    op.execute("""
        CREATE FUNCTION app_organization_attachment_bytes() RETURNS bigint
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            SELECT COALESCE(sum(size_bytes), 0)::bigint FROM public.documents
            WHERE organization_id = public.app_current_org() AND conversation_id IS NOT NULL
        $$
    """)
    op.execute("REVOKE EXECUTE ON FUNCTION app_organization_attachment_bytes() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_organization_attachment_bytes() TO forge_app")
    op.execute("ALTER FUNCTION app_organization_attachment_bytes() OWNER TO forge_expiry")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")


def _claim_priority(*, attachments: bool) -> None:
    priority = (
        "CASE WHEN f.kind = 'context' THEN 2 WHEN f.for_attachment THEN 0 ELSE 1 END"
        if attachments
        else "CASE WHEN f.kind = 'content' THEN 0 ELSE 1 END"
    )
    op.execute("GRANT CREATE ON SCHEMA public TO forge_dispatcher")
    op.execute("SET ROLE forge_dispatcher")
    op.execute(f"""
        CREATE OR REPLACE FUNCTION public.app_claim_ingestion_job(
            p_now timestamptz, p_lease_seconds integer, p_max_attempts integer
        ) RETURNS TABLE (job_id uuid, organization_id uuid, document_id uuid, attempts integer,
                         lease_token uuid, kind text)
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            UPDATE public.ingestion_jobs AS j
               SET attempts = j.attempts + 1, lease_token = gen_random_uuid(),
                   lease_expires_at = p_now + make_interval(secs => p_lease_seconds)
             WHERE j.id = (SELECT f.id FROM public.ingestion_jobs AS f
                           WHERE (f.lease_expires_at IS NULL OR f.lease_expires_at < p_now)
                             AND (f.available_at IS NULL OR f.available_at <= p_now)
                           ORDER BY {priority}, f.created_at, f.id
                           FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING j.id, j.organization_id, j.document_id, j.attempts, j.lease_token, j.kind
        $$
    """)
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_dispatcher")


def _replace_expiry(*, attachments: bool) -> None:
    signature = "timestamptz, timestamptz, integer" if attachments else "timestamptz, integer"
    previous = "timestamptz, integer" if attachments else "timestamptz, timestamptz, integer"
    now_arg = "p_now timestamptz, " if attachments else ""
    expired = (
        "(last_message_at <= p_cutoff OR unasked_until <= p_now)"
        if attachments
        else "last_message_at <= p_cutoff"
    )
    if attachments:
        op.execute("GRANT SELECT (unasked_until) ON conversations TO forge_expiry")
    op.execute("SET ROLE forge_expiry")
    op.execute(f"DROP FUNCTION app_expire_conversations({previous})")
    op.execute("RESET ROLE")
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    op.execute(f"""
        CREATE FUNCTION app_expire_conversations(p_cutoff timestamptz, {now_arg}p_limit integer)
        RETURNS integer LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            WITH deleted AS (
                DELETE FROM public.conversations WHERE {expired} AND id IN (
                    SELECT id FROM public.conversations WHERE {expired}
                    ORDER BY last_message_at, id
                    LIMIT LEAST(500, GREATEST(0, COALESCE(p_limit, 0)))
                ) RETURNING id
            ) SELECT count(*)::integer FROM deleted
        $$
    """)
    op.execute(f"REVOKE EXECUTE ON FUNCTION app_expire_conversations({signature}) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION app_expire_conversations({signature}) TO forge_worker")
    op.execute(f"ALTER FUNCTION app_expire_conversations({signature}) OWNER TO forge_expiry")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")
    if not attachments:
        op.execute("REVOKE SELECT (unasked_until) ON conversations FROM forge_expiry")


def downgrade() -> None:
    op.execute("SET ROLE forge_expiry")
    op.execute("DROP FUNCTION app_organization_attachment_bytes()")
    op.execute("RESET ROLE")
    op.execute("DROP POLICY attachment_volume_read ON documents")
    op.execute(
        "REVOKE SELECT (organization_id, conversation_id, size_bytes) "
        "ON documents FROM forge_expiry"
    )
    _replace_expiry(attachments=False)
    _claim_priority(attachments=False)
    op.execute("ALTER TABLE documents NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM documents WHERE conversation_id IS NOT NULL")
    op.execute("ALTER TABLE documents FORCE ROW LEVEL SECURITY")
    for table in ("documents", "chunks"):
        op.execute(
            f"ALTER POLICY app_org_isolation ON {table} "
            "USING (organization_id = app_current_org()) "
            "WITH CHECK (organization_id = app_current_org())"
        )
    op.execute(
        "ALTER TABLE chunks DROP CONSTRAINT fk_chunks_attachments, "
        "DROP CONSTRAINT ck_chunks_base_or_conversation, "
        "DROP CONSTRAINT ck_chunks_attachment, "
        "DROP COLUMN conversation_id, DROP COLUMN user_id, "
        "ALTER COLUMN knowledge_base_id SET NOT NULL"
    )
    op.execute(
        "ALTER TABLE documents DROP CONSTRAINT fk_documents_conversations, "
        "DROP CONSTRAINT uq_documents_attachment, DROP CONSTRAINT ck_documents_attachment, "
        "DROP CONSTRAINT ck_documents_base_or_conversation, DROP COLUMN conversation_id, "
        "DROP COLUMN attachment_level, ALTER COLUMN knowledge_base_id SET NOT NULL"
    )
    op.execute("ALTER TABLE conversations DROP COLUMN unasked_until")
    op.execute("ALTER TABLE ingestion_jobs DROP COLUMN for_attachment")
