"""A file read at once, never indexed, and forgotten (spec 047, ADR-0037).

Revision ID: 0041
Revises: 0040

- `documents.reading` and `documents.expires_at`: an immediate file belongs to a conversation and
  has an end. Past it, no statement of `forge_app` sees the row any more: the policy says so, not
  each query.
- `chunks.embedding` and `chunks.embedding_model` may be missing, together, and only for a passage
  of a conversation.
- `forge_app` inserts passages: its own, of a conversation, without a vector (a restrictive policy).
- `app_expire_attachments`: SECURITY DEFINER, owned by forge_expiry. It deletes what is past its end
  and nothing else, whoever calls it: the worker, and the application before it adds a file, since
  the same one may be attached again.

Downgrade: the immediate files go, for they have no vector.
"""

from alembic import op

revision: str = "0041"
down_revision: str | None = "0040"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

OWN = (
    "organization_id = app_current_org() AND "
    "(conversation_id IS NULL OR uploaded_by = app_current_user())"
)
NOT_OVER = "(expires_at IS NULL OR expires_at > now())"
INSERTED = (
    "id, organization_id, conversation_id, user_id, document_id, ordinal, text, heading_path, "
    "page_start, page_end, location_kind, token_count, created_at, search_vector"
)


def upgrade() -> None:
    op.execute("""
        ALTER TABLE documents
            ADD COLUMN reading text NOT NULL DEFAULT 'indexed',
            ADD COLUMN expires_at timestamptz,
            ADD CONSTRAINT ck_documents_reading CHECK (
                reading IN ('immediate', 'indexed')
                AND (reading = 'immediate') = (expires_at IS NOT NULL)
                AND (reading = 'indexed' OR conversation_id IS NOT NULL)
            )
    """)
    op.execute(
        "CREATE INDEX ix_documents_expires_at ON documents (expires_at) "
        "WHERE expires_at IS NOT NULL"
    )
    op.execute("""
        ALTER TABLE chunks
            ALTER COLUMN embedding DROP NOT NULL,
            ALTER COLUMN embedding_model DROP NOT NULL,
            ADD CONSTRAINT ck_chunks_vector CHECK (
                (embedding IS NULL) = (embedding_model IS NULL)
                AND (embedding IS NOT NULL OR conversation_id IS NOT NULL)
            )
    """)
    op.execute(
        f"ALTER POLICY app_org_isolation ON documents USING ({OWN} AND {NOT_OVER}) "
        f"WITH CHECK ({OWN})"
    )
    op.execute(f"GRANT INSERT ({INSERTED}) ON chunks TO forge_app")
    op.execute(
        "CREATE POLICY app_immediate_passages ON chunks AS RESTRICTIVE FOR INSERT TO forge_app "
        "WITH CHECK (conversation_id IS NOT NULL AND embedding IS NULL)"
    )

    op.execute("GRANT SELECT (id, expires_at), DELETE ON documents TO forge_expiry")
    for command in ("SELECT", "DELETE"):
        op.execute(
            f"CREATE POLICY attachment_expiry_{command.lower()} ON documents FOR {command} "
            "TO forge_expiry USING (expires_at <= now())"
        )
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    op.execute("""
        CREATE FUNCTION app_expire_attachments(p_limit integer) RETURNS integer
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            WITH deleted AS (
                DELETE FROM public.documents WHERE expires_at <= now() AND id IN (
                    SELECT id FROM public.documents WHERE expires_at <= now()
                    ORDER BY expires_at, id
                    LIMIT LEAST(500, GREATEST(0, COALESCE(p_limit, 0)))
                ) RETURNING id
            ) SELECT count(*)::integer FROM deleted
        $$
    """)
    op.execute("REVOKE EXECUTE ON FUNCTION app_expire_attachments(integer) FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION app_expire_attachments(integer) TO forge_app, forge_worker"
    )
    op.execute("ALTER FUNCTION app_expire_attachments(integer) OWNER TO forge_expiry")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")


def downgrade() -> None:
    op.execute("SET ROLE forge_expiry")  # only the owner of a function drops it
    op.execute("DROP FUNCTION app_expire_attachments(integer)")
    op.execute("RESET ROLE")
    for command in ("select", "delete"):
        op.execute(f"DROP POLICY attachment_expiry_{command} ON documents")
    op.execute("REVOKE SELECT (id, expires_at), DELETE ON documents FROM forge_expiry")
    op.execute("DROP POLICY app_immediate_passages ON chunks")
    op.execute(f"REVOKE INSERT ({INSERTED}) ON chunks FROM forge_app")
    op.execute(f"ALTER POLICY app_org_isolation ON documents USING ({OWN}) WITH CHECK ({OWN})")
    # forge_owner owns the table and has no policy on it: under FORCE it would delete no row.
    op.execute("ALTER TABLE documents NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM documents WHERE reading = 'immediate'")
    op.execute("ALTER TABLE documents FORCE ROW LEVEL SECURITY")
    op.execute(
        "ALTER TABLE chunks DROP CONSTRAINT ck_chunks_vector, "
        "ALTER COLUMN embedding SET NOT NULL, ALTER COLUMN embedding_model SET NOT NULL"
    )
    op.execute("DROP INDEX ix_documents_expires_at")
    op.execute(
        "ALTER TABLE documents DROP CONSTRAINT ck_documents_reading, "
        "DROP COLUMN reading, DROP COLUMN expires_at"
    )
