"""A Mission that worked, kept as a method (spec 039, plan P1, P2 and P6).

Revision ID: 0034
Revises: 0033

- `workflows.method`: a frozen plan and its variables, instead of `steps`, which is then empty.
  Everything else of a workflow stays as it is: its policies, its shares, its bases.
- `missions.executed`: the plan that really gave a complete result, when it is not the one that was
  approved. Of its person alone, like the rest of the row, and gone with the conversation.
- `missions.method_id` and `from_method`: the method that a Mission comes from, and whether it was
  received from someone. Never changed; without its method any more once that one is deleted.
"""

from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

STEPS = (
    "CASE WHEN jsonb_typeof(steps) = 'array' "
    "THEN jsonb_array_length(steps) BETWEEN 2 AND 6 ELSE false END"
)
STEPS_OR_METHOD = (
    f"CASE WHEN method IS NULL THEN {STEPS} "
    "ELSE steps = '[]'::jsonb AND jsonb_typeof(method) = 'object' "
    "AND pg_column_size(method) <= 100000 END"
)


def upgrade() -> None:
    op.execute(f"""
        ALTER TABLE workflows
            ADD COLUMN method jsonb,
            DROP CONSTRAINT ck_workflows_steps,
            ADD CONSTRAINT ck_workflows_steps CHECK ({STEPS_OR_METHOD})
    """)
    op.execute("GRANT UPDATE (method) ON workflows TO forge_app")
    op.execute("""
        ALTER TABLE missions
            ADD COLUMN executed jsonb,
            ADD COLUMN method_id uuid,
            ADD COLUMN from_method text,
            ADD CONSTRAINT ck_missions_executed CHECK (
                executed IS NULL
                OR (jsonb_typeof(executed) = 'object' AND pg_column_size(executed) <= 100000)),
            ADD CONSTRAINT ck_missions_from_method CHECK (
                (from_method IS NULL OR from_method IN ('own', 'received'))
                AND (method_id IS NULL OR from_method IS NOT NULL)),
            ADD CONSTRAINT fk_missions_method
                FOREIGN KEY (organization_id, method_id)
                REFERENCES workflows (organization_id, id) ON DELETE SET NULL (method_id)
    """)
    op.execute("GRANT UPDATE (executed) ON missions TO forge_app")
    op.execute(
        "CREATE INDEX ix_missions_method ON missions (organization_id, method_id) "
        "WHERE method_id IS NOT NULL"
    )
    # The launches of a method by one person (FR-15).
    op.execute(
        "CREATE INDEX ix_audit_events_methods ON audit_events (organization_id, actor_user_id) "
        "WHERE details ? 'method_id'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX ix_audit_events_methods")
    op.execute(
        "ALTER TABLE missions DROP COLUMN from_method, DROP COLUMN method_id, DROP COLUMN executed"
    )
    # forge_owner has no policy on it: under FORCE it would delete no row.
    op.execute("ALTER TABLE workflows NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM workflows WHERE method IS NOT NULL")
    op.execute("ALTER TABLE workflows FORCE ROW LEVEL SECURITY")
    op.execute(f"""
        ALTER TABLE workflows
            DROP CONSTRAINT ck_workflows_steps,
            DROP COLUMN method,
            ADD CONSTRAINT ck_workflows_steps CHECK ({STEPS})
    """)
