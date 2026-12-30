"""The files made from a result (spec 036, plan P9).

Revision ID: 0031
Revises: 0030

`organizations.result_files_enabled`: may the results of the organization be downloaded as files
(Word, PowerPoint, and the Excel of 0030). Allowed by default. The support sheet of 0027 shows it.
`analyses.truncated`: the text of the result was cut; its file must say that it is incomplete.
"""

from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

SHEET = "public.app_read_support_sheet(uuid, text, timestamptz)"
BEFORE = "'mail_access', o.mail_access"
AFTER = "'result_files_enabled', o.result_files_enabled, 'mail_access', o.mail_access"


def _sheet(old: str, new: str) -> None:
    """The function of 0027, with `new` in the place of `old`, still owned by `forge_support`."""
    op.execute("GRANT CREATE ON SCHEMA public TO forge_support")
    op.execute("SET ROLE forge_support")
    op.execute(f"""
        DO $do$
        DECLARE v_before text := pg_get_functiondef('{SHEET}'::regprocedure);
        BEGIN
            IF strpos(v_before, $${old}$$) = 0 THEN
                RAISE EXCEPTION 'the support sheet is not the one that was expected';
            END IF;
            EXECUTE replace(v_before, $${old}$$, $${new}$$);
        END $do$""")
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_support")


def upgrade() -> None:
    op.execute(
        "ALTER TABLE organizations ADD COLUMN result_files_enabled boolean NOT NULL DEFAULT true"
    )
    op.execute("GRANT UPDATE (result_files_enabled) ON organizations TO forge_app")
    op.execute("GRANT SELECT (result_files_enabled) ON organizations TO forge_support")
    _sheet(BEFORE, AFTER)
    op.execute("ALTER TABLE analyses ADD COLUMN truncated boolean NOT NULL DEFAULT false")
    op.execute("GRANT UPDATE (truncated) ON analyses TO forge_app")


def downgrade() -> None:
    op.execute("ALTER TABLE analyses DROP COLUMN truncated")
    _sheet(AFTER, BEFORE)
    op.execute("ALTER TABLE organizations DROP COLUMN result_files_enabled")
