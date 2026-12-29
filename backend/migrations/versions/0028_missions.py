"""Missions: a plan proposed by a model, approved, then run by code (spec 033, ADR-0026).

Revision ID: 0028
Revises: 0027

- `missions`: one request, in a conversation of its person: what was asked, the plan as it was
  shown, and where its tasks are. `plan` holds no text of a document: the preparation is given
  none. `readings` names documents by identifier. The approval is the move from `pending` to
  `running`, once. The notes and the texts of the tasks are never stored (FR-25).
- Like `analyses` (0011): RLS forced, the policy « organization AND owner » TO forge_app, which may
  change the columns of the state only, never what was asked nor the plan shown; no DELETE; gone
  with its conversation. One running Mission per person and organization, one that waits per
  conversation.
- `app_read_support_sheet` (0027) names this agent in the errors, instead of « configured ».
"""

from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

OWNER_POLICY = "organization_id = app_current_org() AND user_id = app_current_user()"
STATE_COLUMNS = (
    "status, task_states, readings, limits, label, lease_expires_at, finished_at, message_id"
)

SHEET = "public.app_read_support_sheet(uuid, text, timestamptz)"
AGENTS_0027 = "('assistant', 'rag', 'analyst')"
AGENTS_0028 = "('assistant', 'rag', 'analyst', 'mission')"


def _name_agents(before: str, after: str) -> None:
    """The same function, but for its list of agents."""
    quoted = [text.replace("'", "''") for text in (before, after)]
    op.execute("GRANT CREATE ON SCHEMA public TO forge_support")
    op.execute("SET ROLE forge_support")
    op.execute(f"""
        DO $do$ BEGIN
            EXECUTE replace(pg_get_functiondef('{SHEET}'::regprocedure), '{quoted[0]}',
                            '{quoted[1]}');
        END $do$
    """)
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_support")


def upgrade() -> None:
    op.execute("""
        CREATE TABLE missions (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            user_id uuid NOT NULL,
            conversation_id uuid NOT NULL,
            request text NOT NULL,
            full_request text NOT NULL,
            asked boolean NOT NULL,
            plan jsonb NOT NULL,
            status text NOT NULL,
            task_states text[] NOT NULL,
            readings jsonb NOT NULL,
            limits text[] NOT NULL,
            label text,
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            lease_expires_at timestamptz,
            finished_at timestamptz,
            message_id uuid,
            CONSTRAINT pk_missions PRIMARY KEY (id),
            CONSTRAINT fk_missions_organization_id_conversations
                FOREIGN KEY (organization_id, user_id, conversation_id)
                REFERENCES conversations (organization_id, user_id, id) ON DELETE CASCADE,
            CONSTRAINT ck_missions_requests CHECK (
                char_length(request) BETWEEN 1 AND 2000
                AND char_length(full_request) BETWEEN 1 AND 8000
            ),
            CONSTRAINT ck_missions_plan CHECK (
                jsonb_typeof(plan) = 'object' AND pg_column_size(plan) <= 100000
            ),
            CONSTRAINT ck_missions_status CHECK (status IN (
                'asking', 'pending', 'simple', 'impossible', 'refused', 'abandoned', 'running',
                'completed', 'interrupted', 'failed'
            )),
            CONSTRAINT ck_missions_lease
                CHECK ((lease_expires_at IS NOT NULL) = (status = 'running')),
            CONSTRAINT ck_missions_task_states CHECK (
                cardinality(task_states) <= 8 AND task_states
                    <@ ARRAY['waiting', 'running', 'done', 'failed', 'skipped']::text[]
            ),
            CONSTRAINT ck_missions_readings CHECK (jsonb_typeof(readings) = 'array'),
            CONSTRAINT ck_missions_limits
                CHECK (limits <@ ARRAY['documents', 'volume', 'duration', 'cost']::text[]),
            CONSTRAINT ck_missions_label CHECK (
                label IS NULL OR label IN ('public', 'private_standard', 'private_confidential')
            )
        )
    """)
    op.execute("ALTER TABLE missions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE missions FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY app_owner_isolation ON missions TO forge_app "
        f"USING ({OWNER_POLICY}) WITH CHECK ({OWNER_POLICY})"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE ({STATE_COLUMNS}) ON missions TO forge_app")
    op.execute("CREATE INDEX ix_missions_conversation_id ON missions (conversation_id)")
    op.execute(
        "CREATE UNIQUE INDEX uq_missions_running ON missions (organization_id, user_id) "
        "WHERE status = 'running'"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_missions_waiting ON missions (conversation_id) "
        "WHERE status IN ('asking', 'pending')"
    )
    _name_agents(AGENTS_0027, AGENTS_0028)


def downgrade() -> None:
    # The conversations stay, out of reach of the previous code, which knows no agent of that name.
    _name_agents(AGENTS_0028, AGENTS_0027)
    op.execute("DROP TABLE missions")
