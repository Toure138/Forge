"""The bases of a request that becomes an assistant (spec 060, FR-5).

Revision ID: 0051
Revises: 0050

- `agent_guides.knowledge_base_ids`: those chosen with the request. Identifiers only: which of them
  the person can read is asked again each time.
"""

from alembic import op

revision: str = "0051"
down_revision: str | None = "0050"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE agent_guides ADD COLUMN knowledge_base_ids uuid[] NOT NULL DEFAULT '{}'"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE agent_guides DROP COLUMN knowledge_base_ids")
