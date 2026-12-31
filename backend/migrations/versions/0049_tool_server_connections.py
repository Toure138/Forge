"""Each person connects to a tool server with their own account (spec 056; ADR-0044).

Revision ID: 0049
Revises: 0048

- `tool_servers.sign_in`: one key for everyone (`shared`, as before), or each person's account.
- `tool_server_logins`: what the publisher said of its connection, and Forge as it knows it.
- `tool_server_connections`: the tokens of a person, encrypted; readable in their organization AND
  by them only. It goes with the server, and with the person's membership.
- `tool_server_authorizations`: a connection in progress, likewise.

Only `forge_app` has rights on the three. Downgrade: they go, with the servers that need them.
"""

from alembic import op

revision: str = "0049"
down_revision: str | None = "0048"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

ORG = "organization_id = app_current_org()"
OWNER = f"{ORG} AND user_id = app_current_user()"

LOGINS = """
    CREATE TABLE tool_server_logins (
        organization_id uuid NOT NULL,
        server_id uuid NOT NULL,
        issuer text NOT NULL,
        resource text NOT NULL,
        authorization_url text NOT NULL,
        token_url text NOT NULL,
        revocation_url text,
        scopes text NOT NULL,
        says_issuer boolean NOT NULL,
        client_id text NOT NULL,
        client_secret_ciphertext bytea,
        auth_method text NOT NULL,
        created_at timestamptz NOT NULL,
        CONSTRAINT pk_tool_server_logins PRIMARY KEY (organization_id, server_id),
        CONSTRAINT fk_tool_server_logins_organization_id_tool_servers
            FOREIGN KEY (organization_id, server_id)
            REFERENCES tool_servers (organization_id, id) ON DELETE CASCADE,
        CONSTRAINT ck_tool_server_logins_auth_method
            CHECK (auth_method IN ('none', 'client_secret_post', 'client_secret_basic')),
        CONSTRAINT ck_tool_server_logins_secret
            CHECK ((auth_method = 'none') = (client_secret_ciphertext IS NULL))
    )
"""
CONNECTIONS = """
    CREATE TABLE tool_server_connections (
        organization_id uuid NOT NULL,
        server_id uuid NOT NULL,
        user_id uuid NOT NULL,
        connection_id uuid NOT NULL,
        tokens_ciphertext bytea NOT NULL,
        status text NOT NULL,
        lease_until timestamptz,
        granted_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL,
        CONSTRAINT pk_tool_server_connections PRIMARY KEY (organization_id, server_id, user_id),
        CONSTRAINT uq_tool_server_connections_connection_id UNIQUE (connection_id),
        CONSTRAINT fk_tool_server_connections_organization_id_tool_servers
            FOREIGN KEY (organization_id, server_id)
            REFERENCES tool_servers (organization_id, id) ON DELETE CASCADE,
        CONSTRAINT fk_tool_server_connections_organization_id_memberships
            FOREIGN KEY (organization_id, user_id)
            REFERENCES memberships (organization_id, user_id) ON DELETE CASCADE,
        CONSTRAINT ck_tool_server_connections_status
            CHECK (status IN ('connected', 'reconnect_required'))
    )
"""
AUTHORIZATIONS = """
    CREATE TABLE tool_server_authorizations (
        token_hash bytea NOT NULL,
        user_id uuid NOT NULL,
        organization_id uuid NOT NULL,
        server_id uuid NOT NULL,
        session_token_hash bytea NOT NULL,
        state text NOT NULL,
        code_verifier text NOT NULL,
        created_at timestamptz NOT NULL,
        expires_at timestamptz NOT NULL,
        CONSTRAINT pk_tool_server_authorizations PRIMARY KEY (token_hash),
        CONSTRAINT fk_tool_server_authorizations_organization_id_tool_servers
            FOREIGN KEY (organization_id, server_id)
            REFERENCES tool_servers (organization_id, id) ON DELETE CASCADE,
        CONSTRAINT fk_tool_server_authorizations_organization_id_memberships
            FOREIGN KEY (organization_id, user_id)
            REFERENCES memberships (organization_id, user_id) ON DELETE CASCADE
    )
"""
TABLES = {
    "tool_server_logins": (LOGINS, "app_org_isolation", ORG, "SELECT, INSERT"),
    "tool_server_connections": (
        CONNECTIONS,
        "app_owner_isolation",
        OWNER,
        "SELECT, INSERT, DELETE, UPDATE (connection_id, tokens_ciphertext, status, lease_until, "
        "granted_at, updated_at)",
    ),
    "tool_server_authorizations": (
        AUTHORIZATIONS,
        "app_owner_isolation",
        OWNER,
        "SELECT, INSERT, DELETE",
    ),
}


def upgrade() -> None:
    op.execute(
        "ALTER TABLE tool_servers ADD COLUMN sign_in text NOT NULL DEFAULT 'shared', "
        "ADD CONSTRAINT ck_tool_servers_sign_in CHECK (sign_in IN ('shared', 'person')), "
        "ADD CONSTRAINT ck_tool_servers_one_way "
        "CHECK (sign_in = 'shared' OR secret_ciphertext IS NULL)"
    )
    for table, (ddl, policy, rule, grants) in TABLES.items():
        op.execute(ddl)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {policy} ON {table} TO forge_app USING ({rule}) WITH CHECK ({rule})"
        )
        op.execute(f"GRANT {grants} ON {table} TO forge_app")
    op.execute(
        "CREATE INDEX ix_tool_server_connections_user_id "
        "ON tool_server_connections (organization_id, user_id)"
    )
    op.execute(
        "CREATE INDEX ix_tool_server_authorizations_user_id ON tool_server_authorizations (user_id)"
    )


def downgrade() -> None:
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table}")
    op.execute("ALTER TABLE tool_servers NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM tool_servers WHERE sign_in = 'person'")
    op.execute("ALTER TABLE tool_servers FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tool_servers DROP COLUMN sign_in")
