"""An assistant made in a conversation (spec 049, ADR-0039).

Revision ID: 0043
Revises: 0042

- `agent_guides`: what a person answered, and the assistant proposed to them, one row for each
  person of an organization. RLS « organization AND owner AND not over »: no administrator reaches
  it, and past its end no statement of `forge_app` sees it. It keeps the agent made from it, so that
  it is made only once; it goes with that agent, and with the membership.
- `app_expire_agent_guides`: SECURITY DEFINER, owned by forge_expiry. It deletes what is past its
  end and nothing else, whoever calls it: the worker, and the application before a new start.

Downgrade: the guides go; the agents made from them stay.
"""

from alembic import op

revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

OWN = "organization_id = app_current_org() AND user_id = app_current_user()"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE agent_guides (
            organization_id uuid NOT NULL,
            user_id uuid NOT NULL,
            id uuid NOT NULL,
            revision uuid NOT NULL,
            confidential boolean NOT NULL,
            turns jsonb NOT NULL,
            draft jsonb,
            agent_id uuid,
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            CONSTRAINT pk_agent_guides PRIMARY KEY (organization_id, user_id),
            CONSTRAINT fk_agent_guides_organization_id_memberships
                FOREIGN KEY (organization_id, user_id)
                REFERENCES memberships (organization_id, user_id) ON DELETE CASCADE,
            CONSTRAINT fk_agent_guides_organization_id_configured_agents
                FOREIGN KEY (organization_id, agent_id)
                REFERENCES configured_agents (organization_id, id) ON DELETE CASCADE,
            CONSTRAINT ck_agent_guides_turns CHECK (
                jsonb_typeof(turns) = 'array' AND jsonb_array_length(turns) <= 8
                AND octet_length(turns::text) <= 60000
            ),
            CONSTRAINT ck_agent_guides_draft CHECK (
                draft IS NULL
                OR (jsonb_typeof(draft) = 'object' AND octet_length(draft::text) <= 60000)
            ),
            CONSTRAINT ck_agent_guides_agent CHECK (agent_id IS NULL OR draft IS NOT NULL),
            CONSTRAINT ck_agent_guides_end CHECK (expires_at > created_at)
        )
    """)
    op.execute("CREATE INDEX ix_agent_guides_expires_at ON agent_guides (expires_at)")
    op.execute("ALTER TABLE agent_guides ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE agent_guides FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY app_owner_isolation ON agent_guides TO forge_app "
        f"USING ({OWN} AND expires_at > now()) WITH CHECK ({OWN})"
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON agent_guides TO forge_app")
    op.execute(
        "GRANT UPDATE (revision, confidential, turns, draft, agent_id) ON agent_guides TO forge_app"
    )

    op.execute("GRANT SELECT (expires_at), DELETE ON agent_guides TO forge_expiry")
    for command in ("SELECT", "DELETE"):
        op.execute(
            f"CREATE POLICY guide_expiry_{command.lower()} ON agent_guides FOR {command} "
            "TO forge_expiry USING (expires_at <= now())"
        )
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    op.execute("""
        CREATE FUNCTION app_expire_agent_guides() RETURNS integer
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            WITH deleted AS (
                DELETE FROM public.agent_guides WHERE expires_at <= now() RETURNING expires_at
            ) SELECT count(*)::integer FROM deleted
        $$
    """)
    op.execute("REVOKE EXECUTE ON FUNCTION app_expire_agent_guides() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_expire_agent_guides() TO forge_app, forge_worker")
    op.execute("ALTER FUNCTION app_expire_agent_guides() OWNER TO forge_expiry")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")


def downgrade() -> None:
    op.execute("SET ROLE forge_expiry")  # only the owner of a function drops it
    op.execute("DROP FUNCTION app_expire_agent_guides()")
    op.execute("RESET ROLE")
    op.execute("DROP TABLE agent_guides")
