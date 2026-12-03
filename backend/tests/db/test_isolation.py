"""Row-level security leak tests (constitution X; AC-42 to AC-45), as `forge_app`.

Every query here is written WITHOUT an organization filter, on purpose: only RLS stands
between Acme's context and Globex's rows.
"""

import uuid
from dataclasses import dataclass

import psycopg
import pytest
from psycopg import errors, sql

from tests.conftest import connect_test_database
from tests.db.conftest import (
    APP_GENERIC_EXCLUDED,
    CHECKPOINT_TABLES,
    DEFAULT_MODEL_ID,
    ORG_TABLES,
    TwoOrgs,
    insert,
    insert_user,
    org_row,
    set_context,
    thread_key,
    vector_literal,
)


@dataclass(frozen=True)
class Writes:
    """A harmless unfiltered UPDATE, and which writes forge_app is granted on the table."""

    update_set: str
    can_update: bool
    can_delete: bool
    # Tables whose rows reference this one without CASCADE: emptied first (in Acme's context).
    dependents: tuple[str, ...] = ()


WRITES = {
    "organizations": Writes("name = 'hacked'", can_update=True, can_delete=False),
    # A membership still used by a base membership cannot be deleted (no CASCADE, spec 004).
    "memberships": Writes(
        "role = 'guest'",
        can_update=True,
        can_delete=True,
        dependents=("knowledge_base_members",),
    ),
    "invitations": Writes("status = 'revoked'", can_update=True, can_delete=False),
    "conversations": Writes("agent_name = 'hacked'", can_update=False, can_delete=False),
    "audit_events": Writes("action = 'hacked'", can_update=False, can_delete=False),
    # Spec 004 (migration 0004).
    "knowledge_bases": Writes("name = 'hacked'", can_update=True, can_delete=True),
    "knowledge_base_members": Writes("role = 'reader'", can_update=True, can_delete=True),
    # The API never changes a document (the worker does); it deletes it (with its job).
    "documents": Writes("status = 'error'", can_update=False, can_delete=True),
    # Migration 0005: a conversation's memory is appended, never rewritten.
    "conversation_knowledge_bases": Writes(
        "knowledge_base_id = knowledge_base_id", can_update=False, can_delete=False
    ),
    "conversation_messages": Writes("content = 'hacked'", can_update=False, can_delete=False),
}
# `ingestion_jobs` (forge_app may only INSERT there), `chunks` (forge_app may only SELECT) and
# the checkpoint tables (generated organization column): these tests skip them; their isolation
# is proven by `test_new_tables_leak[<table>-app]` and `[<table>-worker]`.
assert WRITES.keys() == ORG_TABLES.keys() - APP_GENERIC_EXCLUDED

TABLES = sorted(WRITES)


def org_values(conn: psycopg.Connection, table: str) -> list[uuid.UUID]:
    """Organization of every row of `table` visible to `conn`, with no filter."""
    query = sql.SQL("SELECT {} FROM {}").format(
        sql.Identifier(ORG_TABLES[table]), sql.Identifier(table)
    )
    return [row[0] for row in conn.execute(query).fetchall()]


def fingerprint(conn: psycopg.Connection, table: str) -> list[tuple[object, ...]]:
    query = sql.SQL("SELECT * FROM {} ORDER BY 1, 2").format(sql.Identifier(table))
    return conn.execute(query).fetchall()


@pytest.mark.parametrize("table", TABLES)
def test_unfiltered_select_sees_only_active_org(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, table: str
) -> None:
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert org_values(pg_app, table) == [two_orgs.acme]
    pg_app.rollback()

    set_context(pg_app, org=two_orgs.globex, user=two_orgs.gina)
    assert org_values(pg_app, table) == [two_orgs.globex]


@pytest.mark.parametrize("table", TABLES)
def test_unfiltered_update_delete_cannot_touch_other_org(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, table: str
) -> None:
    writes = WRITES[table]
    set_context(pg_app, org=two_orgs.globex, user=two_orgs.gina)
    globex_before = fingerprint(pg_app, table)
    pg_app.rollback()

    for dependent in writes.dependents:
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        pg_app.execute(sql.SQL("DELETE FROM {}").format(sql.Identifier(dependent)))
        pg_app.commit()

    update = sql.SQL("UPDATE {} SET " + writes.update_set).format(sql.Identifier(table))
    delete = sql.SQL("DELETE FROM {}").format(sql.Identifier(table))
    for statement, allowed in ((update, writes.can_update), (delete, writes.can_delete)):
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        if allowed:
            cursor = pg_app.execute(statement)
            assert cursor.rowcount == 1  # Acme's row only
            pg_app.commit()
        else:
            with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
                pg_app.execute(statement)
            pg_app.rollback()

    set_context(pg_app, org=two_orgs.globex, user=two_orgs.gina)
    assert fingerprint(pg_app, table) == globex_before


@pytest.mark.parametrize("table", TABLES)
def test_insert_or_move_row_into_other_org_is_rejected(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, table: str
) -> None:
    acme, globex = two_orgs.acme, two_orgs.globex
    org_column = ORG_TABLES[table]

    # Insert, from Acme's context, a row that belongs to Globex (or to a new organization).
    set_context(pg_app, org=acme, user=two_orgs.alice)
    target = uuid.uuid4() if table == "organizations" else globex
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        insert(pg_app, table, org_row(table, target, two_orgs.alice))
    pg_app.rollback()

    # Move Acme's row to Globex.
    set_context(pg_app, org=acme, user=two_orgs.alice)
    move = sql.SQL("UPDATE {} SET {} = %s").format(
        sql.Identifier(table), sql.Identifier(org_column)
    )
    expected = "row-level security" if WRITES[table].can_update else "permission denied"
    with pytest.raises(errors.InsufficientPrivilege, match=expected):
        pg_app.execute(move, (globex,))
    pg_app.rollback()

    set_context(pg_app, org=globex, user=two_orgs.gina)
    assert org_values(pg_app, table) == [globex]


@pytest.mark.parametrize("table", TABLES)
def test_no_context_returns_no_rows(two_orgs: TwoOrgs, table: str) -> None:
    with connect_test_database("TEST_DATABASE_URL") as fresh:  # never had any context
        assert org_values(fresh, table) == []
        with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
            insert(fresh, table, org_row(table, two_orgs.acme, two_orgs.alice))
        fresh.rollback()


def test_reused_connection_after_transaction_returns_no_rows(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert org_values(pg_app, "organizations") == [two_orgs.acme]
    pg_app.commit()

    # Same connection, next transaction: the local settings now read '' (not NULL).
    settings = pg_app.execute(
        "SELECT current_setting('app.organization_id', true), current_setting('app.user_id', true)"
    ).fetchone()
    assert settings == ("", "")
    for table in TABLES:
        assert org_values(pg_app, table) == [], table


def test_conversation_visible_only_to_its_owner_user(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    bob = insert_user(pg_app, "Bob")
    set_context(pg_app, org=two_orgs.acme, user=bob)
    insert(pg_app, "memberships", org_row("memberships", two_orgs.acme, bob, role="admin"))
    pg_app.commit()

    # Same organization, another user (even an Admin): Alice's conversation is invisible...
    set_context(pg_app, org=two_orgs.acme, user=bob)
    assert org_values(pg_app, "conversations") == []
    # ... and Bob cannot create a conversation in Alice's name.
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        insert(pg_app, "conversations", org_row("conversations", two_orgs.acme, two_orgs.alice))
    pg_app.rollback()

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert org_values(pg_app, "conversations") == [two_orgs.acme]


# --- Spec 003: model rules (AC-15) -----------------------------------------------------------
# The rules are two columns of `organizations` (plan P8, R1): « a rule of Globex » is Globex's row.

GEMINI = "google_genai:gemini-3.5-flash"
GPT = "openai:gpt-5.5"
GLOBEX_RULES = ([DEFAULT_MODEL_ID, GEMINI], GEMINI)


def model_rules(conn: psycopg.Connection) -> list[tuple[object, ...]]:
    """Every row's rules visible to `conn`, with no filter."""
    query = "SELECT id, allowed_model_ids, default_model_id FROM organizations ORDER BY id"
    return conn.execute(query).fetchall()


def set_globex_rules(two_orgs: TwoOrgs, conn: psycopg.Connection) -> None:
    """Rules of Globex that differ from Acme's, written as forge_app under Globex's context."""
    set_context(conn, org=two_orgs.globex, user=two_orgs.gina)
    conn.execute(
        "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s WHERE id = %s",
        (*GLOBEX_RULES, two_orgs.globex),
    )
    conn.commit()


def assert_globex_rules_unchanged(two_orgs: TwoOrgs, conn: psycopg.Connection) -> None:
    set_context(conn, org=two_orgs.globex, user=two_orgs.gina)
    assert model_rules(conn) == [(two_orgs.globex, *GLOBEX_RULES)]
    conn.rollback()


def test_unfiltered_queries_on_model_rules_stay_in_active_org(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    """AC-15: an unfiltered read and an unfiltered update of the rules, in Acme's context, only
    see and touch Acme's rules."""
    set_globex_rules(two_orgs, pg_app)

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert model_rules(pg_app) == [(two_orgs.acme, [DEFAULT_MODEL_ID], DEFAULT_MODEL_ID)]
    cursor = pg_app.execute(
        "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s", ([GPT], GPT)
    )
    assert cursor.rowcount == 1  # Acme's row only
    pg_app.commit()

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert model_rules(pg_app) == [(two_orgs.acme, [GPT], GPT)]
    pg_app.rollback()
    assert_globex_rules_unchanged(two_orgs, pg_app)


def test_model_rules_cannot_be_written_into_other_org(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    """AC-15: from Acme's context, no write reaches Globex's rules. An UPDATE aimed at Globex
    changes nothing; inserting an organization (new id, or Globex's id, upsert included) or moving
    Acme's row to Globex's id is refused by the policy's WITH CHECK; DELETE is not granted."""
    acme, globex, alice = two_orgs.acme, two_orgs.globex, two_orgs.alice
    set_globex_rules(two_orgs, pg_app)

    set_context(pg_app, org=acme, user=alice)
    cursor = pg_app.execute(
        "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s WHERE id = %s",
        ([GPT], GPT, globex),
    )
    assert cursor.rowcount == 0
    pg_app.commit()

    rules = {"allowed_model_ids": [GPT], "default_model_id": GPT}
    for target in (uuid.uuid4(), globex):
        set_context(pg_app, org=acme, user=alice)
        with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
            insert(pg_app, "organizations", org_row("organizations", target, alice, **rules))
        pg_app.rollback()

    set_context(pg_app, org=acme, user=alice)
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        pg_app.execute(
            "INSERT INTO organizations (id, name, created_at, allowed_model_ids, default_model_id)"
            " VALUES (%s, 'Globex', now(), %s, %s) ON CONFLICT (id) DO UPDATE"
            " SET allowed_model_ids = EXCLUDED.allowed_model_ids,"
            " default_model_id = EXCLUDED.default_model_id",
            (globex, [GPT], GPT),
        )
    pg_app.rollback()

    set_context(pg_app, org=acme, user=alice)
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        pg_app.execute(
            "UPDATE organizations SET id = %s, allowed_model_ids = %s, default_model_id = %s",
            (globex, [GPT], GPT),
        )
    pg_app.rollback()

    for statement, params in (
        ("DELETE FROM organizations", ()),
        ("DELETE FROM organizations WHERE id = %s", (globex,)),
    ):
        set_context(pg_app, org=acme, user=alice)
        with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
            pg_app.execute(statement, params)
        pg_app.rollback()

    assert_globex_rules_unchanged(two_orgs, pg_app)


# --- Spec 004: models permitted for confidential bases (AC-78, FR-53, FR-64) -----------------
# A third column of the rules (`organizations.confidential_model_ids`, migration 0004).

LOCAL = "ollama:qwen3:1.7b"


def confidential_rules(conn: psycopg.Connection) -> list[tuple[object, ...]]:
    query = "SELECT id, confidential_model_ids FROM organizations ORDER BY id"
    return conn.execute(query).fetchall()


def test_unfiltered_queries_on_confidential_rules_stay_in_active_org(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    """In Acme's context, an unfiltered read of the confidential rules sees Acme's only, and an
    unfiltered update (or one aimed at Globex) touches Acme's only."""
    acme, globex = two_orgs.acme, two_orgs.globex
    globex_confidential = [DEFAULT_MODEL_ID, LOCAL]
    set_context(pg_app, org=globex, user=two_orgs.gina)
    pg_app.execute(
        "UPDATE organizations SET allowed_model_ids = %s, confidential_model_ids = %s",
        ([DEFAULT_MODEL_ID, LOCAL], globex_confidential),
    )
    pg_app.commit()

    set_context(pg_app, org=acme, user=two_orgs.alice)
    assert confidential_rules(pg_app) == [(acme, [])]
    cursor = pg_app.execute("UPDATE organizations SET confidential_model_ids = allowed_model_ids")
    assert cursor.rowcount == 1  # Acme's row only
    pg_app.commit()

    set_context(pg_app, org=acme, user=two_orgs.alice)
    aimed = pg_app.execute(
        "UPDATE organizations SET confidential_model_ids = '{}' WHERE id = %s", (globex,)
    )
    assert aimed.rowcount == 0
    assert confidential_rules(pg_app) == [(acme, [DEFAULT_MODEL_ID])]
    pg_app.commit()

    set_context(pg_app, org=globex, user=two_orgs.gina)
    assert confidential_rules(pg_app) == [(globex, globex_confidential)]


# --- Spec 004: leak test of each new table, per database role (AC-78, FR-64) ------------------
# `app` = forge_app (the API), `worker` = forge_worker (the ingestion worker, which works under
# the organization of the job it processes).


@dataclass(frozen=True)
class Access:
    """What a role is granted on a table (plan « RLS et droits »), and a harmless unfiltered
    UPDATE (None: no UPDATE)."""

    update_set: str | None
    can_insert: bool
    can_delete: bool
    can_select: bool = True
    # Rows visible to their owner only (organization AND user), like `conversations`.
    owner_only: bool = False


NEW_TABLE_ACCESS: dict[tuple[str, str], Access] = {
    ("knowledge_bases", "app"): Access("name = 'hacked'", can_insert=True, can_delete=True),
    ("knowledge_base_members", "app"): Access("role = 'reader'", can_insert=True, can_delete=True),
    ("documents", "app"): Access(None, can_insert=True, can_delete=True),
    ("documents", "worker"): Access("status = 'processing'", can_insert=False, can_delete=False),
    ("ingestion_jobs", "app"): Access(None, can_insert=True, can_delete=False, can_select=False),
    ("ingestion_jobs", "worker"): Access(
        "attempts = attempts + 1", can_insert=False, can_delete=True
    ),
    # Passages: read by the API (search), written and replaced by the worker only.
    ("chunks", "app"): Access(None, can_insert=False, can_delete=False),
    ("chunks", "worker"): Access(None, can_insert=True, can_delete=True),
    # Migration 0005 (forge_app only; the worker has nothing there).
    ("conversation_knowledge_bases", "app"): Access(
        None, can_insert=True, can_delete=False, owner_only=True
    ),
    ("conversation_messages", "app"): Access(
        None, can_insert=True, can_delete=False, owner_only=True
    ),
    ("checkpoints", "app"): Access(
        "parent_checkpoint_id = NULL", can_insert=True, can_delete=True, owner_only=True
    ),
    ("checkpoint_blobs", "app"): Access(
        "type = 'hacked'", can_insert=True, can_delete=True, owner_only=True
    ),
    ("checkpoint_writes", "app"): Access(
        "channel = 'hacked'", can_insert=True, can_delete=True, owner_only=True
    ),
}
ROLE_URLS = {"app": "TEST_DATABASE_URL", "worker": "TEST_DATABASE_WORKER_URL"}


def role_connection(role: str) -> psycopg.Connection:
    return connect_test_database(ROLE_URLS[role])


def globex_row(two_orgs: TwoOrgs, table: str) -> dict[str, object]:
    """A row of `table` attached to Globex (its real base or document when the table needs
    one)."""
    row = conversation_row(table, two_orgs.globex, two_orgs.gina, two_orgs.globex_conversation)
    if "knowledge_base_id" in row and table != "conversation_knowledge_bases":
        row["knowledge_base_id"] = two_orgs.globex_kb
    if table == "knowledge_base_members":
        row["user_id"] = insert_globex_member(two_orgs)
    if "document_id" in row:
        row["document_id"] = insert_globex_document(two_orgs)  # one job per document
    return row


def conversation_row(
    table: str, org: uuid.UUID, user: uuid.UUID, conversation: uuid.UUID
) -> dict[str, object]:
    """A new row of `table` for `user`; in a conversation table, one of `conversation` (a second
    message, another base, another checkpoint of the thread)."""
    row = org_row(table, org, user)
    if "conversation_id" in row:
        row["conversation_id"] = conversation
    if table == "conversation_messages":
        row["seq"] = 1
    if table in CHECKPOINT_TABLES:
        row["thread_id"] = thread_key(org, user, conversation)
    return row


def insert_globex_document(two_orgs: TwoOrgs) -> uuid.UUID:
    """A second document in Globex's base (which has no ingestion job yet)."""
    document = org_row(
        "documents", two_orgs.globex, two_orgs.gina, knowledge_base_id=two_orgs.globex_kb
    )
    with role_connection("app") as conn:
        set_context(conn, org=two_orgs.globex, user=two_orgs.gina)
        insert(conn, "documents", document)
    return document["id"]


def insert_globex_member(two_orgs: TwoOrgs) -> uuid.UUID:
    """A second member of Globex (who is not yet a member of Globex's base)."""
    with role_connection("app") as conn:
        greg = insert_user(conn, "Greg")
        set_context(conn, org=two_orgs.globex, user=two_orgs.gina)
        insert(conn, "memberships", org_row("memberships", two_orgs.globex, greg, role="member"))
    return greg


@pytest.mark.parametrize(("table", "role"), sorted(NEW_TABLE_ACCESS), ids=lambda value: str(value))
def test_new_tables_leak(two_orgs: TwoOrgs, table: str, role: str) -> None:
    """In Acme's context, with NO organization filter: reads, updates and deletes see and touch
    Acme's rows only; a row attached to Globex is refused by the policy's WITH CHECK."""
    access = NEW_TABLE_ACCESS[(table, role)]
    acme, globex = two_orgs.acme, two_orgs.globex
    to_globex = globex_row(two_orgs, table)
    # Globex's rows, as seen by a role that may read them (the worker for the jobs).
    observer = role if access.can_select else "worker"

    def globex_rows() -> list[tuple[object, ...]]:
        with role_connection(observer) as reader:
            set_context(reader, org=globex, user=two_orgs.gina)
            return fingerprint(reader, table)

    globex_before = globex_rows()
    assert globex_before != []
    with role_connection(role) as conn:
        # Read.
        set_context(conn, org=acme, user=two_orgs.alice)
        if access.can_select:
            assert org_values(conn, table) == [acme]
        else:
            with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
                org_values(conn, table)
        conn.rollback()

        if access.owner_only:
            # Same organization, another user: Alice's rows are invisible and out of reach, and
            # nothing can be written in her name.
            other = uuid.uuid4()
            set_context(conn, org=acme, user=other)
            assert org_values(conn, table) == []
            if access.update_set is not None:
                update = sql.SQL("UPDATE {} SET " + access.update_set)
                assert conn.execute(update.format(sql.Identifier(table))).rowcount == 0
            if access.can_delete:
                delete = sql.SQL("DELETE FROM {}").format(sql.Identifier(table))
                assert conn.execute(delete).rowcount == 0
            conn.rollback()
            set_context(conn, org=acme, user=other)
            alices = conversation_row(table, acme, two_orgs.alice, two_orgs.acme_conversation)
            with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
                insert(conn, table, alices)
            conn.rollback()
            set_context(conn, org=acme, user=two_orgs.alice)
            assert org_values(conn, table) == [acme]
            conn.rollback()

        # Update and delete, unfiltered: Acme's row only, or refused when not granted.
        statements = (
            (
                sql.SQL(
                    "UPDATE {} SET " + (access.update_set or "organization_id = organization_id")
                ),
                access.update_set is not None,
            ),
            (sql.SQL("DELETE FROM {}"), access.can_delete),
        )
        for statement, allowed in statements:
            set_context(conn, org=acme, user=two_orgs.alice)
            query = statement.format(sql.Identifier(table))
            if allowed:
                assert conn.execute(query).rowcount == 1  # Acme's row only
                conn.commit()
            else:
                with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
                    conn.execute(query)
                conn.rollback()

        # Create, in Acme's context, a row attached to Globex.
        set_context(conn, org=acme, user=two_orgs.alice)
        expected = "row-level security" if access.can_insert else "permission denied"
        with pytest.raises(errors.InsufficientPrivilege, match=expected):
            insert(conn, table, to_globex)
        conn.rollback()

    assert globex_rows() == globex_before


def test_base_delete_cascades_to_its_members(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> None:
    """Deleting a base (forge_app, under RLS) removes its members (composite FK, CASCADE), and
    nothing of Globex."""
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    pg_app.execute("DELETE FROM knowledge_bases WHERE id = %s", (two_orgs.acme_kb,))
    assert org_values(pg_app, "knowledge_base_members") == []
    pg_app.commit()

    set_context(pg_app, org=two_orgs.globex, user=two_orgs.gina)
    assert org_values(pg_app, "knowledge_base_members") == [two_orgs.globex]


def test_membership_still_used_by_a_base_cannot_be_deleted(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    """No CASCADE from `memberships`: leaving the organization must revoke the base memberships
    first (explicitly, with their audit entries); otherwise the deletion fails."""
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    with pytest.raises(errors.ForeignKeyViolation, match="knowledge_base_members"):
        pg_app.execute("DELETE FROM memberships WHERE user_id = %s", (two_orgs.alice,))
    pg_app.rollback()

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    pg_app.execute("DELETE FROM knowledge_base_members WHERE user_id = %s", (two_orgs.alice,))
    deleted = pg_app.execute("DELETE FROM memberships WHERE user_id = %s", (two_orgs.alice,))
    assert deleted.rowcount == 1
    pg_app.rollback()


def test_worker_unfiltered_reads_stay_in_org(
    two_orgs: TwoOrgs, pg_worker: psycopg.Connection
) -> None:
    """AC-36 (documents, jobs and passages): the worker, under the organization of the job it
    processes, reads and changes without any filter only that organization's documents, jobs and
    passages; another organization's document or passage, named by its id, is not there; without
    a context, nothing is."""
    documents = {two_orgs.acme: two_orgs.acme_document, two_orgs.globex: two_orgs.globex_document}
    chunks = {two_orgs.acme: two_orgs.acme_chunk, two_orgs.globex: two_orgs.globex_chunk}
    for org, document in documents.items():
        other = next(d for o, d in documents.items() if o != org)
        other_chunk = next(c for o, c in chunks.items() if o != org)
        set_context(pg_worker, org=org)
        rows = pg_worker.execute(
            "SELECT d.organization_id, d.id, j.organization_id, c.organization_id, c.id "
            "FROM documents d JOIN ingestion_jobs j ON j.document_id = d.id "
            "JOIN chunks c ON c.document_id = d.id"
        ).fetchall()
        assert rows == [(org, document, org, org, chunks[org])]
        by_id = pg_worker.execute("SELECT id FROM documents WHERE id = %s", (other,))
        assert by_id.fetchall() == []
        chunk_by_id = pg_worker.execute("SELECT id FROM chunks WHERE id = %s", (other_chunk,))
        assert chunk_by_id.fetchall() == []
        nearest = pg_worker.execute(
            "SELECT id FROM chunks ORDER BY embedding <=> %s::vector LIMIT 10", (vector_literal(),)
        )
        assert nearest.fetchall() == [(chunks[org],)]
        assert pg_worker.execute("UPDATE documents SET status = 'processing'").rowcount == 1
        aimed = pg_worker.execute(
            "UPDATE documents SET status = 'processing' WHERE id = %s", (other,)
        )
        assert aimed.rowcount == 0
        assert pg_worker.execute("UPDATE ingestion_jobs SET attempts = 1").rowcount == 1
        # A re-indexing replaces the document's passages: another document's are out of reach.
        replaced = pg_worker.execute("DELETE FROM chunks WHERE document_id = %s", (other,))
        assert replaced.rowcount == 0
        assert pg_worker.execute("DELETE FROM chunks").rowcount == 1
        pg_worker.rollback()

    for table in ("documents", "ingestion_jobs", "chunks"):
        assert org_values(pg_worker, table) == [], table
    pg_worker.rollback()


def chunk_count(org: uuid.UUID) -> int:
    """Passages of `org`, read by the worker under that organization."""
    with role_connection("worker") as reader:
        set_context(reader, org=org)
        return len(org_values(reader, "chunks"))


def test_worker_cannot_write_chunk_into_other_org(
    two_orgs: TwoOrgs, pg_worker: psycopg.Connection, pg_app: psycopg.Connection
) -> None:
    """AC-36: under Acme's context, the worker cannot write a passage into Globex: attached to
    Globex (RLS WITH CHECK), or under Acme's id but pointing at Globex's document or base, or at
    a document of another Acme base (composite foreign keys); nor without any context."""
    acme, globex = two_orgs.acme, two_orgs.globex
    # A second Acme base: a passage of the Acme document cannot claim to belong to it.
    other_base = org_row("knowledge_bases", acme, two_orgs.alice)
    set_context(pg_app, org=acme, user=two_orgs.alice)
    insert(pg_app, "knowledge_bases", other_base)
    pg_app.commit()

    def chunk(**overrides: object) -> dict[str, object]:
        return org_row("chunks", acme, two_orgs.alice, ordinal=1, **overrides)

    refusals: tuple[tuple[dict[str, object], str], ...] = (
        (
            chunk(
                organization_id=globex,
                knowledge_base_id=two_orgs.globex_kb,
                document_id=two_orgs.globex_document,
            ),
            "row-level security",
        ),
        (
            chunk(knowledge_base_id=two_orgs.globex_kb, document_id=two_orgs.globex_document),
            "foreign key",
        ),
        (
            chunk(knowledge_base_id=two_orgs.acme_kb, document_id=two_orgs.globex_document),
            "foreign key",
        ),
        (
            chunk(knowledge_base_id=other_base["id"], document_id=two_orgs.acme_document),
            "foreign key",
        ),
    )
    for row, expected in refusals:
        set_context(pg_worker, org=acme)
        with pytest.raises(psycopg.Error, match=expected):
            insert(pg_worker, "chunks", row)
        pg_worker.rollback()
    # No context at all.
    valid = chunk(knowledge_base_id=two_orgs.acme_kb, document_id=two_orgs.acme_document)
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        insert(pg_worker, "chunks", valid)
    pg_worker.rollback()
    # The same passage, in its own organization, base and document: accepted.
    set_context(pg_worker, org=acme)
    insert(pg_worker, "chunks", valid)
    pg_worker.commit()

    assert chunk_count(acme) == 2
    assert chunk_count(globex) == 1


def test_document_delete_cascades_to_chunks_and_job(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    """FR-34, AC-40: the API deletes a document (forge_app, which has no DELETE on `chunks`);
    its passages and its job go with it (composite FKs, CASCADE); nothing of Globex moves."""
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
        pg_app.execute("DELETE FROM chunks WHERE document_id = %s", (two_orgs.acme_document,))
    pg_app.rollback()

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    deleted = pg_app.execute("DELETE FROM documents WHERE id = %s", (two_orgs.acme_document,))
    assert deleted.rowcount == 1
    assert org_values(pg_app, "chunks") == []
    pg_app.commit()

    assert chunk_count(two_orgs.acme) == 0
    with role_connection("worker") as worker:
        set_context(worker, org=two_orgs.acme)
        assert org_values(worker, "ingestion_jobs") == []
        worker.rollback()
        set_context(worker, org=two_orgs.globex)
        assert org_values(worker, "ingestion_jobs") == [two_orgs.globex]
    assert chunk_count(two_orgs.globex) == 1


def test_base_delete_cascades_to_documents_and_chunks(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    """FR-3: deleting a base removes its members, documents, jobs and passages; nothing of
    Globex."""
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    pg_app.execute("DELETE FROM knowledge_bases WHERE id = %s", (two_orgs.acme_kb,))
    for table in ("knowledge_base_members", "documents", "chunks"):
        assert org_values(pg_app, table) == [], table
    pg_app.commit()

    assert chunk_count(two_orgs.acme) == 0
    with role_connection("worker") as worker:
        set_context(worker, org=two_orgs.acme)
        assert org_values(worker, "ingestion_jobs") == []
    set_context(pg_app, org=two_orgs.globex, user=two_orgs.gina)
    for table in ("knowledge_base_members", "documents", "chunks"):
        assert org_values(pg_app, table) == [two_orgs.globex], table
    pg_app.rollback()


def test_worker_audit_is_append_only_in_its_org(
    two_orgs: TwoOrgs, pg_worker: psycopg.Connection, pg_app: psycopg.Connection
) -> None:
    """Plan « RLS et droits » (`audit_events`, forge_worker: INSERT only, for
    `document.rejected_dangerous`): an entry of the job's organization is written; one attached to
    another organization is refused; the worker reads, changes and deletes nothing."""
    acme, globex = two_orgs.acme, two_orgs.globex
    entry = {
        "actor_user_id": None,
        "action": "document.rejected_dangerous",
        "target_type": "document",
    }
    set_context(pg_worker, org=acme)
    acme_entry = org_row("audit_events", acme, two_orgs.alice, **entry)
    acme_entry["target_id"] = str(two_orgs.acme_document)
    insert(pg_worker, "audit_events", acme_entry)
    pg_worker.commit()

    set_context(pg_worker, org=acme)
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        insert(pg_worker, "audit_events", org_row("audit_events", globex, two_orgs.gina, **entry))
    pg_worker.rollback()
    for statement in (
        "SELECT * FROM audit_events",
        "UPDATE audit_events SET action = 'hacked'",
        "DELETE FROM audit_events",
    ):
        set_context(pg_worker, org=acme)
        with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
            pg_worker.execute(statement)
        pg_worker.rollback()

    for org, expected in ((acme, [str(two_orgs.acme_document)]), (globex, [])):
        set_context(pg_app, org=org, user=two_orgs.alice)
        written = pg_app.execute(
            "SELECT target_id FROM audit_events WHERE action = 'document.rejected_dangerous'"
        )
        assert [row[0] for row in written.fetchall()] == expected
        pg_app.rollback()
