"""Deleting an organization: suspended at once, erased fourteen days later (spec 030, ADR-0025).

Revision ID: 0026
Revises: 0025

- `organizations`: who asked, when, the due date; `deletion_started_at` is written by the first
  erased batch only, never by the API: from then on, nothing brings the organization back.
- `forge_app` no longer updates the whole of `organizations`: a list of columns, without that one.
- `forge_eraser` (NOLOGIN, no BYPASSRLS; `infra/postgres/initdb/20-knowledge-bases.sql`, replayed
  BEFORE this migration) owns the three functions of the erasure. Its policies show it the rows of
  the organizations whose erasure has begun, and nothing else; it reads keys, never a content.
- The worker takes neither job nor folder of a suspended organization, purges excepted.
- `erased_organizations`: the trace of an erasure, four fields, out of reach of the API.

The API and the worker must be stopped during this migration, as for 0017.
"""

from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

# Every column that a service changes. A new setting of the organization adds its own GRANT.
APP_COLUMNS = (
    "name",
    "allowed_model_ids",
    "default_model_id",
    "confidential_model_ids",
    "organization_limit_micros",
    "member_limit_micros",
    "guest_limit_micros",
    "result_export_enabled",
    "mail_access",
    "copilot_access",
    "deletion_requested_by",
    "deletion_requested_at",
    "deletion_due_at",
)

# The roots of what an organization owns, in the order of the foreign keys: the rest follows them
# in cascade. The keys that the eraser reads, and how many rows leave at once (all when None).
ROOTS: tuple[tuple[str, str, int | None], ...] = (
    ("conversations", "id", 100),
    ("workflow_runs", "id", 500),
    ("workflows", "id", 500),
    ("configured_agents", "id", 500),
    ("documents", "id", 20),
    ("drive_access_checks", "file_id", None),
    ("knowledge_bases", "id", 100),
    ("tool_servers", "id", None),
    ("copilot_forbidden_sites", "site", None),
    ("spending_reservations", "id", 5_000),
    ("person_spending", "user_id", None),
    ("invitations", "id", 5_000),
    ("memberships", "user_id", None),
    ("audit_events", "id", 5_000),
)

ERASE = "app_erase_organization(timestamptz, uuid[])"
FINISH = "app_finish_erasure(uuid, timestamptz)"
PURGE = "app_purge_erasures(timestamptz)"


def _batches() -> str:
    steps = []
    for table, key, limit in ROOTS:
        chosen = (
            ""
            if limit is None
            else (
                f" AND t.{key} IN (SELECT b.{key} FROM public.{table} AS b"
                f" WHERE b.organization_id = v_id LIMIT {limit})"
            )
        )
        steps.append(f"""
            DELETE FROM public.{table} AS t WHERE t.organization_id = v_id{chosen};
            IF FOUND THEN RETURN QUERY SELECT v_id, false, NULL::text; RETURN; END IF;""")
    return "".join(steps)


def _erasure_functions() -> dict[str, str]:
    return {
        # One batch of one organization whose date is reached, chosen here and never by the
        # caller; `p_skip` only passes over those that failed: a batch that fails changes nothing
        # and tells the code of its error, so that the worker knows whom to pass over. FOR UPDATE:
        # a cancellation holds the same row, so one of the two wins.
        ERASE: f"""
            CREATE FUNCTION public.app_erase_organization(p_now timestamptz, p_skip uuid[])
            RETURNS TABLE (organization_id uuid, done boolean, failure text)
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$
            #variable_conflict use_column
            DECLARE v_id uuid;
            BEGIN
                SELECT o.id INTO v_id FROM public.organizations AS o
                 WHERE o.deletion_due_at <= p_now AND NOT (o.id = ANY (p_skip))
                 ORDER BY o.deletion_due_at, o.id
                 LIMIT 1 FOR UPDATE SKIP LOCKED;
                IF v_id IS NULL THEN RETURN; END IF;
                UPDATE public.organizations AS o SET deletion_started_at = p_now
                 WHERE o.id = v_id AND o.deletion_started_at IS NULL;
                BEGIN{_batches()}
                    RETURN QUERY SELECT v_id, true, NULL::text;
                EXCEPTION WHEN OTHERS THEN
                    RETURN QUERY SELECT v_id, false, SQLSTATE::text;
                END;
            END $$""",
        # The row of the organization goes last: a foreign key refuses while anything is left. No
        # key holds the runs detached from a deleted workflow: checked here.
        FINISH: """
            CREATE FUNCTION public.app_finish_erasure(p_organization_id uuid, p_now timestamptz)
            RETURNS boolean
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$
            DECLARE v_by uuid; v_at timestamptz;
            BEGIN
                IF EXISTS (SELECT 1 FROM public.workflow_runs AS r
                            WHERE r.organization_id = p_organization_id) THEN
                    RAISE EXCEPTION 'runs are left' USING ERRCODE = 'foreign_key_violation';
                END IF;
                DELETE FROM public.organizations AS o
                 WHERE o.id = p_organization_id AND o.deletion_started_at IS NOT NULL
                RETURNING o.deletion_requested_by, o.deletion_requested_at INTO v_by, v_at;
                IF NOT FOUND THEN RETURN false; END IF;
                INSERT INTO public.erased_organizations (id, requested_by, requested_at, erased_at)
                VALUES (p_organization_id, v_by, v_at, p_now);
                RETURN true;
            END $$""",
        PURGE: """
            CREATE FUNCTION public.app_purge_erasures(p_cutoff timestamptz) RETURNS integer
            LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$
                WITH gone AS (
                    DELETE FROM public.erased_organizations AS e WHERE e.erased_at <= p_cutoff
                    RETURNING e.id
                ) SELECT count(*)::integer FROM gone
            $$""",
    }


def _hand_over(signature: str, definition: str, *, owner: str, to: str) -> None:
    op.execute(definition)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {to}")
    op.execute(f"ALTER FUNCTION {signature} OWNER TO {owner}")


def _my_functions(*, deletion: bool) -> None:
    """The person's own reads: their organizations with the due date, and their invitations
    without those of an organization that is about to go."""
    op.execute("GRANT CREATE ON SCHEMA public TO forge_self_reader")
    op.execute("SET ROLE forge_self_reader")
    op.execute("DROP FUNCTION public.app_my_memberships()")
    op.execute("RESET ROLE")
    column = ", deletion_due_at timestamptz" if deletion else ""
    _hand_over(
        "app_my_memberships()",
        f"""
        CREATE FUNCTION public.app_my_memberships()
        RETURNS TABLE (organization_id uuid, organization_name text, role text{column})
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            SELECT m.organization_id, o.name, m.role{", o.deletion_due_at" if deletion else ""}
            FROM public.memberships m
            JOIN public.organizations o ON o.id = m.organization_id
            WHERE m.user_id = public.app_current_user()
            ORDER BY o.name, m.organization_id
        $$""",
        owner="forge_self_reader",
        to="forge_app",
    )
    op.execute("SET ROLE forge_self_reader")
    staying = " AND o.deletion_due_at IS NULL" if deletion else ""
    op.execute(f"""
        CREATE OR REPLACE FUNCTION public.app_my_pending_invitations(p_now timestamptz)
        RETURNS TABLE (id uuid, organization_id uuid, organization_name text, role text,
                       invited_by_name text, expires_at timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            SELECT i.id, i.organization_id, o.name, i.role, u.name, i.expires_at
            FROM public.invitations i
            JOIN public.organizations o ON o.id = i.organization_id{staying}
            JOIN public.users u ON u.id = i.invited_by
            WHERE i.email_normalized = public.app_current_user_email()
              AND i.status = 'pending'
              AND i.expires_at > p_now
            ORDER BY i.created_at, i.id
        $$""")
    leaving = (
        "AND NOT EXISTS (SELECT 1 FROM public.organizations o"
        " WHERE o.id = i.organization_id AND o.deletion_due_at IS NOT NULL)"
        if deletion
        else ""
    )
    op.execute(f"""
        CREATE OR REPLACE FUNCTION public.app_my_invitation(p_id uuid)
        RETURNS TABLE (organization_id uuid, email_normalized text, role text, status text,
                       expires_at timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            SELECT i.organization_id, i.email_normalized, i.role, i.status, i.expires_at
            FROM public.invitations i
            WHERE i.id = p_id
              AND i.email_normalized = public.app_current_user_email()
              {leaving}
        $$""")
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_self_reader")


def _claims(*, deletion: bool) -> None:
    """The worker's queues, without the suspended organizations. A folder is still purged: that
    deletion was due before, and calls nobody."""
    active = (
        "NOT EXISTS (SELECT 1 FROM public.organizations AS o WHERE o.id = f.organization_id"
        " AND o.deletion_due_at IS NOT NULL)"
        if deletion
        else "true"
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
                             AND {active}
                           ORDER BY CASE WHEN f.kind = 'previews' THEN 3
                                         WHEN f.kind = 'context' THEN 2
                                         WHEN f.for_attachment THEN 0 ELSE 1 END,
                                    f.created_at, f.id
                           FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING j.id, j.organization_id, j.document_id, j.attempts, j.lease_token, j.kind
        $$""")
    op.execute(f"""
        CREATE OR REPLACE FUNCTION public.app_claim_drive_mount(
            p_now timestamptz, p_lease_seconds integer
        ) RETURNS TABLE (mount_id uuid, organization_id uuid, lease_token uuid, purpose text)
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            WITH chosen AS MATERIALIZED (SELECT f.id,
                       CASE WHEN f.purge_at <= p_now THEN 'purge' ELSE 'sync' END AS purpose
                  FROM public.drive_mounts AS f
                 WHERE (f.sync_lease_expires_at IS NULL OR f.sync_lease_expires_at < p_now)
                   AND (f.purge_at <= p_now
                        OR ((f.sync_requested_at IS NOT NULL OR f.next_sync_at <= p_now)
                            AND (f.delayed_until IS NULL OR f.delayed_until <= p_now)
                            AND {active}))
                 ORDER BY CASE WHEN f.purge_at <= p_now THEN f.purge_at
                               ELSE LEAST(f.sync_requested_at, f.next_sync_at) END,
                          f.id
                 FOR UPDATE SKIP LOCKED
                 LIMIT 1)
            UPDATE public.drive_mounts AS m
               SET sync_lease_token = gen_random_uuid(),
                   sync_lease_expires_at = p_now + make_interval(secs => p_lease_seconds)
              FROM chosen AS due
             WHERE m.id = due.id
            RETURNING m.id, m.organization_id, m.sync_lease_token, due.purpose
        $$""")
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_dispatcher")


def upgrade() -> None:
    op.execute("""
        ALTER TABLE organizations
            ADD COLUMN deletion_requested_by uuid,
            ADD COLUMN deletion_requested_at timestamptz,
            ADD COLUMN deletion_due_at timestamptz,
            ADD COLUMN deletion_started_at timestamptz,
            ADD CONSTRAINT fk_organizations_deletion_requested_by_users
                FOREIGN KEY (deletion_requested_by) REFERENCES users (id),
            ADD CONSTRAINT ck_organizations_deletion CHECK (
                num_nonnulls(deletion_requested_by, deletion_requested_at, deletion_due_at)
                    IN (0, 3)
                AND (deletion_due_at IS NULL OR deletion_due_at > deletion_requested_at)
                AND (deletion_started_at IS NULL OR deletion_due_at IS NOT NULL))
    """)
    op.execute("""
        CREATE INDEX ix_organizations_deletion_due_at
            ON organizations (deletion_due_at) WHERE deletion_due_at IS NOT NULL
    """)
    op.execute("REVOKE UPDATE ON organizations FROM forge_app")
    op.execute(f"GRANT UPDATE ({', '.join(APP_COLUMNS)}) ON organizations TO forge_app")

    op.execute("""
        CREATE TABLE erased_organizations (
            id uuid NOT NULL,
            requested_by uuid NOT NULL,
            requested_at timestamptz NOT NULL,
            erased_at timestamptz NOT NULL,
            CONSTRAINT pk_erased_organizations PRIMARY KEY (id)
        )
    """)
    op.execute("ALTER TABLE erased_organizations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE erased_organizations FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY eraser_trace ON erased_organizations TO forge_eraser "
        "USING (true) WITH CHECK (true)"
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON erased_organizations TO forge_eraser")

    # The worker sees whether the organization it works for goes on, and nothing else of it.
    op.execute("GRANT SELECT (id, deletion_due_at) ON organizations TO forge_worker")
    op.execute(
        "CREATE POLICY worker_own_organization ON organizations FOR SELECT TO forge_worker "
        "USING (id = app_current_org())"
    )
    op.execute("GRANT SELECT (id, deletion_due_at) ON organizations TO forge_dispatcher")
    op.execute(
        "CREATE POLICY dispatcher_suspended ON organizations FOR SELECT TO forge_dispatcher "
        "USING (deletion_due_at IS NOT NULL)"
    )

    # The eraser: of the suspended organizations, the dates; of those whose erasure has begun,
    # the keys, to delete them.
    op.execute(
        "GRANT SELECT (id, deletion_requested_by, deletion_requested_at, deletion_due_at,"
        " deletion_started_at), UPDATE (deletion_started_at), DELETE"
        " ON organizations TO forge_eraser"
    )
    op.execute(
        "CREATE POLICY eraser_condemned ON organizations TO forge_eraser "
        "USING (deletion_due_at IS NOT NULL) WITH CHECK (deletion_due_at IS NOT NULL)"
    )
    for table, key, _ in ROOTS:
        op.execute(f"GRANT SELECT (organization_id, {key}), DELETE ON {table} TO forge_eraser")
        for command in ("SELECT", "DELETE"):
            op.execute(
                f"CREATE POLICY eraser_condemned_{command.lower()} ON {table} FOR {command} "
                "TO forge_eraser USING (organization_id IN (SELECT o.id FROM organizations o"
                " WHERE o.deletion_started_at IS NOT NULL))"
            )
    op.execute("GRANT CREATE ON SCHEMA public TO forge_eraser")
    for signature, definition in _erasure_functions().items():
        _hand_over(signature, definition, owner="forge_eraser", to="forge_worker")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_eraser")

    _my_functions(deletion=True)
    _claims(deletion=True)


def downgrade() -> None:
    # The code before 030 would open a condemned organization again. The traces are lost.
    op.execute("ALTER TABLE organizations NO FORCE ROW LEVEL SECURITY")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM organizations WHERE deletion_due_at IS NOT NULL) THEN
                RAISE EXCEPTION 'an organization is about to be deleted: cancel it, or wait';
            END IF;
        END $$
    """)
    op.execute("ALTER TABLE organizations FORCE ROW LEVEL SECURITY")
    _claims(deletion=False)
    _my_functions(deletion=False)
    op.execute("SET ROLE forge_eraser")
    for signature in (ERASE, FINISH, PURGE):
        op.execute(f"DROP FUNCTION {signature}")
    op.execute("RESET ROLE")
    for table, _, _ in ROOTS:
        for command in ("select", "delete"):
            op.execute(f"DROP POLICY eraser_condemned_{command} ON {table}")
        op.execute(f"REVOKE ALL ON {table} FROM forge_eraser")
        # REVOKE ALL on a table takes back its column privileges too.
    for policy in ("eraser_condemned", "dispatcher_suspended", "worker_own_organization"):
        op.execute(f"DROP POLICY {policy} ON organizations")
    op.execute("REVOKE ALL ON organizations FROM forge_eraser, forge_dispatcher, forge_worker")
    op.execute("DROP TABLE erased_organizations")
    op.execute("REVOKE UPDATE ON organizations FROM forge_app")
    op.execute(
        "ALTER TABLE organizations DROP COLUMN deletion_requested_by, "
        "DROP COLUMN deletion_requested_at, DROP COLUMN deletion_due_at, "
        "DROP COLUMN deletion_started_at"
    )
    op.execute("GRANT UPDATE ON organizations TO forge_app")
