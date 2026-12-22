"""Track document embedding input and allow an in-place vector refresh (spec 011).

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

CLAIM_SIGNATURE = "public.app_claim_ingestion_job(timestamptz, integer, integer)"


def _replace_claim(*, with_kind: bool) -> None:
    kind_column = ", kind text" if with_kind else ""
    kind_value = ", j.kind" if with_kind else ""
    priority = "CASE WHEN f.kind = 'content' THEN 0 ELSE 1 END, " if with_kind else ""
    op.execute("SET ROLE forge_dispatcher")
    op.execute(f"DROP FUNCTION {CLAIM_SIGNATURE}")
    op.execute("RESET ROLE")
    op.execute("GRANT CREATE ON SCHEMA public TO forge_dispatcher")
    op.execute(
        f"""
        CREATE FUNCTION public.app_claim_ingestion_job(
            p_now timestamptz, p_lease_seconds integer, p_max_attempts integer
        )
        RETURNS TABLE (job_id uuid, organization_id uuid, document_id uuid, attempts integer,
                       lease_token uuid{kind_column})
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            UPDATE public.ingestion_jobs AS j
               SET attempts = j.attempts + 1,
                   lease_token = gen_random_uuid(),
                   lease_expires_at = p_now + make_interval(secs => p_lease_seconds)
             WHERE j.id = (SELECT f.id FROM public.ingestion_jobs AS f
                           WHERE (f.lease_expires_at IS NULL OR f.lease_expires_at < p_now)
                             AND (f.available_at IS NULL OR f.available_at <= p_now)
                           ORDER BY {priority}f.created_at, f.id
                           FOR UPDATE SKIP LOCKED
                           LIMIT 1)
            RETURNING j.id, j.organization_id, j.document_id, j.attempts, j.lease_token{kind_value}
        $$
        """
    )
    op.execute(f"REVOKE EXECUTE ON FUNCTION {CLAIM_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {CLAIM_SIGNATURE} TO forge_worker")
    op.execute(f"ALTER FUNCTION {CLAIM_SIGNATURE} OWNER TO forge_dispatcher")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_dispatcher")


def upgrade() -> None:
    op.execute(
        "ALTER TABLE documents "
        "ADD COLUMN embedding_input_policy text NOT NULL DEFAULT 'raw-v1', "
        "ADD COLUMN embedding_context_stale boolean NOT NULL DEFAULT false, "
        "ADD CONSTRAINT ck_documents_embedding_input_policy "
        "CHECK (embedding_input_policy IN ('raw-v1', 'context-v1'))"
    )
    op.execute(
        "ALTER TABLE ingestion_jobs "
        "ADD COLUMN kind text NOT NULL DEFAULT 'content', "
        "ADD CONSTRAINT ck_ingestion_jobs_kind CHECK (kind IN ('content', 'context'))"
    )
    op.execute(
        "ALTER POLICY app_org_isolation ON ingestion_jobs "
        "WITH CHECK (organization_id = app_current_org() AND kind = 'content')"
    )
    op.execute("GRANT UPDATE (embedding) ON chunks TO forge_worker")
    _replace_claim(with_kind=True)


def downgrade() -> None:
    _replace_claim(with_kind=False)
    op.execute("REVOKE UPDATE (embedding) ON chunks FROM forge_worker")
    op.execute(
        "ALTER POLICY app_org_isolation ON ingestion_jobs "
        "WITH CHECK (organization_id = app_current_org())"
    )
    op.execute("ALTER TABLE ingestion_jobs DROP COLUMN kind")
    op.execute(
        "ALTER TABLE documents DROP COLUMN embedding_context_stale, "
        "DROP COLUMN embedding_input_policy"
    )
