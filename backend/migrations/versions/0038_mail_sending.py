"""Sending emails from one's own Gmail, after agreement (spec 041, plan P1, P2, P7 and P11;
ADR-0034).

Revision ID: 0038
Revises: 0037

- `drive_authorization_requests.purpose` also accepts `send`.
- `gmail_send_connections`: the authorization to send, a copy of `calendar_connections` (0036):
  personal, RLS forced, only for forge_app. Removing one leaves the others.
- `organizations.mail_sending`: `off` by default, with its domain and three limits that can only go
  down. The support sheet of 0027 shows the setting, neither the domain nor the limits.
- `email_batches`: the emails that a Mission prepared, one batch per Mission. The content is
  encrypted by the application, and gone as soon as the batch is over (a constraint). RLS forced,
  « organization AND owner »; no DELETE: it goes with its Mission.
- `email_sendings`: one line per email, for the limits of the day and the doubles of seven days: who
  and when, and a keyed digest. No address. The count of an organization is read by anyone in it;
  each person writes only hers. It outlives the discussion, not the organization.
- `app_expire_email_batch`: SECURITY DEFINER, owned by forge_expiry, for the worker only. It ends a
  batch that nobody confirmed or that nobody follows any more, without being able to read it.

Downgrade: the batches, the lines and the authorizations go.
"""

from alembic import op

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

PERSONAL = "user_id = app_current_user()"
ORGANIZATION = "organization_id = app_current_org()"
OWNER = f"{ORGANIZATION} AND {PERSONAL}"
PURPOSES_0036 = "'read', 'export', 'mail', 'calendar'"

CONNECTIONS = """
    CREATE TABLE gmail_send_connections (
        user_id uuid NOT NULL,
        connection_id uuid NOT NULL,
        google_sub text NOT NULL,
        google_email text NOT NULL,
        refresh_token_ciphertext bytea NOT NULL,
        status text NOT NULL,
        granted_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL,
        CONSTRAINT pk_gmail_send_connections PRIMARY KEY (user_id),
        CONSTRAINT uq_gmail_send_connections_connection_id UNIQUE (connection_id),
        CONSTRAINT fk_gmail_send_connections_user_id_users
            FOREIGN KEY (user_id) REFERENCES users (id),
        CONSTRAINT ck_gmail_send_connections_status
            CHECK (status IN ('connected', 'reconnect_required'))
    )
"""

SETTING = """
    ALTER TABLE organizations
        ADD COLUMN mail_sending text NOT NULL DEFAULT 'off',
        ADD COLUMN mail_sending_domain text,
        ADD COLUMN mail_batch_limit integer NOT NULL DEFAULT 30,
        ADD COLUMN mail_person_limit integer NOT NULL DEFAULT 50,
        ADD COLUMN mail_organization_limit integer NOT NULL DEFAULT 200,
        ADD CONSTRAINT ck_organizations_mail_sending CHECK (
            mail_sending IN ('off', 'domain', 'any')
            AND (mail_sending <> 'domain' OR mail_sending_domain IS NOT NULL)
            AND (mail_sending_domain IS NULL OR (
                char_length(mail_sending_domain) BETWEEN 3 AND 253
                AND mail_sending_domain !~ '[^a-z0-9.-]'
            ))
        ),
        ADD CONSTRAINT ck_organizations_mail_limits CHECK (
            mail_batch_limit BETWEEN 1 AND 30
            AND mail_person_limit BETWEEN 1 AND 50
            AND mail_organization_limit BETWEEN 1 AND 200
        )
"""
SETTING_COLUMNS = (
    "mail_sending, mail_sending_domain, mail_batch_limit, mail_person_limit, "
    "mail_organization_limit"
)

BATCHES = """
    CREATE TABLE email_batches (
        id uuid NOT NULL,
        organization_id uuid NOT NULL,
        user_id uuid NOT NULL,
        mission_id uuid NOT NULL,
        status text NOT NULL,
        reason text,
        version integer NOT NULL,
        content bytea,
        states text[] NOT NULL,
        set_aside integer NOT NULL,
        copy_to_me boolean NOT NULL,
        current integer,
        claimed_at timestamptz,
        stop_requested boolean NOT NULL,
        created_at timestamptz NOT NULL,
        expires_at timestamptz NOT NULL,
        confirmed_at timestamptz,
        active_at timestamptz NOT NULL,
        ended_at timestamptz,
        CONSTRAINT pk_email_batches PRIMARY KEY (id),
        CONSTRAINT uq_email_batches_mission_id UNIQUE (mission_id),
        CONSTRAINT fk_email_batches_organization_id_missions
            FOREIGN KEY (organization_id, mission_id)
            REFERENCES missions (organization_id, id) ON DELETE CASCADE,
        CONSTRAINT ck_email_batches_status
            CHECK (status IN ('draft', 'sending', 'finished', 'stopped', 'expired')),
        CONSTRAINT ck_email_batches_reason CHECK (
            (reason IS NOT NULL) = (status = 'stopped')
            AND (reason IS NULL OR reason IN (
                'person', 'uncertain', 'day_limit', 'google_limit', 'not_authorized', 'disabled',
                'access_lost', 'unreachable', 'abandoned'
            ))
        ),
        CONSTRAINT ck_email_batches_content CHECK (
            (content IS NOT NULL) = (status IN ('draft', 'sending'))
            AND (content IS NULL OR octet_length(content) <= 1000000)
        ),
        CONSTRAINT ck_email_batches_states CHECK (
            cardinality(states) BETWEEN 1 AND 30
            AND array_position(states, NULL) IS NULL
            AND states <@ ARRAY[
                'ready', 'removed', 'sending', 'sent', 'refused', 'uncertain', 'not_sent'
            ]::text[]
        ),
        CONSTRAINT ck_email_batches_counters CHECK (version >= 1 AND set_aside >= 0),
        CONSTRAINT ck_email_batches_current CHECK (
            (current IS NULL) = (claimed_at IS NULL)
            AND (current IS NULL
                 OR (status = 'sending' AND current BETWEEN 1 AND cardinality(states)))
        ),
        CONSTRAINT ck_email_batches_times CHECK (
            (ended_at IS NOT NULL) = (status IN ('finished', 'stopped', 'expired'))
            AND (confirmed_at IS NOT NULL) = (status IN ('sending', 'finished', 'stopped'))
        )
    )
"""
STATE_COLUMNS = (
    "status, reason, version, content, states, copy_to_me, current, claimed_at, stop_requested, "
    "confirmed_at, active_at, ended_at"
)

SENDINGS = """
    CREATE TABLE email_sendings (
        id uuid NOT NULL,
        organization_id uuid NOT NULL,
        user_id uuid NOT NULL,
        sent_at timestamptz NOT NULL,
        digest bytea NOT NULL,
        CONSTRAINT pk_email_sendings PRIMARY KEY (id),
        CONSTRAINT fk_email_sendings_organization_id_organizations
            FOREIGN KEY (organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
        CONSTRAINT ck_email_sendings_digest CHECK (octet_length(digest) = 32)
    )
"""

EXPIRY_GRANTS = {
    "email_batches": (
        "SELECT (id, organization_id, user_id, status, states, set_aside, expires_at, active_at), "
        "UPDATE (status, reason, content, states, current, claimed_at, ended_at)"
    ),
    "email_sendings": "SELECT (sent_at), DELETE",
}

# One batch at a time, with its entry in the journal of its organization, like
# `app_expire_workflow_run`: `p_skip` passes over those that just failed.
EXPIRE_SIGNATURE = "app_expire_email_batch(timestamptz, integer)"
EXPIRE_FUNCTION = """
    CREATE FUNCTION app_expire_email_batch(p_now timestamptz, p_skip integer)
    RETURNS TABLE (organization_id uuid, user_id uuid, batch_id uuid, status text, reason text,
                   states text[], set_aside integer)
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
    DECLARE
        v_batch record;
        v_status text;
        v_reason text;
        v_states text[];
    BEGIN
        DELETE FROM public.email_sendings AS s WHERE s.sent_at < p_now - interval '7 days';
        SELECT b.id, b.organization_id, b.user_id, b.status, b.states, b.set_aside INTO v_batch
          FROM public.email_batches AS b
         WHERE (b.status = 'draft' AND b.expires_at <= p_now)
            OR (b.status = 'sending' AND b.active_at <= p_now - interval '10 minutes')
         ORDER BY b.active_at, b.id
        OFFSET p_skip LIMIT 1
           FOR UPDATE SKIP LOCKED;
        IF NOT FOUND THEN
            RETURN;
        END IF;
        IF v_batch.status = 'draft' THEN
            v_status := 'expired';
        ELSE
            v_status := 'stopped';
            v_reason := 'abandoned';
        END IF;
        -- Nobody knows what became of the email that was leaving.
        v_states := array_replace(array_replace(v_batch.states, 'sending', 'uncertain'),
                                  'ready', 'not_sent');
        UPDATE public.email_batches AS b
           SET status = v_status, reason = v_reason, content = NULL, states = v_states,
               current = NULL, claimed_at = NULL, ended_at = p_now
         WHERE b.id = v_batch.id;
        RETURN QUERY SELECT v_batch.organization_id, v_batch.user_id, v_batch.id, v_status,
                            v_reason, v_states, v_batch.set_aside;
    END
    $$
"""

SHEET = "public.app_read_support_sheet(uuid, text, timestamptz)"
BEFORE = "'calendar_access', o.calendar_access"
AFTER = "'mail_sending', o.mail_sending, 'calendar_access', o.calendar_access"


def _purposes(purposes: str) -> None:
    op.execute(
        "ALTER TABLE drive_authorization_requests "
        "DROP CONSTRAINT ck_drive_authorization_requests_purpose, "
        "ADD CONSTRAINT ck_drive_authorization_requests_purpose "
        f"CHECK (purpose IN ({purposes}))"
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
    for table, definition in (
        ("gmail_send_connections", CONNECTIONS),
        ("email_batches", BATCHES),
        ("email_sendings", SENDINGS),
    ):
        op.execute(definition)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY app_personal_isolation ON gmail_send_connections TO forge_app "
        f"USING ({PERSONAL}) WITH CHECK ({PERSONAL})"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON gmail_send_connections TO forge_app")
    op.execute(
        "CREATE POLICY app_owner_isolation ON email_batches TO forge_app "
        f"USING ({OWNER}) WITH CHECK ({OWNER})"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE ({STATE_COLUMNS}) ON email_batches TO forge_app")
    # What the worker looks for every five minutes, across organizations.
    op.execute(
        "CREATE INDEX ix_email_batches_active_at ON email_batches (active_at) "
        "WHERE status IN ('draft', 'sending')"
    )
    op.execute(
        "CREATE POLICY app_organization_read ON email_sendings FOR SELECT TO forge_app "
        f"USING ({ORGANIZATION})"
    )
    op.execute(
        "CREATE POLICY app_owner_insert ON email_sendings FOR INSERT TO forge_app "
        f"WITH CHECK ({OWNER})"
    )
    op.execute(
        f"CREATE POLICY app_owner_delete ON email_sendings FOR DELETE TO forge_app USING ({OWNER})"
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON email_sendings TO forge_app")
    op.execute(
        "CREATE INDEX ix_email_sendings_organization_id_sent_at "
        "ON email_sendings (organization_id, sent_at)"
    )
    op.execute("CREATE INDEX ix_email_sendings_sent_at ON email_sendings (sent_at)")

    for table, grants in EXPIRY_GRANTS.items():
        op.execute(
            f"CREATE POLICY expiry_all_organizations ON {table} TO forge_expiry "
            "USING (true) WITH CHECK (true)"
        )
        op.execute(f"GRANT {grants} ON {table} TO forge_expiry")
    # As in 0013: CREATE for the hand-over only, and the ACL while forge_owner still owns it.
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    op.execute(EXPIRE_FUNCTION)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {EXPIRE_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {EXPIRE_SIGNATURE} TO forge_worker")
    op.execute(f"ALTER FUNCTION {EXPIRE_SIGNATURE} OWNER TO forge_expiry")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")

    op.execute(SETTING)
    op.execute(f"GRANT UPDATE ({SETTING_COLUMNS}) ON organizations TO forge_app")
    op.execute("GRANT SELECT (mail_sending) ON organizations TO forge_support")
    _sheet(BEFORE, AFTER)
    _purposes(f"{PURPOSES_0036}, 'send'")


def downgrade() -> None:
    # forge_owner owns the table and has no policy on it: under FORCE it would delete no row.
    op.execute("ALTER TABLE drive_authorization_requests NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM drive_authorization_requests WHERE purpose = 'send'")
    op.execute("ALTER TABLE drive_authorization_requests FORCE ROW LEVEL SECURITY")
    _purposes(PURPOSES_0036)
    _sheet(AFTER, BEFORE)
    for column in SETTING_COLUMNS.split(", "):
        op.execute(f"ALTER TABLE organizations DROP COLUMN {column}")
    op.execute("SET ROLE forge_expiry")  # only the owner of a function drops it
    op.execute(f"DROP FUNCTION {EXPIRE_SIGNATURE}")
    op.execute("RESET ROLE")
    for table in ("email_sendings", "email_batches", "gmail_send_connections"):
        op.execute(f"DROP TABLE {table}")
