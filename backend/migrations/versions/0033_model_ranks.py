"""The strength of the models, and the model of each task (spec 038, plan P2 and P4; ADR-0030).

Revision ID: 0033
Revises: 0032

- `organizations`: which of its allowed models is « rapide », « équilibré » and « fort »; none at
  first, the default one then stands for all. On its own row, under the policies it already has.
- `conversations.automatic`: whether these strengths choose the model of each task, fixed at its
  creation like its model.
- `missions.models`: the models agreed to, by task, and the tasks done again by a stronger one.
  Identifiers of the catalog and positions, never a text.
"""

from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

RANKS = ("fast_model_id", "balanced_model_id", "strong_model_id")


def upgrade() -> None:
    columns = ", ".join(f"ADD COLUMN {rank} text" for rank in RANKS)
    allowed = " AND ".join(f"({r} IS NULL OR {r} = ANY (allowed_model_ids))" for r in RANKS)
    op.execute(
        f"ALTER TABLE organizations {columns}, "
        f"ADD CONSTRAINT ck_organizations_model_ranks CHECK ({allowed})"
    )
    op.execute(f"GRANT UPDATE ({', '.join(RANKS)}) ON organizations TO forge_app")
    op.execute("ALTER TABLE conversations ADD COLUMN automatic boolean NOT NULL DEFAULT false")
    op.execute("""
        ALTER TABLE missions
            ADD COLUMN models jsonb,
            ADD CONSTRAINT ck_missions_models CHECK (
                models IS NULL
                OR (jsonb_typeof(models) = 'object' AND pg_column_size(models) <= 8000))
    """)
    op.execute("GRANT UPDATE (models) ON missions TO forge_app")


def downgrade() -> None:
    op.execute("ALTER TABLE missions DROP COLUMN models")
    op.execute("ALTER TABLE conversations DROP COLUMN automatic")
    op.execute(f"ALTER TABLE organizations {', '.join(f'DROP COLUMN {rank}' for rank in RANKS)}")
