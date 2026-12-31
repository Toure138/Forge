"""The public data of data.gouv.fr (spec 051, plan P3; ADR-0040).

Revision ID: 0045
Revises: 0044

- `organizations.public_data`: whether its members may search them, on by default: the service is
  public, without an account, and only what a person types ever leaves.
- `documents.origin`: where a public file comes from, read by Forge itself. Never for a Drive
  document, which has its own item. Under the policies that `documents` already has.

Downgrade: both columns go; the files stay, without their origin.
"""

from alembic import op

revision: str = "0045"
down_revision: str | None = "0044"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE organizations ADD COLUMN public_data boolean NOT NULL DEFAULT true")
    op.execute("GRANT UPDATE (public_data) ON organizations TO forge_app")
    op.execute("""
        ALTER TABLE documents
            ADD COLUMN origin jsonb,
            ADD CONSTRAINT ck_documents_origin CHECK (
                origin IS NULL OR (drive_item_id IS NULL AND jsonb_typeof(origin) = 'object'
                AND pg_column_size(origin) <= 8000))
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE documents DROP COLUMN origin")
    op.execute("ALTER TABLE organizations DROP COLUMN public_data")
