"""Claim one mounted Drive folder at a time, whatever the plan (fix, spec 006).

0006 chose the mount in a subquery of the UPDATE's join. PostgreSQL may scan such a subquery again
for each row of the join: `SKIP LOCKED` then skips the mount that the statement has just updated
and takes another one. `app_claim_drive_mount` gave several leases, and the worker failed. The
choice is now in a MATERIALIZED query, run once. Same signature, owner and rights.

Revision ID: 0015
Revises: 0014
"""

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

CHOICE = """SELECT f.id,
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
                 LIMIT 1"""


def _replace(choice: str, source: str) -> None:
    # Only the owner of a function replaces it, and needs CREATE on the schema for that. Replaced
    # and not dropped: its owner and its rights stay.
    op.execute("GRANT CREATE ON SCHEMA public TO forge_dispatcher")
    op.execute("SET ROLE forge_dispatcher")
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION public.app_claim_drive_mount(
            p_now timestamptz, p_lease_seconds integer
        )
        RETURNS TABLE (mount_id uuid, organization_id uuid, lease_token uuid, purpose text)
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            {choice}
            UPDATE public.drive_mounts AS m
               SET sync_lease_token = gen_random_uuid(),
                   sync_lease_expires_at = p_now + make_interval(secs => p_lease_seconds)
              FROM {source} AS due
             WHERE m.id = due.id
            RETURNING m.id, m.organization_id, m.sync_lease_token, due.purpose
        $$
        """
    )
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_dispatcher")


def upgrade() -> None:
    _replace(f"WITH chosen AS MATERIALIZED ({CHOICE})", "chosen")


def downgrade() -> None:
    _replace("", f"({CHOICE})")
