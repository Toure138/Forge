"""Reading the Gmail of the person who launches a workflow, read-only (spec 023; plan P1, P2, P3,
P6, P12; ADR-0019).

Revision ID: 0019
Revises: 0018

- `drive_authorization_requests.purpose` also accepts `mail`: the authorization to read one's
  mail starts and comes back like the two others (same request table, cookie and callback).
- `gmail_connections`: the authorization to read the mail of a person, a copy of
  `drive_export_connections` (personal: no `organization_id`, RLS forced, the policy of forge_app
  on the current user; same columns, same statuses, same rights for forge_app). It is never mixed
  with the two others: removing one leaves the others (FR-4). forge_worker and forge_expiry have
  NO right on it: nothing but the person's own request uses it.
- `organizations.mail_access`: `off` (the default, Q7), `standard` or `confidential`. forge_app
  already holds UPDATE on the whole table (0002): nothing to grant.
- `workflow_runs.source`: `bases` (the default: every run that exists) or `mail`. A run on the
  mail has no base, a run on bases has 1 to 10 (P3). `emails_found` and `emails_kept`: how many
  emails the search found and the person kept, numbers only, null for a run on bases; forge_app
  writes them (the source is written at the launch, by its INSERT). `ended_reason` gains the three
  ends of P8. A stored reference of a source may also carry `email_id` and `ref` (P6: an opaque
  identifier and an encrypted reference, never a Gmail identifier in clear).
- The three SECURITY DEFINER functions of forge_expiry, in their version of 0016, also tell
  `source`, `emails_found` and `emails_kept`, for the journal (P12). Their result changes: DROP,
  then CREATE, the ACL set while forge_owner still owns them, then the hand-over. forge_expiry
  reads these three columns, and still no text.

forge_worker, forge_dispatcher and forge_spending get nothing new.

Downgrade: the runs on the mail go (with their sendings), as do the authorizations to read the
mail and their requests in progress; the functions, the rights and the constraints of 0018 come
back as they were.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

PERSONAL = "user_id = app_current_user()"

PURPOSES_0018 = "'read', 'export'"
PURPOSES = "'read', 'export', 'mail'"
CONNECTION_STATUSES = "'connected', 'reconnect_required'"  # those of `drive_connections`
MAIL_ACCESS = "'off', 'standard', 'confidential'"
SOURCES = "'bases', 'mail'"

MAIL_CONNECTIONS = f"""
    CREATE TABLE gmail_connections (
        user_id uuid NOT NULL,
        connection_id uuid NOT NULL,
        google_sub text NOT NULL,
        google_email text NOT NULL,
        refresh_token_ciphertext bytea NOT NULL,
        status text NOT NULL,
        granted_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL,
        CONSTRAINT pk_gmail_connections PRIMARY KEY (user_id),
        CONSTRAINT uq_gmail_connections_connection_id UNIQUE (connection_id),
        CONSTRAINT fk_gmail_connections_user_id_users FOREIGN KEY (user_id) REFERENCES users (id),
        CONSTRAINT ck_gmail_connections_status CHECK (status IN ({CONNECTION_STATUSES}))
    )
"""

# --- Constraints of `workflow_runs` -------------------------------------------------------------

KNOWLEDGE_BASES_0013 = (
    "cardinality(knowledge_base_ids) BETWEEN 1 AND 10 "
    "AND array_position(knowledge_base_ids, NULL) IS NULL"
)
KNOWLEDGE_BASES = (
    "cardinality(knowledge_base_ids) BETWEEN 0 AND 10 "
    "AND array_position(knowledge_base_ids, NULL) IS NULL "
    "AND (source = 'bases') = (cardinality(knowledge_base_ids) >= 1)"
)
ENDED_REASONS_0013 = (
    "'model_unavailable', 'agent_error', 'access_lost', 'model_not_allowed', 'member_left'"
)
ENDED_REASONS = f"{ENDED_REASONS_0013}, 'mail_disabled', 'mail_not_authorized', 'mail_unreachable'"


def _ended_reason(reasons: str) -> str:
    return (
        "ended_reason IS NULL OR (status NOT IN ('running', 'waiting') "
        f"AND ended_reason IN ({reasons}))"
    )


# Numbers only; none for a run on bases; kept among those found.
EMAILS = (
    "(source = 'mail' OR (emails_found IS NULL AND emails_kept IS NULL)) "
    "AND (emails_found IS NULL OR emails_found >= 0) "
    "AND (emails_kept IS NULL OR (emails_found IS NOT NULL "
    "AND emails_kept BETWEEN 0 AND emails_found))"
)

# The keys of a stored citation (0013), and those a source of the mail adds.
CITATION_KEYS_0013 = ("n", "chunk_id", "document_id", "knowledge_base_id", "address")
CITATION_KEYS = (*CITATION_KEYS_0013, "email_id", "ref")
ADDRESS_KEYS = ("location_kind", "page_start", "page_end", "heading_path")


def _only_keys(path: str, keys: Sequence[str]) -> str:
    """A jsonpath that finds any key, under `path`, outside `keys` (as in 0013)."""
    condition = " && ".join(f'@.key != "{key}"' for key in keys)
    return f"{path}.keyvalue() ? ({condition})"


def _absent(jsonpath: str) -> str:
    return f"NOT jsonb_path_exists(citations, '{jsonpath}', '{{}}', true)"


def _citations(keys: Sequence[str]) -> str:
    return " AND ".join(
        (
            "jsonb_typeof(citations) = 'array'",
            _absent('strict $[*] ? (@.type() != "object")'),
            _absent(_only_keys("strict $[*]", keys)),
            _absent('lax $[*].address.type() ? (@ != "object")'),
            _absent(_only_keys("lax $[*].address", ADDRESS_KEYS)),
        )
    )


def _replace_check(name: str, condition: str) -> None:
    op.execute(f"ALTER TABLE workflow_runs DROP CONSTRAINT {name}")
    op.execute(f"ALTER TABLE workflow_runs ADD CONSTRAINT {name} CHECK ({condition})")


# --- Functions: those of 0016, with what the journal of a run on the mail needs -----------------

# As in 0013: the whole reservation goes back to its month, once.
GIVE_BACK = """
            SELECT r.month, r.amount_micros INTO v_reserved
              FROM public.spending_reservations AS r
             WHERE r.organization_id = v_run.organization_id
               AND r.user_id = v_run.user_id AND r.id = v_run.reservation_id;
            IF FOUND THEN
                PERFORM public.app_count_platform_spending(v_reserved.month, 0, NULL);
                UPDATE public.spending_reservations AS r
                   SET spent_micros = 0, settled_at = p_now
                 WHERE r.organization_id = v_run.organization_id
                   AND r.user_id = v_run.user_id AND r.id = v_run.reservation_id
                   AND r.settled_at IS NULL;
                IF FOUND THEN
                    PERFORM public.app_count_platform_spending(
                        v_reserved.month, -v_reserved.amount_micros, NULL);
                    UPDATE public.person_spending AS a
                       SET used_micros = a.used_micros - v_reserved.amount_micros
                     WHERE a.organization_id = v_run.organization_id
                       AND a.user_id = v_run.user_id AND a.month = v_reserved.month;
                END IF;
            END IF;
"""
ENDED_RUN_0016 = """
        run_id uuid, workflow_id uuid, model_id text, blocks text[], approvals integer,
        model_calls integer, input_tokens bigint, output_tokens bigint, limits text[],
        spent_micros bigint"""
ENDED_RUN_VALUES_0016 = """v_run.id, v_run.workflow_id, v_run.model_id, v_run.blocks,
                v_run.approvals, v_run.model_calls, v_run.input_tokens, v_run.output_tokens,
                v_run.limits, v_run.spent_micros"""
RUN_COLUMNS_0016 = """w.id, w.organization_id, w.user_id, w.workflow_id, w.model_id, w.status,
                   w.reservation_id, w.spent_micros, w.blocks, w.approvals, w.model_calls,
                   w.input_tokens, w.output_tokens, w.limits"""
# Spec 023: the source, and the numbers of emails; never an email.
ENDED_RUN = f"""{ENDED_RUN_0016}, source text,
        emails_found integer, emails_kept integer"""
ENDED_RUN_VALUES = f"""{ENDED_RUN_VALUES_0016},
                v_run.source, v_run.emails_found, v_run.emails_kept"""
RUN_COLUMNS = f"""{RUN_COLUMNS_0016},
                   w.source, w.emails_found, w.emails_kept"""


def _expire_function(ended_run: str, ended_values: str, run_columns: str) -> str:
    """That of 0016, telling `ended_run`."""
    return f"""
    CREATE FUNCTION app_expire_workflow_run(p_now timestamptz, p_skip integer)
    RETURNS TABLE (organization_id uuid, user_id uuid, status text, ended_reason text, {ended_run})
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
    DECLARE
        -- A stream renews its lease before each call: past it, a slow server has this much more.
        c_margin CONSTANT interval := interval '10 minutes';
        v_run record;
        v_reserved record;
        v_status text;
    BEGIN
        SELECT {run_columns}, w.ended_reason, w.deleted_workflow_id INTO v_run
          FROM public.workflow_runs AS w
         WHERE (w.status = 'waiting' AND w.deadline <= p_now)
            OR (w.status IN ('running', 'stopped') AND w.finished_at IS NULL
                AND w.lease_expires_at <= p_now - c_margin)
         ORDER BY coalesce(w.deadline, w.lease_expires_at + c_margin), w.id
         LIMIT 1
        OFFSET greatest(p_skip, 0)
           FOR UPDATE SKIP LOCKED;
        IF NOT FOUND THEN
            DELETE FROM public.workflow_runs AS w
             WHERE w.workflow_id IS NULL AND w.finished_at IS NOT NULL;
            RETURN;
        END IF;
        v_status := CASE v_run.status
            WHEN 'waiting' THEN 'expired' WHEN 'running' THEN 'interrupted' ELSE 'stopped' END;
        UPDATE public.workflow_runs AS w
           SET status = v_status, pending = NULL, answers = NULL, deadline = NULL,
               lease_expires_at = NULL, finished_at = p_now
         WHERE w.id = v_run.id;
        IF v_run.status = 'waiting' THEN
        {GIVE_BACK}
        ELSE
            -- Nobody knows what it used: all that it set aside stays counted.
            v_run.spent_micros := v_run.spent_micros + coalesce((
                SELECT coalesce(r.spent_micros, r.amount_micros)
                  FROM public.spending_reservations AS r
                 WHERE r.organization_id = v_run.organization_id
                   AND r.user_id = v_run.user_id AND r.id = v_run.reservation_id), 0);
        END IF;
        v_run.workflow_id := coalesce(v_run.workflow_id, v_run.deleted_workflow_id);
        RETURN QUERY SELECT v_run.organization_id, v_run.user_id, v_status, v_run.ended_reason,
                {ended_values};
    END
    $$
"""


def _end_member_function(ended_run: str, ended_values: str, run_columns: str) -> str:
    """That of 0016 (created there by CREATE OR REPLACE), telling `ended_run`."""
    return f"""
    CREATE FUNCTION app_end_member_workflow_runs(p_user_id uuid, p_now timestamptz)
    RETURNS TABLE (previous_status text, {ended_run})
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
    DECLARE
        v_run record;
        v_reserved record;
    BEGIN
        -- Every run first, by identifier; then the months, from the oldest.
        PERFORM 1 FROM public.workflow_runs AS w
          WHERE w.organization_id = public.app_current_org() AND w.user_id = p_user_id
            AND w.status IN ('running', 'waiting')
          ORDER BY w.id
            FOR UPDATE;
        FOR v_run IN
            SELECT {run_columns}
              FROM public.workflow_runs AS w
              LEFT JOIN public.spending_reservations AS s
                ON s.organization_id = w.organization_id AND s.user_id = w.user_id
               AND s.id = w.reservation_id
             WHERE w.organization_id = public.app_current_org() AND w.user_id = p_user_id
               AND w.status IN ('running', 'waiting')
             ORDER BY s.month, w.id
        LOOP
            -- Stopped at work: `finished_at` and the reservation are left to its own stream.
            UPDATE public.workflow_runs AS w
               SET status = 'stopped', ended_reason = 'member_left', pending = NULL,
                   answers = NULL, deadline = NULL,
                   finished_at = CASE WHEN v_run.status = 'waiting' THEN p_now END
             WHERE w.id = v_run.id;
            IF v_run.status = 'waiting' THEN
            {GIVE_BACK}
            END IF;
            RETURN QUERY SELECT v_run.status, {ended_values};
        END LOOP;
    END
    $$
"""


def _end_workflow_function(ended_run: str, ended_values: str, run_columns: str) -> str:
    """That of 0016, telling `ended_run`."""
    return f"""
    CREATE FUNCTION app_end_workflow_runs(
        p_workflow_id uuid, p_kept uuid[], p_deleted boolean, p_now timestamptz
    )
    RETURNS TABLE (user_id uuid, {ended_run})
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
    DECLARE
        -- Nobody keeps a run of a deleted workflow, whoever is named.
        v_kept uuid[] := CASE WHEN p_deleted THEN '{{}}' ELSE coalesce(p_kept, '{{}}') END;
        v_run record;
        v_reserved record;
    BEGIN
        -- Every run first, by identifier; then the months, from the oldest.
        PERFORM 1 FROM public.workflow_runs AS w
          WHERE w.organization_id = public.app_current_org() AND w.workflow_id = p_workflow_id
            AND w.finished_at IS NULL AND w.user_id <> ALL (v_kept)
          ORDER BY w.id
            FOR UPDATE;
        FOR v_run IN
            SELECT {run_columns}
              FROM public.workflow_runs AS w
              LEFT JOIN public.spending_reservations AS s
                ON s.organization_id = w.organization_id AND s.user_id = w.user_id
               AND s.id = w.reservation_id
             WHERE w.organization_id = public.app_current_org() AND w.workflow_id = p_workflow_id
               AND w.status IN ('running', 'waiting') AND w.user_id <> ALL (v_kept)
             ORDER BY s.month, w.id
        LOOP
            -- At work: the lease and the reservation are left to its own stream, or to the worker.
            UPDATE public.workflow_runs AS w
               SET status = 'stopped', ended_reason = 'access_lost', pending = NULL,
                   answers = NULL, deadline = NULL,
                   finished_at = CASE WHEN v_run.status = 'waiting' THEN p_now END
             WHERE w.id = v_run.id;
            IF v_run.status = 'waiting' THEN
            {GIVE_BACK}
                RETURN QUERY SELECT v_run.user_id, {ended_values};
            END IF;
        END LOOP;
        IF p_deleted THEN
            UPDATE public.workflow_runs AS w
               SET workflow_id = NULL, deleted_workflow_id = p_workflow_id
             WHERE w.organization_id = public.app_current_org() AND w.workflow_id = p_workflow_id
               AND w.finished_at IS NULL;
        END IF;
    END
    $$
"""


# Signature -> (definition, the only role that executes it).
FUNCTIONS = {
    "app_expire_workflow_run(timestamptz, integer)": (_expire_function, "forge_worker"),
    "app_end_member_workflow_runs(uuid, timestamptz)": (_end_member_function, "forge_app"),
    "app_end_workflow_runs(uuid, uuid[], boolean, timestamptz)": (
        _end_workflow_function,
        "forge_app",
    ),
}


def _recreate_functions(ended_run: str, ended_values: str, run_columns: str) -> None:
    """DROP (by their owner), then CREATE: their result changes. CREATE on the schema for the
    hand-over only; ACL first, while forge_owner still owns them (after the hand-over its REVOKE
    would be a silent no-op), as in 0016."""
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    op.execute("SET ROLE forge_expiry")
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION {signature}")
    op.execute("RESET ROLE")
    for signature, (definition, role) in FUNCTIONS.items():
        op.execute(definition(ended_run, ended_values, run_columns))
        op.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {role}")
        op.execute(f"ALTER FUNCTION {signature} OWNER TO forge_expiry")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")


def _purpose_check(purposes: str) -> None:
    op.execute(
        "ALTER TABLE drive_authorization_requests "
        "DROP CONSTRAINT ck_drive_authorization_requests_purpose, "
        f"ADD CONSTRAINT ck_drive_authorization_requests_purpose CHECK (purpose IN ({purposes}))"
    )


def upgrade() -> None:
    _purpose_check(PURPOSES)

    op.execute(MAIL_CONNECTIONS)
    op.execute("ALTER TABLE gmail_connections ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE gmail_connections FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY app_personal_isolation ON gmail_connections TO forge_app "
        f"USING ({PERSONAL}) WITH CHECK ({PERSONAL})"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON gmail_connections TO forge_app")

    op.execute(
        "ALTER TABLE organizations ADD COLUMN mail_access text NOT NULL DEFAULT 'off', "
        f"ADD CONSTRAINT ck_organizations_mail_access CHECK (mail_access IN ({MAIL_ACCESS}))"
    )

    op.execute(
        "ALTER TABLE workflow_runs ADD COLUMN source text NOT NULL DEFAULT 'bases', "
        "ADD COLUMN emails_found integer, ADD COLUMN emails_kept integer, "
        f"ADD CONSTRAINT ck_workflow_runs_source CHECK (source IN ({SOURCES})), "
        f"ADD CONSTRAINT ck_workflow_runs_emails CHECK ({EMAILS})"
    )
    _replace_check("ck_workflow_runs_knowledge_bases", KNOWLEDGE_BASES)
    _replace_check("ck_workflow_runs_ended_reason", _ended_reason(ENDED_REASONS))
    _replace_check("ck_workflow_runs_citations", _citations(CITATION_KEYS))
    op.execute("GRANT UPDATE (emails_found, emails_kept) ON workflow_runs TO forge_app")
    op.execute("GRANT SELECT (source, emails_found, emails_kept) ON workflow_runs TO forge_expiry")

    _recreate_functions(ENDED_RUN, ENDED_RUN_VALUES, RUN_COLUMNS)


def downgrade() -> None:
    _recreate_functions(ENDED_RUN_0016, ENDED_RUN_VALUES_0016, RUN_COLUMNS_0016)

    # forge_owner owns the table and has no policy on it: under FORCE it would delete no row. The
    # sendings of these runs go with them (CASCADE).
    op.execute("ALTER TABLE workflow_runs NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM workflow_runs WHERE source = 'mail'")
    op.execute("ALTER TABLE workflow_runs FORCE ROW LEVEL SECURITY")
    _replace_check("ck_workflow_runs_citations", _citations(CITATION_KEYS_0013))
    _replace_check("ck_workflow_runs_ended_reason", _ended_reason(ENDED_REASONS_0013))
    _replace_check("ck_workflow_runs_knowledge_bases", KNOWLEDGE_BASES_0013)
    # Their grants and their constraints go with the columns.
    op.execute(
        "ALTER TABLE workflow_runs DROP COLUMN emails_kept, DROP COLUMN emails_found, "
        "DROP COLUMN source"
    )

    op.execute("ALTER TABLE organizations DROP COLUMN mail_access")
    # Its policy and its grants go with it.
    op.execute("DROP TABLE gmail_connections")

    op.execute("ALTER TABLE drive_authorization_requests NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM drive_authorization_requests WHERE purpose = 'mail'")
    op.execute("ALTER TABLE drive_authorization_requests FORCE ROW LEVEL SECURITY")
    _purpose_check(PURPOSES_0018)
