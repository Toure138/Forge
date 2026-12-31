"""Questions: the calculations of an answer (spec 048).

Revision ID: 0042
Revises: 0041

`conversation_messages.calculations`: as `missions.calculations` (0030), which sheets, which
operations and the fingerprint of each result, to calculate it again with the rights of the moment.
Never a row of a file; only on an answer. The rights and the policy of the table do not change.
"""

from alembic import op

revision: str = "0042"
down_revision: str | None = "0041"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE conversation_messages
            ADD COLUMN calculations jsonb NOT NULL DEFAULT '[]'::jsonb,
            ADD CONSTRAINT ck_conversation_messages_calculations CHECK (
                jsonb_typeof(calculations) = 'array' AND jsonb_array_length(calculations) <= 8
                AND pg_column_size(calculations) <= 200000
                AND (role = 'assistant' OR calculations = '[]'::jsonb)
            )
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE conversation_messages DROP COLUMN calculations")
