"""A run that cannot be ended does not hold the others back (spec 018, FR-18, FR-19; T018).

Revision ID: 0014
Revises: 0013

`app_expire_workflow_run(p_now)` always took the overdue run with the oldest time limit. The worker
cannot read the runs: one that fails each time (a damaged account, for example) was taken again at
each call, and every more recent one waited behind it, with its text and its budget.

`app_expire_workflow_run(p_now, p_skip)` replaces it: the first `p_skip` overdue runs that nobody
holds are passed over, those that just failed in the same pass of the worker. Below 0 or null: none.
They stay locked, unchanged, until the transaction ends. Everything else is that of 0013: body,
rights (EXECUTE for forge_worker only), owner (forge_expiry), frozen `search_path`. No row changes,
in either direction; the downgrade brings the function of 0013 back.
"""

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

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


def _expire_function(parameters: str, offset: str) -> str:
    """The text of the function, that of 0013 but for its parameters and what it passes over."""
    return f"""
    CREATE FUNCTION app_expire_workflow_run({parameters})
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
         LIMIT 1{offset}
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


SIGNATURE_0013 = "app_expire_workflow_run(timestamptz)"
FUNCTION_0013 = _expire_function("p_now timestamptz", "")
SIGNATURE = "app_expire_workflow_run(timestamptz, integer)"
# `greatest` ignores a null.
FUNCTION = _expire_function(
    "p_now timestamptz, p_skip integer", "\n        OFFSET greatest(p_skip, 0)"
)


def _replace(old_signature: str, new_signature: str, definition: str) -> None:
    op.execute("SET ROLE forge_expiry")  # only the owner of a function drops it
    op.execute(f"DROP FUNCTION {old_signature}")
    op.execute("RESET ROLE")
    # As in 0013: CREATE on the schema for the hand-over only; ACL first, while forge_owner still
    # owns the function (after the hand-over its REVOKE would be a silent no-op).
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    op.execute(definition)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {new_signature} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {new_signature} TO forge_worker")
    op.execute(f"ALTER FUNCTION {new_signature} OWNER TO forge_expiry")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")


def upgrade() -> None:
    _replace(SIGNATURE_0013, SIGNATURE, FUNCTION)


def downgrade() -> None:
    _replace(SIGNATURE, SIGNATURE_0013, FUNCTION_0013)
