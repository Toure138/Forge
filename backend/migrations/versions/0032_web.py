"""The web in the Missions (spec 037, plan P7; ADR-0029).

Revision ID: 0032
Revises: 0031

- `organizations`: whether its Missions may search the web, off by default, and its sites, refused
  or the only ones. On its own row: erased with it, under the policies it already has. The support
  sheet of 0027 shows whether it is on, never the sites.
- `missions.web`: with a result, what left and the pages it cites.
- `missions.sending`: the answer of the person to what is about to leave, never the text itself.
  Only while the Mission runs: whoever ends it must erase it.
"""

from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

SHEET = "public.app_read_support_sheet(uuid, text, timestamptz)"
BEFORE = "'mail_access', o.mail_access"
AFTER = "'web_enabled', o.web_enabled, 'mail_access', o.mail_access"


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
    op.execute("""
        ALTER TABLE organizations
            ADD COLUMN web_enabled boolean NOT NULL DEFAULT false,
            ADD COLUMN web_only_listed boolean NOT NULL DEFAULT false,
            ADD COLUMN web_sites text[] NOT NULL DEFAULT '{}'::text[],
            ADD CONSTRAINT ck_organizations_web_sites CHECK (
                cardinality(web_sites) <= 200 AND array_position(web_sites, NULL) IS NULL
                AND array_to_string(web_sites, ' ') !~ '[^a-z0-9. -]')
    """)
    op.execute(
        "GRANT UPDATE (web_enabled, web_only_listed, web_sites) ON organizations TO forge_app"
    )
    op.execute("GRANT SELECT (web_enabled) ON organizations TO forge_support")
    _sheet(BEFORE, AFTER)
    op.execute("""
        ALTER TABLE missions
            ADD COLUMN web jsonb,
            ADD COLUMN sending jsonb,
            ADD CONSTRAINT ck_missions_web CHECK (
                web IS NULL OR (jsonb_typeof(web) = 'object' AND pg_column_size(web) <= 200000)),
            ADD CONSTRAINT ck_missions_sending CHECK (
                sending IS NULL OR (status = 'running' AND jsonb_typeof(sending) = 'object'
                AND pg_column_size(sending) <= 4000))
    """)
    op.execute("GRANT UPDATE (web, sending) ON missions TO forge_app")


def downgrade() -> None:
    op.execute("ALTER TABLE missions DROP COLUMN web, DROP COLUMN sending")
    _sheet(AFTER, BEFORE)
    op.execute("""
        ALTER TABLE organizations
            DROP COLUMN web_enabled, DROP COLUMN web_only_listed, DROP COLUMN web_sites
    """)
