"""A Mission goes on without its page (spec 059, plan « Serveur », ADR-0046).

Revision ID: 0050
Revises: 0049

- `missions.unseen`: it ended while no page of its person followed it. Of its person alone, like the
  rest of the row; a boolean, which says nothing of the Mission.
"""

from alembic import op

revision: str = "0050"
down_revision: str | None = "0049"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE missions ADD COLUMN unseen boolean NOT NULL DEFAULT false")
    op.execute("GRANT UPDATE (unseen) ON missions TO forge_app")


def downgrade() -> None:
    op.execute("ALTER TABLE missions DROP COLUMN unseen")
