"""Sending the result of a workflow to Google Docs or Sheets (spec 022; plan P2, P3, P6; ADR-0018).

Revision ID: 0018
Revises: 0017

- `drive_authorization_requests.purpose`: what an authorization in progress is for, `read` (the
  Drive connection of the 006) or `export` (the authorization to send, `drive.file`). The requests
  of the 006 are for reading: the DEFAULT says so, and the code of the 006 writes nothing else.
- `drive_export_connections`: the authorization to send of a person, a copy of
  `drive_connections` (personal: no `organization_id`, RLS forced, the policy of forge_app on the
  current user; same columns, same statuses, same rights for forge_app). It is never mixed with the
  Drive connection: removing one leaves the other (FR-19). forge_worker has NO right on it: nothing
  but the person's own request uses it.
- `result_exports`: one sending, from its confirmation to its outcome (FR-6): organization, person,
  run, the confirmation (unique: a second request for the same one creates nothing), the kind of
  file, the outcome (none while it runs) and two dates. Never a title, a text, nor the identifier
  or the link of the file (FR-26). RLS forced, the organization policy like `workflow_shares`
  (0017); forge_app inserts a sending and writes its outcome, nothing else. A run deleted takes its
  sendings with it (CASCADE): `workflow_runs` gets `UNIQUE (organization_id, id)`, the target of
  the composite key.
- `organizations.result_export_enabled`: sending is allowed by default (FR-14, Q6). forge_app
  already holds UPDATE on the whole table (0002): nothing to grant.

forge_worker, forge_expiry, forge_dispatcher and forge_spending get nothing new.

Downgrade: the two tables, the column of the organizations and the purpose of the requests go;
the authorizations to send and the history of the sendings are lost.
"""

from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

ORGANIZATION = "organization_id = app_current_org()"
PERSONAL = "user_id = app_current_user()"

PURPOSES = "'read', 'export'"
CONNECTION_STATUSES = "'connected', 'reconnect_required'"  # those of `drive_connections`
KINDS = "'document', 'spreadsheet'"
OUTCOMES = "'created', 'refused', 'unreachable', 'uncertain'"

RUN_KEY = "uq_workflow_runs_organization_id_id"

EXPORT_CONNECTIONS = f"""
    CREATE TABLE drive_export_connections (
        user_id uuid NOT NULL,
        connection_id uuid NOT NULL,
        google_sub text NOT NULL,
        google_email text NOT NULL,
        refresh_token_ciphertext bytea NOT NULL,
        status text NOT NULL,
        granted_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL,
        CONSTRAINT pk_drive_export_connections PRIMARY KEY (user_id),
        CONSTRAINT uq_drive_export_connections_connection_id UNIQUE (connection_id),
        CONSTRAINT fk_drive_export_connections_user_id_users
            FOREIGN KEY (user_id) REFERENCES users (id),
        CONSTRAINT ck_drive_export_connections_status CHECK (status IN ({CONNECTION_STATUSES}))
    )
"""

RESULT_EXPORTS = f"""
    CREATE TABLE result_exports (
        id uuid NOT NULL,
        organization_id uuid NOT NULL,
        user_id uuid NOT NULL,
        run_id uuid NOT NULL,
        confirmation_id uuid NOT NULL,
        kind text NOT NULL,
        outcome text,
        started_at timestamptz NOT NULL,
        finished_at timestamptz,
        CONSTRAINT pk_result_exports PRIMARY KEY (id),
        CONSTRAINT uq_result_exports_confirmation_id UNIQUE (confirmation_id),
        CONSTRAINT fk_result_exports_organization_id_workflow_runs
            FOREIGN KEY (organization_id, run_id)
            REFERENCES workflow_runs (organization_id, id) ON DELETE CASCADE,
        CONSTRAINT fk_result_exports_user_id_users FOREIGN KEY (user_id) REFERENCES users (id),
        CONSTRAINT ck_result_exports_kind CHECK (kind IN ({KINDS})),
        CONSTRAINT ck_result_exports_outcome
            CHECK (outcome IS NULL OR outcome IN ({OUTCOMES})),
        CONSTRAINT ck_result_exports_finished CHECK (
            (outcome IS NULL) = (finished_at IS NULL)
            AND (finished_at IS NULL OR finished_at >= started_at)
        )
    )
"""


def _force_rls(table: str, policy: str, condition: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {policy} ON {table} TO forge_app "
        f"USING ({condition}) WITH CHECK ({condition})"
    )


def upgrade() -> None:
    op.execute(
        "ALTER TABLE drive_authorization_requests "
        "ADD COLUMN purpose text NOT NULL DEFAULT 'read', "
        f"ADD CONSTRAINT ck_drive_authorization_requests_purpose CHECK (purpose IN ({PURPOSES}))"
    )

    op.execute(EXPORT_CONNECTIONS)
    _force_rls("drive_export_connections", "app_personal_isolation", PERSONAL)
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON drive_export_connections TO forge_app")

    op.execute(f"ALTER TABLE workflow_runs ADD CONSTRAINT {RUN_KEY} UNIQUE (organization_id, id)")
    op.execute(RESULT_EXPORTS)
    _force_rls("result_exports", "app_org_isolation", ORGANIZATION)
    op.execute("GRANT SELECT, INSERT, UPDATE (outcome, finished_at) ON result_exports TO forge_app")
    # The sendings of a run: the one in progress (FR-6), and the CASCADE of a deleted run.
    op.execute(
        "CREATE INDEX ix_result_exports_organization_id_run_id "
        "ON result_exports (organization_id, run_id)"
    )

    op.execute(
        "ALTER TABLE organizations ADD COLUMN result_export_enabled boolean NOT NULL DEFAULT true"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE organizations DROP COLUMN result_export_enabled")
    # Policies, grants (column grants included) and indexes go with their tables.
    op.execute("DROP TABLE result_exports")
    op.execute(f"ALTER TABLE workflow_runs DROP CONSTRAINT {RUN_KEY}")
    op.execute("DROP TABLE drive_export_connections")
    op.execute(
        "ALTER TABLE drive_authorization_requests "
        "DROP CONSTRAINT ck_drive_authorization_requests_purpose, DROP COLUMN purpose"
    )
