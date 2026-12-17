"""The roles of the holders of Drive mounts, read by the worker (spec 006).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-17

Explicit SQL only (ADR-0003, ADR-0005). Before every use of a holder's Drive connection, the
worker checks that the holder may still write to the base of the mount (FR-17, plan « Une
synchronisation », step 1): it must read their role in the organization and in the base. This
revision gives `forge_worker` that reading and nothing more (plan « RLS et droits », decision of
2026-12-17):

- columns: the identifiers and the role only (never the dates, nor who was added by an admin);
- rows: in the organization of the context, the people who hold a mount of that organization
  (`memberships`), and only on the base of a mount they hold (`knowledge_base_members`);
- FOR SELECT policies and SELECT grants: the worker writes neither table.

The subqueries on `drive_mounts` are under the worker's own policy on that table (0006).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

POLICY = "worker_holder_roles"
# {table: (columns the worker reads, condition on the mounts `m` of the organization)}
HOLDER_ROLES = {
    "memberships": ("organization_id, user_id, role", "m.holder_user_id = memberships.user_id"),
    "knowledge_base_members": (
        "organization_id, knowledge_base_id, user_id, role",
        "m.holder_user_id = knowledge_base_members.user_id "
        "AND m.knowledge_base_id = knowledge_base_members.knowledge_base_id",
    ),
}


def upgrade() -> None:
    for table, (columns, holds) in HOLDER_ROLES.items():
        op.execute(
            f"CREATE POLICY {POLICY} ON {table} FOR SELECT TO forge_worker USING ("
            "organization_id = public.app_current_org() "
            "AND EXISTS (SELECT 1 FROM public.drive_mounts m "
            f"WHERE m.organization_id = public.app_current_org() AND {holds}))"
        )
        op.execute(f"GRANT SELECT ({columns}) ON {table} TO forge_worker")


def downgrade() -> None:
    for table, (columns, _) in reversed(HOLDER_ROLES.items()):
        op.execute(f"REVOKE SELECT ({columns}) ON {table} FROM forge_worker")
        op.execute(f"DROP POLICY {POLICY} ON {table}")
