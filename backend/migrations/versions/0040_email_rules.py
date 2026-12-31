"""Emails that leave by a rule approved in advance (spec 045, plan P1; ADR-0035).

Revision ID: 0040
Revises: 0039

- `organizations.mail_rules`: off by default, apart from `mail_sending`.
- `email_rules`: who activated a rule, for which method, until when, and numbers. Read by the
  organization, since an administrator counts and ends them; written by its person, whom the others
  can only end (the policy). It goes with its method.
- `email_rule_contents`: the text, the calculation and the addresses of a rule, encrypted by the
  application. RLS « organization AND owner »: no administrator reaches it. Erased once the rule is
  over: at once by its person, else by the worker.
- `email_batches.rule_id`: a batch that leaves by a rule. Without a foreign key: a rule that goes
  with its method never makes an ordinary batch of it. One batch of each kind per Mission.
- `email_sendings`: `rule_id`, for the number of the day of a rule; `recipient`, a keyed digest of
  the method and of the address, kept thirty days instead of seven.
- `app_expire_email_rule`: SECURITY DEFINER, owned by forge_expiry, for the worker only.

Downgrade: the rules and their batches go.
"""

from alembic import op

revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

ORGANIZATION = "organization_id = app_current_org()"
PERSONAL = "user_id = app_current_user()"
OWNER = f"{ORGANIZATION} AND {PERSONAL}"

RULES = """
    CREATE TABLE email_rules (
        id uuid NOT NULL,
        organization_id uuid NOT NULL,
        user_id uuid NOT NULL,
        workflow_id uuid NOT NULL,
        method_revision uuid NOT NULL,
        connection_id uuid NOT NULL,
        status text NOT NULL,
        reason text,
        per_sending integer NOT NULL,
        per_day integer NOT NULL,
        every_days integer NOT NULL,
        created_at timestamptz NOT NULL,
        ends_at timestamptz NOT NULL,
        ended_at timestamptz,
        last_counts integer[] NOT NULL,
        sent_total integer NOT NULL,
        last_sent_at timestamptz,
        CONSTRAINT pk_email_rules PRIMARY KEY (id),
        CONSTRAINT uq_email_rules_organization_id_id UNIQUE (organization_id, id),
        CONSTRAINT fk_email_rules_user_id_users FOREIGN KEY (user_id) REFERENCES users (id),
        CONSTRAINT fk_email_rules_organization_id_workflows
            FOREIGN KEY (organization_id, workflow_id)
            REFERENCES workflows (organization_id, id) ON DELETE CASCADE,
        CONSTRAINT ck_email_rules_status CHECK (
            (reason IS NOT NULL) = (status <> 'active')
            AND (ended_at IS NOT NULL) = (status <> 'active')
            AND CASE status
                WHEN 'active' THEN true
                WHEN 'suspended' THEN reason IN (
                    'numbers', 'refused', 'uncertain', 'table', 'method', 'authorization')
                WHEN 'ended' THEN reason IN (
                    'person', 'administrator', 'date', 'replaced', 'left', 'guest', 'authorization')
                ELSE false END
        ),
        CONSTRAINT ck_email_rules_limits CHECK (
            per_sending BETWEEN 1 AND 30 AND per_day BETWEEN 1 AND 30
            AND every_days IN (7, 14, 30)
            AND ends_at > created_at AND ends_at <= created_at + interval '90 days'
        ),
        CONSTRAINT ck_email_rules_counters CHECK (
            sent_total >= 0 AND cardinality(last_counts) BETWEEN 1 AND 3
            AND array_position(last_counts, NULL) IS NULL AND 0 < ALL (last_counts)
        )
    )
"""
STATE_COLUMNS = "status, reason, ended_at, last_counts, sent_total, last_sent_at"

CONTENTS = """
    CREATE TABLE email_rule_contents (
        rule_id uuid NOT NULL,
        organization_id uuid NOT NULL,
        user_id uuid NOT NULL,
        content bytea NOT NULL,
        CONSTRAINT pk_email_rule_contents PRIMARY KEY (rule_id),
        CONSTRAINT fk_email_rule_contents_organization_id_email_rules
            FOREIGN KEY (organization_id, rule_id)
            REFERENCES email_rules (organization_id, id) ON DELETE CASCADE,
        CONSTRAINT ck_email_rule_contents_content CHECK (octet_length(content) <= 200000)
    )
"""

BATCH_REASONS_0038 = (
    "'person', 'uncertain', 'day_limit', 'google_limit', 'not_authorized', 'disabled', "
    "'access_lost', 'unreachable', 'abandoned'"
)

EXPIRE_SIGNATURE = "app_expire_email_rule(timestamptz, integer)"
EXPIRE_FUNCTION = """
    CREATE FUNCTION app_expire_email_rule(p_now timestamptz, p_skip integer)
    RETURNS TABLE (organization_id uuid, user_id uuid, rule_id uuid)
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
    DECLARE
        v_rule record;
    BEGIN
        -- Those that somebody else than their person ended.
        DELETE FROM public.email_rule_contents AS c
         WHERE c.rule_id IN (SELECT r.id FROM public.email_rules AS r WHERE r.status <> 'active');
        SELECT r.id, r.organization_id, r.user_id INTO v_rule
          FROM public.email_rules AS r
         WHERE r.status = 'active' AND r.ends_at <= p_now
         ORDER BY r.ends_at, r.id
        OFFSET p_skip LIMIT 1
           FOR UPDATE SKIP LOCKED;
        IF NOT FOUND THEN
            RETURN;
        END IF;
        UPDATE public.email_rules AS r
           SET status = 'ended', reason = 'date', ended_at = p_now
         WHERE r.id = v_rule.id;
        DELETE FROM public.email_rule_contents AS c WHERE c.rule_id = v_rule.id;
        RETURN QUERY SELECT v_rule.organization_id, v_rule.user_id, v_rule.id;
    END
    $$
"""
EXPIRY_GRANTS = {
    "email_rules": (
        "SELECT (id, organization_id, user_id, status, ends_at), UPDATE (status, reason, ended_at)"
    ),
    "email_rule_contents": "SELECT (rule_id), DELETE",
}

BATCHES = "public.app_expire_email_batch(timestamptz, integer)"
KEPT_0038 = "WHERE s.sent_at < p_now - interval '7 days'"
KEPT = (
    "WHERE s.sent_at < p_now - CASE WHEN s.recipient IS NULL "
    "THEN interval '7 days' ELSE interval '30 days' END"
)


def _batch_reasons(reasons: str) -> None:
    op.execute(f"""
        ALTER TABLE email_batches
            DROP CONSTRAINT ck_email_batches_reason,
            ADD CONSTRAINT ck_email_batches_reason CHECK (
                (reason IS NOT NULL) = (status = 'stopped')
                AND (reason IS NULL OR reason IN ({reasons})))
    """)


def _expiry(old: str, new: str) -> None:
    """The function of 0038, with `new` in the place of `old`, still owned by `forge_expiry`."""
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    op.execute("SET ROLE forge_expiry")
    op.execute(f"""
        DO $do$
        DECLARE v_before text := pg_get_functiondef('{BATCHES}'::regprocedure);
        BEGIN
            IF strpos(v_before, $${old}$$) = 0 THEN
                RAISE EXCEPTION 'the expiry of the batches is not the one that was expected';
            END IF;
            EXECUTE replace(v_before, $${old}$$, $${new}$$);
        END $do$""")
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")


def upgrade() -> None:
    op.execute("ALTER TABLE organizations ADD COLUMN mail_rules boolean NOT NULL DEFAULT false")
    op.execute("GRANT UPDATE (mail_rules) ON organizations TO forge_app")

    for table, definition in (("email_rules", RULES), ("email_rule_contents", CONTENTS)):
        op.execute(definition)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE UNIQUE INDEX uq_email_rules_active ON email_rules (workflow_id, user_id) "
        "WHERE status = 'active'"
    )
    op.execute(
        "CREATE INDEX ix_email_rules_organization_id_user_id "
        "ON email_rules (organization_id, user_id)"
    )
    op.execute(
        "CREATE POLICY app_organization_read ON email_rules FOR SELECT TO forge_app "
        f"USING ({ORGANIZATION})"
    )
    op.execute(
        "CREATE POLICY app_owner_insert ON email_rules FOR INSERT TO forge_app "
        f"WITH CHECK ({OWNER})"
    )
    # Its person changes it; anybody else of the organization can only end it.
    op.execute(
        "CREATE POLICY app_owner_or_end ON email_rules FOR UPDATE TO forge_app "
        f"USING ({ORGANIZATION}) WITH CHECK ({ORGANIZATION} AND ({PERSONAL} OR status = 'ended'))"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE ({STATE_COLUMNS}) ON email_rules TO forge_app")
    op.execute(
        "CREATE POLICY app_owner_isolation ON email_rule_contents TO forge_app "
        f"USING ({OWNER}) WITH CHECK ({OWNER})"
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON email_rule_contents TO forge_app")

    op.execute("ALTER TABLE email_batches ADD COLUMN rule_id uuid")
    op.execute("ALTER TABLE email_batches DROP CONSTRAINT uq_email_batches_mission_id")
    op.execute(
        "CREATE UNIQUE INDEX uq_email_batches_mission_id ON email_batches (mission_id) "
        "WHERE rule_id IS NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_email_batches_mission_id_by_rule ON email_batches (mission_id) "
        "WHERE rule_id IS NOT NULL"
    )
    _batch_reasons(f"{BATCH_REASONS_0038}, 'rule_off', 'rule_suspended'")
    op.execute("""
        ALTER TABLE email_sendings
            ADD COLUMN rule_id uuid,
            ADD COLUMN recipient bytea,
            ADD CONSTRAINT ck_email_sendings_recipient
                CHECK (recipient IS NULL OR octet_length(recipient) = 32)
    """)

    for table, grants in EXPIRY_GRANTS.items():
        op.execute(
            f"CREATE POLICY expiry_all_organizations ON {table} TO forge_expiry "
            "USING (true) WITH CHECK (true)"
        )
        op.execute(f"GRANT {grants} ON {table} TO forge_expiry")
    op.execute("GRANT SELECT (recipient) ON email_sendings TO forge_expiry")
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    op.execute(EXPIRE_FUNCTION)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {EXPIRE_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {EXPIRE_SIGNATURE} TO forge_worker")
    op.execute(f"ALTER FUNCTION {EXPIRE_SIGNATURE} OWNER TO forge_expiry")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")
    _expiry(KEPT_0038, KEPT)


def downgrade() -> None:
    _expiry(KEPT, KEPT_0038)
    op.execute("SET ROLE forge_expiry")  # only the owner of a function drops it
    op.execute(f"DROP FUNCTION {EXPIRE_SIGNATURE}")
    op.execute("RESET ROLE")
    op.execute("REVOKE SELECT (recipient) ON email_sendings FROM forge_expiry")
    op.execute("ALTER TABLE email_sendings DROP COLUMN recipient, DROP COLUMN rule_id")
    # forge_owner owns the table and has no policy on it: under FORCE it would delete no row.
    op.execute("ALTER TABLE email_batches NO FORCE ROW LEVEL SECURITY")
    op.execute(
        "DELETE FROM email_batches "
        "WHERE rule_id IS NOT NULL OR reason IN ('rule_off', 'rule_suspended')"
    )
    op.execute("ALTER TABLE email_batches FORCE ROW LEVEL SECURITY")
    _batch_reasons(BATCH_REASONS_0038)
    op.execute("DROP INDEX uq_email_batches_mission_id_by_rule")
    op.execute("DROP INDEX uq_email_batches_mission_id")
    op.execute("ALTER TABLE email_batches DROP COLUMN rule_id")
    op.execute(
        "ALTER TABLE email_batches ADD CONSTRAINT uq_email_batches_mission_id UNIQUE (mission_id)"
    )
    op.execute("DROP TABLE email_rule_contents")
    op.execute("DROP TABLE email_rules")
    op.execute("ALTER TABLE organizations DROP COLUMN mail_rules")
