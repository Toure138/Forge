"""The copilot acts on the page (spec 043, plan P6 and P7; ADR-0036).

Revision ID: 0039
Revises: 0038

- `organizations.copilot_acts`: off by default, apart from `copilot_access`. The support sheet of
  0027 shows it, not the sites.
- `copilot_action_sites`: the only sites where it may act, of an organization, RLS forced; gone with
  it.
- `copilot_links.may_act`: said when the person links a browser, never changed after: the links of
  before cannot act.
- `conversation_messages`: the outcome `acted`, what was done on a page, in numbers.
"""

from alembic import op

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

ORG_POLICY = "organization_id = app_current_org()"
OUTCOMES_0025 = "'answered', 'not_found', 'no_source', 'no_documents', 'unsourced'"

SHEET = "public.app_read_support_sheet(uuid, text, timestamptz)"
BEFORE = "'mail_sending', o.mail_sending"
AFTER = "'copilot_acts', o.copilot_acts, 'mail_sending', o.mail_sending"


def _outcomes(outcomes: str) -> None:
    op.execute(f"""
        ALTER TABLE conversation_messages
            DROP CONSTRAINT ck_conversation_messages_outcome,
            ADD CONSTRAINT ck_conversation_messages_outcome CHECK (
                (role = 'assistant') = (outcome IS NOT NULL)
                AND (outcome IS NULL OR outcome IN ({outcomes})))
    """)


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
    op.execute("ALTER TABLE organizations ADD COLUMN copilot_acts boolean NOT NULL DEFAULT false")
    op.execute("GRANT UPDATE (copilot_acts) ON organizations TO forge_app")
    op.execute("GRANT SELECT (copilot_acts) ON organizations TO forge_support")
    _sheet(BEFORE, AFTER)
    op.execute("ALTER TABLE copilot_links ADD COLUMN may_act boolean NOT NULL DEFAULT false")
    op.execute("""
        CREATE TABLE copilot_action_sites (
            organization_id uuid NOT NULL,
            site text NOT NULL,
            CONSTRAINT pk_copilot_action_sites PRIMARY KEY (organization_id, site),
            CONSTRAINT fk_copilot_action_sites_organization_id_organizations
                FOREIGN KEY (organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
            CONSTRAINT ck_copilot_action_sites_site CHECK (
                char_length(site) BETWEEN 1 AND 253 AND site !~ '[^a-z0-9.:-]')
        )
    """)
    op.execute("ALTER TABLE copilot_action_sites ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE copilot_action_sites FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY app_org_isolation ON copilot_action_sites TO forge_app "
        f"USING ({ORG_POLICY}) WITH CHECK ({ORG_POLICY})"
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON copilot_action_sites TO forge_app")
    _outcomes(f"{OUTCOMES_0025}, 'acted'")


def downgrade() -> None:
    # The old rule does not know `acted`: refused rather than lost.
    op.execute("ALTER TABLE conversation_messages NO FORCE ROW LEVEL SECURITY")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM conversation_messages WHERE outcome = 'acted') THEN
                RAISE EXCEPTION 'actions on a page exist: delete these conversations first';
            END IF;
        END $$
    """)
    op.execute("ALTER TABLE conversation_messages FORCE ROW LEVEL SECURITY")
    _outcomes(OUTCOMES_0025)
    op.execute("DROP TABLE copilot_action_sites")
    op.execute("ALTER TABLE copilot_links DROP COLUMN may_act")
    _sheet(AFTER, BEFORE)
    op.execute("ALTER TABLE organizations DROP COLUMN copilot_acts")
