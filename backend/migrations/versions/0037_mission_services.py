"""The mail, the calendar, the external tools and Google Docs in a Mission (spec 044, plan P11 and
P12; ADR-0033).

Revision ID: 0037
Revises: 0036

- `missions.outside`: with a result, the emails and the events that it cites, as encrypted
  references, and the extracts of the answers of an external tool that it cites.
- `result_exports` also counts what a Mission sends to Google: `mission_id`, or `run_id`, exactly
  one of them. It goes with its Mission.

The rights of the other roles do not change: they have none on these columns.

Downgrade: the sendings of the Missions go, with the column.
"""

from alembic import op

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE missions
            ADD COLUMN outside jsonb,
            ADD CONSTRAINT ck_missions_outside CHECK (
                outside IS NULL
                OR (jsonb_typeof(outside) = 'object' AND pg_column_size(outside) <= 200000)
            ),
            ADD CONSTRAINT uq_missions_organization_id_id UNIQUE (organization_id, id)
    """)
    op.execute("GRANT UPDATE (outside) ON missions TO forge_app")
    op.execute("""
        ALTER TABLE result_exports
            ALTER COLUMN run_id DROP NOT NULL,
            ADD COLUMN mission_id uuid,
            ADD CONSTRAINT fk_result_exports_organization_id_missions
                FOREIGN KEY (organization_id, mission_id)
                REFERENCES missions (organization_id, id) ON DELETE CASCADE,
            ADD CONSTRAINT ck_result_exports_origin
                CHECK ((run_id IS NULL) <> (mission_id IS NULL))
    """)
    op.execute(
        "CREATE INDEX ix_result_exports_organization_id_mission_id "
        "ON result_exports (organization_id, mission_id) WHERE mission_id IS NOT NULL"
    )


def downgrade() -> None:
    # forge_owner owns the table and has no policy on it: under FORCE it would delete no row.
    op.execute("ALTER TABLE result_exports NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM result_exports WHERE mission_id IS NOT NULL")
    op.execute("ALTER TABLE result_exports FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE result_exports DROP COLUMN mission_id")
    op.execute("ALTER TABLE result_exports ALTER COLUMN run_id SET NOT NULL")
    op.execute(
        "ALTER TABLE missions DROP CONSTRAINT uq_missions_organization_id_id, DROP COLUMN outside"
    )
