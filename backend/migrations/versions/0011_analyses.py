"""Analyses of the Analyst agent: the plan, its approval and its documents (spec 012).

Revision ID: 0011
Revises: 0010

Explicit SQL only (ADR-0003, ADR-0014).

- `analyses`: one request to the Analyst, in a conversation of its person. It holds the request,
  its rewording (written before any document is read), the announced maximum and the status: the
  approval is the move from `pending` to `running`, once. No document name, no document text and
  no working note is ever stored here (FR-22). `lease_expires_at` is set while the analysis runs,
  and only then. `message_id` names the recorded answer, without a foreign key.
- `analysis_documents`: the documents of the plan, by identifier, with the share of each one and
  how it was read. No foreign key to `documents`, as for `conversation_knowledge_bases`: every
  reading goes through the filtered query again, so a foreign identifier would give nothing.
- Two partial unique indexes: one running analysis per person and organization (FR-13), one plan
  waiting per conversation (FR-5).

Both tables, in this same revision: `organization_id` and `user_id`, ENABLE + FORCE ROW LEVEL
SECURITY, the policy TO forge_app « organization AND owner » (USING and WITH CHECK) as for
`conversations`, and its grants (plan « RLS et droits »). forge_app may change only the listed
columns: neither the request, nor the maximum, nor a document of a plan already shown. No DELETE,
no SECURITY DEFINER function. forge_worker, forge_dispatcher and forge_self_reader have nothing
here. Cascades run as the table owner.
"""

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

OWNER_POLICY = "organization_id = app_current_org() AND user_id = app_current_user()"

# In creation order.
TABLES = {
    "analyses": """
        CREATE TABLE analyses (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            user_id uuid NOT NULL,
            conversation_id uuid NOT NULL,
            request text NOT NULL,
            understanding text NOT NULL,
            status text NOT NULL,
            searches_used integer NOT NULL,
            spent_micros bigint NOT NULL,
            max_cost_micros bigint NOT NULL,
            limits text[] NOT NULL,
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            lease_expires_at timestamptz,
            finished_at timestamptz,
            message_id uuid,
            CONSTRAINT pk_analyses PRIMARY KEY (id),
            CONSTRAINT uq_analyses_organization_id_user_id_id
                UNIQUE (organization_id, user_id, id),
            CONSTRAINT fk_analyses_organization_id_conversations
                FOREIGN KEY (organization_id, user_id, conversation_id)
                REFERENCES conversations (organization_id, user_id, id) ON DELETE CASCADE,
            CONSTRAINT ck_analyses_request_length
                CHECK (char_length(request) BETWEEN 1 AND 2000),
            CONSTRAINT ck_analyses_understanding_length
                CHECK (char_length(understanding) <= 1000),
            CONSTRAINT ck_analyses_status CHECK (status IN (
                'pending', 'running', 'refused', 'abandoned', 'empty', 'completed',
                'interrupted', 'failed'
            )),
            CONSTRAINT ck_analyses_lease
                CHECK ((lease_expires_at IS NOT NULL) = (status = 'running')),
            CONSTRAINT ck_analyses_searches_used CHECK (searches_used BETWEEN 0 AND 20),
            CONSTRAINT ck_analyses_costs CHECK (spent_micros >= 0 AND max_cost_micros >= 0),
            CONSTRAINT ck_analyses_limits CHECK (
                limits <@ ARRAY['documents', 'volume', 'searches', 'duration', 'cost']::text[]
            )
        )
    """,
    "analysis_documents": """
        CREATE TABLE analysis_documents (
            organization_id uuid NOT NULL,
            user_id uuid NOT NULL,
            analysis_id uuid NOT NULL,
            document_id uuid NOT NULL,
            knowledge_base_id uuid NOT NULL,
            position integer NOT NULL,
            planned_characters integer NOT NULL,
            total_characters integer NOT NULL,
            reading text NOT NULL,
            CONSTRAINT pk_analysis_documents PRIMARY KEY (analysis_id, document_id),
            CONSTRAINT fk_analysis_documents_organization_id_analyses
                FOREIGN KEY (organization_id, user_id, analysis_id)
                REFERENCES analyses (organization_id, user_id, id) ON DELETE CASCADE,
            CONSTRAINT ck_analysis_documents_counters CHECK (
                position >= 0 AND planned_characters >= 0 AND total_characters >= 0
            ),
            CONSTRAINT ck_analysis_documents_reading
                CHECK (reading IN ('planned', 'removed', 'full', 'partial', 'unread'))
        )
    """,
}
APP_GRANTS = {
    "analyses": (
        "SELECT, INSERT, UPDATE (status, limits, lease_expires_at, finished_at, message_id)"
    ),
    "analysis_documents": "SELECT, INSERT, UPDATE (reading)",
}


def upgrade() -> None:
    for table, definition in TABLES.items():
        op.execute(definition)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY app_owner_isolation ON {table} TO forge_app "
            f"USING ({OWNER_POLICY}) WITH CHECK ({OWNER_POLICY})"
        )
        op.execute(f"GRANT {APP_GRANTS[table]} ON {table} TO forge_app")
    op.execute(
        "CREATE UNIQUE INDEX uq_analyses_running ON analyses (organization_id, user_id) "
        "WHERE status = 'running'"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_analyses_pending ON analyses (conversation_id) "
        "WHERE status = 'pending'"
    )


def downgrade() -> None:
    # Policies, grants, constraints and indexes go with their tables. The conversations with the
    # Analyst stay, out of reach of the previous code, which knows no agent of that name.
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table}")
