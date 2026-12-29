"""Missions: how the result was judged, and the revisions of the plan (spec 034, plan P11).

Revision ID: 0029
Revises: 0028

- `ending`, `findings` and `revisions`: positions and closed words, never a text: a revision is
  written by a model that read documents. `forge_app` may change them, like the other columns of
  the state; the policy and the other rights do not change.
- `task_states` holds the tasks of the plan, then those of two revisions of four tasks at most; a
  task that the result did not need is « avoided ».
"""

from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def _task_states(most: int, states: str) -> None:
    op.execute(f"""
        ALTER TABLE missions
            DROP CONSTRAINT ck_missions_task_states,
            ADD CONSTRAINT ck_missions_task_states CHECK (
                cardinality(task_states) <= {most} AND task_states <@ ARRAY[{states}]::text[]
            )
    """)


def upgrade() -> None:
    op.execute("""
        ALTER TABLE missions
            ADD COLUMN ending text,
            ADD COLUMN findings jsonb NOT NULL DEFAULT '[]'::jsonb,
            ADD COLUMN revisions jsonb NOT NULL DEFAULT '[]'::jsonb,
            ADD CONSTRAINT ck_missions_ending
                CHECK (ending IS NULL OR ending IN ('complete', 'incomplete', 'failed')),
            ADD CONSTRAINT ck_missions_findings CHECK (
                jsonb_typeof(findings) = 'array' AND jsonb_array_length(findings) <= 20
            ),
            ADD CONSTRAINT ck_missions_revisions CHECK (
                jsonb_typeof(revisions) = 'array' AND jsonb_array_length(revisions) <= 2
            )
    """)
    _task_states(16, "'waiting', 'running', 'done', 'failed', 'skipped', 'avoided'")
    op.execute("GRANT UPDATE (ending, findings, revisions) ON missions TO forge_app")


def downgrade() -> None:
    # The previous code knows eight tasks at most, and no avoided one: what the revisions added is
    # forgotten, the result stays in its conversation.
    # forge_owner has no policy on the table: under FORCE it would update no row (as in 0004).
    op.execute("ALTER TABLE missions NO FORCE ROW LEVEL SECURITY")
    op.execute(
        "UPDATE missions SET task_states = array_replace(task_states[1:8], 'avoided', 'skipped')"
    )
    op.execute("ALTER TABLE missions FORCE ROW LEVEL SECURITY")
    _task_states(8, "'waiting', 'running', 'done', 'failed', 'skipped'")
    op.execute("""
        ALTER TABLE missions DROP COLUMN ending, DROP COLUMN findings, DROP COLUMN revisions
    """)
