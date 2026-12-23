"""Monthly spending limits: limits, accounts, reservations and the platform's total (spec 013).

Revision ID: 0012
Revises: 0011

Explicit SQL only (ADR-0003, ADR-0015). Amounts are millionths of a dollar; a month is its first
day, in Paris time, given by the code.

- `organizations`: three monthly limits (the organization, each Member, each Guest). The DEFAULT
  only fills the rows that exist (50 $, 10 $, 2 $: Q3), then goes: the code writes the limits of a
  new organization, and a creation that forgets them fails.
- `memberships.spending_limit_micros`: the particular limit of a person, null without one. It
  leaves with the membership.
- `person_spending`: what a person used in an organization in a month, reservations included. The
  total of an organization is the sum of its rows: no second counter. No foreign key to
  `memberships`: the spending of a person who left still counts.
- `spending_reservations`: one amount set aside before a paid call (or a whole launch), then
  settled at its real cost, once. Its foreign key is its account, not the organization, so that a
  reservation never waits for a change of the organization.
- `platform_spending`: the total of the platform, per month. Global: neither an organization nor a
  person in it.
- `app_count_platform_spending(p_month, p_delta_micros, p_cap_micros)`: SECURITY DEFINER, owned by
  forge_spending (NOLOGIN, no BYPASSRLS), EXECUTE for forge_app only. It adds the amount if the cap
  allows it, and answers true or false, never an amount: from a readable total, an organization
  could deduce the spending of another. A null cap gives an amount back. It locks the row of the
  month first: that lock is what makes the reservations of the whole platform pass one by one.

Row level security (ENABLE + FORCE, in this same revision): `spending_reservations` as
`conversations` (organization AND person). `person_spending` is read by its organization, for the
sum, and written by its person only; what each role may see is filtered by the code. No DELETE.
forge_app may change only a counter and the end of a reservation. forge_worker, forge_dispatcher
and forge_self_reader have nothing here. forge_spending is created by
`infra/postgres/initdb/20-knowledge-bases.sql`, which must run before this revision.
"""

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

# Q3, for the organizations that exist (`services.organizations.INITIAL_SPENDING_LIMITS`).
LIMITS = {
    "organization_limit_micros": 50_000_000,
    "member_limit_micros": 10_000_000,
    "guest_limit_micros": 2_000_000,
}

FIRST_DAY = "CHECK (EXTRACT(DAY FROM month) = 1)"
# In creation order.
TABLES = {
    "person_spending": f"""
        CREATE TABLE person_spending (
            organization_id uuid NOT NULL,
            user_id uuid NOT NULL,
            month date NOT NULL,
            used_micros bigint NOT NULL,
            CONSTRAINT pk_person_spending PRIMARY KEY (organization_id, user_id, month),
            CONSTRAINT fk_person_spending_organization_id_organizations
                FOREIGN KEY (organization_id) REFERENCES organizations (id),
            CONSTRAINT fk_person_spending_user_id_users
                FOREIGN KEY (user_id) REFERENCES users (id),
            CONSTRAINT ck_person_spending_month {FIRST_DAY},
            CONSTRAINT ck_person_spending_used CHECK (used_micros >= 0)
        )
    """,
    "spending_reservations": f"""
        CREATE TABLE spending_reservations (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            user_id uuid NOT NULL,
            month date NOT NULL,
            amount_micros bigint NOT NULL,
            spent_micros bigint,
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            settled_at timestamptz,
            CONSTRAINT pk_spending_reservations PRIMARY KEY (organization_id, user_id, id),
            CONSTRAINT fk_spending_reservations_organization_id_person_spending
                FOREIGN KEY (organization_id, user_id, month)
                REFERENCES person_spending (organization_id, user_id, month),
            CONSTRAINT ck_spending_reservations_month {FIRST_DAY},
            CONSTRAINT ck_spending_reservations_amounts
                CHECK (amount_micros >= 0 AND (spent_micros IS NULL OR spent_micros >= 0)),
            CONSTRAINT ck_spending_reservations_settled
                CHECK ((spent_micros IS NULL) = (settled_at IS NULL))
        )
    """,
    "platform_spending": f"""
        CREATE TABLE platform_spending (
            month date NOT NULL,
            used_micros bigint NOT NULL,
            CONSTRAINT pk_platform_spending PRIMARY KEY (month),
            CONSTRAINT ck_platform_spending_month {FIRST_DAY},
            CONSTRAINT ck_platform_spending_used CHECK (used_micros >= 0)
        )
    """,
}

ORGANIZATION = "organization_id = app_current_org()"
OWNER = f"{ORGANIZATION} AND user_id = app_current_user()"
POLICIES = {
    "person_spending": (
        f"app_org_read ON person_spending FOR SELECT TO forge_app USING ({ORGANIZATION})",
        f"app_owner_insert ON person_spending FOR INSERT TO forge_app WITH CHECK ({OWNER})",
        f"app_owner_update ON person_spending FOR UPDATE TO forge_app "
        f"USING ({OWNER}) WITH CHECK ({OWNER})",
    ),
    "spending_reservations": (
        f"app_owner_isolation ON spending_reservations TO forge_app "
        f"USING ({OWNER}) WITH CHECK ({OWNER})",
    ),
}
APP_GRANTS = {
    "person_spending": "SELECT, INSERT, UPDATE (used_micros)",
    "spending_reservations": "SELECT, INSERT, UPDATE (spent_micros, settled_at)",
}

COUNT_SIGNATURE = "app_count_platform_spending(date, bigint, bigint)"
# Each statement of a VOLATILE function reads what was committed before it: once the lock of the
# month is held, the UPDATE sees the total left by the transaction that held it.
COUNT_FUNCTION = """
    CREATE FUNCTION app_count_platform_spending(
        p_month date, p_delta_micros bigint, p_cap_micros bigint
    ) RETURNS boolean
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
    BEGIN
        INSERT INTO public.platform_spending (month, used_micros) VALUES (p_month, 0)
            ON CONFLICT (month) DO NOTHING;
        PERFORM 1 FROM public.platform_spending AS p WHERE p.month = p_month FOR UPDATE;
        UPDATE public.platform_spending AS p
           SET used_micros = p.used_micros + p_delta_micros
         WHERE p.month = p_month
           AND (p_cap_micros IS NULL OR p.used_micros + p_delta_micros <= p_cap_micros);
        RETURN FOUND;
    END
    $$
"""


def upgrade() -> None:
    # ADD COLUMN ... DEFAULT fills the existing rows as DDL: row level security is never lifted.
    for column, micros in LIMITS.items():
        op.execute(
            f"ALTER TABLE organizations ADD COLUMN {column} bigint NOT NULL DEFAULT {micros}"
        )
        op.execute(f"ALTER TABLE organizations ALTER COLUMN {column} DROP DEFAULT")
    op.execute(
        "ALTER TABLE organizations ADD CONSTRAINT ck_organizations_spending_limits CHECK ("
        + " AND ".join(f"{column} >= 0" for column in LIMITS)
        + ")"
    )
    op.execute(
        "ALTER TABLE memberships ADD COLUMN spending_limit_micros bigint "
        "CONSTRAINT ck_memberships_spending_limit CHECK (spending_limit_micros >= 0)"
    )

    for definition in TABLES.values():
        op.execute(definition)
    for table, policies in POLICIES.items():
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        for policy in policies:
            op.execute(f"CREATE POLICY {policy}")
        op.execute(f"GRANT {APP_GRANTS[table]} ON {table} TO forge_app")
    op.execute("GRANT SELECT, INSERT, UPDATE ON platform_spending TO forge_spending")

    # ALTER ... OWNER TO needs the new owner to have CREATE on the schema: granted for the
    # hand-over only, then revoked. ACL first, while forge_owner still owns the function: after
    # the hand-over its REVOKE would be a silent no-op.
    op.execute("GRANT CREATE ON SCHEMA public TO forge_spending")
    op.execute(COUNT_FUNCTION)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {COUNT_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {COUNT_SIGNATURE} TO forge_app")
    op.execute(f"ALTER FUNCTION {COUNT_SIGNATURE} OWNER TO forge_spending")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_spending")


def downgrade() -> None:
    # What was spent is lost. The function belongs to forge_spending: only its owner may drop it.
    op.execute("SET ROLE forge_spending")
    op.execute(f"DROP FUNCTION {COUNT_SIGNATURE}")
    op.execute("RESET ROLE")
    # Policies, grants and constraints go with their tables, and their columns.
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table}")
    op.execute("ALTER TABLE memberships DROP COLUMN spending_limit_micros")
    op.execute("ALTER TABLE organizations DROP CONSTRAINT ck_organizations_spending_limits")
    for column in reversed(LIMITS):
        op.execute(f"ALTER TABLE organizations DROP COLUMN {column}")
