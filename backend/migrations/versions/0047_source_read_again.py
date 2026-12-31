"""The source of an attached file read again, unchanged (spec 053, plan P4; ADR-0042).

Revision ID: 0047
Revises: 0046

`forge_app` could only add or delete a document. When its source says the same thing, the file stays
with the time of the new reading: `UPDATE` on `origin` and `updated_at` only, and, by a restrictive
policy, only on a file that the current user attached and that already has an origin. Neither its
content, its level, its owner nor its end changes.

Downgrade: the right and the policy go.
"""

from alembic import op

revision: str = "0047"
down_revision: str | None = "0046"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

TAKEN = "conversation_id IS NOT NULL AND uploaded_by = app_current_user() AND origin IS NOT NULL"


def upgrade() -> None:
    op.execute("GRANT UPDATE (origin, updated_at) ON documents TO forge_app")
    op.execute(
        "CREATE POLICY app_source_read_again ON documents AS RESTRICTIVE FOR UPDATE TO forge_app "
        f"USING ({TAKEN}) WITH CHECK ({TAKEN})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY app_source_read_again ON documents")
    op.execute("REVOKE UPDATE (origin, updated_at) ON documents FROM forge_app")
