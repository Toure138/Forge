"""Drive connector (spec 006).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-16

Explicit SQL only (ADR-0003, ADR-0005, ADR-0007). Written in four parts (tasks T005 to T008 of
spec 006).

Part 1 (T005): mounted Drive folders and the mirror of their tree (plan P5, P6).

- `drive_mounts`: one Drive folder mounted on one knowledge base (once per base: `UNIQUE
  (knowledge_base_id, folder_id)`; the same folder may be on two bases). It carries its schedule
  (`next_sync_at`, `sync_requested_at`), its lease (`sync_lease_token`, `sync_lease_expires_at`,
  both or neither), its holder (a user: no foreign key to `memberships`, a holder who leaves the
  organization suspends the mount, FR-17) and its state: a closed suspension reason, the date of
  the suspension and the purge date are given if and only if the mount is suspended. Deleting a
  base deletes its mounts (composite foreign key, CASCADE).
- `drive_items`: one row per folder and per file of a mount's scope (`UNIQUE (mount_id,
  file_id)`: a Drive file never gives two documents, FR-22), with its place in the tree, its
  remote and indexed versions, the copied permissions (`acl_emails`, `acl_uncertain`) and the
  closed reason of an ignored file. Deleting a mount deletes its items (CASCADE).
- Identifiers that come from Drive are untrusted: `folder_id`, `drive_id`, `file_id` and
  `parent_file_id` have the `DriveId` form (`^[A-Za-z0-9_-]{10,128}$`, plan P13).
- `audit_events`: target type `drive_mount`.
- Policies (plan « RLS et droits »): forge_app (mounts: SELECT, INSERT, UPDATE, DELETE; items:
  SELECT) and forge_worker (mounts: SELECT, UPDATE, DELETE; items: SELECT, INSERT, UPDATE,
  DELETE), both bound to the organization of the context.

Part 2 (T006): personal tables, the Drive connection of a person (plan P4, ADR-0007 decision 4).

- `drive_connections`: one per person (primary key `user_id`), with no `organization_id`: the
  connection belongs to the person, not to an organization (FR-7). `connection_id` identifies
  its generation (a new one at each connection; an access token cached in memory is bound to
  it). The refresh token is stored encrypted only (Fernet, plan P3), in `refresh_token_ciphertext`.
- `drive_authorization_requests`: an authorization in progress, bound to the person and to her
  session (hashes only), single use.
- RLS forced on both; the policy TO forge_app is `user_id = app_current_user()` (USING and WITH
  CHECK): in Eve's request, an unfiltered query sees Eve's rows only. forge_worker reads (and may
  mark « to renew »: UPDATE of `status` and `updated_at` only) the connections of the holders of
  a mount of the organization in context, nothing else; it never sees an authorization request.

Part 3 (T007): cached live checks, Drive documents and deferred jobs (plan P8, P12).

- `drive_access_checks`: the decision of a live check of a reader's access to a Drive file,
  kept 5 minutes; one per (organization, reader, file); policy « organization AND user », like
  `conversations` (FR-53: a cache of organization data, under the database's isolation).
- `documents`: + `drive_item_id` (composite foreign key to the Drive item of the same
  organization, CASCADE, unique: one document per Drive file, FR-22); `uploaded_by` becomes
  nullable, and a document is either uploaded (an uploader) or from Drive (an item), never both
  nor neither. The 004 rule « one name and one content per base » now applies to uploaded
  documents only: partial unique indexes `WHERE drive_item_id IS NULL`, same names (FR-29,
  AC-27).
- `ingestion_jobs`: + `available_at` (a deferred job waits until then; none: available) and
  `deferrals` (0 by default: the 004 code enqueues without it); the index of the free jobs
  carries `available_at`.
- forge_worker: + INSERT, DELETE on `documents` and + INSERT on `ingestion_jobs` (the document
  of a Drive file and its content job), under its organization policy of 0004.

Part 4 (T008): the claim functions (plan P5, P8).

- `app_claim_ingestion_job` is redefined, same signature: a job deferred until `available_at`
  (after a failure of Google) is skipped until `p_now` reaches it.
- `app_claim_drive_mount(p_now, p_lease_seconds)` is created: the mount due the longest whose
  lease is free or expired (strictly before `p_now`), either to purge (`purge_at <= p_now`) or to
  synchronize (requested, or its hour reached, and no delay running; a suspended mount too, to
  see whether its cause disappeared); FOR UPDATE SKIP LOCKED; it takes the lease and returns
  identifiers and the purpose only. It reads `drive_mounts` only; `p_now` is the worker's
  injected clock, never `now()`.
- Both: SECURITY DEFINER, `search_path` frozen, EXECUTE revoked from PUBLIC before the hand-over
  to forge_dispatcher (CREATE on the schema granted just before, revoked just after), EXECUTE for
  forge_worker only. forge_dispatcher gets a policy on `drive_mounts` and column grants only: the
  columns the claim reads, and UPDATE of the lease (plan « RLS et droits »).

Every new organization table, in this same revision: `organization_id`, ENABLE + FORCE ROW LEVEL
SECURITY, its policies (USING and WITH CHECK) and its grants.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ORG_POLICY = "organization_id = app_current_org()"

# The `DriveId` form (plan P13, ADR-0007), for every identifier that comes from Drive.
DRIVE_ID_PATTERN = "^[A-Za-z0-9_-]{10,128}$"


def _drive_id(column: str, *, nullable: bool = False) -> str:
    check = f"{column} ~ '{DRIVE_ID_PATTERN}'"
    return f"{column} IS NULL OR {check}" if nullable else check


# --- Part 1: mounts and the mirror of their folders -------------------------------------------

SUSPENSION_REASONS = (
    "'holder_connection_unusable', 'holder_not_editor', 'holder_left_organization', "
    "'holder_lost_folder_access'"
)
MOUNT_LIMITS = "'files', 'depth'"
SKIP_REASONS = "'unsupported_format', 'file_type_mismatch', 'file_too_large', 'export_failed'"

MOUNT_TABLES = {
    "drive_mounts": f"""
        CREATE TABLE drive_mounts (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            knowledge_base_id uuid NOT NULL,
            folder_id text NOT NULL,
            drive_id text,
            folder_name text NOT NULL,
            ancestor_ids text[] NOT NULL,
            holder_user_id uuid NOT NULL,
            created_by uuid NOT NULL,
            created_at timestamptz NOT NULL,
            state text NOT NULL,
            suspension_reason text,
            suspended_at timestamptz,
            purge_at timestamptz,
            page_token text,
            reconcile_pending boolean NOT NULL,
            reconcile_generation integer NOT NULL,
            last_success_at timestamptz,
            next_sync_at timestamptz NOT NULL,
            sync_requested_at timestamptz,
            last_manual_request_at timestamptz,
            delayed_until timestamptz,
            delay_count integer NOT NULL,
            limit_reached text,
            sync_lease_token uuid,
            sync_lease_expires_at timestamptz,
            CONSTRAINT pk_drive_mounts PRIMARY KEY (id),
            CONSTRAINT uq_drive_mounts_organization_id_id UNIQUE (organization_id, id),
            CONSTRAINT uq_drive_mounts_knowledge_base_id_folder_id
                UNIQUE (knowledge_base_id, folder_id),
            CONSTRAINT fk_drive_mounts_organization_id_knowledge_bases
                FOREIGN KEY (organization_id, knowledge_base_id)
                REFERENCES knowledge_bases (organization_id, id) ON DELETE CASCADE,
            CONSTRAINT fk_drive_mounts_holder_user_id_users
                FOREIGN KEY (holder_user_id) REFERENCES users (id),
            CONSTRAINT fk_drive_mounts_created_by_users
                FOREIGN KEY (created_by) REFERENCES users (id),
            CONSTRAINT ck_drive_mounts_folder_id CHECK ({_drive_id("folder_id")}),
            CONSTRAINT ck_drive_mounts_drive_id CHECK ({_drive_id("drive_id", nullable=True)}),
            CONSTRAINT ck_drive_mounts_folder_name CHECK (char_length(folder_name) <= 255),
            CONSTRAINT ck_drive_mounts_state CHECK (
                state IN ('active', 'suspended')
                AND (state = 'suspended') = (suspension_reason IS NOT NULL)
                AND (state = 'suspended') = (suspended_at IS NOT NULL)
                AND (state = 'suspended') = (purge_at IS NOT NULL)
                AND (suspension_reason IS NULL OR suspension_reason IN ({SUSPENSION_REASONS}))
            ),
            CONSTRAINT ck_drive_mounts_lease
                CHECK ((sync_lease_token IS NULL) = (sync_lease_expires_at IS NULL)),
            CONSTRAINT ck_drive_mounts_limit_reached
                CHECK (limit_reached IS NULL OR limit_reached IN ({MOUNT_LIMITS})),
            CONSTRAINT ck_drive_mounts_counters
                CHECK (reconcile_generation >= 0 AND delay_count >= 0)
        )
    """,
    "drive_items": f"""
        CREATE TABLE drive_items (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            mount_id uuid NOT NULL,
            file_id text NOT NULL,
            kind text NOT NULL,
            parent_file_id text,
            depth integer NOT NULL,
            name text NOT NULL,
            path text[] NOT NULL,
            mime_type text NOT NULL,
            size_bytes bigint,
            remote_version text,
            indexed_version text,
            content_fingerprint text,
            acl_emails text[] NOT NULL,
            acl_uncertain boolean NOT NULL,
            skip_reason text,
            listed boolean NOT NULL,
            seen_generation integer NOT NULL,
            updated_at timestamptz NOT NULL,
            CONSTRAINT pk_drive_items PRIMARY KEY (id),
            CONSTRAINT uq_drive_items_organization_id_id UNIQUE (organization_id, id),
            CONSTRAINT uq_drive_items_mount_id_file_id UNIQUE (mount_id, file_id),
            CONSTRAINT fk_drive_items_organization_id_drive_mounts
                FOREIGN KEY (organization_id, mount_id)
                REFERENCES drive_mounts (organization_id, id) ON DELETE CASCADE,
            CONSTRAINT ck_drive_items_file_id CHECK ({_drive_id("file_id")}),
            CONSTRAINT ck_drive_items_parent_file_id
                CHECK ({_drive_id("parent_file_id", nullable=True)}),
            CONSTRAINT ck_drive_items_kind CHECK (kind IN ('folder', 'file')),
            CONSTRAINT ck_drive_items_skip_reason CHECK (
                skip_reason IS NULL OR (kind = 'file' AND skip_reason IN ({SKIP_REASONS}))
            ),
            CONSTRAINT ck_drive_items_counters CHECK (
                depth >= 0 AND seen_generation >= 0 AND (size_bytes IS NULL OR size_bytes >= 0)
            )
        )
    """,
}
MOUNT_INDEXES = (
    # The worker's policy on the Drive connections: the mounts held by a user in an organization.
    "CREATE INDEX ix_drive_mounts_organization_id_holder_user_id "
    "ON drive_mounts (organization_id, holder_user_id)",
    # The children of a folder, and a subtree by its path (rename, move, deletion).
    "CREATE INDEX ix_drive_items_mount_id_parent_file_id ON drive_items (mount_id, parent_file_id)",
    "CREATE INDEX ix_drive_items_mount_id_path ON drive_items (mount_id, path)",
)
# Plan « RLS et droits ».
MOUNT_APP_GRANTS = {
    "drive_mounts": "SELECT, INSERT, UPDATE, DELETE",  # mount, take over, unmount
    "drive_items": "SELECT",  # the mirror is written by the worker only
}
MOUNT_WORKER_GRANTS = {
    "drive_mounts": "SELECT, UPDATE, DELETE",  # schedule, lease, state, holder; purge
    "drive_items": "SELECT, INSERT, UPDATE, DELETE",
}

# audit_events: the target types of 0004, then `drive_mount`.
AUDIT_TARGET_TYPE_CHECK = "ck_audit_events_target_type"
AUDIT_TARGET_TYPES_0004 = (
    "'organization', 'member', 'invitation', 'agent', 'knowledge_base', 'document'"
)
AUDIT_TARGET_TYPES_0006 = f"{AUDIT_TARGET_TYPES_0004}, 'drive_mount'"


def _protect(table: str, app_grants: str) -> None:
    """RLS enabled and forced, the organization policy TO forge_app, and its grants."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY app_org_isolation ON {table} TO forge_app "
        f"USING ({ORG_POLICY}) WITH CHECK ({ORG_POLICY})"
    )
    op.execute(f"GRANT {app_grants} ON {table} TO forge_app")


def _protect_for_worker(table: str, grants: str) -> None:
    """The organization policy TO forge_worker (who works under its job's organization)."""
    op.execute(
        f"CREATE POLICY worker_org_isolation ON {table} TO forge_worker "
        f"USING ({ORG_POLICY}) WITH CHECK ({ORG_POLICY})"
    )
    op.execute(f"GRANT {grants} ON {table} TO forge_worker")


def _set_audit_target_types(values: str, *, not_valid: bool = False) -> None:
    suffix = " NOT VALID" if not_valid else ""
    op.execute(f"ALTER TABLE audit_events DROP CONSTRAINT {AUDIT_TARGET_TYPE_CHECK}")
    op.execute(
        f"ALTER TABLE audit_events ADD CONSTRAINT {AUDIT_TARGET_TYPE_CHECK} "
        f"CHECK (target_type IS NULL OR target_type IN ({values})){suffix}"
    )


def _create_mounts() -> None:
    for ddl in MOUNT_TABLES.values():
        op.execute(ddl)
    for ddl in MOUNT_INDEXES:
        op.execute(ddl)
    for table, grants in MOUNT_APP_GRANTS.items():
        _protect(table, grants)
    for table, grants in MOUNT_WORKER_GRANTS.items():
        _protect_for_worker(table, grants)
    _set_audit_target_types(AUDIT_TARGET_TYPES_0006)


def _drop_mounts() -> None:
    # Rows written since 0006 (target `drive_mount`) may exist: the constraint of 0004 comes back
    # NOT VALID, enforced on new rows only (as in 0004's downgrade).
    _set_audit_target_types(AUDIT_TARGET_TYPES_0004, not_valid=True)
    # Policies, grants and indexes go with their tables.
    for table in reversed(MOUNT_TABLES):
        op.execute(f"DROP TABLE {table}")


# --- Part 2: personal tables (the Drive connection of a person) --------------------------------

PERSONAL_POLICY = "user_id = app_current_user()"
# The worker: the connections of the holders of a mount of the organization in context (the
# subquery is under the worker's own policy on `drive_mounts`).
HOLDER_POLICY = (
    "EXISTS (SELECT 1 FROM public.drive_mounts m "
    "WHERE m.holder_user_id = drive_connections.user_id "
    "AND m.organization_id = public.app_current_org())"
)
CONNECTION_STATUSES = "'connected', 'reconnect_required'"

PERSONAL_TABLES = {
    "drive_connections": f"""
        CREATE TABLE drive_connections (
            user_id uuid NOT NULL,
            connection_id uuid NOT NULL,
            google_sub text NOT NULL,
            google_email text NOT NULL,
            refresh_token_ciphertext bytea NOT NULL,
            status text NOT NULL,
            granted_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL,
            CONSTRAINT pk_drive_connections PRIMARY KEY (user_id),
            CONSTRAINT uq_drive_connections_connection_id UNIQUE (connection_id),
            CONSTRAINT fk_drive_connections_user_id_users
                FOREIGN KEY (user_id) REFERENCES users (id),
            CONSTRAINT ck_drive_connections_status CHECK (status IN ({CONNECTION_STATUSES}))
        )
    """,
    "drive_authorization_requests": """
        CREATE TABLE drive_authorization_requests (
            token_hash bytea NOT NULL,
            user_id uuid NOT NULL,
            session_token_hash bytea NOT NULL,
            state text NOT NULL,
            nonce text NOT NULL,
            code_verifier text NOT NULL,
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            CONSTRAINT pk_drive_authorization_requests PRIMARY KEY (token_hash),
            CONSTRAINT fk_drive_authorization_requests_user_id_users
                FOREIGN KEY (user_id) REFERENCES users (id)
        )
    """,
}
PERSONAL_INDEXES = (
    "CREATE INDEX ix_drive_authorization_requests_user_id "
    "ON drive_authorization_requests (user_id)",
)
PERSONAL_APP_GRANTS = {
    "drive_connections": "SELECT, INSERT, UPDATE, DELETE",
    "drive_authorization_requests": "SELECT, INSERT, DELETE",  # created, then consumed
}


def _create_personal_tables() -> None:
    for ddl in PERSONAL_TABLES.values():
        op.execute(ddl)
    for ddl in PERSONAL_INDEXES:
        op.execute(ddl)
    for table, grants in PERSONAL_APP_GRANTS.items():
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY app_personal_isolation ON {table} TO forge_app "
            f"USING ({PERSONAL_POLICY}) WITH CHECK ({PERSONAL_POLICY})"
        )
        op.execute(f"GRANT {grants} ON {table} TO forge_app")
    op.execute(
        "CREATE POLICY worker_holder_connections ON drive_connections TO forge_worker "
        f"USING ({HOLDER_POLICY}) WITH CHECK ({HOLDER_POLICY})"
    )
    op.execute("GRANT SELECT ON drive_connections TO forge_worker")
    op.execute("GRANT UPDATE (status, updated_at) ON drive_connections TO forge_worker")


def _drop_personal_tables() -> None:
    # Policies, grants (column grants included) and indexes go with their tables.
    for table in reversed(PERSONAL_TABLES):
        op.execute(f"DROP TABLE {table}")


# --- Part 3: cached live checks, Drive documents and deferred jobs -----------------------------

OWNER_POLICY = "organization_id = app_current_org() AND user_id = app_current_user()"

ACCESS_CHECKS_TABLE = f"""
    CREATE TABLE drive_access_checks (
        organization_id uuid NOT NULL,
        user_id uuid NOT NULL,
        connection_id uuid NOT NULL,
        file_id text NOT NULL,
        allowed boolean NOT NULL,
        checked_at timestamptz NOT NULL,
        CONSTRAINT pk_drive_access_checks PRIMARY KEY (organization_id, user_id, file_id),
        CONSTRAINT fk_drive_access_checks_organization_id_organizations
            FOREIGN KEY (organization_id) REFERENCES organizations (id),
        CONSTRAINT fk_drive_access_checks_user_id_users
            FOREIGN KEY (user_id) REFERENCES users (id),
        CONSTRAINT ck_drive_access_checks_file_id CHECK ({_drive_id("file_id")})
    )
"""

DOCUMENT_UNIQUE_KEYS = {
    "uq_documents_knowledge_base_id_name_key": "knowledge_base_id, name_key",
    "uq_documents_knowledge_base_id_sha256": "knowledge_base_id, sha256",
}
DOCUMENT_SOURCE_CHECK = "ck_documents_uploaded_by_or_drive_item"
OLD_FREE_JOBS_INDEX = (
    "CREATE INDEX ix_ingestion_jobs_created_at_id ON ingestion_jobs (created_at, id) "
    "WHERE lease_expires_at IS NULL"
)
# Jobs never reserved, oldest first; a deferred job is skipped until `available_at`.
FREE_JOBS_INDEX = (
    "CREATE INDEX ix_ingestion_jobs_created_at_id_available_at "
    "ON ingestion_jobs (created_at, id, available_at) WHERE lease_expires_at IS NULL"
)


def _create_access_checks_and_drive_documents() -> None:
    op.execute(ACCESS_CHECKS_TABLE)
    op.execute("ALTER TABLE drive_access_checks ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE drive_access_checks FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY app_owner_isolation ON drive_access_checks TO forge_app "
        f"USING ({OWNER_POLICY}) WITH CHECK ({OWNER_POLICY})"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON drive_access_checks TO forge_app")

    op.execute("ALTER TABLE documents ADD COLUMN drive_item_id uuid")
    op.execute(
        "ALTER TABLE documents ADD CONSTRAINT fk_documents_organization_id_drive_items "
        "FOREIGN KEY (organization_id, drive_item_id) "
        "REFERENCES drive_items (organization_id, id) ON DELETE CASCADE"
    )
    op.execute(
        "ALTER TABLE documents ADD CONSTRAINT uq_documents_drive_item_id UNIQUE (drive_item_id)"
    )
    op.execute("ALTER TABLE documents ALTER COLUMN uploaded_by DROP NOT NULL")
    op.execute(
        f"ALTER TABLE documents ADD CONSTRAINT {DOCUMENT_SOURCE_CHECK} "
        "CHECK ((drive_item_id IS NULL) = (uploaded_by IS NOT NULL))"
    )
    for name, columns in DOCUMENT_UNIQUE_KEYS.items():
        op.execute(f"ALTER TABLE documents DROP CONSTRAINT {name}")
        op.execute(
            f"CREATE UNIQUE INDEX {name} ON documents ({columns}) WHERE drive_item_id IS NULL"
        )

    op.execute("ALTER TABLE ingestion_jobs ADD COLUMN available_at timestamptz")
    op.execute("ALTER TABLE ingestion_jobs ADD COLUMN deferrals integer NOT NULL DEFAULT 0")
    op.execute(
        "ALTER TABLE ingestion_jobs ADD CONSTRAINT ck_ingestion_jobs_deferrals "
        "CHECK (deferrals >= 0)"
    )
    op.execute("DROP INDEX ix_ingestion_jobs_created_at_id")
    op.execute(FREE_JOBS_INDEX)

    op.execute("GRANT INSERT, DELETE ON documents TO forge_worker")
    op.execute("GRANT INSERT ON ingestion_jobs TO forge_worker")


def _drop_access_checks_and_drive_documents() -> None:
    op.execute("REVOKE INSERT ON ingestion_jobs FROM forge_worker")
    op.execute("REVOKE INSERT, DELETE ON documents FROM forge_worker")

    op.execute("DROP INDEX ix_ingestion_jobs_created_at_id_available_at")
    op.execute(OLD_FREE_JOBS_INDEX)
    op.execute("ALTER TABLE ingestion_jobs DROP COLUMN deferrals")
    op.execute("ALTER TABLE ingestion_jobs DROP COLUMN available_at")

    # The Drive documents cannot outlive the connector (they have no uploader): deleted with
    # their passages and jobs (CASCADE). forge_owner has no policy on `documents`: under FORCE it
    # would delete no row, so FORCE is lifted for this DELETE only, inside the revision's
    # transaction (ALTER TABLE holds an ACCESS EXCLUSIVE lock until the commit, as in 0004).
    op.execute("ALTER TABLE documents NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM documents WHERE drive_item_id IS NOT NULL")
    op.execute("ALTER TABLE documents FORCE ROW LEVEL SECURITY")
    for name, columns in DOCUMENT_UNIQUE_KEYS.items():
        op.execute(f"DROP INDEX {name}")
        op.execute(f"ALTER TABLE documents ADD CONSTRAINT {name} UNIQUE ({columns})")
    op.execute(f"ALTER TABLE documents DROP CONSTRAINT {DOCUMENT_SOURCE_CHECK}")
    op.execute("ALTER TABLE documents ALTER COLUMN uploaded_by SET NOT NULL")
    # Its foreign key and unique constraint go with the column.
    op.execute("ALTER TABLE documents DROP COLUMN drive_item_id")

    op.execute("DROP TABLE drive_access_checks")


# --- Part 4: the claim functions -------------------------------------------------------------

CLAIM_JOB_FUNCTION = (
    "app_claim_ingestion_job(p_now timestamptz, p_lease_seconds integer, p_max_attempts integer)"
)
CLAIM_JOB_SIGNATURE = "app_claim_ingestion_job(timestamptz, integer, integer)"
# The definition of 0004, copied as it was (the downgrade brings it back).
CLAIM_JOB_DEFINITION_0004 = """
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
# Same, a deferred job skipped until `available_at`.
CLAIM_JOB_DEFINITION = """
    RETURNS TABLE (job_id uuid, organization_id uuid, document_id uuid, attempts integer,
                   lease_token uuid)
    LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
        UPDATE public.ingestion_jobs AS j
           SET attempts = j.attempts + 1,
               lease_token = gen_random_uuid(),
               lease_expires_at = p_now + make_interval(secs => p_lease_seconds)
         WHERE j.id = (SELECT f.id FROM public.ingestion_jobs AS f
                       WHERE (f.lease_expires_at IS NULL OR f.lease_expires_at < p_now)
                         AND (f.available_at IS NULL OR f.available_at <= p_now)
                       ORDER BY f.created_at, f.id
                       FOR UPDATE SKIP LOCKED
                       LIMIT 1)
        RETURNING j.id, j.organization_id, j.document_id, j.attempts, j.lease_token
    $$"""

CLAIM_MOUNT_FUNCTION = "app_claim_drive_mount(p_now timestamptz, p_lease_seconds integer)"
CLAIM_MOUNT_SIGNATURE = "app_claim_drive_mount(timestamptz, integer)"
# Due: purge date reached (purge), or requested / hour reached without a running delay (sync).
# The mount due the longest first: a purge from its purge date, a synchronization from the
# earlier of its request and its hour.
CLAIM_MOUNT_DEFINITION = """
    RETURNS TABLE (mount_id uuid, organization_id uuid, lease_token uuid, purpose text)
    LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
        UPDATE public.drive_mounts AS m
           SET sync_lease_token = gen_random_uuid(),
               sync_lease_expires_at = p_now + make_interval(secs => p_lease_seconds)
          FROM (SELECT f.id,
                       CASE WHEN f.purge_at <= p_now THEN 'purge' ELSE 'sync' END AS purpose
                  FROM public.drive_mounts AS f
                 WHERE (f.sync_lease_expires_at IS NULL OR f.sync_lease_expires_at < p_now)
                   AND (f.purge_at <= p_now
                        OR ((f.sync_requested_at IS NOT NULL OR f.next_sync_at <= p_now)
                            AND (f.delayed_until IS NULL OR f.delayed_until <= p_now)))
                 ORDER BY CASE WHEN f.purge_at <= p_now THEN f.purge_at
                               ELSE LEAST(f.sync_requested_at, f.next_sync_at) END,
                          f.id
                 FOR UPDATE SKIP LOCKED
                 LIMIT 1) AS due
         WHERE m.id = due.id
        RETURNING m.id, m.organization_id, m.sync_lease_token, due.purpose
    $$"""
# forge_dispatcher on `drive_mounts`: what the claim reads (RETURNING included), and the lease.
DISPATCHER_MOUNT_READS = (
    "id, organization_id, purge_at, next_sync_at, sync_requested_at, delayed_until, "
    "sync_lease_token, sync_lease_expires_at"
)
DISPATCHER_MOUNT_WRITES = "sync_lease_token, sync_lease_expires_at"


def _install_claim_function(header: str, signature: str, definition: str) -> None:
    """A claim function owned by forge_dispatcher, executable by forge_worker only (as 0004)."""
    # ALTER ... OWNER TO needs the new owner to have CREATE on the schema: granted for the
    # hand-over only, then revoked (forge_owner may SET ROLE forge_dispatcher, see initdb).
    op.execute("GRANT CREATE ON SCHEMA public TO forge_dispatcher")
    op.execute(f"CREATE FUNCTION {header} {definition}")
    # ACL first, while forge_owner still owns the function: after the hand-over its REVOKE
    # would be a silent no-op. The ACL follows the new owner.
    op.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO forge_worker")
    op.execute(f"ALTER FUNCTION {signature} OWNER TO forge_dispatcher")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_dispatcher")


def _drop_claim_function(signature: str) -> None:
    # The function belongs to forge_dispatcher: only its owner may drop it.
    op.execute("SET ROLE forge_dispatcher")
    op.execute(f"DROP FUNCTION {signature}")
    op.execute("RESET ROLE")


def _create_claim_functions() -> None:
    op.execute(
        "CREATE POLICY dispatcher_claim ON drive_mounts TO forge_dispatcher "
        "USING (true) WITH CHECK (true)"
    )
    op.execute(f"GRANT SELECT ({DISPATCHER_MOUNT_READS}) ON drive_mounts TO forge_dispatcher")
    op.execute(f"GRANT UPDATE ({DISPATCHER_MOUNT_WRITES}) ON drive_mounts TO forge_dispatcher")
    _drop_claim_function(CLAIM_JOB_SIGNATURE)
    _install_claim_function(CLAIM_JOB_FUNCTION, CLAIM_JOB_SIGNATURE, CLAIM_JOB_DEFINITION)
    _install_claim_function(CLAIM_MOUNT_FUNCTION, CLAIM_MOUNT_SIGNATURE, CLAIM_MOUNT_DEFINITION)


def _drop_claim_functions() -> None:
    _drop_claim_function(CLAIM_MOUNT_SIGNATURE)
    _drop_claim_function(CLAIM_JOB_SIGNATURE)
    _install_claim_function(CLAIM_JOB_FUNCTION, CLAIM_JOB_SIGNATURE, CLAIM_JOB_DEFINITION_0004)
    op.execute(
        f"REVOKE SELECT ({DISPATCHER_MOUNT_READS}), UPDATE ({DISPATCHER_MOUNT_WRITES}) "
        "ON drive_mounts FROM forge_dispatcher"
    )
    op.execute("DROP POLICY dispatcher_claim ON drive_mounts")


def upgrade() -> None:
    _create_mounts()
    _create_personal_tables()
    _create_access_checks_and_drive_documents()
    _create_claim_functions()


def downgrade() -> None:
    _drop_claim_functions()
    _drop_access_checks_and_drive_documents()
    _drop_personal_tables()
    _drop_mounts()
