"""Conversation persistence (spec 004).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-02

Explicit SQL only (ADR-0003, ADR-0005, plan P17).

- `conversation_knowledge_bases`: the bases chosen when a RAG conversation started (FR-46). No
  foreign key to `knowledge_bases`: a deleted base still counts in « N of M bases » (AC-43); the
  row holds identifiers only.
- `conversation_messages`: the RAG conversation's memory (FR-61, FR-62): the question, or the
  displayed (verified) answer, its outcome and its citations as references only
  (`{n, chunk_id, document_id, knowledge_base_id, address}`). A CHECK refuses any other key in a
  citation (or in its address), so that no passage text nor document name can be stored there
  (AC-44, AC-62, defence in depth).
- `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`: the `assistant` agent's
  `AsyncPostgresSaver` (langgraph-checkpoint-postgres 3.2.1). Their DDL is the library's
  `MIGRATIONS`, copied (`CHECKPOINT_MIGRATIONS`, entry by entry), without `CONCURRENTLY` (useless
  on empty tables, and refused inside the revision's transaction); entry 0
  (`checkpoint_migrations`) is not created: `setup()` is never called, and forge_app may not
  create anything. `tests/db/test_migrations.py::test_checkpoint_schema_matches_library_migrations`
  compares them with the installed library. Added: `organization_id` and `user_id`, GENERATED
  from the thread key `org/user/conversation` (the checkpointer writes the key only), and a CHECK
  on the key's canonical form (three lowercase UUIDs): a malformed key is refused.
- `conversations`: `UNIQUE (organization_id, user_id, id)`, target of the composite foreign keys
  of the two conversation tables (a row always belongs to its conversation's organization and
  owner). Columns and grants unchanged (still no UPDATE for forge_app).

Every new table, in this same revision: `organization_id` (and `user_id`), ENABLE + FORCE ROW
LEVEL SECURITY, a policy TO forge_app « organization AND owner » (USING and WITH CHECK), as for
`conversations` (a conversation is visible to its owner only), and its grants (plan « RLS et
droits »). Nothing for forge_worker nor forge_dispatcher.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER_POLICY = "organization_id = app_current_org() AND user_id = app_current_user()"

CONVERSATIONS_TARGET = "uq_conversations_organization_id_user_id_id"

# --- Conversation bases and RAG messages ------------------------------------------------------

RAG_OUTCOMES = "'answered', 'not_found', 'no_source', 'no_documents'"
# The only keys of a stored citation, and of its address (plan « Conversations et mémoire »).
CITATION_KEYS = ("n", "chunk_id", "document_id", "knowledge_base_id", "address")
ADDRESS_KEYS = ("location_kind", "page_start", "page_end", "heading_path")
PARTIAL_ACCESS_KEYS = ("readable", "total")


def _only_keys(path: str, keys: Sequence[str]) -> str:
    """A jsonpath that finds any key, under `path`, outside `keys`."""
    condition = " && ".join(f'@.key != "{key}"' for key in keys)
    return f"{path}.keyvalue() ? ({condition})"


def _absent(column: str, jsonpath: str) -> str:
    # silent => true: an item method applied to the wrong type (keyvalue() of a scalar) gives NULL
    # instead of raising; each such case is refused by a type check of the same AND (false AND
    # NULL is false).
    return f"NOT jsonb_path_exists({column}, '{jsonpath}', '{{}}', true)"


# `strict` for the elements: `lax` would unwrap a nested array (`[[{...}]]`) and check its
# objects instead. `lax` for the optional address (a missing key finds nothing), whose type is
# read with .type(), which never unwraps.
CITATIONS_CHECK = " AND ".join(
    (
        "jsonb_typeof(citations) = 'array'",
        _absent("citations", 'strict $[*] ? (@.type() != "object")'),
        _absent("citations", _only_keys("strict $[*]", CITATION_KEYS)),
        _absent("citations", 'lax $[*].address.type() ? (@ != "object")'),
        _absent("citations", _only_keys("lax $[*].address", ADDRESS_KEYS)),
    )
)
PARTIAL_ACCESS_CHECK = (
    "partial_access IS NULL OR (jsonb_typeof(partial_access) = 'object' AND "
    + _absent("partial_access", _only_keys("strict $", PARTIAL_ACCESS_KEYS))
    + ")"
)

CONVERSATION_TABLES = {
    "conversation_knowledge_bases": """
        CREATE TABLE conversation_knowledge_bases (
            organization_id uuid NOT NULL,
            conversation_id uuid NOT NULL,
            user_id uuid NOT NULL,
            knowledge_base_id uuid NOT NULL,
            CONSTRAINT pk_conversation_knowledge_bases
                PRIMARY KEY (conversation_id, knowledge_base_id),
            CONSTRAINT fk_conversation_knowledge_bases_organization_id_conversations
                FOREIGN KEY (organization_id, user_id, conversation_id)
                REFERENCES conversations (organization_id, user_id, id) ON DELETE CASCADE
        )
    """,
    "conversation_messages": f"""
        CREATE TABLE conversation_messages (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            conversation_id uuid NOT NULL,
            user_id uuid NOT NULL,
            seq integer NOT NULL,
            role text NOT NULL,
            content text NOT NULL,
            outcome text,
            citations jsonb NOT NULL,
            partial_access jsonb,
            created_at timestamptz NOT NULL,
            CONSTRAINT pk_conversation_messages PRIMARY KEY (id),
            CONSTRAINT uq_conversation_messages_conversation_id_seq UNIQUE (conversation_id, seq),
            CONSTRAINT fk_conversation_messages_organization_id_conversations
                FOREIGN KEY (organization_id, user_id, conversation_id)
                REFERENCES conversations (organization_id, user_id, id) ON DELETE CASCADE,
            CONSTRAINT ck_conversation_messages_role CHECK (role IN ('user', 'assistant')),
            CONSTRAINT ck_conversation_messages_outcome CHECK (
                (role = 'assistant') = (outcome IS NOT NULL)
                AND (outcome IS NULL OR outcome IN ({RAG_OUTCOMES}))
            ),
            CONSTRAINT ck_conversation_messages_seq CHECK (seq >= 0),
            CONSTRAINT ck_conversation_messages_citations CHECK (
                {CITATIONS_CHECK}
                AND (role = 'assistant' OR citations = '[]'::jsonb)
            ),
            CONSTRAINT ck_conversation_messages_partial_access CHECK ({PARTIAL_ACCESS_CHECK})
        )
    """,
}
CONVERSATION_GRANTS = "SELECT, INSERT"  # memory is appended, never rewritten

# --- Checkpoint tables (langgraph-checkpoint-postgres 3.2.1) ---------------------------------

# One entry per entry of `langgraph.checkpoint.postgres.base.MIGRATIONS` (3.2.1: ten), in the same
# order: the library's text, `CONCURRENTLY` removed; None for the one not reproduced.
CHECKPOINT_MIGRATIONS: tuple[str | None, ...] = (
    None,  # 0: checkpoint_migrations (the library's own bookkeeping; setup() is never called)
    """CREATE TABLE IF NOT EXISTS checkpoints (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    parent_checkpoint_id TEXT,
    type TEXT,
    checkpoint JSONB NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);""",
    """CREATE TABLE IF NOT EXISTS checkpoint_blobs (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    channel TEXT NOT NULL,
    version TEXT NOT NULL,
    type TEXT NOT NULL,
    blob BYTEA,
    PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
);""",
    """CREATE TABLE IF NOT EXISTS checkpoint_writes (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    idx INTEGER NOT NULL,
    channel TEXT NOT NULL,
    type TEXT,
    blob BYTEA NOT NULL,
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);""",
    "ALTER TABLE checkpoint_blobs ALTER COLUMN blob DROP not null;",
    "SELECT 1;",
    """
    CREATE INDEX IF NOT EXISTS checkpoints_thread_id_idx ON checkpoints(thread_id);
    """,
    """
    CREATE INDEX IF NOT EXISTS checkpoint_blobs_thread_id_idx ON checkpoint_blobs(thread_id);
    """,
    """
    CREATE INDEX IF NOT EXISTS checkpoint_writes_thread_id_idx ON checkpoint_writes(thread_id);
    """,
    "ALTER TABLE checkpoint_writes ADD COLUMN IF NOT EXISTS task_path TEXT NOT NULL DEFAULT '';",
)
CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")
CHECKPOINT_GRANTS = "SELECT, INSERT, UPDATE, DELETE"  # upserts, and the thread's deletion

# The thread key `f"{organization_id}/{user_id}/{conversation_id}"`, canonical (lowercase) UUIDs.
UUID_PATTERN = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
THREAD_KEY_PATTERN = f"^{UUID_PATTERN}/{UUID_PATTERN}/{UUID_PATTERN}$"


def _add_thread_owner(table: str) -> None:
    """`organization_id` and `user_id` derived from the thread key, and the key's form."""
    for column, segment in (("organization_id", 1), ("user_id", 2)):
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN {column} uuid "
            f"GENERATED ALWAYS AS (split_part(thread_id, '/', {segment})::uuid) STORED NOT NULL"
        )
    op.execute(
        f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_thread_id "
        f"CHECK (thread_id ~ '{THREAD_KEY_PATTERN}')"
    )


def _protect(table: str, grants: str) -> None:
    """RLS enabled and forced, the « organization and owner » policy TO forge_app, its grants."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY app_owner_isolation ON {table} TO forge_app "
        f"USING ({OWNER_POLICY}) WITH CHECK ({OWNER_POLICY})"
    )
    op.execute(f"GRANT {grants} ON {table} TO forge_app")


def upgrade() -> None:
    op.execute(
        f"ALTER TABLE conversations ADD CONSTRAINT {CONVERSATIONS_TARGET} "
        "UNIQUE (organization_id, user_id, id)"
    )
    for table, ddl in CONVERSATION_TABLES.items():
        op.execute(ddl)
        _protect(table, CONVERSATION_GRANTS)

    for ddl in CHECKPOINT_MIGRATIONS:
        if ddl is not None:
            op.execute(ddl)
    for table in CHECKPOINT_TABLES:
        _add_thread_owner(table)
        _protect(table, CHECKPOINT_GRANTS)


def downgrade() -> None:
    # Policies, grants, constraints and indexes go with their tables.
    for table in reversed(CHECKPOINT_TABLES):
        op.execute(f"DROP TABLE {table}")
    for table in reversed(CONVERSATION_TABLES):
        op.execute(f"DROP TABLE {table}")
    op.execute(f"ALTER TABLE conversations DROP CONSTRAINT {CONVERSATIONS_TARGET}")
