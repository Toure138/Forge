"""Regular tasks: an approved plan, done again at fixed dates (spec 063, ADR-0048).

Revision ID: 0052
Revises: 0051

- `regular_tasks`: the request, its frozen plan, what was agreed to (a digest and a maximum cost),
  the rhythm and the next date. RLS « organization AND owner »: no administrator reaches it. It goes
  with the membership, and outlives its conversation: that one is found again, or made again.
- `missions.regular_task_id`: the Missions that it made; they stay when it goes.
- `app_claim_regular_task`: SECURITY DEFINER, owned by forge_expiry, for the API: its loop serves
  every organization. It takes the one that is the latest, for ten minutes, and tells identifiers
  only; everything else is then read under the RLS of its person.

Downgrade: the tasks go, their Missions stay.
"""

from alembic import op

revision: str = "0052"
down_revision: str | None = "0051"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

OWN = "organization_id = app_current_org() AND user_id = app_current_user()"
CHANGED = (
    "conversation_id, cadence, weekday, month_day, at_minute, timezone, status, reason, "
    "next_at, last_at, claimed_until"
)
SIGNATURE = "app_claim_regular_task(timestamptz)"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE regular_tasks (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            user_id uuid NOT NULL,
            first_mission_id uuid NOT NULL,
            conversation_id uuid,
            request text NOT NULL,
            plan jsonb NOT NULL,
            model_id text NOT NULL,
            automatic boolean NOT NULL,
            terms text NOT NULL,
            max_cost_micros bigint NOT NULL,
            cadence text NOT NULL,
            weekday smallint,
            month_day smallint,
            at_minute smallint NOT NULL,
            timezone text NOT NULL,
            status text NOT NULL,
            reason text,
            next_at timestamptz NOT NULL,
            last_at timestamptz,
            claimed_until timestamptz,
            created_at timestamptz NOT NULL,
            CONSTRAINT pk_regular_tasks PRIMARY KEY (id),
            CONSTRAINT uq_regular_tasks_organization_id_id UNIQUE (organization_id, id),
            CONSTRAINT uq_regular_tasks_organization_id_first_mission_id
                UNIQUE (organization_id, first_mission_id),
            CONSTRAINT fk_regular_tasks_organization_id_memberships
                FOREIGN KEY (organization_id, user_id)
                REFERENCES memberships (organization_id, user_id) ON DELETE CASCADE,
            CONSTRAINT ck_regular_tasks_request CHECK (char_length(request) BETWEEN 1 AND 8000),
            CONSTRAINT ck_regular_tasks_plan CHECK (
                jsonb_typeof(plan) = 'object' AND pg_column_size(plan) <= 100000),
            CONSTRAINT ck_regular_tasks_terms CHECK (terms ~ '^[0-9a-f]{64}$'),
            CONSTRAINT ck_regular_tasks_max_cost_micros CHECK (max_cost_micros >= 0),
            CONSTRAINT ck_regular_tasks_rhythm CHECK (
                cadence IN ('daily', 'weekdays', 'weekly', 'monthly')
                AND (weekday IS NOT NULL) = (cadence = 'weekly')
                AND (weekday IS NULL OR weekday BETWEEN 0 AND 6)
                AND (month_day IS NOT NULL) = (cadence = 'monthly')
                AND (month_day IS NULL OR month_day BETWEEN 1 AND 31)
                AND at_minute BETWEEN 0 AND 1439
                AND char_length(timezone) BETWEEN 1 AND 64),
            CONSTRAINT ck_regular_tasks_status CHECK (
                status IN ('active', 'paused')
                AND (reason IS NOT NULL) = (status = 'paused')
                AND (reason IS NULL OR reason IN (
                    'person', 'unread', 'bases', 'rights', 'model', 'changed')))
        )
    """)
    op.execute(
        "CREATE INDEX ix_regular_tasks_next_at ON regular_tasks (next_at) WHERE status = 'active'"
    )
    op.execute(
        "CREATE INDEX ix_regular_tasks_organization_id_user_id "
        "ON regular_tasks (organization_id, user_id)"
    )
    op.execute("ALTER TABLE regular_tasks ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE regular_tasks FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY app_owner_isolation ON regular_tasks TO forge_app USING ({OWN}) "
        f"WITH CHECK ({OWN})"
    )
    op.execute(f"GRANT SELECT, INSERT, DELETE, UPDATE ({CHANGED}) ON regular_tasks TO forge_app")

    op.execute("""
        ALTER TABLE missions
            ADD COLUMN regular_task_id uuid,
            ADD CONSTRAINT fk_missions_regular_task
                FOREIGN KEY (organization_id, regular_task_id)
                REFERENCES regular_tasks (organization_id, id) ON DELETE SET NULL (regular_task_id)
    """)
    op.execute(
        "CREATE INDEX ix_missions_regular_task ON missions (organization_id, regular_task_id) "
        "WHERE regular_task_id IS NOT NULL"
    )

    op.execute(
        "CREATE POLICY regular_claim ON regular_tasks TO forge_expiry "
        "USING (true) WITH CHECK (true)"
    )
    op.execute(
        "GRANT SELECT (id, organization_id, user_id, status, next_at, claimed_until), "
        "UPDATE (claimed_until) ON regular_tasks TO forge_expiry"
    )
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    op.execute("""
        CREATE FUNCTION app_claim_regular_task(p_now timestamptz)
        RETURNS TABLE (organization_id uuid, user_id uuid, task_id uuid)
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            UPDATE public.regular_tasks AS t
               SET claimed_until = p_now + interval '10 minutes'
             WHERE t.id = (
                SELECT d.id FROM public.regular_tasks AS d
                 WHERE d.status = 'active' AND d.next_at <= p_now
                   AND (d.claimed_until IS NULL OR d.claimed_until <= p_now)
                 ORDER BY d.next_at, d.id
                 LIMIT 1
                   FOR UPDATE SKIP LOCKED)
            RETURNING t.organization_id, t.user_id, t.id
        $$
    """)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO forge_app")
    op.execute(f"ALTER FUNCTION {SIGNATURE} OWNER TO forge_expiry")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")


def downgrade() -> None:
    op.execute("SET ROLE forge_expiry")  # only the owner of a function drops it
    op.execute(f"DROP FUNCTION {SIGNATURE}")
    op.execute("RESET ROLE")
    op.execute("ALTER TABLE missions DROP COLUMN regular_task_id")
    op.execute("DROP TABLE regular_tasks")
