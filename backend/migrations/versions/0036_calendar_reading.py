"""Reading the calendar of the person who launches a workflow, read-only (spec 029, plan P1, P2,
P8 and P10; ADR-0032).

Revision ID: 0036
Revises: 0035

- `drive_authorization_requests.purpose` also accepts `calendar`.
- `calendar_connections`: the authorization to read one's calendar, a copy of `gmail_connections`
  (0019): personal, RLS forced, only for forge_app. Removing one leaves the others.
- `organizations.calendar_access`: `off` by default, apart from the setting of the mail. The
  support sheet of 0027 shows it.
- `workflow_runs`: `source` accepts `calendar`, whose numbers of events are in `emails_found` and
  `emails_kept` (plan P8), and `ended_reason` its three ends.

Downgrade: the runs on a calendar go, as do the authorizations and their requests in progress.
"""

from alembic import op

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

PERSONAL = "user_id = app_current_user()"
PURPOSES_0019 = "'read', 'export', 'mail'"
SOURCES_0019 = "'bases', 'mail'"
REASONS_0019 = (
    "'model_unavailable', 'agent_error', 'access_lost', 'model_not_allowed', 'member_left', "
    "'mail_disabled', 'mail_not_authorized', 'mail_unreachable'"
)
REASONS = f"{REASONS_0019}, 'calendar_disabled', 'calendar_not_authorized', 'calendar_unreachable'"

CONNECTIONS = """
    CREATE TABLE calendar_connections (
        user_id uuid NOT NULL,
        connection_id uuid NOT NULL,
        google_sub text NOT NULL,
        google_email text NOT NULL,
        refresh_token_ciphertext bytea NOT NULL,
        status text NOT NULL,
        granted_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL,
        CONSTRAINT pk_calendar_connections PRIMARY KEY (user_id),
        CONSTRAINT uq_calendar_connections_connection_id UNIQUE (connection_id),
        CONSTRAINT fk_calendar_connections_user_id_users
            FOREIGN KEY (user_id) REFERENCES users (id),
        CONSTRAINT ck_calendar_connections_status
            CHECK (status IN ('connected', 'reconnect_required'))
    )
"""

SHEET = "public.app_read_support_sheet(uuid, text, timestamptz)"
BEFORE = "'mail_access', o.mail_access"
AFTER = "'calendar_access', o.calendar_access, 'mail_access', o.mail_access"


def _replace_check(table: str, name: str, condition: str) -> None:
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({condition})")


def _checks(purposes: str, sources: str, reasons: str, counted: str) -> None:
    _replace_check(
        "drive_authorization_requests",
        "ck_drive_authorization_requests_purpose",
        f"purpose IN ({purposes})",
    )
    _replace_check("workflow_runs", "ck_workflow_runs_source", f"source IN ({sources})")
    _replace_check(
        "workflow_runs",
        "ck_workflow_runs_ended_reason",
        "ended_reason IS NULL OR (status NOT IN ('running', 'waiting') "
        f"AND ended_reason IN ({reasons}))",
    )
    _replace_check(
        "workflow_runs",
        "ck_workflow_runs_emails",
        f"({counted} OR (emails_found IS NULL AND emails_kept IS NULL)) "
        "AND (emails_found IS NULL OR emails_found >= 0) "
        "AND (emails_kept IS NULL OR (emails_found IS NOT NULL "
        "AND emails_kept BETWEEN 0 AND emails_found))",
    )


def _sheet(old: str, new: str) -> None:
    """The function of 0027, with `new` in the place of `old`, still owned by `forge_support`."""
    op.execute("GRANT CREATE ON SCHEMA public TO forge_support")
    op.execute("SET ROLE forge_support")
    op.execute(f"""
        DO $do$
        DECLARE v_before text := pg_get_functiondef('{SHEET}'::regprocedure);
        BEGIN
            IF strpos(v_before, $${old}$$) = 0 THEN
                RAISE EXCEPTION 'the support sheet is not the one that was expected';
            END IF;
            EXECUTE replace(v_before, $${old}$$, $${new}$$);
        END $do$""")
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_support")


def upgrade() -> None:
    op.execute(CONNECTIONS)
    op.execute("ALTER TABLE calendar_connections ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE calendar_connections FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY app_personal_isolation ON calendar_connections TO forge_app "
        f"USING ({PERSONAL}) WITH CHECK ({PERSONAL})"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON calendar_connections TO forge_app")
    op.execute(
        "ALTER TABLE organizations ADD COLUMN calendar_access text NOT NULL DEFAULT 'off', "
        "ADD CONSTRAINT ck_organizations_calendar_access "
        "CHECK (calendar_access IN ('off', 'standard', 'confidential'))"
    )
    op.execute("GRANT UPDATE (calendar_access) ON organizations TO forge_app")
    op.execute("GRANT SELECT (calendar_access) ON organizations TO forge_support")
    _sheet(BEFORE, AFTER)
    _checks(
        f"{PURPOSES_0019}, 'calendar'", f"{SOURCES_0019}, 'calendar'", REASONS, "source <> 'bases'"
    )


def downgrade() -> None:
    # forge_owner owns the tables and has no policy on them: under FORCE it would delete no row.
    for table, condition in (
        ("workflow_runs", "source = 'calendar'"),
        ("drive_authorization_requests", "purpose = 'calendar'"),
    ):
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"DELETE FROM {table} WHERE {condition}")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    _checks(PURPOSES_0019, SOURCES_0019, REASONS_0019, "source = 'mail'")
    _sheet(AFTER, BEFORE)
    op.execute("ALTER TABLE organizations DROP COLUMN calendar_access")
    op.execute("DROP TABLE calendar_connections")
