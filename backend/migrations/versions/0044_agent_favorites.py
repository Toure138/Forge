"""The assistants that a person keeps at hand (spec 050).

Revision ID: 0044
Revises: 0043

- `agent_favorites`: one row for each favorite of a person, in an organization. RLS « organization
  AND person »: nobody else sees it, an administrator included. It goes with the agent and with the
  membership. It gives no right: an agent that the person may no longer use is not shown.

Downgrade: the favorites go; the agents stay.
"""

from alembic import op

revision: str = "0044"
down_revision: str | None = "0043"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

OWN = "organization_id = app_current_org() AND user_id = app_current_user()"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE agent_favorites (
            organization_id uuid NOT NULL,
            user_id uuid NOT NULL,
            agent_id uuid NOT NULL,
            created_at timestamptz NOT NULL,
            CONSTRAINT pk_agent_favorites PRIMARY KEY (organization_id, user_id, agent_id),
            CONSTRAINT fk_agent_favorites_organization_id_memberships
                FOREIGN KEY (organization_id, user_id)
                REFERENCES memberships (organization_id, user_id) ON DELETE CASCADE,
            CONSTRAINT fk_agent_favorites_organization_id_configured_agents
                FOREIGN KEY (organization_id, agent_id)
                REFERENCES configured_agents (organization_id, id) ON DELETE CASCADE
        )
    """)
    op.execute(
        "CREATE INDEX ix_agent_favorites_agent ON agent_favorites (organization_id, agent_id)"
    )
    op.execute("ALTER TABLE agent_favorites ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE agent_favorites FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY app_owner_isolation ON agent_favorites TO forge_app "
        f"USING ({OWN}) WITH CHECK ({OWN})"
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON agent_favorites TO forge_app")


def downgrade() -> None:
    op.execute("DROP TABLE agent_favorites")
