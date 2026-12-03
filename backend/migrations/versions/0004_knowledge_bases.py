"""Knowledge bases (spec 004).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-02

Explicit SQL only (ADR-0003, ADR-0005). Written in four parts (tasks T005 to T008 of spec 004);
this revision is not applied to the developer's `forge` database before migration 0005 exists.

Part 1 (T005): knowledge bases and their members.

- `knowledge_bases`: one organization each; the name is NOT unique (FR-1: two bases of one
  organization may share a name, and a unique name would reveal another base, AC-3);
  `UNIQUE (organization_id, id)` is the target of the composite foreign keys, so that a row that
  points at a base always carries the base's own organization.
- `knowledge_base_members`: a member of a base is a member of the base's organization (composite
  foreign key to `memberships`, FR-6). No CASCADE from `memberships`: leaving the organization
  revokes the memberships of its bases explicitly, with their audit entries (spec 004, FR-9); a
  forgotten revocation fails instead of passing silently. Deleting a base deletes its members.
- `audit_events`: target types `knowledge_base` and `document`.

Part 2 (T006): models permitted for confidential bases (FR-53).

- `organizations.confidential_model_ids text[] NOT NULL`, a subset of `allowed_model_ids`
  (`ck_organizations_confidential_models`). The value of an existing row depends on that row (its
  allowed models whose data stay on the platform, i.e. the local `ollama:` ones), which a DEFAULT
  cannot express: the column is filled by an UPDATE, with FORCE ROW LEVEL SECURITY lifted for
  that UPDATE only, inside this revision's transaction. ALTER TABLE takes an ACCESS EXCLUSIVE
  lock, held until the commit: no other session ever sees the table unforced. The migration cannot
  read the catalog (code): it recognizes local models by their id prefix, `LOCAL_MODEL_PREFIX`;
  `tests/llm/test_catalog.py::test_migration_confidential_rule_matches_catalog` keeps the prefix
  and `data_destination == "platform"` equivalent. New organizations get theirs from the code
  (`services.organizations.create`), no DEFAULT is left.

Part 3 (T007): documents, ingestion jobs and the claim function (plan P1, P16).

- `documents`: per base, no two documents with the same name key or the same content (FR-21,
  AC-28: per base, never across bases); a closed status and media type; a closed error reason,
  given exactly when the document is in error (FR-28). Deleting a base deletes its documents.
- `ingestion_jobs`: one per document, created by the API in the upload's transaction (FR-20);
  deleting a document deletes its job (a worker holding it sees its lease renewal match no row).
- Policies: forge_app (documents: SELECT, INSERT, DELETE; jobs: INSERT only) and forge_worker
  (documents: SELECT, UPDATE; jobs: SELECT, UPDATE, DELETE; audit_events: INSERT), both bound to
  the organization of the context; forge_dispatcher: every job (SELECT, UPDATE), and nothing else.
- `app_claim_ingestion_job(p_now, p_lease_seconds, p_max_attempts)`: SECURITY DEFINER, owned by
  forge_dispatcher (NOLOGIN, no BYPASSRLS), EXECUTE for forge_worker only. The worker calls it
  without an organization context and gets identifiers only; it then works under the job's
  organization. `p_now` is the worker's injected clock, never the database's `now()`.

Part 4 (T008): passages and their vectors (plan P9, P10).

- `chunks`: the passages of an indexed document, written by the worker only, all at once (it
  deletes the document's passages then inserts the new ones: SELECT, INSERT, DELETE, no UPDATE);
  read by the API's search (SELECT). `embedding vector(1024)` (bge-m3) and `embedding_model`
  (name@revision, FR-32): a search compares vectors of one model only. One passage per ordinal
  in a document.
- Composite foreign keys: (organization, base, document) to `documents`, so that a passage is
  always in its document's base and organization (the search filters on the passage's base,
  P10), CASCADE (deleting a document deletes its passages, even though forge_app has no DELETE
  on `chunks`: cascades run as the table owner); and (organization, base) to `knowledge_bases`,
  CASCADE. `documents` gains `UNIQUE (organization_id, knowledge_base_id, id)` as their target.
- Indexes: HNSW with the cosine operator class (the search orders by `<=>`; at search time,
  `hnsw.iterative_scan = strict_order` keeps `k` results under a selective filter, see the plan's
  « Note après T002 »), and (organization, base) for the filtered exact scan Postgres prefers at
  small scale.
- `vector` is not a trusted extension: the superuser script
  (`infra/postgres/initdb/20-knowledge-bases.sql`) creates it in `forge` and `forge_test`;
  `CREATE EXTENSION IF NOT EXISTS vector` here is then a no-op (a notice). The downgrade leaves
  it in place (forge_owner does not own it).

Every new table, in this same revision: `organization_id`, ENABLE + FORCE ROW LEVEL SECURITY, a
policy TO forge_app (USING and WITH CHECK) and its grants (plan « RLS et droits »). forge_worker
and forge_dispatcher have nothing on the bases and their members.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ORG_POLICY = "organization_id = app_current_org()"

# --- Part 1: knowledge bases and their members -------------------------------------------------

KNOWLEDGE_BASE_TABLES = {
    "knowledge_bases": """
        CREATE TABLE knowledge_bases (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            name text NOT NULL,
            level text NOT NULL,
            created_by uuid NOT NULL,
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL,
            CONSTRAINT pk_knowledge_bases PRIMARY KEY (id),
            CONSTRAINT uq_knowledge_bases_organization_id_id UNIQUE (organization_id, id),
            CONSTRAINT fk_knowledge_bases_organization_id_organizations
                FOREIGN KEY (organization_id) REFERENCES organizations (id),
            CONSTRAINT fk_knowledge_bases_created_by_users
                FOREIGN KEY (created_by) REFERENCES users (id),
            CONSTRAINT ck_knowledge_bases_name_length
                CHECK (char_length(name) BETWEEN 1 AND 100 AND btrim(name) <> ''),
            CONSTRAINT ck_knowledge_bases_level CHECK (level IN ('standard', 'confidential'))
        )
    """,
    "knowledge_base_members": """
        CREATE TABLE knowledge_base_members (
            organization_id uuid NOT NULL,
            knowledge_base_id uuid NOT NULL,
            user_id uuid NOT NULL,
            role text NOT NULL,
            added_as_admin_at timestamptz,
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL,
            CONSTRAINT pk_knowledge_base_members PRIMARY KEY (knowledge_base_id, user_id),
            CONSTRAINT fk_knowledge_base_members_organization_id_knowledge_bases
                FOREIGN KEY (organization_id, knowledge_base_id)
                REFERENCES knowledge_bases (organization_id, id) ON DELETE CASCADE,
            CONSTRAINT fk_knowledge_base_members_organization_id_memberships
                FOREIGN KEY (organization_id, user_id)
                REFERENCES memberships (organization_id, user_id),
            CONSTRAINT ck_knowledge_base_members_role
                CHECK (role IN ('owner', 'editor', 'reader'))
        )
    """,
}
KNOWLEDGE_BASE_INDEXES = (
    # « My bases » (the current user's memberships) and the foreign key to `memberships`.
    "CREATE INDEX ix_knowledge_base_members_organization_id_user_id "
    "ON knowledge_base_members (organization_id, user_id)",
)
# Plan « RLS et droits »: forge_app only.
KNOWLEDGE_BASE_APP_GRANTS = {
    "knowledge_bases": "SELECT, INSERT, UPDATE, DELETE",
    "knowledge_base_members": "SELECT, INSERT, UPDATE, DELETE",
}

# audit_events: the target types of 0003, then those of 0004 (`knowledge_base`, `document`).
AUDIT_TARGET_TYPE_CHECK = "ck_audit_events_target_type"
AUDIT_TARGET_TYPES_0003 = "'organization', 'member', 'invitation', 'agent'"
AUDIT_TARGET_TYPES_0004 = f"{AUDIT_TARGET_TYPES_0003}, 'knowledge_base', 'document'"


# --- Part 2: models permitted for confidential bases ------------------------------------------

# Models whose data stay on the platform (catalog `data_destination == "platform"`).
LOCAL_MODEL_PREFIX = "ollama:"
CONFIDENTIAL_CHECK = "ck_organizations_confidential_models"


def _add_confidential_model_ids() -> None:
    op.execute("ALTER TABLE organizations ADD COLUMN confidential_model_ids text[]")
    # forge_owner owns the table and has no policy on it: under FORCE it would update no row.
    op.execute("ALTER TABLE organizations NO FORCE ROW LEVEL SECURITY")
    op.execute(
        "UPDATE organizations SET confidential_model_ids = ARRAY("
        "SELECT m FROM unnest(allowed_model_ids) WITH ORDINALITY AS a(m, n) "
        f"WHERE starts_with(m, '{LOCAL_MODEL_PREFIX}') ORDER BY n)"
    )
    op.execute("ALTER TABLE organizations FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE organizations ALTER COLUMN confidential_model_ids SET NOT NULL")
    op.execute(
        f"ALTER TABLE organizations ADD CONSTRAINT {CONFIDENTIAL_CHECK} "
        "CHECK (confidential_model_ids <@ allowed_model_ids)"
    )


def _drop_confidential_model_ids() -> None:
    op.execute(f"ALTER TABLE organizations DROP CONSTRAINT {CONFIDENTIAL_CHECK}")
    op.execute("ALTER TABLE organizations DROP COLUMN confidential_model_ids")


# --- Part 3: documents, ingestion jobs and the claim function ---------------------------------

MEDIA_TYPES = "'pdf', 'docx', 'pptx', 'xlsx', 'png', 'jpeg', 'tiff', 'txt', 'md', 'csv', 'html'"
DOCUMENT_STATUSES = "'pending', 'processing', 'indexed', 'error'"
DOCUMENT_ERROR_REASONS = (
    "'password_protected', 'unreadable', 'no_text', 'too_long', 'dangerous_content', "
    "'timeout', 'internal_error'"
)

DOCUMENT_TABLES = {
    "documents": f"""
        CREATE TABLE documents (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            knowledge_base_id uuid NOT NULL,
            name text NOT NULL,
            name_key text NOT NULL,
            media_type text NOT NULL,
            size_bytes bigint NOT NULL,
            sha256 text NOT NULL,
            status text NOT NULL,
            error_reason text,
            page_count integer,
            uploaded_by uuid NOT NULL,
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL,
            indexed_at timestamptz,
            CONSTRAINT pk_documents PRIMARY KEY (id),
            CONSTRAINT uq_documents_organization_id_id UNIQUE (organization_id, id),
            CONSTRAINT uq_documents_organization_id_knowledge_base_id_id
                UNIQUE (organization_id, knowledge_base_id, id),
            CONSTRAINT uq_documents_knowledge_base_id_name_key UNIQUE (knowledge_base_id, name_key),
            CONSTRAINT uq_documents_knowledge_base_id_sha256 UNIQUE (knowledge_base_id, sha256),
            CONSTRAINT fk_documents_organization_id_knowledge_bases
                FOREIGN KEY (organization_id, knowledge_base_id)
                REFERENCES knowledge_bases (organization_id, id) ON DELETE CASCADE,
            CONSTRAINT fk_documents_uploaded_by_users
                FOREIGN KEY (uploaded_by) REFERENCES users (id),
            CONSTRAINT ck_documents_name_length CHECK (char_length(name) BETWEEN 1 AND 255),
            CONSTRAINT ck_documents_media_type CHECK (media_type IN ({MEDIA_TYPES})),
            CONSTRAINT ck_documents_status CHECK (status IN ({DOCUMENT_STATUSES})),
            CONSTRAINT ck_documents_error_reason CHECK (
                (status = 'error') = (error_reason IS NOT NULL)
                AND (error_reason IS NULL OR error_reason IN ({DOCUMENT_ERROR_REASONS}))
            ),
            CONSTRAINT ck_documents_size_bytes CHECK (size_bytes >= 0),
            CONSTRAINT ck_documents_sha256 CHECK (sha256 ~ '^[0-9a-f]{{64}}$'),
            CONSTRAINT ck_documents_page_count CHECK (page_count IS NULL OR page_count >= 0)
        )
    """,
    "ingestion_jobs": """
        CREATE TABLE ingestion_jobs (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            document_id uuid NOT NULL,
            attempts integer NOT NULL,
            lease_token uuid,
            lease_expires_at timestamptz,
            created_at timestamptz NOT NULL,
            CONSTRAINT pk_ingestion_jobs PRIMARY KEY (id),
            CONSTRAINT uq_ingestion_jobs_document_id UNIQUE (document_id),
            CONSTRAINT fk_ingestion_jobs_organization_id_documents
                FOREIGN KEY (organization_id, document_id)
                REFERENCES documents (organization_id, id) ON DELETE CASCADE,
            CONSTRAINT ck_ingestion_jobs_attempts CHECK (attempts >= 0),
            CONSTRAINT ck_ingestion_jobs_lease
                CHECK ((lease_token IS NULL) = (lease_expires_at IS NULL))
        )
    """,
}
DOCUMENT_INDEXES = (
    # The documents of a base, newest first (pagination `before`).
    "CREATE INDEX ix_documents_knowledge_base_id_created_at_id "
    "ON documents (knowledge_base_id, created_at DESC, id)",
    # Jobs never reserved, oldest first (plan: partial index on the free jobs; a job whose lease
    # expired is found by the same query, the queue being short).
    "CREATE INDEX ix_ingestion_jobs_created_at_id ON ingestion_jobs (created_at, id) "
    "WHERE lease_expires_at IS NULL",
)
# Plan « RLS et droits ».
DOCUMENT_APP_GRANTS = {
    "documents": "SELECT, INSERT, DELETE",  # the worker changes them; deleting cascades
    "ingestion_jobs": "INSERT",  # enqueued with its document; never read nor reserved by the API
}
WORKER_GRANTS = {
    "documents": "SELECT, UPDATE",
    "ingestion_jobs": "SELECT, UPDATE, DELETE",
}

CLAIM_FUNCTION = (
    "app_claim_ingestion_job(p_now timestamptz, p_lease_seconds integer, p_max_attempts integer)"
)
CLAIM_SIGNATURE = "app_claim_ingestion_job(timestamptz, integer, integer)"
# The oldest free job (never reserved, or whose lease expired strictly before `p_now`), across
# organizations; SKIP LOCKED: a job being reserved by another worker is skipped, never waited
# for. `p_now` is the worker's injected clock (never `now()`). Identifiers and counters only;
# `p_max_attempts` is not read here: the worker decides on `attempts` (plan « Worker »).
CLAIM_DEFINITION = """
    RETURNS TABLE (job_id uuid, organization_id uuid, document_id uuid, attempts integer,
                   lease_token uuid)
    LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
        UPDATE public.ingestion_jobs AS j
           SET attempts = j.attempts + 1,
               lease_token = gen_random_uuid(),
               lease_expires_at = p_now + make_interval(secs => p_lease_seconds)
         WHERE j.id = (SELECT f.id FROM public.ingestion_jobs AS f
                       WHERE f.lease_expires_at IS NULL OR f.lease_expires_at < p_now
                       ORDER BY f.created_at, f.id
                       FOR UPDATE SKIP LOCKED
                       LIMIT 1)
        RETURNING j.id, j.organization_id, j.document_id, j.attempts, j.lease_token
    $$"""


def _protect_for_worker(table: str, grants: str) -> None:
    """The organization policy TO forge_worker (who works under the job's organization)."""
    op.execute(
        f"CREATE POLICY worker_org_isolation ON {table} TO forge_worker "
        f"USING ({ORG_POLICY}) WITH CHECK ({ORG_POLICY})"
    )
    op.execute(f"GRANT {grants} ON {table} TO forge_worker")


def _create_documents_and_jobs() -> None:
    for ddl in DOCUMENT_TABLES.values():
        op.execute(ddl)
    for ddl in DOCUMENT_INDEXES:
        op.execute(ddl)
    for table, grants in DOCUMENT_APP_GRANTS.items():
        _protect(table, grants)
    for table, grants in WORKER_GRANTS.items():
        _protect_for_worker(table, grants)
    # forge_dispatcher: every job, SELECT and UPDATE only, reached through the claim function.
    op.execute(
        "CREATE POLICY dispatcher_claim ON ingestion_jobs TO forge_dispatcher "
        "USING (true) WITH CHECK (true)"
    )
    op.execute("GRANT SELECT, UPDATE ON ingestion_jobs TO forge_dispatcher")
    # The worker's audit entries (`document.rejected_dangerous`): INSERT only, in its job's
    # organization (plan « RLS et droits », `audit_events`).
    op.execute(
        "CREATE POLICY worker_org_isolation ON audit_events FOR INSERT TO forge_worker "
        f"WITH CHECK ({ORG_POLICY})"
    )
    op.execute("GRANT INSERT ON audit_events TO forge_worker")

    # ALTER ... OWNER TO needs the new owner to have CREATE on the schema: granted for the
    # hand-over only, then revoked (as 0002 for forge_self_reader; forge_owner may SET ROLE
    # forge_dispatcher, see initdb).
    op.execute("GRANT CREATE ON SCHEMA public TO forge_dispatcher")
    op.execute(f"CREATE FUNCTION {CLAIM_FUNCTION} {CLAIM_DEFINITION}")
    # ACL first, while forge_owner still owns the function: after the hand-over its REVOKE
    # would be a silent no-op. The ACL follows the new owner.
    op.execute(f"REVOKE EXECUTE ON FUNCTION {CLAIM_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {CLAIM_SIGNATURE} TO forge_worker")
    op.execute(f"ALTER FUNCTION {CLAIM_SIGNATURE} OWNER TO forge_dispatcher")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_dispatcher")


def _drop_documents_and_jobs() -> None:
    # The function belongs to forge_dispatcher: only its owner may drop it.
    op.execute("SET ROLE forge_dispatcher")
    op.execute(f"DROP FUNCTION {CLAIM_SIGNATURE}")
    op.execute("RESET ROLE")
    op.execute("DROP POLICY worker_org_isolation ON audit_events")
    op.execute("REVOKE ALL ON audit_events FROM forge_worker")
    # Policies, grants and indexes go with their tables.
    for table in reversed(DOCUMENT_TABLES):
        op.execute(f"DROP TABLE {table}")


# --- Part 4: passages and their vectors ------------------------------------------------------

EMBEDDING_DIMENSION = 1024  # bge-m3 (plan P9)
LOCATION_KINDS = "'page', 'slide', 'sheet', 'none'"

CHUNKS_TABLE = f"""
    CREATE TABLE chunks (
        id uuid NOT NULL,
        organization_id uuid NOT NULL,
        knowledge_base_id uuid NOT NULL,
        document_id uuid NOT NULL,
        ordinal integer NOT NULL,
        text text NOT NULL,
        heading_path text[] NOT NULL,
        page_start integer,
        page_end integer,
        location_kind text NOT NULL,
        token_count integer NOT NULL,
        embedding vector({EMBEDDING_DIMENSION}) NOT NULL,
        embedding_model text NOT NULL,
        created_at timestamptz NOT NULL,
        CONSTRAINT pk_chunks PRIMARY KEY (id),
        CONSTRAINT uq_chunks_document_id_ordinal UNIQUE (document_id, ordinal),
        CONSTRAINT fk_chunks_organization_id_documents
            FOREIGN KEY (organization_id, knowledge_base_id, document_id)
            REFERENCES documents (organization_id, knowledge_base_id, id) ON DELETE CASCADE,
        CONSTRAINT fk_chunks_organization_id_knowledge_bases
            FOREIGN KEY (organization_id, knowledge_base_id)
            REFERENCES knowledge_bases (organization_id, id) ON DELETE CASCADE,
        CONSTRAINT ck_chunks_location_kind CHECK (location_kind IN ({LOCATION_KINDS})),
        CONSTRAINT ck_chunks_pages CHECK (
            (page_start IS NULL) = (page_end IS NULL)
            AND (page_start IS NULL OR (page_start >= 1 AND page_end >= page_start))
        ),
        CONSTRAINT ck_chunks_ordinal CHECK (ordinal >= 0),
        CONSTRAINT ck_chunks_token_count CHECK (token_count >= 0),
        CONSTRAINT ck_chunks_text CHECK (char_length(text) > 0)
    )
"""
CHUNK_INDEXES = (
    # Nearest passages by cosine distance (`<=>`, plan P9).
    "CREATE INDEX ix_chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops)",
    # The search's filter (organization, requested and readable bases), exact scan.
    "CREATE INDEX ix_chunks_organization_id_knowledge_base_id "
    "ON chunks (organization_id, knowledge_base_id)",
)
CHUNK_APP_GRANTS = "SELECT"  # the search; a document's deletion cascades to its passages
CHUNK_WORKER_GRANTS = "SELECT, INSERT, DELETE"  # all-or-nothing replacement, no UPDATE


def _create_chunks() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(CHUNKS_TABLE)
    for ddl in CHUNK_INDEXES:
        op.execute(ddl)
    _protect("chunks", CHUNK_APP_GRANTS)
    _protect_for_worker("chunks", CHUNK_WORKER_GRANTS)


def _set_audit_target_types(values: str, *, not_valid: bool = False) -> None:
    suffix = " NOT VALID" if not_valid else ""
    op.execute(f"ALTER TABLE audit_events DROP CONSTRAINT {AUDIT_TARGET_TYPE_CHECK}")
    op.execute(
        f"ALTER TABLE audit_events ADD CONSTRAINT {AUDIT_TARGET_TYPE_CHECK} "
        f"CHECK (target_type IS NULL OR target_type IN ({values})){suffix}"
    )


def _protect(table: str, app_grants: str) -> None:
    """RLS enabled and forced, the organization policy TO forge_app, and its grants."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY app_org_isolation ON {table} TO forge_app "
        f"USING ({ORG_POLICY}) WITH CHECK ({ORG_POLICY})"
    )
    op.execute(f"GRANT {app_grants} ON {table} TO forge_app")


def upgrade() -> None:
    for ddl in KNOWLEDGE_BASE_TABLES.values():
        op.execute(ddl)
    for ddl in KNOWLEDGE_BASE_INDEXES:
        op.execute(ddl)
    for table, grants in KNOWLEDGE_BASE_APP_GRANTS.items():
        _protect(table, grants)
    _set_audit_target_types(AUDIT_TARGET_TYPES_0004)
    _add_confidential_model_ids()
    _create_documents_and_jobs()
    _create_chunks()


def downgrade() -> None:
    # Policies, grants and indexes go with the table; the extension stays (not ours to drop).
    op.execute("DROP TABLE chunks")
    _drop_documents_and_jobs()
    _drop_confidential_model_ids()
    # Rows written since 0004 (target `knowledge_base` or `document`) may exist: the constraint
    # of 0003 comes back NOT VALID, enforced on new rows only (as in 0003's downgrade).
    _set_audit_target_types(AUDIT_TARGET_TYPES_0003, not_valid=True)
    # Policies, grants and indexes go with their tables.
    for table in reversed(KNOWLEDGE_BASE_TABLES):
        op.execute(f"DROP TABLE {table}")
