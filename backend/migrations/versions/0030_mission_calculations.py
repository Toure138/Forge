"""Missions: the calculations of the result (spec 035, plan P8).

Revision ID: 0030
Revises: 0029

`calculations`: which tables, which operations and the fingerprint of each result, to calculate it
again with the rights of the moment. A recipe names columns and values that it looks for, never a
row: it is erased with the Mission, like its plan. `forge_app` may change the column, like the
others of the result; the policy and the other rights do not change.
"""

from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE missions
            ADD COLUMN calculations jsonb NOT NULL DEFAULT '[]'::jsonb,
            ADD CONSTRAINT ck_missions_calculations CHECK (
                jsonb_typeof(calculations) = 'array' AND jsonb_array_length(calculations) <= 8
                AND pg_column_size(calculations) <= 200000
            )
    """)
    op.execute("GRANT UPDATE (calculations) ON missions TO forge_app")


def downgrade() -> None:
    op.execute("ALTER TABLE missions DROP COLUMN calculations")
