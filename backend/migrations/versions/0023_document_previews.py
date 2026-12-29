"""Previews of the documents, made by the worker and served by the API (spec 028, ADR-0023)."""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE documents
            ADD COLUMN preview_bytes bigint NOT NULL DEFAULT 0,
            ADD COLUMN previews_made_at timestamptz,
            ADD CONSTRAINT ck_documents_preview_bytes
                CHECK (preview_bytes >= 0 AND (drive_item_id IS NULL OR preview_bytes = 0))
    """)
    op.execute(r"""
        CREATE TABLE document_previews (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            document_id uuid NOT NULL,
            page integer NOT NULL,
            kind text NOT NULL,
            media_type text NOT NULL,
            width integer NOT NULL,
            height integer NOT NULL,
            content bytea NOT NULL,
            size_bytes integer NOT NULL GENERATED ALWAYS AS (octet_length(content)) STORED,
            created_at timestamptz NOT NULL,
            CONSTRAINT pk_document_previews PRIMARY KEY (id),
            CONSTRAINT uq_document_previews_page
                UNIQUE (organization_id, document_id, kind, page),
            CONSTRAINT fk_document_previews_documents
                FOREIGN KEY (organization_id, document_id)
                REFERENCES documents (organization_id, id) ON DELETE CASCADE,
            CONSTRAINT ck_document_previews_page CHECK (page >= 1),
            CONSTRAINT ck_document_previews_kind CHECK (kind IN ('page', 'thumbnail')),
            CONSTRAINT ck_document_previews_media_type CHECK (media_type = 'image/jpeg'),
            CONSTRAINT ck_document_previews_size
                CHECK (octet_length(content) BETWEEN 4 AND 1048576),
            CONSTRAINT ck_document_previews_jpeg
                CHECK (substring(content FROM 1 FOR 3) = '\xffd8ff'::bytea),
            CONSTRAINT ck_document_previews_dimensions CHECK (
                width >= 1 AND height >= 1
                AND greatest(width, height) <= CASE kind WHEN 'page' THEN 1600 ELSE 320 END
            )
        )
    """)
    # A JPEG does not compress again.
    op.execute("ALTER TABLE document_previews ALTER COLUMN content SET STORAGE EXTERNAL")
    op.execute("ALTER TABLE document_previews ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE document_previews FORCE ROW LEVEL SECURITY")
    # Read like its document: the policy of `documents` applies to the EXISTS, so the preview of
    # an attached file belongs to its author only (0022).
    visible = (
        "organization_id = app_current_org() AND EXISTS (SELECT 1 FROM documents d "
        "WHERE d.organization_id = document_previews.organization_id "
        "AND d.id = document_previews.document_id)"
    )
    op.execute(
        "CREATE POLICY app_org_isolation ON document_previews TO forge_app "
        f"USING ({visible}) WITH CHECK ({visible})"
    )
    op.execute(
        "CREATE POLICY worker_org_isolation ON document_previews TO forge_worker "
        "USING (organization_id = app_current_org()) "
        "WITH CHECK (organization_id = app_current_org())"
    )
    op.execute("GRANT SELECT ON document_previews TO forge_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON document_previews TO forge_worker")
    _job_kinds("'content', 'context', 'previews'")
    _claim_priority(previews=True)
    op.execute("GRANT SELECT (preview_bytes) ON documents TO forge_expiry")
    _attachment_bytes("size_bytes + preview_bytes")


def _job_kinds(kinds: str) -> None:
    op.execute("ALTER TABLE ingestion_jobs DROP CONSTRAINT ck_ingestion_jobs_kind")
    op.execute(
        "ALTER TABLE ingestion_jobs ADD CONSTRAINT ck_ingestion_jobs_kind "
        f"CHECK (kind IN ({kinds}))"
    )


def _claim_priority(*, previews: bool) -> None:
    last = "WHEN f.kind = 'previews' THEN 3 " if previews else ""
    priority = f"CASE {last}WHEN f.kind = 'context' THEN 2 WHEN f.for_attachment THEN 0 ELSE 1 END"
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


def _attachment_bytes(counted: str) -> None:
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    op.execute("SET ROLE forge_expiry")
    op.execute(f"""
        CREATE OR REPLACE FUNCTION public.app_organization_attachment_bytes() RETURNS bigint
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            SELECT COALESCE(sum({counted}), 0)::bigint FROM public.documents
            WHERE organization_id = public.app_current_org() AND conversation_id IS NOT NULL
        $$
    """)
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")


def downgrade() -> None:
    _attachment_bytes("size_bytes")
    op.execute("REVOKE SELECT (preview_bytes) ON documents FROM forge_expiry")
    _claim_priority(previews=False)
    # Forced RLS applies to the owner of the table too.
    op.execute("ALTER TABLE ingestion_jobs NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM ingestion_jobs WHERE kind = 'previews'")
    op.execute("ALTER TABLE ingestion_jobs FORCE ROW LEVEL SECURITY")
    _job_kinds("'content', 'context'")
    op.execute("DROP TABLE document_previews")
    op.execute(
        "ALTER TABLE documents DROP CONSTRAINT ck_documents_preview_bytes, "
        "DROP COLUMN preview_bytes, DROP COLUMN previews_made_at"
    )
