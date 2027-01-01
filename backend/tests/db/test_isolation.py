"""Row-level security leak tests (constitution X; AC-42 to AC-45), as `forge_app`.

Every query here is written WITHOUT an organization filter, on purpose: only RLS stands
between Acme's context and Globex's rows.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import psycopg
import pytest
from psycopg import errors, sql
from psycopg.types.json import Jsonb

from tests.conftest import connect_test_database
from tests.db.conftest import (
    APP_GENERIC_EXCLUDED,
    CHECKPOINT_TABLES,
    DEFAULT_MODEL_ID,
    NOW,
    ORG_TABLES,
    PERSONAL_TABLES,
    TwoOrgs,
    drive_document_row,
    insert,
    insert_chunk,
    insert_user,
    org_row,
    personal_row,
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
    # UPDATE granted on some columns only, the organization not among them (spec 009).
    columns_only: bool = False


WRITES = {
    "organizations": Writes(
        "name = 'hacked'",
        can_update=True,
        can_delete=False,
        columns_only=True,  # spec 030
    ),
    # A membership still used by a base membership (spec 004), or by an agent or a share (spec
    # 009; deleting the agent deletes its shares; spec 020: the same for a workflow), cannot be
    # deleted: no CASCADE.
    "memberships": Writes(
        "role = 'guest'",
        can_update=True,
        can_delete=True,
        dependents=("knowledge_base_members", "configured_agents", "workflows"),
    ),
    "invitations": Writes("status = 'revoked'", can_update=True, can_delete=False),
    "conversations": Writes(
        "title = 'hacked', title_key = 'hacked'",
        can_update=True,
        can_delete=True,
        columns_only=True,
    ),
    "audit_events": Writes("action = 'hacked'", can_update=False, can_delete=False),
    # Spec 004 (migration 0004).
    "knowledge_bases": Writes("name = 'hacked'", can_update=True, can_delete=True),
    "knowledge_base_members": Writes("role = 'reader'", can_update=True, can_delete=True),
    # The API never changes a document (the worker does); it deletes it (with its job).
    "documents": Writes("status = 'error'", can_update=False, can_delete=True),
    # Migration 0005: a conversation's memory is appended, never rewritten. Its bases stay too:
    # one taken out is only marked so (spec 040).
    "conversation_knowledge_bases": Writes(
        "active = false", can_update=True, can_delete=False, columns_only=True
    ),
    "conversation_messages": Writes(
        "discarded = true", can_update=True, can_delete=False, columns_only=True
    ),
    # Spec 006 (migration 0006): the API mounts, unmounts and takes over a Drive folder, and
    # caches the live checks of a reader's access (organization AND user).
    "drive_mounts": Writes("folder_name = 'hacked'", can_update=True, can_delete=True),
    "drive_access_checks": Writes("allowed = false", can_update=True, can_delete=True),
    # Spec 009 (migration 0010).
    "configured_agents": Writes(
        "name = 'hacked'", can_update=True, can_delete=True, columns_only=True
    ),
    "configured_agent_knowledge_bases": Writes(
        "created_at = created_at", can_update=False, can_delete=True
    ),
    "configured_agent_shares": Writes("created_at = created_at", can_update=False, can_delete=True),
    # Spec 015 (migration 0024): a version is never changed; a draft is.
    "configured_agent_versions": Writes("name = 'hacked'", can_update=False, can_delete=True),
    "configured_agent_drafts": Writes(
        "name = 'hacked'", can_update=True, can_delete=True, columns_only=True
    ),
    # Spec 012 (migration 0011): an analysis moves from status to status; its plan never changes.
    "analyses": Writes("status = 'refused'", can_update=True, can_delete=False, columns_only=True),
    "analysis_documents": Writes(
        "reading = 'unread'", can_update=True, can_delete=False, columns_only=True
    ),
    # Spec 033 (migration 0028): the same for a Mission.
    "missions": Writes("status = 'refused'", can_update=True, can_delete=False, columns_only=True),
    # Spec 013 (migration 0012): a counter moves, a reservation is settled; nothing is deleted.
    "person_spending": Writes(
        "used_micros = 0", can_update=True, can_delete=False, columns_only=True
    ),
    "spending_reservations": Writes(
        "spent_micros = 0, settled_at = created_at",
        can_update=True,
        can_delete=False,
        columns_only=True,
    ),
    # Spec 018 (migration 0013): a workflow is changed and deleted; a run moves on and is never
    # deleted, but with its workflow. Spec 020 (migration 0017): a share comes and goes.
    "workflows": Writes("name = 'hacked'", can_update=True, can_delete=True, columns_only=True),
    "workflow_knowledge_bases": Writes(
        "created_at = created_at", can_update=False, can_delete=True
    ),
    "workflow_shares": Writes("created_at = created_at", can_update=False, can_delete=True),
    "workflow_runs": Writes(
        "approvals = approvals + 1", can_update=True, can_delete=False, columns_only=True
    ),
    # Spec 022 (migration 0018): a sending gets its outcome, and is never deleted but with its run.
    "result_exports": Writes(
        "outcome = 'created', finished_at = started_at",
        can_update=True,
        can_delete=False,
        columns_only=True,
    ),
    # Spec 041 (migration 0038): a batch moves on and goes with its Mission; a line of the count
    # is taken back by its person when nothing left.
    "email_batches": Writes(
        "version = version + 1", can_update=True, can_delete=False, columns_only=True
    ),
    "email_sendings": Writes("sent_at = sent_at", can_update=False, can_delete=True),
    # Spec 045 (migration 0040): a rule moves on and goes with its method; what it says is erased.
    "email_rules": Writes(
        "sent_total = sent_total + 1", can_update=True, can_delete=False, columns_only=True
    ),
    "email_rule_contents": Writes("content = 'hacked'", can_update=False, can_delete=True),
    # Spec 049 (migration 0043).
    "regular_tasks": Writes("at_minute = 0", can_update=True, can_delete=True, columns_only=True),
    "agent_guides": Writes(
        "revision = gen_random_uuid()", can_update=True, can_delete=True, columns_only=True
    ),
    "agent_favorites": Writes("created_at = now()", can_update=False, can_delete=True),  # spec 050
    # Spec 042 (migration 0025): a forbidden site is added or taken back, never changed.
    "copilot_forbidden_sites": Writes("site = 'hacked'", can_update=False, can_delete=True),
    "copilot_action_sites": Writes("site = 'hacked'", can_update=False, can_delete=True),
    # Spec 052 (migration 0046).
    "data_sources": Writes("name = 'hacked'", can_update=True, can_delete=True, columns_only=True),
    "data_source_people": Writes("user_id = user_id", can_update=False, can_delete=True),
    "data_source_tables": Writes(
        "label = 'hacked'", can_update=True, can_delete=True, columns_only=True
    ),
    # Spec 031 (migration 0027): the code is replaced, never deleted but with its organization.
    "support_codes": Writes(
        "code = repeat('0', 26)", can_update=True, can_delete=False, columns_only=True
    ),
}
# `ingestion_jobs` (forge_app may only INSERT there), `chunks` and `drive_items` (forge_app may
# only SELECT) and the checkpoint tables (generated organization column): these tests skip them;
# their isolation is proven by `test_new_tables_leak[<table>-app]` and `[<table>-worker]`.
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
    can_move = WRITES[table].can_update and not WRITES[table].columns_only
    expected = "row-level security" if can_move else "permission denied"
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
    with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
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
    # With `owner_only`: written by their owner only, but read by the whole organization, whose
    # total is their sum (spec 013).
    org_read: bool = False


NEW_TABLE_ACCESS: dict[tuple[str, str], Access] = {
    ("knowledge_bases", "app"): Access("name = 'hacked'", can_insert=True, can_delete=True),
    ("knowledge_base_members", "app"): Access("role = 'reader'", can_insert=True, can_delete=True),
    ("documents", "app"): Access(None, can_insert=True, can_delete=True),
    # Spec 006: the worker also creates the document of a Drive file and deletes it (FR-21).
    ("documents", "worker"): Access("status = 'processing'", can_insert=True, can_delete=True),
    ("ingestion_jobs", "app"): Access(None, can_insert=True, can_delete=False, can_select=False),
    # Spec 006: the worker also enqueues the content job of a Drive file.
    ("ingestion_jobs", "worker"): Access(
        "attempts = attempts + 1", can_insert=True, can_delete=True
    ),
    # Passages: read by the API (search), written and replaced by the worker only.
    ("chunks", "app"): Access(None, can_insert=False, can_delete=False),
    ("chunks", "worker"): Access(None, can_insert=True, can_delete=True),
    # Spec 028 (migration 0023): the previews, like the passages.
    ("document_previews", "app"): Access(None, can_insert=False, can_delete=False),
    ("document_previews", "worker"): Access(None, can_insert=True, can_delete=True),
    # Migration 0005 (forge_app only; the worker has nothing there).
    ("conversation_knowledge_bases", "app"): Access(
        "active = false", can_insert=True, can_delete=False, owner_only=True
    ),
    ("conversation_messages", "app"): Access(
        "discarded = true", can_insert=True, can_delete=False, owner_only=True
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
    # Spec 006 (migration 0006, plan « RLS et droits »). A mount: created, unmounted and taken
    # over by the API; its schedule, lease, state and holder changed by the worker, which purges
    # it but never creates one. Its mirror: written by the worker only, read by the API.
    ("drive_mounts", "app"): Access("folder_name = 'hacked'", can_insert=True, can_delete=True),
    ("drive_mounts", "worker"): Access(
        "delay_count = delay_count + 1", can_insert=False, can_delete=True
    ),
    ("drive_items", "app"): Access(None, can_insert=False, can_delete=False),
    ("drive_items", "worker"): Access("name = 'hacked'", can_insert=True, can_delete=True),
    # A reader's cached checks: hers only, in her organization (plan P12).
    ("drive_access_checks", "app"): Access(
        "allowed = false", can_insert=True, can_delete=True, owner_only=True
    ),
    # The documents and jobs of Drive files, written by the worker (T007): a Drive document (no
    # uploader, a Drive item) or its job, attached to Globex, is refused like any other.
    ("documents_drive", "worker"): Access(
        "status = 'processing'", can_insert=True, can_delete=True
    ),
    ("ingestion_jobs_drive", "worker"): Access(
        "deferrals = deferrals + 1", can_insert=True, can_delete=True
    ),
    # Spec 007 (migration 0008, plan « Droits par rôle »): the backfill state, filled by the
    # migration only; the worker reads it and updates its counter and its end; the API has no
    # right on it at all (FR-20: no organization view shows it).
    ("search_backfill", "app"): Access(None, can_insert=False, can_delete=False, can_select=False),
    ("search_backfill", "worker"): Access(
        "remaining = remaining", can_insert=False, can_delete=False
    ),
    # Spec 009 (migration 0010, AC-22): forge_app only; the worker has nothing there.
    ("configured_agents", "app"): Access("name = 'hacked'", can_insert=True, can_delete=True),
    ("configured_agent_knowledge_bases", "app"): Access(None, can_insert=True, can_delete=True),
    ("configured_agent_shares", "app"): Access(None, can_insert=True, can_delete=True),
    # Spec 015 (migration 0024, AC-18).
    ("configured_agent_versions", "app"): Access(None, can_insert=True, can_delete=True),
    ("configured_agent_drafts", "app"): Access("name = 'hacked'", can_insert=True, can_delete=True),
    # Spec 012 (migration 0011, AC-18): the plan of a person and its documents, hers only.
    ("analyses", "app"): Access(
        "status = 'refused'", can_insert=True, can_delete=False, owner_only=True
    ),
    ("analysis_documents", "app"): Access(
        "reading = 'unread'", can_insert=True, can_delete=False, owner_only=True
    ),
    # Spec 033 (migration 0028, AC-10): a Mission is its person's only.
    ("missions", "app"): Access(
        "status = 'refused'", can_insert=True, can_delete=False, owner_only=True
    ),
    # Spec 013 (migration 0012, AC-17): forge_app only. The spending of a person is read by her
    # organization (its total is a sum; what each person may see is the code's filter), written
    # by her only; her reservations are hers only.
    ("person_spending", "app"): Access(
        "used_micros = 0", can_insert=True, can_delete=False, owner_only=True, org_read=True
    ),
    ("spending_reservations", "app"): Access(
        "spent_micros = 0, settled_at = created_at",
        can_insert=True,
        can_delete=False,
        owner_only=True,
    ),
    # Spec 018 (migration 0013, AC-23): forge_app only. What forge_expiry reaches is in
    # `test_db_roles.py`. Spec 020 (migration 0017, AC-18): a workflow, its bases and its shares
    # are read by the organization (who may see what is `authz.workflow_actions`); a run stays its
    # person's only.
    ("workflows", "app"): Access("name = 'hacked'", can_insert=True, can_delete=True),
    ("workflow_knowledge_bases", "app"): Access(None, can_insert=True, can_delete=True),
    ("workflow_shares", "app"): Access(None, can_insert=True, can_delete=True),
    ("workflow_runs", "app"): Access(
        "approvals = approvals + 1", can_insert=True, can_delete=False, owner_only=True
    ),
    # Spec 022 (migration 0018, AC-4, AC-14): forge_app only, read by the organization; the
    # sending of Acme is out of reach from Globex.
    ("result_exports", "app"): Access(
        "outcome = 'refused', finished_at = started_at", can_insert=True, can_delete=False
    ),
    # Spec 041 (migration 0038, AC-12): a batch is its person's only; the lines are counted by the
    # organization. What forge_expiry reaches is in `test_email_expiry.py`.
    ("email_batches", "app"): Access(
        "version = version + 1", can_insert=True, can_delete=False, owner_only=True
    ),
    ("email_sendings", "app"): Access(
        None, can_insert=True, can_delete=True, owner_only=True, org_read=True
    ),
    # Spec 045 (migration 0040, AC-2, AC-8): who may end the rule of another is in
    # `test_nobody_but_its_person_moves_a_rule`.
    ("email_rules", "app"): Access(
        "sent_total = sent_total + 1", can_insert=True, can_delete=False
    ),
    ("email_rule_contents", "app"): Access(None, can_insert=True, can_delete=True, owner_only=True),
    # Spec 063 (migration 0052, AC-8): the same.
    ("regular_tasks", "app"): Access(
        "at_minute = 1", can_insert=True, can_delete=True, owner_only=True
    ),
    # Spec 049 (migration 0043, AC-9): a colleague and an administrator see none of it.
    ("agent_guides", "app"): Access(
        "revision = gen_random_uuid()", can_insert=True, can_delete=True, owner_only=True
    ),
    ("agent_favorites", "app"): Access(None, can_insert=True, can_delete=True, owner_only=True),
    # Spec 042 (migration 0025, AC-13): forge_app only.
    ("copilot_forbidden_sites", "app"): Access(None, can_insert=True, can_delete=True),
    ("copilot_action_sites", "app"): Access(None, can_insert=True, can_delete=True),  # spec 043
    # Spec 052 (migration 0046, AC-6): the API only; neither the worker nor the support.
    ("data_sources", "app"): Access("name = 'other'", can_insert=True, can_delete=True),
    ("data_source_people", "app"): Access(None, can_insert=True, can_delete=True),
    ("data_source_tables", "app"): Access("label = 'other'", can_insert=True, can_delete=True),
    # Spec 031 (migration 0027, AC-9): what forge_support reaches is in
    # `test_support_functions.py`.
    ("support_codes", "app"): Access("code = repeat('0', 26)", can_insert=True, can_delete=False),
    ("support_requests", "app"): Access(
        "status = 'refused', decided_at = created_at, decided_by = operator_user_id",
        can_insert=False,
        can_delete=False,
    ),
}
# Variants of a table: the same table, a row of another kind (spec 006: a Drive document).
TABLE_VARIANTS = {"documents_drive": "documents", "ingestion_jobs_drive": "ingestion_jobs"}
ROLE_URLS = {"app": "TEST_DATABASE_URL", "worker": "TEST_DATABASE_WORKER_URL"}


def role_connection(role: str) -> psycopg.Connection:
    return connect_test_database(ROLE_URLS[role])


def globex_row(two_orgs: TwoOrgs, table: str) -> dict[str, object]:
    """A row of `table` attached to Globex (its real base or document when the table needs
    one)."""
    if table == "documents_drive":
        return drive_document_row(two_orgs.globex, two_orgs.globex_kb, two_orgs.globex_item)
    if table == "ingestion_jobs_drive":
        job = org_row("ingestion_jobs", two_orgs.globex, two_orgs.gina)
        return job | {"document_id": insert_globex_drive_document(two_orgs), "deferrals": 2}
    row = conversation_row(table, two_orgs.globex, two_orgs.gina, two_orgs.globex_conversation)
    if "knowledge_base_id" in row and table != "conversation_knowledge_bases":
        row["knowledge_base_id"] = two_orgs.globex_kb
    if table in ("knowledge_base_members", "configured_agent_shares", "workflow_shares"):
        row["user_id"] = insert_globex_member(two_orgs)
    if table == "configured_agent_knowledge_bases":
        row["agent_id"] = insert_globex_agent(two_orgs)  # not plugged into Globex's base yet
    if table in ("configured_agent_shares", "agent_favorites"):
        row["agent_id"] = two_orgs.globex_agent
    if table == "configured_agent_versions":
        row |= {"agent_id": two_orgs.globex_agent, "number": 2}
    if table == "configured_agent_drafts":
        row["agent_id"] = insert_globex_agent(two_orgs)  # one draft per agent
    if "document_id" in row:
        row["document_id"] = insert_globex_document(two_orgs)  # one job per document
    if "mount_id" in row:
        row["mount_id"] = two_orgs.globex_mount
    if "analysis_id" in row:
        row["analysis_id"] = two_orgs.globex_analysis
    if table in ("workflow_runs", "workflow_shares"):
        row["workflow_id"] = two_orgs.globex_workflow
    if "run_id" in row:
        row["run_id"] = two_orgs.globex_run
    if table == "workflow_knowledge_bases":
        row["workflow_id"] = insert_globex_workflow(two_orgs)  # not plugged into the base yet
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


def insert_globex_drive_document(two_orgs: TwoOrgs) -> uuid.UUID:
    """The Drive document of Globex's item (which has none yet), written by the worker."""
    document = drive_document_row(two_orgs.globex, two_orgs.globex_kb, two_orgs.globex_item)
    with role_connection("worker") as conn:
        set_context(conn, org=two_orgs.globex)
        insert(conn, "documents", document)
    return document["id"]


def insert_globex_agent(two_orgs: TwoOrgs) -> uuid.UUID:
    """A second configured agent of Globex, without any base."""
    agent = org_row("configured_agents", two_orgs.globex, two_orgs.gina)
    with role_connection("app") as conn:
        set_context(conn, org=two_orgs.globex, user=two_orgs.gina)
        insert(conn, "configured_agents", agent)
    return agent["id"]


def insert_globex_workflow(two_orgs: TwoOrgs) -> uuid.UUID:
    """A second workflow of Gina, without any base."""
    workflow = org_row("workflows", two_orgs.globex, two_orgs.gina)
    with role_connection("app") as conn:
        set_context(conn, org=two_orgs.globex, user=two_orgs.gina)
        insert(conn, "workflows", workflow)
    return workflow["id"]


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
    table = TABLE_VARIANTS.get(table, table)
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
            # Same organization, another user: Alice's rows are invisible (or only read) and out
            # of reach, and nothing can be written in her name.
            other = uuid.uuid4()
            set_context(conn, org=acme, user=other)
            assert org_values(conn, table) == ([acme] if access.org_read else [])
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


def test_conversation_cannot_point_at_foreign_agent(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    """AC-22 (spec 009): under Acme's organization, a conversation, a plugged base or a share
    cannot reach Globex's agent, nor an agent of Acme a base or a person of Globex (composite
    foreign keys: a foreign id is refused like an unknown one). A conversation is linked at its
    creation only."""
    acme, alice = two_orgs.acme, two_orgs.alice

    def linked(agent: uuid.UUID) -> dict[str, object]:
        return org_row(
            "conversations", acme, alice, agent_name="configured", configured_agent_id=agent
        )

    def plugged(agent: uuid.UUID, base: uuid.UUID) -> dict[str, object]:
        return org_row(
            "configured_agent_knowledge_bases", acme, alice, agent_id=agent, knowledge_base_id=base
        )

    def shared(agent: uuid.UUID, user: uuid.UUID) -> dict[str, object]:
        return org_row("configured_agent_shares", acme, user, agent_id=agent)

    refused: list[tuple[str, dict[str, object], str]] = []
    for agent in (two_orgs.globex_agent, uuid.uuid4()):
        refused += [
            ("conversations", linked(agent), "configured_agents"),
            (
                "configured_agent_knowledge_bases",
                plugged(agent, two_orgs.acme_kb),
                "configured_agents",
            ),
            ("configured_agent_shares", shared(agent, alice), "configured_agents"),
        ]
        # Spec 040: nor the answer of an agent in a discussion with « Forge ».
        answer = conversation_row("conversation_messages", acme, alice, two_orgs.acme_conversation)
        answer |= {"role": "assistant", "mode": "agent", "configured_agent_id": agent}
        refused.append(("conversation_messages", answer, "configured_agents"))
    second = org_row("configured_agents", acme, alice)
    refused += [
        (
            "configured_agent_knowledge_bases",
            plugged(second["id"], two_orgs.globex_kb),
            "knowledge_bases",
        ),
        ("configured_agent_shares", shared(second["id"], two_orgs.gina), "memberships"),
        (
            "configured_agents",
            org_row("configured_agents", acme, two_orgs.gina),
            "memberships",
        ),
    ]
    for table, row, referenced in refused:
        set_context(pg_app, org=acme, user=alice)
        insert(pg_app, "configured_agents", second)
        with pytest.raises(errors.ForeignKeyViolation, match=f'table "{referenced}"'):
            insert(pg_app, table, row)
        pg_app.rollback()

    # Acme's own agent is accepted, and the link then never changes (no UPDATE).
    set_context(pg_app, org=acme, user=alice)
    insert(pg_app, "conversations", linked(two_orgs.acme_agent))
    pg_app.commit()
    set_context(pg_app, org=acme, user=alice)
    with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
        pg_app.execute(
            "UPDATE conversations SET configured_agent_id = %s", (two_orgs.globex_agent,)
        )
    pg_app.rollback()


# Spec 012 (FR-5): what the person approved is what was shown (table, column, new value).
ANALYSIS_FIXED_VALUES: tuple[tuple[str, str, object], ...] = (
    ("analyses", "request", "Une autre demande"),
    ("analyses", "understanding", "Une autre compréhension"),
    ("analyses", "max_cost_micros", 5_000_000),
    ("analyses", "spent_micros", 0),
    ("analyses", "searches_used", 0),
    ("analyses", "expires_at", datetime(2030, 1, 1, tzinfo=UTC)),
    ("analyses", "conversation_id", uuid.uuid4()),
    ("analyses", "user_id", uuid.uuid4()),
    ("analysis_documents", "document_id", uuid.uuid4()),
    ("analysis_documents", "knowledge_base_id", uuid.uuid4()),
    ("analysis_documents", "analysis_id", uuid.uuid4()),
    ("analysis_documents", "user_id", uuid.uuid4()),
    ("analysis_documents", "position", 7),
    ("analysis_documents", "planned_characters", 1_800_000),
    ("analysis_documents", "total_characters", 1_800_000),
    # Spec 033 (FR-24).
    ("missions", "request", "Une autre demande"),
    ("missions", "full_request", "Une autre demande"),
    ("missions", "asked", True),
    ("missions", "plan", "{}"),
    ("missions", "expires_at", datetime(2030, 1, 1, tzinfo=UTC)),
    ("missions", "conversation_id", uuid.uuid4()),
    ("missions", "user_id", uuid.uuid4()),
    # Spec 039: whose method it comes from is not changed either.
    ("missions", "method_id", None),
    ("missions", "from_method", "own"),
    ("missions", "regular_task_id", None),  # spec 063
    # What was agreed to never changes (spec 063, FR-4).
    ("regular_tasks", "plan", "{}"),
    ("regular_tasks", "terms", "1" * 64),
    ("regular_tasks", "max_cost_micros", 10**9),
    ("regular_tasks", "model_id", "other"),
    ("regular_tasks", "user_id", uuid.uuid4()),
    # Spec 041: nor when a batch expires, nor whose it is.
    ("email_batches", "expires_at", datetime(2030, 1, 1, tzinfo=UTC)),
    ("email_batches", "mission_id", uuid.uuid4()),
    ("email_batches", "user_id", uuid.uuid4()),
    # Spec 045: a batch never enters nor leaves a rule; a rule keeps its limits.
    ("email_batches", "rule_id", uuid.uuid4()),
    ("email_rules", "per_sending", 30),
    ("email_rules", "every_days", 7),
    ("email_rules", "ends_at", datetime(2030, 1, 1, tzinfo=UTC)),
    ("email_rules", "connection_id", uuid.uuid4()),
    ("email_rules", "method_revision", uuid.uuid4()),
    ("email_rules", "user_id", uuid.uuid4()),
    # Spec 049: whose it is, its level and its end.
    ("agent_guides", "user_id", uuid.uuid4()),
    ("agent_guides", "expires_at", datetime(2100, 1, 1, tzinfo=UTC)),
)


def test_shown_plan_cannot_be_rewritten(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> None:
    """Spec 012: the API itself can change neither the request, nor the maximum, nor a document
    of a recorded plan, nor delete one; nor attach its rows to an analysis or a conversation of
    somebody else (composite foreign keys)."""
    acme, alice = two_orgs.acme, two_orgs.alice
    for table, column, value in ANALYSIS_FIXED_VALUES:
        set_context(pg_app, org=acme, user=alice)
        update = sql.SQL("UPDATE {} SET {} = %s").format(
            sql.Identifier(table), sql.Identifier(column)
        )
        with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
            pg_app.execute(update, (value,))
        pg_app.rollback()

    for foreign in (two_orgs.globex_conversation, uuid.uuid4()):
        set_context(pg_app, org=acme, user=alice)
        with pytest.raises(errors.ForeignKeyViolation, match='table "conversations"'):
            row = org_row(
                "analyses", acme, alice, conversation_id=foreign, status="abandoned"
            )  # not `pending`: Globex's conversation already has its waiting plan
            insert(pg_app, "analyses", row)
        pg_app.rollback()
    for foreign in (two_orgs.globex_analysis, uuid.uuid4()):
        set_context(pg_app, org=acme, user=alice)
        with pytest.raises(errors.ForeignKeyViolation, match='table "analyses"'):
            row = org_row("analysis_documents", acme, alice, analysis_id=foreign)
            insert(pg_app, "analysis_documents", row)
        pg_app.rollback()


def add_colleague(conn: psycopg.Connection, two_orgs: TwoOrgs) -> uuid.UUID:
    """Bob, a second member of Acme."""
    bob = insert_user(conn, "Bob")
    set_context(conn, org=two_orgs.acme, user=two_orgs.alice)
    insert(conn, "memberships", org_row("memberships", two_orgs.acme, bob, role="member"))
    conn.commit()
    return bob


def test_attachments_stay_with_their_conversation_owner(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    bob = add_colleague(pg_app, two_orgs)
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    conversation = org_row("conversations", two_orgs.acme, two_orgs.alice, agent_name="rag")
    insert(pg_app, "conversations", conversation)
    document = org_row(
        "documents",
        two_orgs.acme,
        two_orgs.alice,
        knowledge_base_id=None,
        conversation_id=conversation["id"],
        attachment_level="standard",
    )
    insert(pg_app, "documents", document)
    pg_app.commit()
    with role_connection("worker") as worker:
        set_context(worker, org=two_orgs.acme)
        chunk = org_row(
            "chunks",
            two_orgs.acme,
            two_orgs.alice,
            knowledge_base_id=None,
            conversation_id=conversation["id"],
            user_id=two_orgs.alice,
            document_id=document["id"],
        )
        insert_chunk(worker, chunk)
        with pytest.raises(errors.ForeignKeyViolation), worker.transaction():
            insert_chunk(worker, chunk | {"id": uuid.uuid4(), "ordinal": 1, "user_id": bob})
    for org, person in ((two_orgs.acme, bob), (two_orgs.globex, two_orgs.gina)):
        set_context(pg_app, org=org, user=person)
        for table in ("documents", "chunks"):
            assert (
                pg_app.execute(
                    f"SELECT id FROM {table} WHERE conversation_id IS NOT NULL"
                ).fetchall()
                == []
            )
        assert (
            pg_app.execute("DELETE FROM documents WHERE id = %s", (document["id"],)).rowcount == 0
        )
        with pytest.raises(errors.InsufficientPrivilege), pg_app.transaction():
            insert(pg_app, "documents", document | {"id": uuid.uuid4()})
        pg_app.rollback()
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert pg_app.execute(
        "SELECT id FROM documents WHERE id = %s", (document["id"],)
    ).fetchone() == (document["id"],)
    assert pg_app.execute("SELECT id FROM chunks WHERE id = %s", (chunk["id"],)).fetchone()
    with pytest.raises(errors.ForeignKeyViolation), pg_app.transaction():
        insert(
            pg_app,
            "documents",
            document | {"id": uuid.uuid4(), "conversation_id": two_orgs.globex_conversation},
        )
    pg_app.execute("DELETE FROM conversations WHERE id = %s", (conversation["id"],))
    assert (
        pg_app.execute("SELECT id FROM documents WHERE id = %s", (document["id"],)).fetchone()
        is None
    )
    assert pg_app.execute("SELECT id FROM chunks WHERE id = %s", (chunk["id"],)).fetchone() is None
    pg_app.commit()


def test_workflow_rows_stay_in_their_organization(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    """AC-18 (spec 020): a plugged base, a share or a run cannot reach the workflow of another
    organization, nor a workflow a base or a person of Globex (composite foreign keys: a foreign id
    is refused like an unknown one). Within Acme, a colleague's request finds the workflow, its
    bases and its shares: what they may see of it is decided by the code."""
    acme, alice = two_orgs.acme, two_orgs.alice
    bob = add_colleague(pg_app, two_orgs)
    foreign = [
        (table, {"workflow_id": workflow} | values, "workflows")
        for workflow in (two_orgs.globex_workflow, uuid.uuid4())
        for table, values in (
            ("workflow_knowledge_bases", {"knowledge_base_id": two_orgs.acme_kb}),
            ("workflow_shares", {"user_id": bob}),
            ("workflow_runs", {}),
        )
    ]
    base = {"workflow_id": two_orgs.acme_workflow, "knowledge_base_id": two_orgs.globex_kb}
    person = {"workflow_id": two_orgs.acme_workflow, "user_id": two_orgs.gina}
    for table, values, referenced in [
        *foreign,
        ("workflow_knowledge_bases", base, "knowledge_bases"),
        ("workflow_shares", person, "memberships"),
    ]:
        set_context(pg_app, org=acme, user=alice)
        with pytest.raises(errors.ForeignKeyViolation, match=f'table "{referenced}"'):
            insert(pg_app, table, org_row(table, acme, alice, **values))
        pg_app.rollback()

    for table in ("workflows", "workflow_knowledge_bases", "workflow_shares"):
        for org, user, seen in (
            (acme, bob, [acme]),
            (two_orgs.globex, two_orgs.gina, [two_orgs.globex]),
        ):
            set_context(pg_app, org=org, user=user)
            assert org_values(pg_app, table) == seen, table
            pg_app.rollback()


def test_runs_stay_with_their_person(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> None:
    """AC-18 (spec 020, FR-9): the run of a colleague on Alice's own workflow does not exist for
    her, and she writes none in his name. Her workflow still takes it away when it is deleted."""
    acme, alice = two_orgs.acme, two_orgs.alice
    bob = add_colleague(pg_app, two_orgs)
    bobs = org_row("workflow_runs", acme, bob, workflow_id=two_orgs.acme_workflow)
    everyone = sql.SQL("SELECT id FROM workflow_runs")

    set_context(pg_app, org=acme, user=alice)
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        insert(pg_app, "workflow_runs", bobs)
    pg_app.rollback()
    set_context(pg_app, org=acme, user=bob)
    insert(pg_app, "workflow_runs", bobs)
    pg_app.commit()

    set_context(pg_app, org=acme, user=alice)
    assert pg_app.execute(everyone).fetchall() == [(two_orgs.acme_run,)]
    changed = pg_app.execute("UPDATE workflow_runs SET approvals = 1 WHERE id = %s", (bobs["id"],))
    assert changed.rowcount == 0
    pg_app.rollback()
    set_context(pg_app, org=acme, user=bob)
    assert pg_app.execute(everyone).fetchall() == [(bobs["id"],)]
    pg_app.rollback()

    set_context(pg_app, org=acme, user=alice)
    delete = "DELETE FROM workflows WHERE id = %s"
    assert pg_app.execute(delete, (two_orgs.acme_workflow,)).rowcount == 1
    pg_app.commit()
    set_context(pg_app, org=acme, user=bob)
    assert pg_app.execute(everyone).fetchall() == []


def test_the_missions_of_a_method_lose_it_when_it_goes(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    """Spec 039: the deletion of a method leaves the Missions of everyone, without it, and touches
    nothing else of them; a Mission never comes from the method of another organization."""
    acme, alice = two_orgs.acme, two_orgs.alice
    method = org_row("workflows", acme, alice, steps=Jsonb([]), method=Jsonb({}))
    theirs = insert_globex_workflow(two_orgs)
    bob = add_colleague(pg_app, two_orgs)
    set_context(pg_app, org=acme, user=alice)
    insert(pg_app, "workflows", method)
    pg_app.commit()
    set_context(pg_app, org=acme, user=bob)
    talk = org_row("conversations", acme, bob)
    insert(pg_app, "conversations", talk)
    row = org_row("missions", acme, bob, conversation_id=talk["id"], from_method="received")
    insert(pg_app, "missions", row | {"method_id": method["id"]})
    pg_app.commit()
    set_context(pg_app, org=acme, user=bob)
    with pytest.raises(errors.ForeignKeyViolation, match='table "workflows"'):
        other = row | {"id": uuid.uuid4(), "status": "refused", "method_id": theirs}
        insert(pg_app, "missions", other)
    pg_app.rollback()

    set_context(pg_app, org=acme, user=alice)
    pg_app.execute("DELETE FROM workflows WHERE id = %s", (method["id"],))
    pg_app.commit()
    set_context(pg_app, org=acme, user=bob)
    left = pg_app.execute("SELECT method_id, from_method, status FROM missions").fetchall()
    assert left == [(None, "received", row["status"])]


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
    """No CASCADE from `memberships`: leaving the organization must revoke the base memberships,
    release the agents owned and remove the shares received (specs 009, 020) first, explicitly, with
    their audit entries; a single one forgotten makes the deletion fail."""
    releases = {
        "knowledge_base_members": "DELETE FROM knowledge_base_members WHERE user_id = %s",
        "configured_agents": (
            "UPDATE configured_agents SET owner_user_id = NULL WHERE owner_user_id = %s"
        ),
        "configured_agent_shares": "DELETE FROM configured_agent_shares WHERE user_id = %s",
        "workflow_shares": "DELETE FROM workflow_shares WHERE user_id = %s",
    }
    for forgotten in (*releases, None):
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        for table, release in releases.items():
            if table != forgotten:
                assert pg_app.execute(release, (two_orgs.alice,)).rowcount == 1, table
        delete = "DELETE FROM memberships WHERE user_id = %s"
        if forgotten is None:
            assert pg_app.execute(delete, (two_orgs.alice,)).rowcount == 1
        else:
            with pytest.raises(errors.ForeignKeyViolation, match=f"fk_{forgotten}_"):
                pg_app.execute(delete, (two_orgs.alice,))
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
            insert_chunk(pg_worker, row)
        pg_worker.rollback()
    # No context at all.
    valid = chunk(knowledge_base_id=two_orgs.acme_kb, document_id=two_orgs.acme_document)
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        insert_chunk(pg_worker, valid)
    pg_worker.rollback()
    # The same passage, in its own organization, base and document: accepted.
    set_context(pg_worker, org=acme)
    insert_chunk(pg_worker, valid)
    pg_worker.commit()

    assert chunk_count(acme) == 2
    assert chunk_count(globex) == 1


@pytest.mark.parametrize("role", ["app", "worker"])
def test_search_vectors_stay_in_org(two_orgs: TwoOrgs, role: str) -> None:
    """Spec 007, AC-16 (the search terms, a column of `chunks`, migration 0008): in Acme's
    context, WITHOUT any filter, the search terms read are Acme's only; the API cannot write them;
    the worker rewrites Acme's only; Globex's passages, terms included, are untouched."""
    acme, globex = two_orgs.acme, two_orgs.globex

    def globex_rows() -> list[tuple[object, ...]]:
        with role_connection("worker") as reader:
            set_context(reader, org=globex)
            return reader.execute(
                "SELECT *, search_vector::text FROM chunks ORDER BY id"
            ).fetchall()

    globex_before = globex_rows()
    assert globex_before != []
    rewrite = "UPDATE chunks SET search_vector = app_search_vector(NULL, heading_path, text)"
    with role_connection(role) as conn:
        set_context(conn, org=acme, user=two_orgs.alice)
        rows = conn.execute("SELECT organization_id, search_vector FROM chunks").fetchall()
        assert [row[0] for row in rows] == [acme]
        conn.rollback()

        set_context(conn, org=acme, user=two_orgs.alice)
        if role == "app":
            with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
                conn.execute(rewrite)
            conn.rollback()
        else:
            assert conn.execute(rewrite).rowcount == 1  # Acme's passage only
            aimed = conn.execute(rewrite + " WHERE id = %s", (two_orgs.globex_chunk,))
            assert aimed.rowcount == 0
            conn.commit()
            set_context(conn, org=acme)
            terms = conn.execute("SELECT search_vector::text FROM chunks").fetchall()
            assert terms != [(None,)]
            conn.rollback()
        columns = ["text", "id", "organization_id", "document_id"]
        if role == "app":
            columns.append("embedding")
        for column in columns:
            set_context(conn, org=acme)
            with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
                conn.execute(f"UPDATE chunks SET {column} = {column}")
            conn.rollback()

    assert globex_rows() == globex_before


def test_context_embedding_updates_respect_columns_and_organization(two_orgs: TwoOrgs) -> None:
    other_vector = vector_literal(1)
    with role_connection("worker") as conn:
        set_context(conn, org=two_orgs.acme)
        assert conn.execute("UPDATE chunks SET embedding = %s", (other_vector,)).rowcount == 1
        denied = conn.execute(
            "UPDATE chunks SET embedding = %s WHERE id = %s",
            (other_vector, two_orgs.globex_chunk),
        )
        assert denied.rowcount == 0
        conn.commit()
        set_context(conn, org=two_orgs.acme)
        stored = conn.execute("SELECT id, embedding::text FROM chunks").fetchall()
        assert stored == [(two_orgs.acme_chunk, other_vector)]
        conn.rollback()
        set_context(conn, org=two_orgs.globex)
        stored = conn.execute("SELECT id, embedding::text FROM chunks").fetchall()
        assert stored == [(two_orgs.globex_chunk, vector_literal())]


def test_api_enqueues_content_jobs_only(two_orgs: TwoOrgs) -> None:
    """Spec 011 (migration 0009): a context refresh is the operator's and the worker's; the API
    role may enqueue a content job, never a `context` one, even in its own organization."""
    document = insert_globex_document(two_orgs)
    job = {"organization_id": two_orgs.globex, "document_id": document, "attempts": 0}
    job["created_at"] = datetime(2026, 12, 22, tzinfo=UTC)
    with role_connection("app") as conn:
        set_context(conn, org=two_orgs.globex, user=two_orgs.gina)
        with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
            insert(conn, "ingestion_jobs", {"id": uuid.uuid4(), **job, "kind": "context"})
        conn.rollback()
        set_context(conn, org=two_orgs.globex, user=two_orgs.gina)
        insert(conn, "ingestion_jobs", {"id": uuid.uuid4(), **job})
        conn.commit()
    with role_connection("worker") as worker:
        set_context(worker, org=two_orgs.globex)
        kinds = worker.execute(
            "SELECT kind FROM ingestion_jobs WHERE document_id = %s", (document,)
        ).fetchall()
        assert kinds == [("content",)]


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


# --- Spec 006: personal tables (FR-7, FR-54, AC-53, ADR-0007 decision 4) ----------------------
# A Drive connection, and an authorization in progress, belong to a person, not to an
# organization: only RLS on `user_id = app_current_user()` stands between Eve's request and
# Carole's row. Every query below is written WITHOUT a user filter, on purpose.

PERSONAL_UPDATES = {
    # The API replaces the connection (new token, new generation) and marks it « to renew ».
    "drive_connections": "status = 'reconnect_required'",
    # An authorization request is created, then consumed (deleted): never updated.
    "drive_authorization_requests": None,
    # Spec 022: the authorization to send, replaced and marked « to renew » like the connection.
    "drive_export_connections": "status = 'reconnect_required'",
    # Spec 023: the authorization to read one's mail, likewise.
    "gmail_connections": "status = 'reconnect_required'",
    # Spec 029: the authorization to read one's calendar, likewise.
    "calendar_connections": "status = 'reconnect_required'",
    # Spec 041: the authorization to send an email, likewise.
    "gmail_send_connections": "status = 'reconnect_required'",
}
assert PERSONAL_UPDATES.keys() == set(PERSONAL_TABLES)


def personal_owners(conn: psycopg.Connection, table: str) -> list[uuid.UUID]:
    query = sql.SQL("SELECT user_id FROM {}").format(sql.Identifier(table))
    return [row[0] for row in conn.execute(query).fetchall()]


@pytest.mark.parametrize("table", PERSONAL_TABLES)
def test_personal_tables_are_private(
    clean_db: None, pg_app: psycopg.Connection, table: str
) -> None:
    """In Eve's request (forge_app), unfiltered reads, updates and deletes see and touch Eve's row
    only; inserting a row in Carole's name, or moving Eve's row to Carole, is refused; without a
    user context nothing is visible; Carole's row never changes. The organization of the context
    changes nothing (the row has none)."""
    carole, eve = insert_user(pg_app, "Carole"), insert_user(pg_app, "Eve")
    pg_app.commit()
    for user in (carole, eve):
        set_context(pg_app, user=user)
        insert(pg_app, table, personal_row(table, user))
        pg_app.commit()

    def caroles_rows() -> list[tuple[object, ...]]:
        set_context(pg_app, user=carole)
        rows = fingerprint(pg_app, table)
        pg_app.rollback()
        return rows

    before = caroles_rows()
    assert len(before) == 1
    update_set = PERSONAL_UPDATES[table]
    for org in (None, uuid.uuid4()):
        set_context(pg_app, user=eve, org=org)
        assert personal_owners(pg_app, table) == [eve]
        pg_app.rollback()

        update = sql.SQL("UPDATE {} SET " + (update_set or "user_id = user_id")).format(
            sql.Identifier(table)
        )
        set_context(pg_app, user=eve, org=org)
        if update_set is None:
            with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
                pg_app.execute(update)
        else:
            assert pg_app.execute(update).rowcount == 1  # Eve's row only
            aimed = sql.SQL("UPDATE {} SET " + update_set + " WHERE user_id = %s")
            assert pg_app.execute(aimed.format(sql.Identifier(table)), (carole,)).rowcount == 0
        pg_app.rollback()

        set_context(pg_app, user=eve, org=org)
        delete = sql.SQL("DELETE FROM {}").format(sql.Identifier(table))
        assert pg_app.execute(delete).rowcount == 1  # Eve's row only
        pg_app.rollback()
        set_context(pg_app, user=eve, org=org)
        aimed_delete = sql.SQL("DELETE FROM {} WHERE user_id = %s").format(sql.Identifier(table))
        assert pg_app.execute(aimed_delete, (carole,)).rowcount == 0
        pg_app.rollback()

        # A row in Carole's name, and Eve's row moved to Carole.
        set_context(pg_app, user=eve, org=org)
        with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
            insert(pg_app, table, personal_row(table, carole))
        pg_app.rollback()
        set_context(pg_app, user=eve, org=org)
        move = sql.SQL("UPDATE {} SET user_id = %s").format(sql.Identifier(table))
        expected = "permission denied" if update_set is None else "row-level security"
        with pytest.raises(errors.InsufficientPrivilege, match=expected):
            pg_app.execute(move, (carole,))
        pg_app.rollback()

    with connect_test_database("TEST_DATABASE_URL") as fresh:  # never had any context
        assert personal_owners(fresh, table) == []
        with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
            insert(fresh, table, personal_row(table, eve))
        fresh.rollback()

    assert caroles_rows() == before


def test_worker_sees_only_holders_of_its_organization(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """Plan « Isolation de la connexion Drive », point 2: the worker, under Acme's context, sees
    the connection of Carole, who holds a mount of Acme, and not Eve's (she holds none); under
    Globex's context (whose mount is held by Gina, without a connection), none; without a
    context, none. It may only read them and change their `status` and `updated_at`; it never
    sees an authorization request."""
    acme, globex = two_orgs.acme, two_orgs.globex
    carole, eve = insert_user(pg_app, "Carole"), insert_user(pg_app, "Eve")
    pg_app.commit()
    set_context(pg_app, org=acme, user=two_orgs.alice)
    for member in (carole, eve):
        insert(pg_app, "memberships", org_row("memberships", acme, member, role="member"))
    pg_app.execute(
        "UPDATE drive_mounts SET holder_user_id = %s WHERE id = %s", (carole, two_orgs.acme_mount)
    )
    pg_app.commit()
    connections = {}
    for user in (carole, eve):
        row = personal_row("drive_connections", user)
        connections[user] = row["connection_id"]
        set_context(pg_app, user=user)
        insert(pg_app, "drive_connections", row)
        insert(
            pg_app,
            "drive_authorization_requests",
            personal_row("drive_authorization_requests", user),
        )
        pg_app.commit()

    set_context(pg_worker, org=acme)
    rows = pg_worker.execute("SELECT user_id, connection_id FROM drive_connections").fetchall()
    assert rows == [(carole, connections[carole])]
    by_id = pg_worker.execute("SELECT user_id FROM drive_connections WHERE user_id = %s", (eve,))
    assert by_id.fetchall() == []
    changed = pg_worker.execute(
        "UPDATE drive_connections SET status = 'reconnect_required', updated_at = %s", (NOW,)
    )
    assert changed.rowcount == 1  # Carole's only
    pg_worker.rollback()

    for statement in (
        "UPDATE drive_connections SET refresh_token_ciphertext = 'x'::bytea",
        "UPDATE drive_connections SET google_email = 'hacked@example.com'",
        "UPDATE drive_connections SET user_id = user_id",
        "DELETE FROM drive_connections",
        "SELECT user_id FROM drive_authorization_requests",
        "DELETE FROM drive_authorization_requests",
    ):
        set_context(pg_worker, org=acme)
        with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
            pg_worker.execute(statement)
        pg_worker.rollback()
    set_context(pg_worker, org=acme)
    with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
        insert(pg_worker, "drive_connections", personal_row("drive_connections", carole))
    pg_worker.rollback()

    set_context(pg_worker, org=globex)
    assert pg_worker.execute("SELECT user_id FROM drive_connections").fetchall() == []
    assert pg_worker.execute("UPDATE drive_connections SET status = status").rowcount == 0
    pg_worker.rollback()
    assert pg_worker.execute("SELECT user_id FROM drive_connections").fetchall() == []
    pg_worker.rollback()

    # The holder changes: the worker of Acme now sees Eve's connection, and no longer Carole's.
    set_context(pg_app, org=acme, user=two_orgs.alice)
    pg_app.execute("UPDATE drive_mounts SET holder_user_id = %s", (eve,))
    pg_app.commit()
    set_context(pg_worker, org=acme)
    rows = pg_worker.execute("SELECT user_id FROM drive_connections").fetchall()
    assert rows == [(eve,)]
    pg_worker.rollback()


def test_worker_never_reaches_the_sendings(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """Spec 022 (ADR-0018, FR-19): the worker reaches neither the authorization to send of a
    person, even the holder of a mount of its organization, nor the sendings of its organization:
    nothing but the person's own request uses them."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, user=alice)  # Alice holds Acme's mount
    insert(pg_app, "drive_export_connections", personal_row("drive_export_connections", alice))
    pg_app.commit()

    for statement in (
        "SELECT user_id FROM drive_export_connections",
        "UPDATE drive_export_connections SET status = 'reconnect_required'",
        "DELETE FROM drive_export_connections",
        "SELECT id FROM result_exports",
        "UPDATE result_exports SET outcome = 'created', finished_at = started_at",
        "DELETE FROM result_exports",
    ):
        set_context(pg_worker, org=acme)
        with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
            pg_worker.execute(statement)  # type: ignore[call-overload]
        pg_worker.rollback()
    for table, row in (
        ("drive_export_connections", personal_row("drive_export_connections", alice)),
        ("result_exports", org_row("result_exports", acme, alice, run_id=two_orgs.acme_run)),
    ):
        set_context(pg_worker, org=acme)
        with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
            insert(pg_worker, table, row)
        pg_worker.rollback()


@pytest.mark.parametrize(
    "table", ["gmail_connections", "calendar_connections", "gmail_send_connections"]
)
def test_only_the_api_reaches_a_reading_authorization(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection, table: str
) -> None:
    """Spec 023 (ADR-0019, FR-6, AC-3), spec 029 (AC-1): the authorization to read Carole's mail,
    or her calendar, is used by her own requests only. The worker, under the context of her
    organization, and forge_expiry reach it in no way; nor does anyone else through forge_app
    (`test_personal_tables_are_private`)."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, user=alice)  # Alice holds Acme's mount
    insert(pg_app, table, personal_row(table, alice))
    pg_app.commit()

    statements = (
        f"SELECT user_id FROM {table}",
        f"UPDATE {table} SET status = 'reconnect_required'",
        f"DELETE FROM {table}",
    )
    for statement in statements:
        set_context(pg_worker, org=acme, user=alice)
        with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
            pg_worker.execute(statement)  # type: ignore[call-overload]
        pg_worker.rollback()
    set_context(pg_worker, org=acme, user=alice)
    with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
        insert(pg_worker, table, personal_row(table, alice))
    pg_worker.rollback()

    with connect_test_database("TEST_DATABASE_OWNER_URL") as owner:
        for statement in statements:
            with owner.transaction(force_rollback=True):
                owner.execute("SET LOCAL ROLE forge_expiry")
                with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
                    owner.execute(statement)  # type: ignore[call-overload]


HOLDER_ROLE_QUERIES = {
    "memberships": "SELECT organization_id, user_id, role FROM memberships",
    "knowledge_base_members": (
        "SELECT organization_id, knowledge_base_id, user_id, role FROM knowledge_base_members"
    ),
}


def test_worker_reads_the_role_of_holders_only(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """Migration 0007: unfiltered, under Acme's context, the worker reads the roles of Carole, who
    holds the mount of Acme's base: in the organization, and in that base only. Neither Eve nor
    Alice, members of the same organization and base who hold nothing, nor Carole's role in
    another base, nor Globex; without a context, nothing. A column outside the grant, and any
    write, are refused."""
    acme, globex = two_orgs.acme, two_orgs.globex
    carole, eve = insert_user(pg_app, "Carole"), insert_user(pg_app, "Eve")
    set_context(pg_app, org=acme, user=two_orgs.alice)
    other_base = org_row("knowledge_bases", acme, two_orgs.alice, name="Autre")
    insert(pg_app, "knowledge_bases", other_base)
    for member in (carole, eve):
        insert(pg_app, "memberships", org_row("memberships", acme, member, role="member"))
        for base in (two_orgs.acme_kb, other_base["id"]):
            row = org_row(
                "knowledge_base_members", acme, member, knowledge_base_id=base, role="editor"
            )
            insert(pg_app, "knowledge_base_members", row)
    pg_app.execute(
        "UPDATE drive_mounts SET holder_user_id = %s WHERE id = %s", (carole, two_orgs.acme_mount)
    )
    # Carole also belongs to Globex, where she holds nothing.
    pg_app.commit()
    set_context(pg_app, org=globex, user=two_orgs.gina)
    insert(pg_app, "memberships", org_row("memberships", globex, carole, role="member"))
    pg_app.commit()

    def roles(org: uuid.UUID | None) -> dict[str, list[tuple[object, ...]]]:
        if org is not None:
            set_context(pg_worker, org=org)
        found = {t: pg_worker.execute(q).fetchall() for t, q in HOLDER_ROLE_QUERIES.items()}
        pg_worker.rollback()
        return found

    assert roles(acme) == {
        "memberships": [(acme, carole, "member")],
        "knowledge_base_members": [(acme, two_orgs.acme_kb, carole, "editor")],
    }
    assert roles(globex) == {
        "memberships": [(globex, two_orgs.gina, "owner")],
        "knowledge_base_members": [(globex, two_orgs.globex_kb, two_orgs.gina, "owner")],
    }
    assert roles(None) == {"memberships": [], "knowledge_base_members": []}

    # The same people of Acme, named by their id.
    set_context(pg_worker, org=acme)
    for person in (eve, two_orgs.alice, two_orgs.gina):
        for query in HOLDER_ROLE_QUERIES.values():
            assert pg_worker.execute(f"{query} WHERE user_id = %s", (person,)).fetchall() == []
    pg_worker.rollback()

    for statement in (
        "SELECT created_at FROM memberships",
        "SELECT * FROM memberships",
        "UPDATE memberships SET role = 'owner'",
        "DELETE FROM memberships",
        "SELECT added_as_admin_at FROM knowledge_base_members",
        "SELECT * FROM knowledge_base_members",
        "UPDATE knowledge_base_members SET role = 'owner'",
        "DELETE FROM knowledge_base_members",
        "SELECT id FROM knowledge_bases",
        "SELECT id FROM users",
    ):
        set_context(pg_worker, org=acme)
        with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
            pg_worker.execute(statement)
        pg_worker.rollback()
    set_context(pg_worker, org=acme)
    with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
        insert(pg_worker, "memberships", org_row("memberships", acme, two_orgs.gina))
    pg_worker.rollback()

    # The mount changes hands: the worker now reads Eve's roles, and no longer Carole's.
    set_context(pg_app, org=acme, user=two_orgs.alice)
    pg_app.execute("UPDATE drive_mounts SET holder_user_id = %s", (eve,))
    pg_app.commit()
    assert roles(acme) == {
        "memberships": [(acme, eve, "member")],
        "knowledge_base_members": [(acme, two_orgs.acme_kb, eve, "editor")],
    }


# --- Spec 006: Drive documents and jobs, written by the worker (AC-28, AC-53, T007) ----------


def add_drive_documents(two_orgs: TwoOrgs) -> dict[uuid.UUID, uuid.UUID]:
    """The Drive document of each organization's item, and its content job, written by the
    worker under the organization's context (as a synchronization does). {org: document}."""
    documents: dict[uuid.UUID, uuid.UUID] = {}
    items = {two_orgs.acme: two_orgs.acme_item, two_orgs.globex: two_orgs.globex_item}
    bases = {two_orgs.acme: two_orgs.acme_kb, two_orgs.globex: two_orgs.globex_kb}
    with role_connection("worker") as worker:
        for org, item in items.items():
            set_context(worker, org=org)
            document = drive_document_row(org, bases[org], item)
            insert(worker, "documents", document)
            job = org_row("ingestion_jobs", org, uuid.uuid4(), document_id=document["id"])
            insert(worker, "ingestion_jobs", job | {"available_at": NOW, "deferrals": 1})
            worker.commit()
            documents[org] = document["id"]
    return documents


def test_worker_drive_writes_cannot_reach_other_org(
    two_orgs: TwoOrgs, pg_worker: psycopg.Connection
) -> None:
    """AC-28 (database side): under Acme's context, the worker cannot create a Drive document or
    a job in Globex: attached to Globex (RLS WITH CHECK), or under Acme's id but pointing at
    Globex's Drive item, base or document (composite foreign keys); nor without any context. It
    cannot delete Globex's documents, named by their id."""
    acme, globex = two_orgs.acme, two_orgs.globex
    documents = add_drive_documents(two_orgs)
    # A free item (no document yet) in each organization, and a Globex Drive document without
    # a job: a refusal below is then the one under test, not a uniqueness.
    other_item = org_row("drive_items", acme, two_orgs.alice, mount_id=two_orgs.acme_mount)
    globex_free = org_row("drive_items", globex, two_orgs.gina, mount_id=two_orgs.globex_mount)
    globex_used = org_row("drive_items", globex, two_orgs.gina, mount_id=two_orgs.globex_mount)
    jobless = drive_document_row(globex, two_orgs.globex_kb, globex_used["id"])
    for org, rows in (
        (acme, (("drive_items", other_item),)),
        (
            globex,
            (("drive_items", globex_free), ("drive_items", globex_used), ("documents", jobless)),
        ),
    ):
        set_context(pg_worker, org=org)
        for table, row in rows:
            insert(pg_worker, table, row)
        pg_worker.commit()

    def drive_document(**overrides: object) -> dict[str, object]:
        return drive_document_row(acme, two_orgs.acme_kb, other_item["id"], **overrides)

    refusals: tuple[tuple[str, dict[str, object], str], ...] = (
        (
            "documents",
            drive_document_row(globex, two_orgs.globex_kb, two_orgs.globex_item),
            "row-level security",
        ),
        ("documents", drive_document(drive_item_id=globex_free["id"]), "foreign key"),
        ("documents", drive_document(knowledge_base_id=two_orgs.globex_kb), "foreign key"),
        (
            "ingestion_jobs",
            org_row("ingestion_jobs", globex, two_orgs.gina, document_id=jobless["id"]),
            "row-level security",
        ),
        (
            "ingestion_jobs",
            org_row("ingestion_jobs", acme, two_orgs.alice, document_id=jobless["id"]),
            "foreign key",
        ),
    )
    for table, row, expected in refusals:
        set_context(pg_worker, org=acme)
        with pytest.raises(psycopg.Error, match=expected):
            insert(pg_worker, table, row)
        pg_worker.rollback()
    # No context at all.
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        insert(pg_worker, "documents", drive_document())
    pg_worker.rollback()
    # Globex's Drive document, named by its id: out of reach.
    set_context(pg_worker, org=acme)
    deleted = pg_worker.execute("DELETE FROM documents WHERE id = %s", (documents[globex],))
    assert deleted.rowcount == 0
    pg_worker.commit()
    # The same document, in its own organization, base and item: accepted.
    set_context(pg_worker, org=acme)
    insert(pg_worker, "documents", drive_document())
    pg_worker.commit()

    with role_connection("worker") as reader:
        for org, expected_count in ((acme, 3), (globex, 3)):
            set_context(reader, org=org)
            assert len(org_values(reader, "documents")) == expected_count, org
            reader.rollback()


def test_worker_unfiltered_drive_reads_stay_in_org(
    two_orgs: TwoOrgs, pg_worker: psycopg.Connection
) -> None:
    """AC-28 (database side): the worker, under the organization of the mount or job it handles,
    reads and changes without any filter only that organization's mounts, Drive items, Drive
    documents and their jobs; Globex's, named by their id, are not there; without a context,
    nothing is."""
    documents = add_drive_documents(two_orgs)
    mounts = {two_orgs.acme: two_orgs.acme_mount, two_orgs.globex: two_orgs.globex_mount}
    items = {two_orgs.acme: two_orgs.acme_item, two_orgs.globex: two_orgs.globex_item}
    for org, document in documents.items():
        other = next(o for o in documents if o != org)
        set_context(pg_worker, org=org)
        rows = pg_worker.execute(
            "SELECT m.organization_id, m.id, i.id, d.id, j.organization_id, j.deferrals "
            "FROM drive_mounts m JOIN drive_items i ON i.mount_id = m.id "
            "JOIN documents d ON d.drive_item_id = i.id "
            "JOIN ingestion_jobs j ON j.document_id = d.id"
        ).fetchall()
        assert rows == [(org, mounts[org], items[org], document, org, 1)]
        for table, other_id in (
            ("documents", documents[other]),
            ("drive_items", items[other]),
            ("drive_mounts", mounts[other]),
        ):
            query = sql.SQL("SELECT id FROM {} WHERE id = %s").format(sql.Identifier(table))
            assert pg_worker.execute(query, (other_id,)).fetchall() == [], table
        drive_documents = "SELECT id FROM documents WHERE drive_item_id IS NOT NULL"
        assert pg_worker.execute(drive_documents).fetchall() == [(document,)]
        assert pg_worker.execute("UPDATE drive_items SET acl_uncertain = true").rowcount == 1
        assert pg_worker.execute("UPDATE drive_mounts SET delay_count = 1").rowcount == 1
        assert pg_worker.execute("UPDATE ingestion_jobs SET deferrals = 2").rowcount == 2
        assert (
            pg_worker.execute("DELETE FROM documents WHERE drive_item_id IS NOT NULL").rowcount == 1
        )
        assert pg_worker.execute("DELETE FROM drive_mounts").rowcount == 1
        pg_worker.rollback()

    for table in ("drive_mounts", "drive_items", "documents", "ingestion_jobs"):
        assert org_values(pg_worker, table) == [], table
    pg_worker.rollback()


def test_tool_server_organization_and_confirmation_owner(two_orgs, pg_app):
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    server_id, conversation_id, confirmation_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    insert(
        pg_app,
        "tool_servers",
        {
            "id": server_id,
            "organization_id": two_orgs.acme,
            "name": "Test",
            "url": "https://tools.example.test/mcp",
            "host": "tools.example.test",
            "level": "standard",
            "created_at": now,
            "updated_at": now,
        },
    )
    insert(
        pg_app,
        "tool_server_tools",
        {
            "organization_id": two_orgs.acme,
            "server_id": server_id,
            "name": "read",
            "description": "Read",
            "input_schema_text": '{"type":"object"}',
            "fingerprint": "a" * 64,
            "read_at": now,
        },
    )
    insert(
        pg_app,
        "conversations",
        org_row(
            "conversations",
            two_orgs.acme,
            two_orgs.alice,
            id=conversation_id,
            agent_name="assistant",
            tool_server_id=server_id,
            had_tool_server=True,
        ),
    )
    insert(
        pg_app,
        "tool_confirmations",
        {
            "id": confirmation_id,
            "organization_id": two_orgs.acme,
            "user_id": two_orgs.alice,
            "conversation_id": conversation_id,
            "server_id": server_id,
            "tool_name": "read",
            "tool_call_id": "call",
            "fingerprint": "a" * 64,
            "arguments_digest": "b" * 64,
            "status": "pending",
            "created_at": now,
            "expires_at": now + timedelta(hours=1),
        },
    )
    with pytest.raises(errors.CheckViolation), pg_app.transaction():
        pg_app.execute("UPDATE tool_server_tools SET open = true")
    with pytest.raises(errors.CheckViolation), pg_app.transaction():
        pg_app.execute("UPDATE tool_servers SET level = 'unknown'")
    with pytest.raises(errors.CheckViolation), pg_app.transaction():
        pg_app.execute("UPDATE tool_confirmations SET status = 'unknown'")
    with pytest.raises(errors.UniqueViolation), pg_app.transaction():
        pg_app.execute(
            """
            INSERT INTO tool_confirmations
                (id, organization_id, user_id, conversation_id, server_id, tool_name, tool_call_id,
                 fingerprint, arguments_digest, status, created_at, expires_at)
            SELECT %s, organization_id, user_id, conversation_id, server_id, tool_name, 'other',
                fingerprint, arguments_digest, status, created_at, expires_at
            FROM tool_confirmations WHERE id = %s
            """,
            (uuid.uuid4(), confirmation_id),
        )
    pg_app.commit()

    set_context(pg_app, org=two_orgs.globex, user=two_orgs.gina)
    for table in ("tool_servers", "tool_server_tools", "tool_confirmations"):
        assert not pg_app.execute(
            sql.SQL("SELECT * FROM {}").format(sql.Identifier(table))
        ).fetchall()
    assert pg_app.execute("UPDATE tool_servers SET name = 'other'").rowcount == 0
    assert pg_app.execute("UPDATE tool_server_tools SET description = 'other'").rowcount == 0
    assert pg_app.execute("DELETE FROM tool_server_tools").rowcount == 0
    assert pg_app.execute("DELETE FROM tool_servers").rowcount == 0
    assert pg_app.execute("UPDATE tool_confirmations SET status = 'approved'").rowcount == 0
    with pytest.raises(errors.InsufficientPrivilege), pg_app.transaction():
        insert(
            pg_app,
            "tool_servers",
            {
                "id": uuid.uuid4(),
                "organization_id": two_orgs.acme,
                "name": "Other",
                "url": "https://tools.example.test/mcp",
                "host": "tools.example.test",
                "level": "standard",
                "created_at": now,
                "updated_at": now,
            },
        )
    with pytest.raises(errors.InsufficientPrivilege), pg_app.transaction():
        insert(
            pg_app,
            "tool_server_tools",
            {
                "organization_id": two_orgs.acme,
                "server_id": server_id,
                "name": "other",
                "description": "Other",
                "input_schema_text": '{"type":"object"}',
                "fingerprint": "a" * 64,
                "read_at": now,
            },
        )
    with pytest.raises(errors.InsufficientPrivilege), pg_app.transaction():
        insert(
            pg_app,
            "tool_confirmations",
            {
                "id": uuid.uuid4(),
                "organization_id": two_orgs.acme,
                "user_id": two_orgs.alice,
                "conversation_id": conversation_id,
                "server_id": server_id,
                "tool_name": "read",
                "tool_call_id": "other",
                "fingerprint": "a" * 64,
                "arguments_digest": "b" * 64,
                "status": "pending",
                "created_at": now,
                "expires_at": now + timedelta(hours=1),
            },
        )
    pg_app.rollback()

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.gina)
    assert pg_app.execute("SELECT id FROM tool_servers").fetchall() == [(server_id,)]
    assert not pg_app.execute("SELECT id FROM tool_confirmations").fetchall()
    assert pg_app.execute("UPDATE tool_confirmations SET status = 'approved'").rowcount == 0
    pg_app.rollback()

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert pg_app.execute("DELETE FROM tool_servers").rowcount == 1
    assert pg_app.execute(
        "SELECT tool_server_id, had_tool_server FROM conversations WHERE id = %s",
        (conversation_id,),
    ).fetchone() == (None, True)
    assert pg_app.execute(
        "SELECT server_id FROM tool_confirmations WHERE id = %s", (confirmation_id,)
    ).fetchone() == (None,)
    assert not pg_app.execute("SELECT * FROM tool_server_tools").fetchall()
    pg_app.rollback()


def test_history_rename_delete_and_checkpoint_owner(two_orgs: TwoOrgs, pg_app) -> None:
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    own = pg_app.execute("SELECT id FROM conversations").fetchone()[0]
    assert (
        pg_app.execute("UPDATE conversations SET title = 'Private', title_key = 'private'").rowcount
        == 1
    )
    pg_app.commit()

    set_context(pg_app, org=two_orgs.globex, user=two_orgs.gina)
    assert (
        pg_app.execute(
            "UPDATE conversations SET title = 'Foreign', title_key = 'foreign' WHERE id = %s",
            (own,),
        ).rowcount
        == 0
    )
    assert pg_app.execute("DELETE FROM conversations WHERE id = %s", (own,)).rowcount == 0
    pg_app.rollback()

    bob = insert_user(pg_app, "Bob")
    set_context(pg_app, org=two_orgs.acme, user=bob)
    insert(pg_app, "memberships", org_row("memberships", two_orgs.acme, bob, role="admin"))
    pg_app.commit()
    set_context(pg_app, org=two_orgs.acme, user=bob)
    assert (
        pg_app.execute("UPDATE conversations SET title = 'Foreign', title_key = 'foreign'").rowcount
        == 0
    )
    assert pg_app.execute("DELETE FROM conversations").rowcount == 0
    pg_app.rollback()

    for table in CHECKPOINT_TABLES:
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        with pytest.raises(errors.ForeignKeyViolation):
            insert(pg_app, table, org_row(table, two_orgs.acme, two_orgs.alice))
        pg_app.rollback()

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert pg_app.execute("SELECT title FROM conversations WHERE id = %s", (own,)).fetchone() == (
        "Private",
    )
    assert pg_app.execute("DELETE FROM conversations WHERE id = %s", (own,)).rowcount == 1
    for table in CHECKPOINT_TABLES:
        assert pg_app.execute(
            sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
        ).fetchone() == (0,)
    pg_app.rollback()


# --- Spec 045 (migration 0040): a rule that sends by itself ---


def test_nobody_but_its_person_moves_a_rule(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> None:
    """AC-2, AC-8: another member can end a rule, and nothing else: neither start it again, nor
    change its numbers, nor write one in the name of its person, nor read what it says."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, org=acme, user=alice)
    [workflow] = pg_app.execute("SELECT id FROM workflows").fetchone() or [None]
    bob = insert_user(pg_app, "Bob")
    insert(pg_app, "memberships", org_row("memberships", acme, bob, role="admin"))
    pg_app.commit()

    set_context(pg_app, org=acme, user=bob)
    assert pg_app.execute("SELECT user_id FROM email_rules").fetchall() == [(alice,)]
    assert pg_app.execute("SELECT rule_id FROM email_rule_contents").fetchall() == []
    assert pg_app.execute("DELETE FROM email_rule_contents").rowcount == 0
    refused = (
        "UPDATE email_rules SET sent_total = 7",
        "UPDATE email_rules SET status = 'suspended', reason = 'table', ended_at = now()",
    )
    end = "UPDATE email_rules SET status = 'ended', reason = 'administrator', ended_at = now()"
    for statement in refused:
        with pytest.raises(errors.InsufficientPrivilege, match="row-level"), pg_app.transaction():
            pg_app.execute(statement)  # type: ignore[call-overload]
    with pytest.raises(errors.InsufficientPrivilege, match="row-level"), pg_app.transaction():
        insert(pg_app, "email_rules", org_row("email_rules", acme, alice, workflow_id=workflow))
    assert pg_app.execute(end).rowcount == 1
    again = "UPDATE email_rules SET status = 'active', reason = NULL, ended_at = NULL"
    with pytest.raises(errors.InsufficientPrivilege, match="row-level"), pg_app.transaction():
        pg_app.execute(again)
    pg_app.rollback()
