"""Support access: a request, the agreement of an Owner, a closed sheet (spec 031, ADR-0028).

Revision ID: 0027
Revises: 0026

- `support_codes`: what an Owner gives to the operator, to be asked for an access. Alone, it
  opens nothing.
- `support_requests`: one row per request. Without an organization when its code led nowhere: the
  operator sees no difference.
- `forge_support` (NOLOGIN, no BYPASSRLS; `infra/postgres/initdb/20-knowledge-bases.sql`, replayed
  BEFORE this migration) owns the four functions. It reads the columns of the sheet and no other,
  and only of the organizations that accepted the current person.
- Both tables are roots of the erasure (spec 030): `app_erase_organization` takes them too.
"""

from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

# As in 0026, with the two tables of this migration.
ROOTS_0026: tuple[tuple[str, str, int | None], ...] = (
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
ROOTS_0027: tuple[tuple[str, str, int | None], ...] = (
    ("support_requests", "id", None),
    ("support_codes", "code", None),
)

# What the sheet shows (spec 031, FR-9), and nothing else. Neither the name of a base, of a folder
# nor of a person.
SHEET_COLUMNS: dict[str, tuple[str, ...]] = {
    "organizations": (
        "id",
        "name",
        "created_at",
        "deletion_due_at",
        "allowed_model_ids",
        "default_model_id",
        "confidential_model_ids",
        "organization_limit_micros",
        "member_limit_micros",
        "guest_limit_micros",
        "result_export_enabled",
        "mail_access",
        "copilot_access",
    ),
    "memberships": ("organization_id", "user_id", "role"),
    "knowledge_bases": ("organization_id", "id", "created_at"),
    "documents": ("organization_id", "knowledge_base_id", "status", "error_reason"),
    "drive_mounts": (
        "organization_id",
        "id",
        "created_at",
        "state",
        "last_success_at",
        "suspension_reason",
    ),
    "person_spending": ("organization_id", "month", "used_micros"),
    "audit_events": (
        "organization_id",
        "id",
        "occurred_at",
        "action",
        "target_id",
        "outcome",
        "details",
    ),
}
ACCEPTED = (
    "(SELECT r.organization_id FROM support_requests r"
    " WHERE r.operator_user_id = app_current_user() AND r.status = 'open')"
)

REQUEST = "app_request_support(uuid, text, text, text, text, integer, timestamptz)"
MINE = "app_my_support_requests()"
SHEET = "app_read_support_sheet(uuid, text, timestamptz)"
END = "app_end_support_accesses(timestamptz, text[])"

# A closed value, never a text: what does not look like a code is not shown.
CODE = "'^[a-z0-9_]{1,64}$'"
MODEL = "'^[a-z0-9_]{1,32}:[A-Za-z0-9._:/-]{1,120}$'"

PARTS = {
    "organization": """
        SELECT jsonb_build_object(
            'name', o.name, 'created_at', o.created_at,
            'members', (SELECT coalesce(jsonb_object_agg(g.role, g.total), '{}'::jsonb)
                          FROM (SELECT m.role, count(*) AS total FROM public.memberships AS m
                                 WHERE m.organization_id = v_org GROUP BY m.role) AS g))
          INTO v_sheet FROM public.organizations AS o WHERE o.id = v_org""",
    "settings": """
        SELECT jsonb_build_object(
            'allowed_model_ids', o.allowed_model_ids, 'default_model_id', o.default_model_id,
            'confidential_model_ids', o.confidential_model_ids,
            'organization_limit_micros', o.organization_limit_micros,
            'member_limit_micros', o.member_limit_micros,
            'guest_limit_micros', o.guest_limit_micros,
            'result_export_enabled', o.result_export_enabled,
            'mail_access', o.mail_access, 'copilot_access', o.copilot_access)
          INTO v_sheet FROM public.organizations AS o WHERE o.id = v_org""",
    # The files attached to a conversation (spec 017) belong to a person: they are not counted.
    "documents": """
        WITH groups AS MATERIALIZED (
            SELECT d.knowledge_base_id, d.status, d.error_reason, count(*) AS total
              FROM public.documents AS d
             WHERE d.organization_id = v_org AND d.knowledge_base_id IS NOT NULL
             GROUP BY d.knowledge_base_id, d.status, d.error_reason
        ), bases AS (
            SELECT b.id, row_number() OVER (ORDER BY b.created_at, b.id) AS number
              FROM public.knowledge_bases AS b WHERE b.organization_id = v_org
        )
        SELECT jsonb_build_object('bases', coalesce(jsonb_agg(jsonb_build_object(
            'number', b.number,
            'statuses', (SELECT coalesce(jsonb_object_agg(s.status, s.total), '{}'::jsonb)
                           FROM (SELECT g.status, sum(g.total) AS total FROM groups AS g
                                  WHERE g.knowledge_base_id = b.id GROUP BY g.status) AS s),
            'reasons', (SELECT coalesce(jsonb_object_agg(g.error_reason, g.total), '{}'::jsonb)
                          FROM groups AS g
                         WHERE g.knowledge_base_id = b.id AND g.error_reason IS NOT NULL)
            ) ORDER BY b.number), '[]'::jsonb))
          INTO v_sheet FROM bases AS b""",
    "drive": """
        SELECT jsonb_build_object('folders', coalesce(jsonb_agg(jsonb_build_object(
            'number', f.number, 'state', f.state, 'last_success_at', f.last_success_at,
            'reason', f.suspension_reason) ORDER BY f.number), '[]'::jsonb))
          INTO v_sheet
          FROM (SELECT row_number() OVER (ORDER BY d.created_at, d.id) AS number,
                       d.state, d.last_success_at, d.suspension_reason
                  FROM public.drive_mounts AS d WHERE d.organization_id = v_org) AS f""",
    "errors": f"""
        SELECT jsonb_build_object('errors', coalesce(jsonb_agg(jsonb_build_object(
            'occurred_at', e.occurred_at, 'agent', e.agent,
            'model_id', CASE WHEN e.model_id ~ {MODEL} THEN e.model_id END,
            'reason', CASE WHEN e.reason ~ {CODE} THEN e.reason END
            ) ORDER BY e.id DESC), '[]'::jsonb))
          INTO v_sheet
          FROM (SELECT a.id, a.occurred_at,
                       CASE WHEN a.action = 'workflow.run' THEN 'workflow'
                            WHEN a.action = 'workflow.proposed' THEN 'workflow_proposal'
                            WHEN a.target_id IN ('assistant', 'rag', 'analyst') THEN a.target_id
                            ELSE 'configured' END AS agent,
                       a.details ->> 'model_id' AS model_id,
                       coalesce(a.details ->> 'category', a.details ->> 'reason',
                                a.details ->> 'result') AS reason
                  FROM public.audit_events AS a
                 WHERE a.organization_id = v_org AND a.outcome = 'error'
                   AND a.action IN ('agent.run', 'workflow.run', 'workflow.proposed')
                   AND a.occurred_at > p_now - interval '30 days'
                 ORDER BY a.id DESC LIMIT 100) AS e""",
    "spending": """
        SELECT jsonb_build_object(
            'month', date_trunc('month', p_now AT TIME ZONE 'UTC')::date,
            'used_micros', coalesce(sum(p.used_micros), 0))
          INTO v_sheet
          FROM public.person_spending AS p
         WHERE p.organization_id = v_org
           AND p.month = date_trunc('month', p_now AT TIME ZONE 'UTC')::date""",
}


def _sheet_parts() -> str:
    return "".join(
        f"\n            {'IF' if i == 0 else 'ELSIF'} p_part = '{part}' THEN{query};"
        for i, (part, query) in enumerate(PARTS.items())
    )


def _support_functions() -> dict[str, tuple[str, str]]:
    return {
        # What is over, or whose operator is not designated any more (none when `p_operators` is
        # null). A request nobody answered is not told to the log: nothing was opened.
        END: (
            "forge_worker",
            """
            CREATE FUNCTION public.app_end_support_accesses(p_now timestamptz, p_operators text[])
            RETURNS integer
            LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$
                WITH gone AS (
                    UPDATE public.support_requests AS r
                       SET status = 'ended', ended_at = LEAST(r.expires_at, p_now),
                           end_reason = CASE WHEN r.expires_at > p_now THEN 'operator_removed'
                                             WHEN r.status = 'pending' THEN 'unanswered'
                                             ELSE 'expired' END
                     WHERE r.status IN ('pending', 'open')
                       AND (r.expires_at <= p_now OR NOT r.operator_email = ANY (p_operators))
                    RETURNING r.organization_id, r.operator_user_id, r.ended_at, r.end_reason,
                              r.decided_at
                ), told AS (
                    INSERT INTO public.audit_events
                        (organization_id, occurred_at, actor_user_id, action, target_type,
                         target_id, outcome, details)
                    SELECT g.organization_id, g.ended_at, NULL, 'support.ended', 'organization',
                           g.organization_id::text, 'success',
                           jsonb_build_object('reason', g.end_reason,
                                              'user_id', g.operator_user_id::text)
                      FROM gone AS g
                     WHERE g.organization_id IS NOT NULL AND g.decided_at IS NOT NULL
                ) SELECT count(*)::integer FROM gone
            $$""",
        ),
        # One request at a time per operator (the lock): ten per hour, whatever the codes. A code
        # that leads nowhere, for whatever cause, leaves a row without an organization.
        REQUEST: (
            "forge_app",
            """
            CREATE FUNCTION public.app_request_support(
                p_id uuid, p_code text, p_code_hash text, p_email text, p_reason text,
                p_hours integer, p_now timestamptz
            ) RETURNS text
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$
            DECLARE v_user uuid := public.app_current_user(); v_org uuid;
            BEGIN
                IF v_user IS NULL THEN RAISE EXCEPTION 'no current user'; END IF;
                PERFORM pg_advisory_xact_lock(hashtextextended('support:' || v_user::text, 0));
                PERFORM public.app_end_support_accesses(p_now, NULL);
                IF (SELECT count(*) FROM public.support_requests AS r
                     WHERE r.operator_user_id = v_user
                       AND r.created_at > p_now - interval '1 hour') >= 10 THEN
                    RETURN 'too_many';
                END IF;
                IF EXISTS (SELECT 1 FROM public.support_requests AS r
                            WHERE r.operator_user_id = v_user AND r.code_hash = p_code_hash
                              AND r.status IN ('pending', 'open')) THEN
                    RETURN 'already_open';
                END IF;
                SELECT c.organization_id INTO v_org FROM public.support_codes AS c
                 WHERE c.code = p_code
                   AND NOT EXISTS (SELECT 1 FROM public.organizations AS o
                                    WHERE o.id = c.organization_id
                                      AND o.deletion_due_at IS NOT NULL)
                   AND NOT EXISTS (SELECT 1 FROM public.memberships AS m
                                    WHERE m.organization_id = c.organization_id
                                      AND m.user_id = v_user)
                   AND NOT EXISTS (SELECT 1 FROM public.support_requests AS r
                                    WHERE r.organization_id = c.organization_id
                                      AND r.operator_user_id = v_user
                                      AND r.status IN ('pending', 'open'));
                INSERT INTO public.support_requests
                    (id, organization_id, operator_user_id, operator_email, code_hash, reason,
                     hours, status, created_at, expires_at)
                VALUES (p_id, v_org, v_user, p_email, p_code_hash, p_reason, p_hours, 'pending',
                        p_now, p_now + interval '7 days');
                IF v_org IS NULL THEN RETURN 'unknown'; END IF;
                INSERT INTO public.audit_events
                    (organization_id, occurred_at, actor_user_id, action, target_type, target_id,
                     outcome, details)
                VALUES (v_org, p_now, v_user, 'support.requested', 'organization', v_org::text,
                        'success', jsonb_build_object('hours', p_hours));
                RETURN 'sent';
            END $$""",
        ),
        MINE: (
            "forge_app",
            """
            CREATE FUNCTION public.app_my_support_requests()
            RETURNS TABLE (id uuid, reason text, hours integer, status text,
                           created_at timestamptz, expires_at timestamptz, end_reason text)
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$
                SELECT r.id, r.reason, r.hours, r.status, r.created_at, r.expires_at, r.end_reason
                  FROM public.support_requests AS r
                 WHERE r.operator_user_id = public.app_current_user()
                 ORDER BY r.created_at DESC, r.id LIMIT 50
            $$""",
        ),
        # The agreement is read again here, at each part; the log is written before the sheet.
        SHEET: (
            "forge_app",
            f"""
            CREATE FUNCTION public.app_read_support_sheet(
                p_request uuid, p_part text, p_now timestamptz
            ) RETURNS TABLE (outcome text, sheet jsonb)
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_user uuid := public.app_current_user();
                v_org uuid; v_status text; v_expires timestamptz; v_decided timestamptz;
                v_sheet jsonb;
            BEGIN
                SELECT r.organization_id, r.status, r.expires_at, r.decided_at
                  INTO v_org, v_status, v_expires, v_decided
                  FROM public.support_requests AS r
                 WHERE r.id = p_request AND r.operator_user_id = v_user;
                IF v_org IS NULL OR v_decided IS NULL OR v_status = 'refused'
                   OR p_part <> ALL (ARRAY[{", ".join(repr(p) for p in PARTS)}]) THEN
                    RETURN QUERY SELECT 'missing', NULL::jsonb; RETURN;
                END IF;
                IF v_status <> 'open' OR v_expires <= p_now
                   OR EXISTS (SELECT 1 FROM public.organizations AS o
                               WHERE o.id = v_org AND o.deletion_due_at IS NOT NULL)
                   OR EXISTS (SELECT 1 FROM public.memberships AS m
                               WHERE m.organization_id = v_org AND m.user_id = v_user) THEN
                    RETURN QUERY SELECT 'ended', NULL::jsonb; RETURN;
                END IF;
                INSERT INTO public.audit_events
                    (organization_id, occurred_at, actor_user_id, action, target_type, target_id,
                     outcome, details)
                VALUES (v_org, p_now, v_user, 'support.viewed', 'organization', v_org::text,
                        'success', jsonb_build_object('part', p_part));{_sheet_parts()}
                END IF;
                RETURN QUERY SELECT 'read', v_sheet;
            END $$""",
        ),
    }


def _batches(roots: tuple[tuple[str, str, int | None], ...]) -> str:
    steps = []
    for table, key, limit in roots:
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


def _erasure(roots: tuple[tuple[str, str, int | None], ...]) -> None:
    """The function of 0026, over `roots`."""
    op.execute("GRANT CREATE ON SCHEMA public TO forge_eraser")
    op.execute("SET ROLE forge_eraser")
    op.execute(f"""
        CREATE OR REPLACE FUNCTION public.app_erase_organization(p_now timestamptz, p_skip uuid[])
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
            BEGIN{_batches(roots)}
                RETURN QUERY SELECT v_id, true, NULL::text;
            EXCEPTION WHEN OTHERS THEN
                RETURN QUERY SELECT v_id, false, SQLSTATE::text;
            END;
        END $$""")
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_eraser")


def upgrade() -> None:
    op.execute("""
        CREATE TABLE support_codes (
            organization_id uuid NOT NULL,
            code text NOT NULL,
            created_at timestamptz NOT NULL,
            CONSTRAINT pk_support_codes PRIMARY KEY (organization_id),
            CONSTRAINT uq_support_codes_code UNIQUE (code),
            CONSTRAINT fk_support_codes_organization_id_organizations
                FOREIGN KEY (organization_id) REFERENCES organizations (id),
            CONSTRAINT ck_support_codes_code CHECK (code ~ '^[0-9A-Z]{26}$')
        )
    """)
    op.execute("""
        CREATE TABLE support_requests (
            id uuid NOT NULL,
            organization_id uuid,
            operator_user_id uuid NOT NULL,
            operator_email text NOT NULL,
            code_hash text NOT NULL,
            reason text NOT NULL,
            hours integer NOT NULL,
            status text NOT NULL,
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            decided_at timestamptz,
            decided_by uuid,
            ended_at timestamptz,
            ended_by uuid,
            end_reason text,
            CONSTRAINT pk_support_requests PRIMARY KEY (id),
            CONSTRAINT fk_support_requests_organization_id_organizations
                FOREIGN KEY (organization_id) REFERENCES organizations (id),
            CONSTRAINT fk_support_requests_operator_user_id_users
                FOREIGN KEY (operator_user_id) REFERENCES users (id),
            CONSTRAINT fk_support_requests_decided_by_users
                FOREIGN KEY (decided_by) REFERENCES users (id),
            CONSTRAINT fk_support_requests_ended_by_users
                FOREIGN KEY (ended_by) REFERENCES users (id),
            CONSTRAINT ck_support_requests_reason_length
                CHECK (char_length(reason) BETWEEN 10 AND 300),
            CONSTRAINT ck_support_requests_hours CHECK (hours IN (1, 24, 72)),
            CONSTRAINT ck_support_requests_code_hash CHECK (code_hash ~ '^[0-9a-f]{64}$'),
            CONSTRAINT ck_support_requests_status CHECK (
                status IN ('pending', 'open', 'refused', 'ended')
                AND (status <> 'pending' OR decided_at IS NULL)
                AND (status NOT IN ('open', 'refused') OR decided_at IS NOT NULL)
                AND (organization_id IS NOT NULL OR decided_at IS NULL)
                AND (decided_at IS NULL) = (decided_by IS NULL)
                AND (status = 'ended') = (ended_at IS NOT NULL)
                AND (status = 'ended') = (end_reason IS NOT NULL)),
            CONSTRAINT ck_support_requests_end_reason CHECK (
                end_reason IS NULL OR end_reason IN ('stopped', 'expired', 'unanswered',
                    'became_member', 'organization_suspended', 'operator_removed'))
        )
    """)
    op.execute(
        "CREATE UNIQUE INDEX uq_support_requests_live ON support_requests"
        " (organization_id, operator_user_id) WHERE status IN ('pending', 'open')"
    )
    op.execute(
        "CREATE INDEX ix_support_requests_operator_user_id_created_at"
        " ON support_requests (operator_user_id, created_at)"
    )
    op.execute(
        "CREATE INDEX ix_audit_events_errors ON audit_events (organization_id, id)"
        " WHERE outcome = 'error'"
    )
    for table in ("support_codes", "support_requests"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY app_org_isolation ON {table} TO forge_app "
            "USING (organization_id = app_current_org()) "
            "WITH CHECK (organization_id = app_current_org())"
        )
        op.execute(f"CREATE POLICY support_own ON {table} TO forge_support USING (true)")
    op.execute("GRANT SELECT, INSERT, UPDATE (code, created_at) ON support_codes TO forge_app")
    op.execute(
        "GRANT SELECT, UPDATE (status, expires_at, decided_at, decided_by, ended_at, ended_by,"
        " end_reason) ON support_requests TO forge_app"
    )
    op.execute("GRANT SELECT (organization_id, code) ON support_codes TO forge_support")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE (status, ended_at, end_reason)"
        " ON support_requests TO forge_support"
    )

    # The sheet: of the organizations that accepted the current person.
    for table, columns in SHEET_COLUMNS.items():
        op.execute(f"GRANT SELECT ({', '.join(columns)}) ON {table} TO forge_support")
        key = "id" if table == "organizations" else "organization_id"
        # Beside them: which organizations are suspended, and where the person is a member.
        besides = {
            "organizations": " OR deletion_due_at IS NOT NULL",
            "memberships": " OR user_id = app_current_user()",
        }.get(table, "")
        op.execute(
            f"CREATE POLICY support_accepted ON {table} FOR SELECT TO forge_support "
            f"USING ({key} IN {ACCEPTED}{besides})"
        )
    op.execute(
        "GRANT INSERT (organization_id, occurred_at, actor_user_id, action, target_type,"
        " target_id, outcome, details) ON audit_events TO forge_support"
    )
    op.execute(
        "CREATE POLICY support_told ON audit_events FOR INSERT TO forge_support "
        "WITH CHECK (action LIKE 'support.%')"
    )
    op.execute("GRANT CREATE ON SCHEMA public TO forge_support")
    for signature, (caller, definition) in _support_functions().items():
        op.execute(definition)
        op.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {caller}")
        op.execute(f"ALTER FUNCTION {signature} OWNER TO forge_support")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_support")

    for table, key, _ in ROOTS_0027:
        op.execute(f"GRANT SELECT (organization_id, {key}), DELETE ON {table} TO forge_eraser")
        for command in ("SELECT", "DELETE"):
            op.execute(
                f"CREATE POLICY eraser_condemned_{command.lower()} ON {table} FOR {command} "
                "TO forge_eraser USING (organization_id IN (SELECT o.id FROM organizations o"
                " WHERE o.deletion_started_at IS NOT NULL))"
            )
    # The log goes last: an access that ends meanwhile writes there.
    _erasure(ROOTS_0027 + ROOTS_0026)


def downgrade() -> None:
    _erasure(ROOTS_0026)
    op.execute("SET ROLE forge_support")
    for signature in (SHEET, MINE, REQUEST, END):
        op.execute(f"DROP FUNCTION {signature}")
    op.execute("RESET ROLE")
    op.execute("DROP POLICY support_told ON audit_events")
    for table in SHEET_COLUMNS:
        op.execute(f"DROP POLICY support_accepted ON {table}")
        op.execute(f"REVOKE ALL ON {table} FROM forge_support")
    op.execute("DROP INDEX ix_audit_events_errors")
    op.execute("DROP TABLE support_requests")
    op.execute("DROP TABLE support_codes")
