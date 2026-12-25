"""The end of the runs that a crash of the server cut (spec 020, FR-12, FR-21; ADR-0016, amended).

Revision ID: 0016
Revises: 0015

Until now, a run cut by a crash ended only if its person came back; the one of a deleted workflow
went with its row, and with its entry in the journal.

- `workflow_runs.lease_expires_at` stays after a stop, until the end of the run is written: past
  this time, no stream of it is open any more. A run already stopped without its end gets the time
  given by the rule of the 018 (24 hours for each approval, 30 minutes of work and a lease).
- `workflow_runs.deleted_workflow_id`: a run whose end is still to be written when its workflow is
  deleted is DETACHED from it: `workflow_id` is null, and the CASCADE does not find it. It is
  stopped, and goes for good once its end is written. Exactly one of the two columns is set.

Three functions of forge_expiry, SECURITY DEFINER as in 0013:

- `app_expire_workflow_run(p_now, p_skip)` (forge_worker) also ends the runs whose stream is dead,
  ten minutes after their lease: « interrupted » if they were at work, still « stopped » if they
  had been. What they set aside stays counted, and is in their cost. It tells the status and the
  reason too. When nothing is left to end, it erases the detached rows whose end is written.
- `app_end_member_workflow_runs(p_user_id, p_now)` (forge_app): the run at work keeps its lease.
- `app_end_workflow_runs(p_workflow_id, p_kept, p_deleted, p_now)` (forge_app), new: ends the runs
  of a workflow, in the ACTIVE organization only, but for the people of `p_kept` (nobody is kept
  when it is deleted). The one at work is stopped: its stream, or the worker, writes its end. One
  that waits is over, its texts erased, its rest given back once. Only these are told, with what
  the journal needs. `p_deleted` also detaches those whose end is still to be written: the
  deletion of the workflow comes next, in the same transaction.

forge_expiry reads four more columns, moves a run to its deleted workflow, and may DELETE runs. It
still reads neither the steps, nor the answers, nor a waiting text, nor the sources.

Downgrade: the detached runs are erased and the stopped ones lose their lease; the functions, the
rights and the constraints of 0013 and 0014 come back as they were. What was set aside stays
counted.
"""

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

# --- Table ------------------------------------------------------------------------------------

LEASE_0013 = "(lease_expires_at IS NOT NULL) = (status = 'running')"
LEASE = (
    "(lease_expires_at IS NOT NULL) = "
    "(status = 'running' OR (status = 'stopped' AND finished_at IS NULL))"
)
WORKFLOW = (
    "num_nonnulls(workflow_id, deleted_workflow_id) = 1 "
    "AND (deleted_workflow_id IS NULL OR status = 'stopped')"
)
EXPIRY_GRANTS = (
    "SELECT (lease_expires_at, finished_at, ended_reason, deleted_workflow_id)",
    "UPDATE (workflow_id, deleted_workflow_id)",
    "DELETE",
)

# --- Functions --------------------------------------------------------------------------------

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
ENDED_RUN = """
        run_id uuid, workflow_id uuid, model_id text, blocks text[], approvals integer,
        model_calls integer, input_tokens bigint, output_tokens bigint, limits text[],
        spent_micros bigint"""
ENDED_RUN_VALUES = """v_run.id, v_run.workflow_id, v_run.model_id, v_run.blocks,
                v_run.approvals, v_run.model_calls, v_run.input_tokens, v_run.output_tokens,
                v_run.limits, v_run.spent_micros"""
RUN_COLUMNS = """w.id, w.organization_id, w.user_id, w.workflow_id, w.model_id, w.status,
                   w.reservation_id, w.spent_micros, w.blocks, w.approvals, w.model_calls,
                   w.input_tokens, w.output_tokens, w.limits"""

EXPIRE_SIGNATURE = "app_expire_workflow_run(timestamptz, integer)"
# That of 0014.
EXPIRE_FUNCTION_0014 = f"""
    CREATE FUNCTION app_expire_workflow_run(p_now timestamptz, p_skip integer)
    RETURNS TABLE (organization_id uuid, user_id uuid, {ENDED_RUN})
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
    DECLARE
        v_run record;
        v_reserved record;
    BEGIN
        SELECT {RUN_COLUMNS} INTO v_run
          FROM public.workflow_runs AS w
         WHERE w.status = 'waiting' AND w.deadline <= p_now
         ORDER BY w.deadline, w.id
         LIMIT 1
        OFFSET greatest(p_skip, 0)
           FOR UPDATE SKIP LOCKED;
        IF NOT FOUND THEN
            RETURN;
        END IF;
        UPDATE public.workflow_runs AS w
           SET status = 'expired', pending = NULL, answers = NULL, deadline = NULL,
               finished_at = p_now
         WHERE w.id = v_run.id;
        {GIVE_BACK}
        RETURN QUERY SELECT v_run.organization_id, v_run.user_id, {ENDED_RUN_VALUES};
    END
    $$
"""
EXPIRE_FUNCTION = f"""
    CREATE FUNCTION app_expire_workflow_run(p_now timestamptz, p_skip integer)
    RETURNS TABLE (organization_id uuid, user_id uuid, status text, ended_reason text, {ENDED_RUN})
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
    DECLARE
        -- A stream renews its lease before each call: past it, a slow server has this much more.
        c_margin CONSTANT interval := interval '10 minutes';
        v_run record;
        v_reserved record;
        v_status text;
    BEGIN
        SELECT {RUN_COLUMNS}, w.ended_reason, w.deleted_workflow_id INTO v_run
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
                {ENDED_RUN_VALUES};
    END
    $$
"""

END_MEMBER_LEASE_0013 = "answers = NULL, deadline = NULL, lease_expires_at = NULL,"
END_MEMBER_LEASE = "answers = NULL, deadline = NULL,"


def _end_member_function(cleared: str) -> str:
    """That of 0013, but for what it clears."""
    return f"""
    CREATE OR REPLACE FUNCTION app_end_member_workflow_runs(p_user_id uuid, p_now timestamptz)
    RETURNS TABLE (previous_status text, {ENDED_RUN})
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
            SELECT {RUN_COLUMNS}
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
                   {cleared}
                   finished_at = CASE WHEN v_run.status = 'waiting' THEN p_now END
             WHERE w.id = v_run.id;
            IF v_run.status = 'waiting' THEN
            {GIVE_BACK}
            END IF;
            RETURN QUERY SELECT v_run.status, {ENDED_RUN_VALUES};
        END LOOP;
    END
    $$
"""


END_WORKFLOW_SIGNATURE = "app_end_workflow_runs(uuid, uuid[], boolean, timestamptz)"
END_WORKFLOW_FUNCTION = f"""
    CREATE FUNCTION app_end_workflow_runs(
        p_workflow_id uuid, p_kept uuid[], p_deleted boolean, p_now timestamptz
    )
    RETURNS TABLE (user_id uuid, {ENDED_RUN})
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
            SELECT {RUN_COLUMNS}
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
                RETURN QUERY SELECT v_run.user_id, {ENDED_RUN_VALUES};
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


def _as_owner(*statements: str) -> None:
    """Only the owner of a function drops or replaces it."""
    op.execute("SET ROLE forge_expiry")
    for statement in statements:
        op.execute(statement)
    op.execute("RESET ROLE")


def _hand_over(signature: str, definition: str, role: str) -> None:
    # ACL first, while forge_owner still owns the function: after the hand-over its REVOKE would be
    # a silent no-op.
    op.execute(definition)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {role}")
    op.execute(f"ALTER FUNCTION {signature} OWNER TO forge_expiry")


def _set_check(name: str, condition: str) -> None:
    op.execute(f"ALTER TABLE workflow_runs ADD CONSTRAINT {name} CHECK ({condition})")


def upgrade() -> None:
    op.execute("ALTER TABLE workflow_runs ALTER COLUMN workflow_id DROP NOT NULL")
    op.execute("ALTER TABLE workflow_runs ADD COLUMN deleted_workflow_id uuid")
    op.execute("ALTER TABLE workflow_runs DROP CONSTRAINT ck_workflow_runs_lease")
    # forge_owner owns the table and has no policy on it: under FORCE it would update no row.
    op.execute("ALTER TABLE workflow_runs NO FORCE ROW LEVEL SECURITY")
    op.execute(
        "UPDATE workflow_runs SET lease_expires_at = created_at"
        " + approvals * interval '24 hours' + interval '36 minutes'"
        " WHERE status = 'stopped' AND finished_at IS NULL"
    )
    op.execute("ALTER TABLE workflow_runs FORCE ROW LEVEL SECURITY")
    _set_check("ck_workflow_runs_lease", LEASE)
    _set_check("ck_workflow_runs_workflow", WORKFLOW)
    # What the worker looks for every five minutes, across organizations.
    op.execute(
        "CREATE INDEX ix_workflow_runs_lease_expires_at ON workflow_runs (lease_expires_at) "
        "WHERE lease_expires_at IS NOT NULL"
    )
    op.execute(f"GRANT {', '.join(EXPIRY_GRANTS)} ON workflow_runs TO forge_expiry")

    # CREATE on the schema for the time of the hand-over only.
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    _as_owner(f"DROP FUNCTION {EXPIRE_SIGNATURE}", _end_member_function(END_MEMBER_LEASE))
    _hand_over(EXPIRE_SIGNATURE, EXPIRE_FUNCTION, "forge_worker")
    _hand_over(END_WORKFLOW_SIGNATURE, END_WORKFLOW_FUNCTION, "forge_app")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")


def downgrade() -> None:
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    _as_owner(
        f"DROP FUNCTION {END_WORKFLOW_SIGNATURE}",
        f"DROP FUNCTION {EXPIRE_SIGNATURE}",
        _end_member_function(END_MEMBER_LEASE_0013),
    )
    _hand_over(EXPIRE_SIGNATURE, EXPIRE_FUNCTION_0014, "forge_worker")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")

    op.execute("DROP INDEX ix_workflow_runs_lease_expires_at")
    op.execute("ALTER TABLE workflow_runs DROP CONSTRAINT ck_workflow_runs_workflow")
    op.execute("ALTER TABLE workflow_runs DROP CONSTRAINT ck_workflow_runs_lease")
    op.execute("ALTER TABLE workflow_runs NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM workflow_runs WHERE workflow_id IS NULL")
    op.execute("UPDATE workflow_runs SET lease_expires_at = NULL WHERE status = 'stopped'")
    op.execute("ALTER TABLE workflow_runs FORCE ROW LEVEL SECURITY")
    _set_check("ck_workflow_runs_lease", LEASE_0013)
    # Those on the columns of 0013 stay; the grants on the new column go with it.
    op.execute("REVOKE DELETE ON workflow_runs FROM forge_expiry")
    op.execute(
        "REVOKE SELECT (lease_expires_at, finished_at, ended_reason), UPDATE (workflow_id) "
        "ON workflow_runs FROM forge_expiry"
    )
    op.execute("ALTER TABLE workflow_runs DROP COLUMN deleted_workflow_id")
    op.execute("ALTER TABLE workflow_runs ALTER COLUMN workflow_id SET NOT NULL")
