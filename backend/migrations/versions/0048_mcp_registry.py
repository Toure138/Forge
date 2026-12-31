"""The official MCP registry, copied, and the last test of a tool server (spec 054; ADR-0043).

Revision ID: 0048
Revises: 0047

- `registry_servers`, `registry_state`: public data, of no organization, so without RLS. Only
  `forge_worker` writes them; `forge_app` reads them, and may ask for an update: the only row of
  `registry_state`, and its `requested_at` alone.
- `tool_servers`: switched off, its last real test, and its entry in the registry when it was added.
  RLS and policies of 0020 unchanged.

Downgrade: the copy and these columns go; no other data is touched.
"""

from alembic import op

revision: str = "0048"
down_revision: str | None = "0047"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

SERVERS = """
    CREATE TABLE registry_servers (
        name text NOT NULL,
        title text NOT NULL,
        description text NOT NULL,
        version text NOT NULL,
        url text NOT NULL,
        host text NOT NULL,
        needs_secret boolean NOT NULL,
        status text NOT NULL,
        published_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL,
        CONSTRAINT pk_registry_servers PRIMARY KEY (name),
        CONSTRAINT ck_registry_servers_status
            CHECK (status IN ('active', 'deprecated', 'deleted'))
    )
"""
STATE = """
    CREATE TABLE registry_state (
        id boolean NOT NULL DEFAULT true,
        requested_at timestamptz,
        started_at timestamptz,
        succeeded_at timestamptz,
        whole_at timestamptz,
        failed_at timestamptz,
        problem text,
        left_out integer NOT NULL DEFAULT 0,
        CONSTRAINT pk_registry_state PRIMARY KEY (id),
        CONSTRAINT ck_registry_state_one_row CHECK (id),
        CONSTRAINT ck_registry_state_problem
            CHECK (problem IN ('unreachable', 'unreadable', 'too_large'))
    )
"""
COLUMNS = (
    "disabled boolean NOT NULL DEFAULT false",
    "tested_at timestamptz",
    "test_outcome text",
    "resource_count integer",
    "prompt_count integer",
    "registry_name text",
    "registry_version text",
)
CHANGED = "disabled, tested_at, test_outcome, resource_count, prompt_count, registry_name, " + (
    "registry_version"
)


def upgrade() -> None:
    op.execute(SERVERS)
    op.execute("CREATE INDEX ix_registry_servers_url ON registry_servers (url)")
    op.execute(STATE)
    op.execute("GRANT SELECT ON registry_servers, registry_state TO forge_app")
    op.execute("GRANT INSERT (requested_at), UPDATE (requested_at) ON registry_state TO forge_app")
    op.execute("GRANT SELECT, INSERT, UPDATE ON registry_servers TO forge_worker")
    op.execute("GRANT SELECT, UPDATE ON registry_state TO forge_worker")
    op.execute(
        "ALTER TABLE tool_servers " + ", ".join(f"ADD COLUMN {column}" for column in COLUMNS)
    )
    op.execute(
        "ALTER TABLE tool_servers ADD CONSTRAINT ck_tool_servers_test_outcome CHECK (test_outcome "
        "IN ('connected', 'unauthorized', 'unreachable', 'incompatible'))"
    )
    op.execute(f"GRANT UPDATE ({CHANGED}) ON tool_servers TO forge_app")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE tool_servers "
        + ", ".join(f"DROP COLUMN {column.split()[0]}" for column in COLUMNS)
    )
    op.execute("DROP TABLE registry_state")
    op.execute("DROP TABLE registry_servers")
