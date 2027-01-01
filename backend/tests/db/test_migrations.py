"""Alembic migrations against `forge_test`: tables, constraints, indexes, downgrade.

Constraints are checked by behaviour, on TEMP copies of the tables (`LIKE … INCLUDING ALL`
copies CHECK, NOT NULL, unique and partial indexes, but neither foreign keys nor RLS), so these
tests keep working once the organization tables are under FORCE ROW LEVEL SECURITY.
"""

import uuid
import warnings
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psycopg
import pytest
from alembic import command as alembic_command
from alembic.autogenerate import compare_metadata
from alembic.config import Config as AlembicConfig
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from psycopg import errors, sql
from psycopg.types.json import Jsonb
from sqlalchemy import create_engine, pool
from sqlalchemy.exc import SAWarning

from app.db.tables import metadata
from app.services.organizations import INITIAL_SPENDING_LIMITS
from tests.conftest import connect_test_database, database_url_from_env
from tests.db.conftest import (
    CHECKPOINT_TABLES,
    EMBEDDING_DIMENSION,
    PERSONAL_TABLES,
    SPENDING_MONTH,
    TwoOrgs,
    citation,
    document_row,
    drive_document_row,
    drive_id,
    insert,
    insert_user,
    org_row,
    organization_rules,
    personal_row,
    set_context,
    suspend,
    thread_key,
    vector_literal,
)

EXPECTED_TABLES = {
    "users",
    "sessions",
    "login_requests",
    "organizations",
    "memberships",
    "invitations",
    "conversations",
    "audit_events",
    # Spec 004 (migration 0004).
    "knowledge_bases",
    "knowledge_base_members",
    "documents",
    "ingestion_jobs",
    "chunks",
    # Spec 028 (migration 0023).
    "document_previews",
    # Spec 004 (migration 0005).
    "conversation_knowledge_bases",
    "conversation_messages",
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    # Spec 006 (migration 0006).
    "drive_mounts",
    "drive_items",
    "drive_connections",
    "drive_authorization_requests",
    "drive_access_checks",
    # Spec 007 (migration 0008).
    "search_backfill",
    # Spec 009 (migration 0010).
    "configured_agents",
    "configured_agent_knowledge_bases",
    "configured_agent_shares",
    # Spec 015 (migration 0024).
    "configured_agent_versions",
    "configured_agent_drafts",
    # Spec 012 (migration 0011).
    "analyses",
    "analysis_documents",
    # Spec 013 (migration 0012).
    "person_spending",
    "spending_reservations",
    "platform_spending",
    # Spec 018 (migration 0013).
    "workflows",
    "workflow_knowledge_bases",
    "workflow_runs",
    # Spec 020 (migration 0017).
    "workflow_shares",
    # Spec 022 (migration 0018).
    "drive_export_connections",
    "result_exports",
    # Spec 023 (migration 0019).
    "gmail_connections",
    "tool_servers",
    "tool_server_tools",
    "tool_confirmations",
    # Spec 042 (migration 0025).
    "copilot_links",
    "copilot_forbidden_sites",
    "copilot_action_sites",  # spec 043 (migration 0039)
    # Spec 030 (migration 0026).
    "erased_organizations",
    # Spec 031 (migration 0027).
    "support_codes",
    "support_requests",
    # Spec 033 (migration 0028).
    "missions",
    # Spec 029 (migration 0036).
    "calendar_connections",
    # Spec 041 (migration 0038).
    "gmail_send_connections",
    "email_batches",
    "email_sendings",
    # Spec 045 (migration 0040).
    "email_rules",
    "email_rule_contents",
    "regular_tasks",  # spec 063 (migration 0052)
    "agent_guides",  # spec 049 (migration 0043)
    "agent_favorites",  # spec 050 (migration 0044)
    # Spec 052 (migration 0046).
    "data_sources",
    "data_source_people",
    "data_source_tables",
    # Spec 054 (migration 0048).
    "registry_servers",
    "registry_state",
    # Spec 056 (migration 0049).
    "tool_server_logins",
    "tool_server_connections",
    "tool_server_authorizations",
}
TABLES_ADDED_BY_0008 = {"search_backfill"}
TABLES_ADDED_BY_0010 = {
    "configured_agents",
    "configured_agent_knowledge_bases",
    "configured_agent_shares",
}
TABLES_ADDED_BY_0011 = {"analyses", "analysis_documents"}
TABLES_ADDED_BY_0012 = {"person_spending", "spending_reservations", "platform_spending"}
TABLES_ADDED_BY_0013 = {"workflows", "workflow_knowledge_bases", "workflow_runs"}
TABLES_ADDED_BY_0017 = {"workflow_shares"}
TABLES_ADDED_BY_0018 = {"drive_export_connections", "result_exports"}
TABLES_ADDED_BY_0019 = {"gmail_connections"}
TABLES_ADDED_BY_0020 = {"tool_servers", "tool_server_tools", "tool_confirmations"}
TABLES_ADDED_BY_0023 = {"document_previews"}
TABLES_ADDED_BY_0024 = {"configured_agent_versions", "configured_agent_drafts"}
TABLES_ADDED_BY_0025 = {"copilot_links", "copilot_forbidden_sites"}
# What every downgrade before 0026 takes away beside its own: add here the tables of a migration
# to come.
TABLES_ADDED_BY_0027 = {"support_codes", "support_requests"}
TABLES_ADDED_BY_0028 = {"missions"}
TABLES_ADDED_BY_0036 = {"calendar_connections"}
TABLES_ADDED_BY_0038 = {"gmail_send_connections", "email_batches", "email_sendings"}
TABLES_ADDED_BY_0039 = {"copilot_action_sites"}
TABLES_ADDED_BY_0040 = {"email_rules", "email_rule_contents"}
TABLES_ADDED_BY_0043 = {"agent_guides"}
TABLES_ADDED_BY_0044 = {"agent_favorites"}
TABLES_ADDED_BY_0046 = {"data_sources", "data_source_people", "data_source_tables"}
TABLES_ADDED_BY_0048 = {"registry_servers", "registry_state"}
TABLES_ADDED_BY_0049 = {
    "tool_server_logins",
    "tool_server_connections",
    "tool_server_authorizations",
}
TABLES_ADDED_BY_0052 = {"regular_tasks"}
TABLES_ADDED_SINCE_0028 = (
    TABLES_ADDED_BY_0028
    | TABLES_ADDED_BY_0036
    | TABLES_ADDED_BY_0038
    | TABLES_ADDED_BY_0039
    | TABLES_ADDED_BY_0040
    | TABLES_ADDED_BY_0043
    | TABLES_ADDED_BY_0044
    | TABLES_ADDED_BY_0046
    | TABLES_ADDED_BY_0048
    | TABLES_ADDED_BY_0049
    | TABLES_ADDED_BY_0052
)
TABLES_ADDED_SINCE_0027 = TABLES_ADDED_BY_0027 | TABLES_ADDED_SINCE_0028
TABLES_ADDED_SINCE_0026 = {"erased_organizations"} | TABLES_ADDED_SINCE_0027
NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


def test_0009_context_defaults_for_existing_documents_and_jobs(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_worker: psycopg.Connection,
) -> None:
    acme = two_orgs.acme
    alembic_command.downgrade(migrated_db, "0008")
    try:
        set_context(pg_worker, org=acme)
        assert pg_worker.execute("SELECT count(*) FROM documents").fetchone() == (1,)
        with pytest.raises(errors.UndefinedColumn):
            pg_worker.execute("SELECT embedding_input_policy FROM documents").fetchone()
    finally:
        pg_worker.rollback()
        alembic_command.upgrade(migrated_db, "head")

    set_context(pg_worker, org=acme)
    assert pg_worker.execute(
        "SELECT embedding_input_policy, embedding_context_stale FROM documents"
    ).fetchall() == [("raw-v1", False)]
    assert pg_worker.execute("SELECT kind FROM ingestion_jobs").fetchall() == [("content",)]
    pg_worker.rollback()
    set_context(pg_worker, org=acme)
    with pytest.raises(errors.CheckViolation, match="ck_documents_embedding_input_policy"):
        pg_worker.execute("UPDATE documents SET embedding_input_policy = 'future'")
    pg_worker.rollback()
    set_context(pg_worker, org=acme)
    with pytest.raises(errors.CheckViolation, match="ck_ingestion_jobs_kind"):
        pg_worker.execute("UPDATE ingestion_jobs SET kind = 'other'")
    pg_worker.rollback()


def public_tables(conn: psycopg.Connection) -> set[str]:
    rows = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()
    return {r[0] for r in rows}


def base_row(table: str) -> dict[str, Any]:
    """A valid row for `table` (foreign keys are not copied to the TEMP table)."""
    org, user = uuid.uuid4(), uuid.uuid4()
    rows: dict[str, dict[str, Any]] = {
        "users": {
            "id": uuid.uuid4(),
            "google_sub": "sub-1",
            "email": "Alice@Example.com",
            "email_normalized": "alice@example.com",
            "name": "Alice",
            "picture_url": None,
            "created_at": NOW,
            "last_login_at": NOW,
        },
        "organizations": {"id": org, "name": "Acme", "created_at": NOW, **organization_rules()},
        "memberships": {
            "organization_id": org,
            "user_id": user,
            "role": "member",
            "created_at": NOW,
            "updated_at": NOW,
        },
        "copilot_action_sites": {"organization_id": org, "site": "acme.fr"},
        "invitations": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "email_normalized": "bob@example.com",
            "role": "member",
            "invited_by": user,
            "created_at": NOW,
            "expires_at": NOW + timedelta(days=7),
            "status": "pending",
            "decided_at": None,
            "decided_by": None,
        },
        "audit_events": {
            "organization_id": org,
            "occurred_at": NOW,
            "actor_user_id": user,
            "action": "organization.created",
            "target_type": "organization",
            "target_id": str(org),
            "outcome": "success",
            "details": Jsonb({}),
        },
        "knowledge_bases": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "name": "Contrats",
            "level": "standard",
            "created_by": user,
            "created_at": NOW,
            "updated_at": NOW,
        },
        "knowledge_base_members": {
            "organization_id": org,
            "knowledge_base_id": uuid.uuid4(),
            "user_id": user,
            "role": "owner",
            "added_as_admin_at": None,
            "created_at": NOW,
            "updated_at": NOW,
        },
        "documents": document_row(org, user),
        "ingestion_jobs": org_row("ingestion_jobs", org, user),
        # Spec 007: a passage carries search terms (a literal here: these rows only probe the
        # constraints of a TEMP copy; the passages of the tests get theirs from the SQL function).
        "chunks": org_row("chunks", org, user, search_vector="'preav':1"),
        **{
            table: org_row(table, org, user)
            for table in (
                "conversation_knowledge_bases",
                "conversation_messages",
                "checkpoints",
                "checkpoint_blobs",
                "checkpoint_writes",
                "drive_mounts",
                "drive_items",
                "drive_access_checks",
                "conversations",
                "configured_agents",
                "configured_agent_versions",
                "configured_agent_drafts",
                "analyses",
                "analysis_documents",
                "missions",
                "person_spending",
                "spending_reservations",
                "workflows",
                "workflow_knowledge_bases",
                "workflow_runs",
                "workflow_shares",
                "result_exports",
                "email_batches",
                "email_sendings",
                "email_rules",
                "email_rule_contents",
                "regular_tasks",
                "agent_guides",
                "agent_favorites",
                "data_sources",
                "data_source_people",
                "data_source_tables",
                "support_requests",
            )
        },
        **{table: personal_row(table, user) for table in PERSONAL_TABLES},
        "search_backfill": org_row("search_backfill", org, user),
        "platform_spending": {"month": SPENDING_MONTH, "used_micros": 0},
    }
    return rows[table]


class TempTable:
    """TEMP copy of a real table, with its constraints and indexes, for behavioural checks."""

    def __init__(self, conn: psycopg.Connection, table: str) -> None:
        self.conn, self.table, self.name = conn, table, f"tmp_{table}"
        conn.execute(
            sql.SQL("CREATE TEMP TABLE {} (LIKE {} INCLUDING ALL)").format(
                sql.Identifier(self.name), sql.Identifier(table)
            )
        )

    def insert(self, **overrides: Any) -> None:
        row = base_row(self.table) | overrides
        query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier(self.name),
            sql.SQL(", ").join(map(sql.Identifier, row)),
            sql.SQL(", ").join(sql.Placeholder() * len(row)),
        )
        self.conn.execute(query, list(row.values()))

    def rejects(self, error: type[Exception], *rows: dict[str, Any]) -> bool:
        """True if inserting `rows` (in one rolled-back savepoint) raises `error`."""
        try:
            with self.conn.transaction(force_rollback=True):
                for row in rows:
                    self.insert(**row)
        except error:
            return True
        return False


def test_upgrade_creates_expected_tables(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    assert public_tables(pg_owner) == EXPECTED_TABLES | {"alembic_version"}

    # users: google_sub unique; email_normalized indexed but NOT unique (FR-33: emails change).
    users = TempTable(pg_owner, "users")
    assert users.rejects(errors.UniqueViolation, {}, {"id": uuid.uuid4()})
    assert not users.rejects(Exception, {}, {"id": uuid.uuid4(), "google_sub": "sub-2"}), (
        "two accounts may share an email_normalized"
    )
    email_indexes = pg_owner.execute(
        """
        SELECT i.indisunique FROM pg_index i
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
        WHERE i.indrelid = 'users'::regclass AND a.attname = 'email_normalized'
        """
    ).fetchall()
    assert email_indexes == [(False,)]

    # invitations: one pending invitation per (organization, email); others are history.
    inv = TempTable(pg_owner, "invitations")
    org = uuid.uuid4()
    pending = {"organization_id": org, "status": "pending"}
    assert inv.rejects(errors.UniqueViolation, pending, pending | {"id": uuid.uuid4()})
    assert not inv.rejects(
        Exception, pending, {"organization_id": org, "status": "revoked", "id": uuid.uuid4()}
    )
    assert not inv.rejects(
        Exception, pending, pending | {"id": uuid.uuid4(), "organization_id": uuid.uuid4()}
    )

    # CHECK constraints: roles, statuses, outcome, target type, organization name length.
    members = TempTable(pg_owner, "memberships")
    for role in ("owner", "admin", "member", "guest"):
        assert not members.rejects(Exception, {"role": role})
        assert not inv.rejects(Exception, {"role": role})
    assert members.rejects(errors.CheckViolation, {"role": "superadmin"})
    assert members.rejects(errors.CheckViolation, {"role": "Owner"})
    assert inv.rejects(errors.CheckViolation, {"role": "root"})
    for status in ("pending", "accepted", "declined", "revoked", "expired"):
        assert not inv.rejects(Exception, {"status": status})
    assert inv.rejects(errors.CheckViolation, {"status": "done"})

    orgs = TempTable(pg_owner, "organizations")
    assert not orgs.rejects(Exception, {"name": "x"})
    assert not orgs.rejects(Exception, {"name": "x" * 100})
    for bad in ("", "   ", "x" * 101):
        assert orgs.rejects(errors.CheckViolation, {"name": bad}), repr(bad)

    audit = TempTable(pg_owner, "audit_events")
    assert not audit.rejects(Exception, {"outcome": "denied", "target_type": None})
    assert audit.rejects(errors.CheckViolation, {"outcome": "maybe"})
    assert audit.rejects(errors.CheckViolation, {"target_type": "user"})


def current_revision(conn: psycopg.Connection) -> str | None:
    row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    return row[0] if row else None


def test_upgrade_downgrade_roundtrip(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    head = ScriptDirectory.from_config(migrated_db).get_current_head()
    assert head is not None
    pg_owner.autocommit = True

    alembic_command.downgrade(migrated_db, "base")
    assert public_tables(pg_owner) == {"alembic_version"}
    assert current_revision(pg_owner) is None

    alembic_command.upgrade(migrated_db, "head")
    assert public_tables(pg_owner) == EXPECTED_TABLES | {"alembic_version"}
    assert current_revision(pg_owner) == head


def test_migrations_match_table_definitions(migrated_db: AlembicConfig) -> None:
    """`app/db/tables.py` (used by the code) and the migrations (the real schema) agree.

    SQLAlchemy (2.1) reflects the `NOT VALID` check constraint of 0008 (`ck_chunks_search_vector`)
    with `dialect_options={"not_valid": True}` and passes that dict to `CheckConstraint` as a
    keyword it cannot validate (`SAWarning: Can't validate argument 'dialect_options'`): a
    reflection quirk, not a difference of schema. That warning only is absorbed; any other
    warning of the comparison fails the test."""
    engine = create_engine(
        database_url_from_env("TEST_DATABASE_OWNER_URL"), poolclass=pool.NullPool
    )
    try:
        with engine.connect() as conn, warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            diff = compare_metadata(MigrationContext.configure(conn), metadata)
    finally:
        engine.dispose()
    assert diff == []
    unexpected = [
        str(w.message)
        for w in caught
        if not (issubclass(w.category, SAWarning) and "'dialect_options'" in str(w.message))
    ]
    assert unexpected == []


@pytest.mark.parametrize("table", sorted(EXPECTED_TABLES))
def test_timestamps_have_no_server_default(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection, table: str
) -> None:
    """Dates come from the injected clock (plan T14), never from a `DEFAULT now()`."""
    defaults = pg_owner.execute(
        """
        SELECT column_name, column_default FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s AND column_default IS NOT NULL
          AND data_type LIKE 'timestamp%%'
        """,
        (table,),
    ).fetchall()
    assert defaults == []


# --- Spec 003: migration 0003_model_gateway ---------------------------------------------------

# The platform default when spec 003 shipped: rules of the existing organizations and model of the
# existing conversations (plan « Données et persistance », R6).
INITIAL_MODEL_ID = "anthropic:claude-opus-5-5"


def test_0003_fills_existing_organizations_and_conversations(
    clean_db: None, migrated_db: AlembicConfig, pg_app: psycopg.Connection
) -> None:
    """AC-7 (existing organizations), FR-9, FR-18: rows written at revision 0002 (as forge_app,
    under their context: FORCE RLS) get the platform default when 0003 runs. The fill is the
    columns' DEFAULT (DDL), not an UPDATE: RLS is never disabled."""
    org, conversation = uuid.uuid4(), uuid.uuid4()
    alembic_command.downgrade(migrated_db, "0002")
    try:
        alice = insert_user(pg_app, "Alice")
        set_context(pg_app, org=org, user=alice)
        insert(pg_app, "organizations", {"id": org, "name": "Legacy", "created_at": NOW})
        insert(
            pg_app,
            "conversations",
            {
                "id": conversation,
                "organization_id": org,
                "user_id": alice,
                "agent_name": "assistant",
                "created_at": NOW,
            },
        )
        pg_app.commit()  # no lock held by forge_app while the migration runs
    finally:
        alembic_command.upgrade(migrated_db, "head")

    set_context(pg_app, org=org, user=alice)
    rules = pg_app.execute("SELECT allowed_model_ids, default_model_id FROM organizations")
    assert rules.fetchall() == [([INITIAL_MODEL_ID], INITIAL_MODEL_ID)]
    models = pg_app.execute("SELECT id, model_id FROM conversations").fetchall()
    assert models == [(conversation, INITIAL_MODEL_ID)]
    pg_app.rollback()


# Rules the database refuses (AC-10, database side): CHECK ck_organizations_model_rules.
OTHER_MODEL_ID = "google_genai:gemini-3.5-flash"
INVALID_RULES = {
    "empty": ([], INITIAL_MODEL_ID),
    "default_not_allowed": ([OTHER_MODEL_ID], INITIAL_MODEL_ID),
    "over_50": ([INITIAL_MODEL_ID] + [f"ollama:model-{i}" for i in range(50)], INITIAL_MODEL_ID),
}


def organization(org: uuid.UUID, allowed: list[str], default: str) -> dict[str, Any]:
    """An `organizations` row with these rules (from 0004 on, with its confidential models)."""
    return {"id": org, "name": "Acme", "created_at": NOW} | organization_rules(
        tuple(allowed), default
    )


@pytest.mark.parametrize("case", sorted(INVALID_RULES))
def test_model_rules_check_constraint(
    clean_db: None, pg_app: psycopg.Connection, case: str
) -> None:
    """Refused by the database itself, as forge_app under the organization's context: on INSERT
    (a new organization) and on UPDATE (the rules of an existing one)."""
    allowed, default = INVALID_RULES[case]
    org = uuid.uuid4()

    set_context(pg_app, org=org)
    with pytest.raises(errors.CheckViolation, match="ck_organizations_model_rules"):
        insert(pg_app, "organizations", organization(org, allowed, default))
    pg_app.rollback()

    set_context(pg_app, org=org)
    insert(pg_app, "organizations", organization(org, [INITIAL_MODEL_ID], INITIAL_MODEL_ID))
    pg_app.commit()
    set_context(pg_app, org=org)
    with pytest.raises(errors.CheckViolation, match="ck_organizations_model_rules"):
        pg_app.execute(
            "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s",
            (allowed, default),
        )
    pg_app.rollback()


@pytest.mark.parametrize(
    ("allowed", "default"),
    [
        pytest.param([INITIAL_MODEL_ID], INITIAL_MODEL_ID, id="one"),
        pytest.param([INITIAL_MODEL_ID, OTHER_MODEL_ID], OTHER_MODEL_ID, id="default_second"),
        pytest.param(
            [INITIAL_MODEL_ID] + [f"ollama:model-{i}" for i in range(49)],
            INITIAL_MODEL_ID,
            id="50",
        ),
    ],
)
def test_model_rules_check_constraint_accepts_valid_rules(
    clean_db: None, pg_app: psycopg.Connection, allowed: list[str], default: str
) -> None:
    """The bounds of the CHECK: 1 to 50 allowed models, the default among them."""
    org = uuid.uuid4()
    set_context(pg_app, org=org)
    insert(pg_app, "organizations", organization(org, allowed, default))
    row = pg_app.execute("SELECT allowed_model_ids, default_model_id FROM organizations")
    assert row.fetchall() == [(allowed, default)]
    pg_app.rollback()


def test_audit_accepts_error_outcome_and_agent_target(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """Usage log (FR-29): an agent run is audited with outcome `error` and target `agent`."""
    audit = TempTable(pg_owner, "audit_events")
    assert not audit.rejects(Exception, {"outcome": "error"})
    assert not audit.rejects(
        Exception, {"action": "agent.run", "target_type": "agent", "target_id": "assistant"}
    )
    for outcome in ("success", "denied"):
        assert not audit.rejects(Exception, {"outcome": outcome})
    assert audit.rejects(errors.CheckViolation, {"outcome": "failed"})
    assert audit.rejects(errors.CheckViolation, {"target_type": "model"})


# Columns that must be given explicitly from 0003 on (no DEFAULT after the fill of existing rows).
MODEL_COLUMNS = {
    ("organizations", "allowed_model_ids"),
    ("organizations", "default_model_id"),
    ("conversations", "model_id"),
    # Spec 004 (0004): filled for the existing rows by the migration, then given by the code.
    ("organizations", "confidential_model_ids"),
    # Spec 009 (0010): optional, null when the agent has none.
    ("configured_agents", "default_model_id"),
    # Spec 015 (0024): the same, for a version and for a draft.
    # Spec 040 (0035): of an answer or of a plan; null before it.
    ("conversation_messages", "model_id"),
    ("analyses", "model_id"),
    ("missions", "model_id"),
    ("regular_tasks", "model_id"),  # spec 063 (0052): that of its plan
    ("configured_agent_versions", "default_model_id"),
    ("configured_agent_drafts", "default_model_id"),
    # Spec 018 (0013): the same for a workflow; the model of a run is given at its launch.
    ("workflows", "default_model_id"),
    ("workflow_runs", "model_id"),
}


def test_rules_and_conversation_model_have_no_default(
    clean_db: None, pg_owner: psycopg.Connection, pg_app: psycopg.Connection
) -> None:
    """FR-9, FR-18: the DEFAULT only filled the rows that existed before 0003. Afterwards, creating
    an organization without its rules, or a conversation without its model, fails."""
    defaults = pg_owner.execute(
        """
        SELECT table_name, column_name, column_default FROM information_schema.columns
        WHERE table_schema = 'public'
          AND column_name IN ('allowed_model_ids', 'default_model_id', 'model_id',
                              'confidential_model_ids')
        """
    ).fetchall()
    assert {(table, column) for table, column, _ in defaults} == MODEL_COLUMNS
    assert [d for d in defaults if d[2] is not None] == []

    org = uuid.uuid4()
    alice = insert_user(pg_app, "Alice")
    pg_app.commit()
    set_context(pg_app, org=org, user=alice)
    with pytest.raises(errors.NotNullViolation, match="allowed_model_ids"):
        insert(pg_app, "organizations", {"id": org, "name": "Acme", "created_at": NOW})
    pg_app.rollback()

    set_context(pg_app, org=org, user=alice)
    insert(pg_app, "organizations", organization(org, [INITIAL_MODEL_ID], INITIAL_MODEL_ID))
    conversation = {
        "id": uuid.uuid4(),
        "organization_id": org,
        "user_id": alice,
        "agent_name": "assistant",
        "created_at": NOW,
    }
    with pytest.raises(errors.NotNullViolation, match="model_id"):
        insert(pg_app, "conversations", conversation)
    pg_app.rollback()


# --- Spec 004: migration 0004_knowledge_bases (1/4: bases and their members) -----------------

# Each case: the TEMP table, accepted values, refused values (CHECK constraints).
KNOWLEDGE_BASE_CHECKS: dict[str, tuple[str, str, list[object], list[object]]] = {
    "level": ("knowledge_bases", "level", ["standard", "confidential"], ["secret", "Standard", ""]),
    "name_length": (
        "knowledge_bases",
        "name",
        ["x", "x" * 100, "Contrats"],
        ["", "   ", "x" * 101],
    ),
    "role": (
        "knowledge_base_members",
        "role",
        ["owner", "editor", "reader"],
        ["admin", "member", "Owner", "writer"],
    ),
}


@pytest.mark.parametrize("case", sorted(KNOWLEDGE_BASE_CHECKS))
def test_knowledge_base_constraints(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection, case: str
) -> None:
    """FR-1: no uniqueness of the name; the level and the base roles are closed lists."""
    table, column, accepted, refused = KNOWLEDGE_BASE_CHECKS[case]
    temp = TempTable(pg_owner, table)
    for value in accepted:
        assert not temp.rejects(Exception, {column: value}), repr(value)
    for value in refused:
        assert temp.rejects(errors.CheckViolation, {column: value}), repr(value)
    if case == "name_length":
        # FR-1, AC-3: two bases of one organization may have the same name.
        org = uuid.uuid4()
        same_name = {"organization_id": org, "name": "Contrats"}
        assert not temp.rejects(Exception, same_name, same_name | {"id": uuid.uuid4()})


def test_member_must_belong_to_organization(clean_db: None, pg_app: psycopg.Connection) -> None:
    """FR-6 (database side): a member of a base is a member of the base's organization
    (composite FK to `memberships`), and a member row cannot point at another organization's
    base (composite FK to `knowledge_bases`)."""
    acme, globex = uuid.uuid4(), uuid.uuid4()
    alice, gina, outsider = (insert_user(pg_app, n) for n in ("Alice", "Gina", "Olivia"))
    pg_app.commit()
    bases: dict[uuid.UUID, uuid.UUID] = {}
    for org, owner in ((acme, alice), (globex, gina)):
        set_context(pg_app, org=org, user=owner)
        insert(pg_app, "organizations", org_row("organizations", org, owner))
        insert(pg_app, "memberships", org_row("memberships", org, owner))
        base = org_row("knowledge_bases", org, owner)
        bases[org] = base["id"]
        insert(pg_app, "knowledge_bases", base)
        pg_app.commit()

    def add_member(user: uuid.UUID, base: uuid.UUID) -> None:
        set_context(pg_app, org=acme, user=alice)
        row = org_row("knowledge_base_members", acme, user, knowledge_base_id=base, role="reader")
        insert(pg_app, "knowledge_base_members", row)

    # Olivia belongs to no organization, Gina to Globex only: both refused in Acme's base.
    for user in (outsider, gina):
        with pytest.raises(errors.ForeignKeyViolation, match="memberships"):
            add_member(user, bases[acme])
        pg_app.rollback()
    # Alice (Acme) into Globex's base, under Acme's organization id: refused.
    with pytest.raises(errors.ForeignKeyViolation, match="knowledge_bases"):
        add_member(alice, bases[globex])
    pg_app.rollback()

    add_member(alice, bases[acme])
    pg_app.commit()
    set_context(pg_app, org=acme, user=alice)
    members = pg_app.execute("SELECT knowledge_base_id, user_id FROM knowledge_base_members")
    assert members.fetchall() == [(bases[acme], alice)]
    pg_app.rollback()


def test_audit_accepts_knowledge_base_and_document_targets(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    audit = TempTable(pg_owner, "audit_events")
    for target in ("knowledge_base", "document"):
        assert not audit.rejects(
            Exception, {"action": "knowledge_base.created", "target_type": target}
        ), target
    for target in ("organization", "member", "invitation", "agent", None):
        assert not audit.rejects(Exception, {"target_type": target}), target
    assert audit.rejects(errors.CheckViolation, {"target_type": "chunk"})


def test_0004_downgrade_keeps_audit_of_knowledge_bases(
    clean_db: None, migrated_db: AlembicConfig, pg_app: psycopg.Connection
) -> None:
    """Rows written since 0004 (target `knowledge_base`) do not block the downgrade: the
    constraint of 0003 comes back NOT VALID (enforced on new rows only), as 0003's downgrade."""
    org, alice = uuid.uuid4(), insert_user(pg_app, "Alice")
    set_context(pg_app, org=org, user=alice)
    insert(pg_app, "organizations", org_row("organizations", org, alice))
    audit = org_row("audit_events", org, alice, target_type="knowledge_base", target_id="kb")
    insert(pg_app, "audit_events", audit)
    pg_app.commit()

    alembic_command.downgrade(migrated_db, "0003")
    try:
        set_context(pg_app, org=org, user=alice)
        assert pg_app.execute("SELECT target_type FROM audit_events").fetchall() == [
            ("knowledge_base",)
        ]
        with pytest.raises(errors.CheckViolation, match="ck_audit_events_target_type"):
            insert(pg_app, "audit_events", audit)
    finally:
        pg_app.rollback()  # no lock held by forge_app while the migration runs
        alembic_command.upgrade(migrated_db, "head")


# --- Spec 004: migration 0004 (2/4: models permitted for confidential bases) -----------------

LOCAL_MODEL_ID = "ollama:qwen3:1.7b"


def test_0004_confidential_defaults_for_existing_orgs(
    clean_db: None,
    migrated_db: AlembicConfig,
    pg_app: psycopg.Connection,
    pg_owner: psycopg.Connection,
) -> None:
    """AC-63 (existing organizations), FR-53: organizations created at revision 0003 get, as
    models permitted for confidential bases, their allowed models whose data stay on the platform
    (the local `ollama:` ones, in their order), and nothing else (not Claude)."""
    mixed, external = uuid.uuid4(), uuid.uuid4()
    rules = {
        mixed: [INITIAL_MODEL_ID, LOCAL_MODEL_ID, OTHER_MODEL_ID, "ollama:other-local"],
        external: [INITIAL_MODEL_ID, OTHER_MODEL_ID],
    }
    alembic_command.downgrade(migrated_db, "0003")
    try:
        alice = insert_user(pg_app, "Alice")
        pg_app.commit()
        for org, allowed in rules.items():
            set_context(pg_app, org=org, user=alice)
            # The columns of revision 0003 only.
            row = {
                "id": org,
                "name": "Legacy",
                "created_at": NOW,
                "allowed_model_ids": allowed,
                "default_model_id": INITIAL_MODEL_ID,
            }
            insert(pg_app, "organizations", row)
            pg_app.commit()  # no lock held by forge_app while the migration runs
    finally:
        alembic_command.upgrade(migrated_db, "head")

    expected = {mixed: [LOCAL_MODEL_ID, "ollama:other-local"], external: []}
    for org, confidential in expected.items():
        set_context(pg_app, org=org, user=alice)
        rows = pg_app.execute("SELECT allowed_model_ids, confidential_model_ids FROM organizations")
        assert rows.fetchall() == [(rules[org], confidential)]
        pg_app.rollback()
    # The fill lifted FORCE ROW LEVEL SECURITY inside the migration's transaction only.
    forced = pg_owner.execute(
        "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
        "WHERE oid = 'organizations'::regclass"
    ).fetchone()
    assert forced == (True, True)


CONFIDENTIAL_CHECK = "ck_organizations_confidential_models"


def test_confidential_ids_must_be_subset_of_allowed(
    clean_db: None, pg_app: psycopg.Connection
) -> None:
    """The database itself refuses a model permitted for confidential bases that is not allowed,
    on INSERT and on UPDATE (either column), and a missing list. Any subset is accepted, the empty
    list and an external model included (an Admin may permit Claude, AC-67)."""
    org = uuid.uuid4()
    both = [INITIAL_MODEL_ID, LOCAL_MODEL_ID]

    set_context(pg_app, org=org)
    refused = organization(org, [INITIAL_MODEL_ID], INITIAL_MODEL_ID)
    with pytest.raises(errors.CheckViolation, match=CONFIDENTIAL_CHECK):
        insert(pg_app, "organizations", refused | {"confidential_model_ids": [LOCAL_MODEL_ID]})
    pg_app.rollback()

    set_context(pg_app, org=org)
    with pytest.raises(errors.NotNullViolation, match="confidential_model_ids"):
        insert(pg_app, "organizations", refused | {"confidential_model_ids": None})
    pg_app.rollback()

    for confidential in ([], [LOCAL_MODEL_ID], [INITIAL_MODEL_ID], both):
        set_context(pg_app, org=org)
        row = organization(org, both, INITIAL_MODEL_ID) | {"confidential_model_ids": confidential}
        insert(pg_app, "organizations", row)
        stored = pg_app.execute("SELECT confidential_model_ids FROM organizations").fetchall()
        assert stored == [(confidential,)]
        pg_app.rollback()

    set_context(pg_app, org=org)
    row = organization(org, both, INITIAL_MODEL_ID) | {"confidential_model_ids": [LOCAL_MODEL_ID]}
    insert(pg_app, "organizations", row)
    pg_app.commit()
    refusals: tuple[tuple[str, tuple[object, ...], type[Exception], str], ...] = (
        (
            "UPDATE organizations SET confidential_model_ids = %s",
            ([OTHER_MODEL_ID],),
            errors.CheckViolation,
            CONFIDENTIAL_CHECK,
        ),
        # The local model leaves the allowed list but stays permitted: refused.
        (
            "UPDATE organizations SET allowed_model_ids = %s",
            ([INITIAL_MODEL_ID],),
            errors.CheckViolation,
            CONFIDENTIAL_CHECK,
        ),
        (
            "UPDATE organizations SET confidential_model_ids = NULL",
            (),
            errors.NotNullViolation,
            "confidential_model_ids",
        ),
    )
    for statement, params, error, message in refusals:
        set_context(pg_app, org=org)
        with pytest.raises(error, match=message):
            pg_app.execute(statement, params)
        pg_app.rollback()


# --- Spec 004: migration 0004 (3/4: documents and ingestion jobs) ----------------------------

MEDIA_TYPES = ("pdf", "docx", "pptx", "xlsx", "png", "jpeg", "tiff", "txt", "md", "csv", "html")
ERROR_REASONS = (
    "password_protected",
    "unreadable",
    "no_text",
    "too_long",
    "dangerous_content",
    "timeout",
    "internal_error",
)
# Each case: rows accepted, rows refused by a CHECK (schema `documents.py` of the plan, FR-28).
DOCUMENT_CHECKS: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {
    "status": (
        [{"status": s} for s in ("pending", "processing", "indexed")]
        + [{"status": "error", "error_reason": "unreadable"}],
        [{"status": s} for s in ("done", "Pending", "")],
    ),
    # A closed reason, given exactly when the document is in error.
    "error_reason": (
        [{"status": "error", "error_reason": reason} for reason in ERROR_REASONS],
        [
            {"status": "error", "error_reason": None},
            {"status": "pending", "error_reason": "unreadable"},
            {"status": "indexed", "error_reason": "internal_error"},
            {"status": "error", "error_reason": "virus"},
        ],
    ),
    "media_type": (
        [{"media_type": m} for m in MEDIA_TYPES],
        [{"media_type": m} for m in ("zip", "doc", "exe", "jpg", "PDF", "")],
    ),
}


@pytest.mark.parametrize("case", sorted(DOCUMENT_CHECKS))
def test_document_constraints(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection, case: str
) -> None:
    accepted, refused = DOCUMENT_CHECKS[case]
    documents = TempTable(pg_owner, "documents")
    for row in accepted:
        assert not documents.rejects(Exception, row), row
    for row in refused:
        assert documents.rejects(errors.CheckViolation, row), row


def test_document_unique_name_and_content_per_base_only(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """FR-21, AC-28: in one base, no two documents with the same name key or the same content;
    in two bases (even of the same organization), both are accepted."""
    documents = TempTable(pg_owner, "documents")
    org, base, other_base = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    sha = "a" * 64
    first = {"organization_id": org, "knowledge_base_id": base, "name_key": "contrat.pdf"}
    same_name = first | {"id": uuid.uuid4(), "name_key": "contrat.pdf"}
    same_content = {"organization_id": org, "knowledge_base_id": base, "sha256": sha}

    assert documents.rejects(errors.UniqueViolation, first, same_name)
    assert documents.rejects(
        errors.UniqueViolation, same_content, same_content | {"id": uuid.uuid4()}
    )
    elsewhere = {"knowledge_base_id": other_base, "id": uuid.uuid4()}
    assert not documents.rejects(
        Exception, first | {"sha256": sha}, first | elsewhere | {"sha256": sha}
    )


def test_ingestion_job_constraints(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """One job per document; a lease has both its token and its expiry, or neither."""
    jobs = TempTable(pg_owner, "ingestion_jobs")
    document = {"document_id": uuid.uuid4()}
    assert jobs.rejects(errors.UniqueViolation, document, document | {"id": uuid.uuid4()})
    leased = {"lease_token": uuid.uuid4(), "lease_expires_at": NOW, "attempts": 1}
    assert not jobs.rejects(Exception, leased)
    for bad in (
        {"lease_token": uuid.uuid4(), "lease_expires_at": None},
        {"lease_token": None, "lease_expires_at": NOW},
        {"attempts": -1},
    ):
        assert jobs.rejects(errors.CheckViolation, bad), bad


# --- Spec 004: migration 0004 (4/4: passages and vectors) ------------------------------------


def test_chunks_vector_dimension_and_unique_ordinal(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """P9, FR-32: a passage carries a vector of exactly the model's dimension (1 024, bge-m3)
    and its model; a document has one passage per ordinal (a re-indexing never duplicates)."""
    chunks = TempTable(pg_owner, "chunks")
    assert not chunks.rejects(Exception, {"embedding": vector_literal(5)})
    for dimension in (EMBEDDING_DIMENSION - 1, EMBEDDING_DIMENSION + 1, 3):
        bad = {"embedding": vector_literal(dimension=dimension)}
        assert chunks.rejects(errors.DataException, bad), dimension
    for missing in ("text", "heading_path"):
        assert chunks.rejects(errors.NotNullViolation, {missing: None}), missing
    # Spec 047: only a passage of a conversation goes without a vector, and without its model too.
    for missing in ({"embedding": None}, {"embedding_model": None}):
        assert chunks.rejects(errors.CheckViolation, missing), missing

    document = uuid.uuid4()
    first = {"document_id": document, "ordinal": 0}
    assert chunks.rejects(errors.UniqueViolation, first, first | {"id": uuid.uuid4()})
    assert not chunks.rejects(
        Exception,
        first,
        first | {"id": uuid.uuid4(), "ordinal": 1},
        first | {"id": uuid.uuid4(), "document_id": uuid.uuid4()},
    )


# Each case: rows accepted, rows refused by a CHECK (address of a passage, plan « Découpage »).
CHUNK_CHECKS: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {
    "location_kind": (
        [{"location_kind": k} for k in ("page", "slide", "sheet")]
        + [{"location_kind": "none", "page_start": None, "page_end": None}],
        [{"location_kind": k} for k in ("paragraph", "Page", "")],
    ),
    "pages": (
        [
            {"page_start": 1, "page_end": 1},
            {"page_start": 2, "page_end": 5},
            {"page_start": None, "page_end": None},
        ],
        [
            {"page_start": 0, "page_end": 1},
            {"page_start": 3, "page_end": 2},
            {"page_start": 1, "page_end": None},
            {"page_start": None, "page_end": 1},
        ],
    ),
    "counters": (
        [{"ordinal": 0, "token_count": 0}, {"ordinal": 7, "token_count": 400}],
        [{"ordinal": -1}, {"token_count": -1}],
    ),
    "text": ([{"text": "x"}], [{"text": ""}]),
    # Spec 007 (migration 0008): no new passage without search terms.
    "search_vector": ([{"search_vector": "'contrat':1 'ctr-2024-118'"}], [{"search_vector": None}]),
}


@pytest.mark.parametrize("case", sorted(CHUNK_CHECKS))
def test_chunk_constraints(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection, case: str
) -> None:
    accepted, refused = CHUNK_CHECKS[case]
    chunks = TempTable(pg_owner, "chunks")
    for row in accepted:
        assert not chunks.rejects(Exception, row), row
    for row in refused:
        assert chunks.rejects(errors.CheckViolation, row), row


def test_hnsw_cosine_index_exists(
    clean_db: None, pg_owner: psycopg.Connection, pg_app: psycopg.Connection
) -> None:
    """P9: an HNSW index on the embedding with the cosine operator class (the search orders by
    `<=>`), and the (organization, base) index of the filtered search; the cosine order can use
    the HNSW index."""
    indexes = pg_owner.execute(
        """
        SELECT c.relname, am.amname, array_agg(a.attname ORDER BY k.n),
               array_agg(opc.opcname ORDER BY k.n)
        FROM pg_index i
        JOIN pg_class c ON c.oid = i.indexrelid
        JOIN pg_am am ON am.oid = c.relam
        CROSS JOIN LATERAL unnest(i.indkey, i.indclass) WITH ORDINALITY AS k(attnum, opclass, n)
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = k.attnum
        JOIN pg_opclass opc ON opc.oid = k.opclass
        WHERE i.indrelid = 'chunks'::regclass AND NOT i.indisprimary AND NOT i.indisunique
        GROUP BY c.relname, am.amname
        """
    ).fetchall()
    assert sorted((name, am, columns) for name, am, columns, _ in indexes) == [
        # Spec 017 (migration 0022): the passages of the files of a conversation.
        ("ix_chunks_conversation", "btree", ["organization_id", "conversation_id"]),
        ("ix_chunks_embedding", "hnsw", ["embedding"]),
        (
            "ix_chunks_organization_id_knowledge_base_id",
            "btree",
            ["organization_id", "knowledge_base_id"],
        ),
        # Spec 007 (migration 0008): the search terms, and the passages still without them.
        ("ix_chunks_search_pending", "btree", ["organization_id"]),
        ("ix_chunks_search_vector", "gin", ["search_vector"]),
    ]
    assert {name: ops for name, _, _, ops in indexes}["ix_chunks_embedding"] == [
        "vector_cosine_ops"
    ]

    # The cosine order of the search (`<=>`) can be served by the HNSW index (forge_app, under
    # its context; the other plans disabled for the check, as in the T002 spike: at small scale
    # Postgres prefers an exact scan and a sort, « Note après T002 »).
    set_context(pg_app, org=uuid.uuid4(), user=uuid.uuid4())
    for setting in ("enable_seqscan", "enable_bitmapscan", "enable_sort"):
        pg_app.execute(f"SET LOCAL {setting} = off")
    plan = pg_app.execute(
        "EXPLAIN SELECT id FROM chunks ORDER BY embedding <=> %s::vector LIMIT 8",
        (vector_literal(),),
    ).fetchall()
    pg_app.rollback()
    assert any("ix_chunks_embedding" in line for (line,) in plan), plan


# --- Spec 004: migration 0005_conversation_persistence ----------------------------------------


def migration_module(config: AlembicConfig, revision: str) -> Any:
    script = ScriptDirectory.from_config(config).get_revision(revision)
    assert script is not None
    return script.module


def normalized(ddl: str) -> str:
    return " ".join(ddl.split())


def table_columns(conn: psycopg.Connection, schema: str, table: str) -> dict[str, tuple[Any, ...]]:
    rows = conn.execute(
        """
        SELECT column_name, data_type, is_nullable, column_default, is_generated
        FROM information_schema.columns WHERE table_schema = %s AND table_name = %s
        """,
        (schema, table),
    ).fetchall()
    return {row[0]: row[1:] for row in rows}


def table_indexes(conn: psycopg.Connection, schema: str, table: str) -> set[str]:
    rows = conn.execute(
        "SELECT indexdef FROM pg_indexes WHERE schemaname = %s AND tablename = %s",
        (schema, table),
    ).fetchall()
    return {row[0].replace(f"{schema}.", "") for row in rows}


def test_checkpoint_schema_matches_library_migrations(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """P17: the checkpoint tables are the library's (`AsyncPostgresSaver.MIGRATIONS`, copied entry
    by entry without CONCURRENTLY, the first one excepted), plus the two generated columns. A new
    version of langgraph-checkpoint-postgres that adds a migration fails here: a new revision of
    ours must copy it."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    library = AsyncPostgresSaver.MIGRATIONS
    ours = migration_module(migrated_db, "0005").CHECKPOINT_MIGRATIONS
    assert len(ours) == len(library) == 10
    assert ours[0] is None and "checkpoint_migrations" in library[0]
    for index, (copied, original) in enumerate(zip(ours[1:], library[1:], strict=True), start=1):
        assert copied is not None, index
        assert normalized(copied) == normalized(original.replace(" CONCURRENTLY", "")), index

    # The library's tables, created by its own migrations in a scratch schema (rolled back).
    with pg_owner.transaction(force_rollback=True):
        pg_owner.execute("CREATE SCHEMA checkpoint_probe")
        pg_owner.execute("SET LOCAL search_path = checkpoint_probe")
        for ddl in library:
            pg_owner.execute(ddl.replace(" CONCURRENTLY", ""))
        for table in CHECKPOINT_TABLES:
            theirs = table_columns(pg_owner, "checkpoint_probe", table)
            mine = table_columns(pg_owner, "public", table)
            generated = {
                column: mine.pop(column)
                for column in ("organization_id", "user_id", "conversation_id")
            }
            assert mine == theirs, table
            assert generated == dict.fromkeys(
                ("organization_id", "user_id", "conversation_id"), ("uuid", "NO", None, "ALWAYS")
            )
            assert {
                index
                for index in table_indexes(pg_owner, "public", table)
                if f"ix_{table}_conversation" not in index
            } == table_indexes(pg_owner, "checkpoint_probe", table), table
    pg_owner.rollback()
    assert "checkpoint_migrations" not in public_tables(pg_owner)


ACME, ALICE, CONVERSATION = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
MALFORMED_KEYS = {
    "not_a_key": "not-a-key",
    "two_parts": f"{ACME}/{ALICE}",
    "four_parts": f"{ACME}/{ALICE}/{CONVERSATION}/extra",
    "not_uuid": f"{ACME}/{ALICE}/conversation",
    "uppercase": f"{ACME}/{ALICE}/{str(CONVERSATION).upper()}",
    "spaces": f" {ACME}/{ALICE}/{CONVERSATION}",
    "empty": "",
}


@pytest.mark.parametrize("table", CHECKPOINT_TABLES)
def test_checkpoint_key_must_be_org_user_conversation(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, table: str
) -> None:
    """P17, FR-64: the organization and the user of a checkpoint row are derived from its key;
    a key that is not `org/user/conversation` (three canonical UUIDs) is refused, and neither
    column can be written directly."""
    for case, key in MALFORMED_KEYS.items():
        set_context(pg_app, org=ACME, user=ALICE)
        with pytest.raises(
            (errors.CheckViolation, errors.InvalidTextRepresentation, errors.InsufficientPrivilege)
        ):
            insert(pg_app, table, org_row(table, ACME, ALICE, thread_id=key))
        pg_app.rollback()
        assert case

    for column in ("organization_id", "user_id"):
        set_context(pg_app, org=ACME, user=ALICE)
        with pytest.raises(errors.GeneratedAlways):
            insert(pg_app, table, org_row(table, ACME, ALICE) | {column: ACME})
        pg_app.rollback()

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    conversation = pg_app.execute("SELECT id FROM conversations").fetchone()[0]
    insert(
        pg_app,
        table,
        org_row(
            table,
            two_orgs.acme,
            two_orgs.alice,
            thread_id=thread_key(two_orgs.acme, two_orgs.alice, conversation),
        ),
    )
    query = sql.SQL("SELECT organization_id, user_id FROM {}").format(sql.Identifier(table))
    assert set(pg_app.execute(query).fetchall()) == {(two_orgs.acme, two_orgs.alice)}
    pg_app.rollback()


def test_malformed_keys_are_refused_by_the_check_itself(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """The CHECK on the key's form, alone (TEMP copy: no RLS): keys whose segments cast to UUIDs
    but are not canonical, or that carry a fourth segment, are refused too (a non-UUID segment
    already fails the generated columns' cast)."""
    for table in CHECKPOINT_TABLES:
        temp = TempTable(pg_owner, table)
        assert not temp.rejects(Exception, {"thread_id": thread_key(ACME, ALICE, CONVERSATION)})
        for case in ("four_parts", "uppercase"):
            bad = {"thread_id": MALFORMED_KEYS[case]}
            assert temp.rejects(errors.CheckViolation, bad), (table, case)


# Each case: citations accepted, citations refused (references only, FR-62, AC-44, AC-62).
CITATION_CASES: tuple[list[Any], list[Any]] = (
    [[], [citation()], [citation(), citation(n=2)], [citation(address={"location_kind": "none"})]],
    [
        [citation(text="Le préavis de résiliation est de trois mois.")],
        [citation(document_name="Contrat Dupont.pdf")],
        [citation(), citation(n=2, text="passage")],
        [citation(address={"location_kind": "page", "text": "passage"})],
        [citation(address="p. 3")],
        [citation(address=[{"location_kind": "page"}])],
        [citation(address=[{"text": "passage"}])],
        ["Le préavis de résiliation est de trois mois."],
        [[citation()]],
        {"n": 1},
        "citations",
    ],
)


def test_conversation_messages_citations_reject_other_keys(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    messages = TempTable(pg_owner, "conversation_messages")
    accepted, refused = CITATION_CASES
    for citations in accepted:
        assert not messages.rejects(Exception, {"citations": Jsonb(citations)}), citations
    for citations in refused:
        assert messages.rejects(errors.CheckViolation, {"citations": Jsonb(citations)}), citations


MESSAGE_CHECKS: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {
    "role_and_outcome": (
        [{"role": "user", "outcome": None, "citations": Jsonb([])}]
        + [
            {"role": "assistant", "outcome": o}
            for o in ("answered", "not_found", "no_source", "no_documents")
        ],
        [
            {"role": "system"},
            {"role": "assistant", "outcome": None},
            {"role": "assistant", "outcome": "maybe"},
            {"role": "user", "outcome": "answered", "citations": Jsonb([])},
            {"role": "user", "outcome": None},  # a question carries no citation
        ],
    ),
    "partial_access": (
        [{"partial_access": None}, {"partial_access": Jsonb({"readable": 1, "total": 2})}],
        [
            {"partial_access": Jsonb({"readable": 1, "names": ["RH"]})},
            {"partial_access": Jsonb([1, 2])},
        ],
    ),
    "seq": ([{"seq": 0}, {"seq": 41}], [{"seq": -1}]),
    "calculations": (  # spec 048
        [{"calculations": Jsonb([])}, {"calculations": Jsonb([{}] * 8)}],
        [
            {"calculations": Jsonb({})},
            {"calculations": Jsonb([{}] * 9)},
            {"calculations": Jsonb(["x" * 200_001])},
            {"role": "user", "outcome": None, "citations": Jsonb([]), "calculations": Jsonb([{}])},
        ],
    ),
}


@pytest.mark.parametrize("case", sorted(MESSAGE_CHECKS))
def test_conversation_message_constraints(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection, case: str
) -> None:
    accepted, refused = MESSAGE_CHECKS[case]
    messages = TempTable(pg_owner, "conversation_messages")
    for row in accepted:
        assert not messages.rejects(Exception, row), row
    for row in refused:
        assert messages.rejects(errors.CheckViolation, row), row
    if case == "seq":
        conversation = {"conversation_id": uuid.uuid4(), "seq": 3}
        assert messages.rejects(
            errors.UniqueViolation, conversation, conversation | {"id": uuid.uuid4()}
        )


def test_conversation_rows_belong_to_the_conversation_owner(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    """A conversation's bases and messages carry its organization and its owner (composite FK
    to `conversations`): another user of the organization cannot attach rows to Alice's
    conversation, even in their own name."""
    acme, bob = two_orgs.acme, insert_user(pg_app, "Bob")
    pg_app.commit()
    for table in ("conversation_knowledge_bases", "conversation_messages"):
        row = org_row(table, acme, bob, conversation_id=two_orgs.acme_conversation, seq=5)
        if table == "conversation_knowledge_bases":
            del row["seq"]
        set_context(pg_app, org=acme, user=bob)
        with pytest.raises(errors.ForeignKeyViolation, match="conversations"):
            insert(pg_app, table, row)
        pg_app.rollback()


# --- Spec 006: migration 0006_drive_connector (1/4: mounts and the mirror of their folders) ----

# Identifiers that come from Drive are untrusted: the `DriveId` form only (plan P13, ADR-0007).
DRIVE_IDS_ACCEPTED = ["a" * 10, "A" * 128, "1AbC-_9xYz", drive_id()]
DRIVE_IDS_REFUSED = [
    "a" * 9,
    "a" * 129,
    "",
    "abc/def/ghij",
    "abc def ghij",
    "abcdefghij'",
    "é" * 12,
]
SUSPENSION_REASONS = (
    "holder_connection_unusable",
    "holder_not_editor",
    "holder_left_organization",
    "holder_lost_folder_access",
)
SKIP_REASONS = ("unsupported_format", "file_type_mismatch", "file_too_large", "export_failed")


def suspended(reason: str = "holder_not_editor") -> dict[str, Any]:
    return {
        "state": "suspended",
        "suspension_reason": reason,
        "suspended_at": NOW,
        "purge_at": NOW + timedelta(days=30),
    }


# Each case: the TEMP table, rows accepted, rows refused by a CHECK.
DRIVE_CHECKS: dict[str, tuple[str, list[dict[str, Any]], list[dict[str, Any]]]] = {
    "mount_folder_id": (
        "drive_mounts",
        [{"folder_id": value} for value in DRIVE_IDS_ACCEPTED],
        [{"folder_id": value} for value in DRIVE_IDS_REFUSED],
    ),
    "mount_drive_id": (
        "drive_mounts",
        [{"drive_id": value} for value in [None, *DRIVE_IDS_ACCEPTED]],
        [{"drive_id": value} for value in DRIVE_IDS_REFUSED],
    ),
    # A reason and a purge date if and only if suspended (FR-17, Q2); a closed reason.
    "mount_state": (
        "drive_mounts",
        [{"state": "active"}, *(suspended(reason) for reason in SUSPENSION_REASONS)],
        [
            {"state": "paused"},
            {"state": "Active"},
            suspended("holder_gone"),
            suspended() | {"suspension_reason": None},
            suspended() | {"purge_at": None},
            suspended() | {"suspended_at": None},
            {"suspension_reason": "holder_not_editor"},
            {"purge_at": NOW},
            {"suspended_at": NOW},
        ],
    ),
    # A lease has both its token and its expiry, or neither.
    "mount_lease": (
        "drive_mounts",
        [
            {"sync_lease_token": None, "sync_lease_expires_at": None},
            {"sync_lease_token": uuid.uuid4(), "sync_lease_expires_at": NOW},
        ],
        [
            {"sync_lease_token": uuid.uuid4(), "sync_lease_expires_at": None},
            {"sync_lease_token": None, "sync_lease_expires_at": NOW},
        ],
    ),
    "mount_counters": (
        "drive_mounts",
        [{"limit_reached": value} for value in (None, "files", "depth")]
        + [{"delay_count": 3, "reconcile_generation": 7}],
        [
            {"limit_reached": "size"},
            {"delay_count": -1},
            {"reconcile_generation": -1},
            {"folder_name": "x" * 256},
        ],
    ),
    "item_file_id": (
        "drive_items",
        [{"file_id": value} for value in DRIVE_IDS_ACCEPTED]
        + [{"parent_file_id": value} for value in [None, *DRIVE_IDS_ACCEPTED]],
        [{"file_id": value} for value in DRIVE_IDS_REFUSED]
        + [{"parent_file_id": value} for value in DRIVE_IDS_REFUSED],
    ),
    # A closed reason, for a file only (a folder is listed or not, never « ignored »).
    "item_kind_and_skip": (
        "drive_items",
        [{"kind": "folder", "listed": True, "size_bytes": None}, {"kind": "file"}]
        + [{"skip_reason": reason} for reason in SKIP_REASONS],
        [
            {"kind": "shortcut"},
            {"kind": "File"},
            {"skip_reason": "too_big"},
            {"kind": "folder", "skip_reason": "unsupported_format"},
        ],
    ),
    "item_counters": (
        "drive_items",
        [{"depth": 0}, {"depth": 20}, {"size_bytes": 0}, {"seen_generation": 0}],
        [{"depth": -1}, {"size_bytes": -1}, {"seen_generation": -1}],
    ),
}


@pytest.mark.parametrize("case", sorted(DRIVE_CHECKS))
def test_drive_mount_and_item_constraints(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection, case: str
) -> None:
    """P5, P6: identifiers of the `DriveId` form, closed states and reasons, a reason and a purge
    date if and only if suspended, a coherent lease, no negative counter."""
    table, accepted, refused = DRIVE_CHECKS[case]
    temp = TempTable(pg_owner, table)
    for row in accepted:
        assert not temp.rejects(Exception, row), row
    for row in refused:
        assert temp.rejects(errors.CheckViolation, row), row


def test_drive_mount_and_item_uniqueness(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """A folder is mounted once per base (`UNIQUE (knowledge_base_id, folder_id)`), and may be on
    two bases; a Drive file is one item per mount (`UNIQUE (mount_id, file_id)`, FR-22), and may
    be in two mounts."""
    mounts = TempTable(pg_owner, "drive_mounts")
    base, folder = uuid.uuid4(), drive_id("d")
    first = {"knowledge_base_id": base, "folder_id": folder}
    assert mounts.rejects(errors.UniqueViolation, first, first | {"id": uuid.uuid4()})
    elsewhere = {"knowledge_base_id": uuid.uuid4(), "folder_id": folder, "id": uuid.uuid4()}
    assert not mounts.rejects(Exception, first, elsewhere)

    items = TempTable(pg_owner, "drive_items")
    mount, file = uuid.uuid4(), drive_id()
    item = {"mount_id": mount, "file_id": file}
    assert items.rejects(errors.UniqueViolation, item, item | {"id": uuid.uuid4()})
    other_mount = {"mount_id": uuid.uuid4(), "file_id": file, "id": uuid.uuid4()}
    assert not items.rejects(Exception, item, other_mount)


def test_drive_mounts_and_items_follow_their_base(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """Composite foreign keys: a mount is in its base's organization, an item in its mount's
    (even under the right organization id, another organization's base or mount is refused);
    deleting a base deletes its mounts and their items (CASCADE), nothing of Globex."""
    acme = two_orgs.acme
    mount = org_row("drive_mounts", acme, two_orgs.alice, knowledge_base_id=two_orgs.globex_kb)
    set_context(pg_app, org=acme, user=two_orgs.alice)
    with pytest.raises(errors.ForeignKeyViolation, match="knowledge_bases"):
        insert(pg_app, "drive_mounts", mount)
    pg_app.rollback()

    item = org_row("drive_items", acme, two_orgs.alice, mount_id=two_orgs.globex_mount)
    set_context(pg_worker, org=acme)
    with pytest.raises(errors.ForeignKeyViolation, match="drive_mounts"):
        insert(pg_worker, "drive_items", item)
    pg_worker.rollback()

    set_context(pg_app, org=acme, user=two_orgs.alice)
    pg_app.execute("DELETE FROM knowledge_bases WHERE id = %s", (two_orgs.acme_kb,))
    assert pg_app.execute("SELECT id FROM drive_mounts").fetchall() == []
    assert pg_app.execute("SELECT id FROM drive_items").fetchall() == []
    pg_app.commit()

    set_context(pg_app, org=two_orgs.globex, user=two_orgs.gina)
    assert pg_app.execute("SELECT id FROM drive_mounts").fetchall() == [(two_orgs.globex_mount,)]
    assert pg_app.execute("SELECT id FROM drive_items").fetchall() == [(two_orgs.globex_item,)]
    pg_app.rollback()


def test_audit_target_type_accepts_drive_mount(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """Plan « Journaux »: the audit entries of a mount (`drive_mount.*`) target it."""
    audit = TempTable(pg_owner, "audit_events")
    assert not audit.rejects(
        Exception, {"action": "drive_mount.created", "target_type": "drive_mount"}
    )
    for target in ("organization", "member", "invitation", "agent", "knowledge_base", "document"):
        assert not audit.rejects(Exception, {"target_type": target}), target
    for refused in ("drive_item", "drive_connection", "Drive_mount"):
        assert audit.rejects(errors.CheckViolation, {"target_type": refused}), refused


# --- Spec 006: migration 0006 (2/4: personal tables) ------------------------------------------


def test_drive_connection_constraints(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """One connection per person (primary key `user_id`), a generation identifier of its own
    (`UNIQUE (connection_id)`), a closed status (P3, FR-8)."""
    connections = TempTable(pg_owner, "drive_connections")
    for status in ("connected", "reconnect_required"):
        assert not connections.rejects(Exception, {"status": status}), status
    for status in ("not_connected", "Connected", ""):
        assert connections.rejects(errors.CheckViolation, {"status": status}), status
    user = {"user_id": uuid.uuid4()}
    assert connections.rejects(errors.UniqueViolation, user, user)
    generation = {"connection_id": uuid.uuid4()}
    assert connections.rejects(
        errors.UniqueViolation, generation, generation | {"user_id": uuid.uuid4()}
    )
    for missing in ("refresh_token_ciphertext", "google_email", "google_sub", "connection_id"):
        assert connections.rejects(errors.NotNullViolation, {missing: None}), missing


# --- Spec 006: migration 0006 (3/4: cached checks, Drive documents and jobs) ------------------


def test_drive_document_constraints(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """FR-22, FR-29, AC-27: a document is uploaded (an uploader, no Drive item) or comes from
    Drive (a Drive item, no uploader), never both nor neither; one document per Drive item. The
    rule « one name and one content per base » of the 004 applies to uploaded documents only
    (partial unique indexes): two Drive documents of one base may share their name and their
    content, and a Drive document never blocks an upload."""
    documents = TempTable(pg_owner, "documents")
    org, base, user = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    uploaded = {"organization_id": org, "knowledge_base_id": base, "uploaded_by": user}

    def from_drive(**overrides: Any) -> dict[str, Any]:
        return {
            "organization_id": org,
            "knowledge_base_id": base,
            "uploaded_by": None,
            "drive_item_id": uuid.uuid4(),
            "id": uuid.uuid4(),
        } | overrides

    assert not documents.rejects(Exception, uploaded | {"drive_item_id": None})
    assert not documents.rejects(Exception, from_drive())
    for bad in (
        uploaded | {"drive_item_id": uuid.uuid4()},
        {"uploaded_by": None, "drive_item_id": None},
    ):
        assert documents.rejects(errors.CheckViolation, bad), bad

    item = uuid.uuid4()
    assert documents.rejects(
        errors.UniqueViolation, from_drive(drive_item_id=item), from_drive(drive_item_id=item)
    )

    same = {"name_key": "contrat.pdf", "sha256": "0" * 64}
    assert not documents.rejects(Exception, from_drive(**same), from_drive(**same))
    assert not documents.rejects(Exception, uploaded | same, from_drive(**same))
    # The 004 rule is unchanged for uploads: same name, or same content, in one base.
    first = uploaded | {"name_key": "contrat.pdf", "sha256": "a" * 64}
    for duplicate in ({"name_key": "contrat.pdf"}, {"sha256": "a" * 64}):
        second = uploaded | {"id": uuid.uuid4()} | duplicate
        assert documents.rejects(errors.UniqueViolation, first, second), duplicate

    unique_indexes = pg_owner.execute(
        """
        SELECT c.relname, pg_get_expr(i.indpred, i.indrelid) FROM pg_index i
        JOIN pg_class c ON c.oid = i.indexrelid
        WHERE i.indrelid = 'documents'::regclass AND i.indisunique AND NOT i.indisprimary
        """
    ).fetchall()
    assert sorted(unique_indexes) == [
        # Spec 017 (migration 0022): one name and one content per conversation, apart from bases.
        ("uq_documents_attachment", None),
        ("uq_documents_conversation_name_key", "(conversation_id IS NOT NULL)"),
        ("uq_documents_conversation_sha256", "(conversation_id IS NOT NULL)"),
        ("uq_documents_drive_item_id", None),
        ("uq_documents_knowledge_base_id_name_key", "(drive_item_id IS NULL)"),
        ("uq_documents_knowledge_base_id_sha256", "(drive_item_id IS NULL)"),
        ("uq_documents_organization_id_id", None),
        ("uq_documents_organization_id_knowledge_base_id_id", None),
    ]


def test_ingestion_job_deferral_columns(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """Plan P8: a deferred job carries the instant it becomes available again (none: available)
    and the number of its deferrals, 0 by default (the 004 code enqueues without it)."""
    jobs = TempTable(pg_owner, "ingestion_jobs")
    assert not jobs.rejects(Exception, {"available_at": NOW, "deferrals": 4})
    assert jobs.rejects(errors.CheckViolation, {"deferrals": -1})
    with pg_owner.transaction(force_rollback=True):
        jobs.insert()
        stored = pg_owner.execute("SELECT available_at, deferrals FROM tmp_ingestion_jobs")
        assert stored.fetchall() == [(None, 0)]
    pg_owner.rollback()


def test_drive_access_check_constraints(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """One cached decision per (organization, reader, file); a file id of the `DriveId` form."""
    checks = TempTable(pg_owner, "drive_access_checks")
    key = {"organization_id": uuid.uuid4(), "user_id": uuid.uuid4(), "file_id": drive_id()}
    assert checks.rejects(errors.UniqueViolation, key, key | {"allowed": False})
    assert not checks.rejects(Exception, key, key | {"user_id": uuid.uuid4()})
    for value in DRIVE_IDS_REFUSED:
        assert checks.rejects(errors.CheckViolation, {"file_id": value}), value


# --- Spec 006: migration 0006 (4/4: claim functions, downgrade) -------------------------------


def function_source(conn: psycopg.Connection, name: str) -> str | None:
    row = conn.execute("SELECT prosrc FROM pg_proc WHERE proname = %s", (name,)).fetchone()
    return row[0] if row else None


def unique_constraints(conn: psycopg.Connection, table: str) -> set[str]:
    rows = conn.execute(
        "SELECT conname FROM pg_constraint WHERE conrelid = %s::regclass AND contype = 'u'",
        (table,),
    ).fetchall()
    return {row[0] for row in rows}


DRIVE_TABLES = {
    "drive_mounts",
    "drive_items",
    "drive_connections",
    "drive_authorization_requests",
    "drive_access_checks",
}


def test_0006_downgrade_and_upgrade(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
) -> None:
    """The downgrade of 0006 removes the Drive tables and the Drive documents (with their
    passages and jobs: they have no uploader), brings back the unique constraints of 0004 on the
    documents, `uploaded_by NOT NULL` and the claim function of 0004 (without `available_at`),
    keeps an audit entry of a mount (its target type comes back NOT VALID); the upgrade brings
    0006 back whole."""
    acme = two_orgs.acme
    drive_document = drive_document_row(acme, two_orgs.acme_kb, two_orgs.acme_item)
    with connect_test_database("TEST_DATABASE_WORKER_URL") as worker:
        set_context(worker, org=acme)
        insert(worker, "documents", drive_document)
    set_context(pg_app, org=acme, user=two_orgs.alice)
    audit = org_row("audit_events", acme, two_orgs.alice, target_type="drive_mount", target_id="m")
    insert(pg_app, "audit_events", audit)
    pg_app.commit()
    assert "available_at" in (function_source(pg_owner, "app_claim_ingestion_job") or "")
    pg_owner.rollback()

    alembic_command.downgrade(migrated_db, "0005")
    try:
        assert public_tables(pg_owner) == (
            EXPECTED_TABLES
            - DRIVE_TABLES
            - TABLES_ADDED_BY_0008
            - TABLES_ADDED_BY_0010
            - TABLES_ADDED_BY_0011
            - TABLES_ADDED_BY_0012
            - TABLES_ADDED_BY_0013
            - TABLES_ADDED_BY_0017
            - TABLES_ADDED_BY_0018
            - TABLES_ADDED_BY_0019
            - TABLES_ADDED_BY_0020
            - TABLES_ADDED_BY_0023
            - TABLES_ADDED_BY_0024
            - TABLES_ADDED_BY_0025
            - TABLES_ADDED_SINCE_0026
        ) | {"alembic_version"}
        assert function_source(pg_owner, "app_claim_drive_mount") is None
        old_claim = function_source(pg_owner, "app_claim_ingestion_job") or ""
        assert "lease_expires_at" in old_claim and "available_at" not in old_claim
        assert {
            "uq_documents_knowledge_base_id_name_key",
            "uq_documents_knowledge_base_id_sha256",
        } <= unique_constraints(pg_owner, "documents")
        columns = table_columns(pg_owner, "public", "documents")
        assert "drive_item_id" not in columns
        assert columns["uploaded_by"][1] == "NO"
        assert {"available_at", "deferrals"}.isdisjoint(
            table_columns(pg_owner, "public", "ingestion_jobs")
        )
        pg_owner.rollback()
        set_context(pg_app, org=acme, user=two_orgs.alice)
        assert pg_app.execute("SELECT id FROM documents").fetchall() == [(two_orgs.acme_document,)]
        assert pg_app.execute(
            "SELECT target_type FROM audit_events WHERE target_id = 'm'"
        ).fetchall() == [("drive_mount",)]
        with pytest.raises(errors.CheckViolation, match="ck_audit_events_target_type"):
            insert(pg_app, "audit_events", audit | {"target_id": "m2"})
    finally:
        pg_app.rollback()  # no lock held by forge_app while the migration runs
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")

    assert public_tables(pg_owner) == EXPECTED_TABLES | {"alembic_version"}
    assert "available_at" in (function_source(pg_owner, "app_claim_ingestion_job") or "")
    assert function_source(pg_owner, "app_claim_drive_mount") is not None
    assert "uq_documents_knowledge_base_id_name_key" not in unique_constraints(
        pg_owner, "documents"
    )
    pg_owner.rollback()


# --- Spec 006: migration 0007 (the roles of the holders, read by the worker) --------------------


def worker_member_access(conn: psycopg.Connection) -> tuple[list[Any], list[Any]]:
    """The policies and the column grants of `forge_worker` on the members' tables."""
    tables = ["memberships", "knowledge_base_members"]
    policies = conn.execute(
        "SELECT c.relname FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid"
        " WHERE 'forge_worker'::regrole = ANY (p.polroles) AND c.relname = ANY (%s)"
        " ORDER BY c.relname",
        (tables,),
    ).fetchall()
    grants = conn.execute(
        "SELECT c.relname, a.attname, x.privilege_type FROM pg_attribute a"
        " JOIN pg_class c ON c.oid = a.attrelid CROSS JOIN LATERAL aclexplode(a.attacl) x"
        " WHERE x.grantee = 'forge_worker'::regrole AND c.relname = ANY (%s)"
        " ORDER BY c.relname, a.attname",
        (tables,),
    ).fetchall()
    conn.rollback()
    return policies, grants


def test_0007_downgrade_and_upgrade(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """The downgrade of 0007 takes back the worker's reading of the members, and only that (the
    tables of 0006 stay); the upgrade gives it again, the same."""
    before = worker_member_access(pg_owner)
    assert before[0] == [("knowledge_base_members",), ("memberships",)]
    alembic_command.downgrade(migrated_db, "0006")
    try:
        assert worker_member_access(pg_owner) == ([], [])
        assert public_tables(pg_owner) == (
            EXPECTED_TABLES
            - TABLES_ADDED_BY_0008
            - TABLES_ADDED_BY_0010
            - TABLES_ADDED_BY_0011
            - TABLES_ADDED_BY_0012
            - TABLES_ADDED_BY_0013
            - TABLES_ADDED_BY_0017
            - TABLES_ADDED_BY_0018
            - TABLES_ADDED_BY_0019
            - TABLES_ADDED_BY_0020
            - TABLES_ADDED_BY_0023
            - TABLES_ADDED_BY_0024
            - TABLES_ADDED_BY_0025
            - TABLES_ADDED_SINCE_0026
        ) | {"alembic_version"}
        pg_owner.rollback()
    finally:
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")
    assert worker_member_access(pg_owner) == before


# --- Spec 007: migration 0008 (1/2: the search terms of the passages) ----------------------------

SEARCH_TERM_FUNCTIONS = {
    "app_search_vector": "app_search_vector(text,text[],text)",
    "app_search_query": "app_search_query(text)",
}
# The words of each configuration (plan P2): stop words of both languages dropped, accents
# removed, then the stemmer of the configuration's language; words with digits and numbers kept
# whole (no stemming); no other token type is indexed.
WORD_TOKENS = ("asciiword", "hword_asciipart", "hword_part", "word")
NUMBER_TOKENS = ("hword_numpart", "numhword", "numword", "uint")
SEARCH_CONFIGURATIONS = {
    configuration: {
        **{token: ["forge_stop_fr", "forge_stop_en", "unaccent", stemmer] for token in WORD_TOKENS},
        **{token: ["unaccent", "simple"] for token in NUMBER_TOKENS},
    }
    for configuration, stemmer in (("forge_fr", "french_stem"), ("forge_en", "english_stem"))
}


def search_terms_objects(conn: psycopg.Connection) -> dict[str, Any]:
    """What migration 0008 (part 1) creates, read from the catalog."""
    found: dict[str, Any] = {
        "extension": conn.execute(
            "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace"
            " WHERE e.extname = 'unaccent'"
        ).fetchall(),
        "dictionaries": conn.execute(
            "SELECT d.dictname, t.tmplname, d.dictinitoption FROM pg_ts_dict d"
            " JOIN pg_ts_template t ON t.oid = d.dicttemplate"
            " WHERE d.dictname IN ('forge_stop_fr', 'forge_stop_en') ORDER BY d.dictname"
        ).fetchall(),
        "functions": conn.execute(
            "SELECT p.oid::regprocedure::text, l.lanname, p.provolatile, p.prosecdef,"
            " p.proparallel, pg_get_userbyid(p.proowner), p.proconfig,"
            " has_function_privilege('forge_app', p.oid, 'EXECUTE'),"
            " has_function_privilege('forge_worker', p.oid, 'EXECUTE')"
            " FROM pg_proc p JOIN pg_language l ON l.oid = p.prolang"
            " WHERE p.proname IN ('app_search_vector', 'app_search_query') ORDER BY 1"
        ).fetchall(),
        "column": conn.execute(
            "SELECT format_type(a.atttypid, a.atttypmod), a.attnotnull FROM pg_attribute a"
            " WHERE a.attrelid = 'chunks'::regclass AND a.attname = 'search_vector'"
            " AND NOT a.attisdropped"
        ).fetchall(),
        "indexes": conn.execute(
            "SELECT indexname, indexdef FROM pg_indexes"
            " WHERE tablename = 'chunks' AND indexname LIKE 'ix_chunks_search%%' ORDER BY 1"
        ).fetchall(),
        "configurations": {},
    }
    for name in SEARCH_CONFIGURATIONS:
        rows = conn.execute(
            "SELECT t.alias, array_agg(d.dictname::text ORDER BY m.mapseqno)"
            " FROM pg_ts_config c JOIN pg_ts_config_map m ON m.mapcfg = c.oid"
            " JOIN pg_ts_dict d ON d.oid = m.mapdict"
            " JOIN LATERAL ts_token_type(c.cfgparser) AS t ON t.tokid = m.maptokentype"
            " WHERE c.cfgname = %s GROUP BY t.alias",
            (name,),
        ).fetchall()
        if rows:
            found["configurations"][name] = dict(rows)
    conn.rollback()
    return found


def test_0008_search_terms_schema(migrated_db: AlembicConfig, pg_owner: psycopg.Connection) -> None:
    """P1, P2, P3, P7 (plan « Migration 0008, partie 1 »): `unaccent`, the two stop-word
    dictionaries (`simple`, `ACCEPT = false`) and the two configurations; the two functions of the
    search terms, plain SQL functions of the invoker (STABLE, never SECURITY DEFINER), executable
    by the API and the worker; `chunks.search_vector tsvector` (nullable: the existing passages
    are filled by the backfill), its GIN index and the partial index of the passages still
    without terms. The downgrade to 0007 removes all of it; the upgrade brings it back, the
    same."""
    found = search_terms_objects(pg_owner)
    assert found["extension"] == [("public",)]
    assert found["dictionaries"] == [
        ("forge_stop_en", "simple", "stopwords = 'english', accept = 'false'"),
        ("forge_stop_fr", "simple", "stopwords = 'french', accept = 'false'"),
    ]
    assert found["configurations"] == SEARCH_CONFIGURATIONS
    assert found["functions"] == [
        (signature, "sql", "s", False, "s", "forge_owner", None, True, True)
        for signature in sorted(SEARCH_TERM_FUNCTIONS.values())
    ]
    assert found["column"] == [("tsvector", False)]
    assert found["indexes"] == [
        (
            "ix_chunks_search_pending",
            "CREATE INDEX ix_chunks_search_pending ON public.chunks USING btree "
            "(organization_id) WHERE (search_vector IS NULL)",
        ),
        (
            "ix_chunks_search_vector",
            "CREATE INDEX ix_chunks_search_vector ON public.chunks USING gin (search_vector)",
        ),
    ]

    alembic_command.downgrade(migrated_db, "0007")
    try:
        assert search_terms_objects(pg_owner) == {
            "extension": [],
            "dictionaries": [],
            "functions": [],
            "column": [],
            "indexes": [],
            "configurations": {},
        }
    finally:
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")
    assert search_terms_objects(pg_owner) == found


SEARCH_VECTOR_CHECK = "ck_chunks_search_vector"


def test_0008_new_passages_must_carry_terms(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_owner: psycopg.Connection,
    pg_worker: psycopg.Connection,
) -> None:
    """FR-18, P7 (`ck_chunks_search_vector`, NOT VALID): a passage written at revision 0007 keeps
    no terms after the upgrade, and stays (the backfill gives it its terms); but no passage can
    be inserted, nor any passage updated, without terms."""
    acme = two_orgs.acme
    alembic_command.downgrade(migrated_db, "0007")
    try:
        legacy = org_row(
            "chunks",
            acme,
            two_orgs.alice,
            ordinal=1,
            knowledge_base_id=two_orgs.acme_kb,
            document_id=two_orgs.acme_document,
        )
        set_context(pg_worker, org=acme)
        insert(pg_worker, "chunks", legacy)  # the columns of 0007
        pg_worker.commit()  # no lock held by forge_worker while the migration runs
    finally:
        alembic_command.upgrade(migrated_db, "head")

    constraint = pg_owner.execute(
        "SELECT pg_get_constraintdef(oid), convalidated FROM pg_constraint"
        " WHERE conrelid = 'chunks'::regclass AND conname = %s",
        (SEARCH_VECTOR_CHECK,),
    ).fetchall()
    pg_owner.rollback()
    assert constraint == [("CHECK ((search_vector IS NOT NULL)) NOT VALID", False)]

    set_context(pg_worker, org=acme)
    terms = pg_worker.execute("SELECT id, search_vector FROM chunks ORDER BY ordinal").fetchall()
    assert terms == [(two_orgs.acme_chunk, None), (legacy["id"], None)]
    pg_worker.rollback()

    new = org_row(
        "chunks",
        acme,
        two_orgs.alice,
        ordinal=2,
        knowledge_base_id=two_orgs.acme_kb,
        document_id=two_orgs.acme_document,
    )
    set_context(pg_worker, org=acme)
    with pytest.raises(errors.CheckViolation, match=SEARCH_VECTOR_CHECK):
        insert(pg_worker, "chunks", new)
    pg_worker.rollback()

    # The backfill's write gives the legacy passage its terms; taking them back is refused.
    set_context(pg_worker, org=acme)
    filled = pg_worker.execute(
        "UPDATE chunks SET search_vector = app_search_vector(NULL, heading_path, text)"
        " WHERE id = %s",
        (legacy["id"],),
    )
    assert filled.rowcount == 1
    pg_worker.commit()
    set_context(pg_worker, org=acme)
    with pytest.raises(errors.CheckViolation, match=SEARCH_VECTOR_CHECK):
        pg_worker.execute("UPDATE chunks SET search_vector = NULL WHERE id = %s", (legacy["id"],))
    pg_worker.rollback()


# --- Spec 007: migration 0008 (2/2: the state of the backfill) ------------------------------------


def test_0008_counts_existing_passages_per_organization(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
    pg_worker: psycopg.Connection,
) -> None:
    """FR-19, FR-20, P9 (plan « Migration 0008, partie 2 »): the passages written at revision
    0007 are counted per organization by the upgrade, with FORCE ROW LEVEL SECURITY lifted on
    `chunks` inside the migration's transaction only: one row per organization with passages,
    with its exact count and no end date; none for an organization without passages. The
    downgrade removes the state, its function and its grants."""
    acme, globex = two_orgs.acme, two_orgs.globex
    initech = uuid.uuid4()
    set_context(pg_app, org=initech, user=two_orgs.alice)
    insert(pg_app, "organizations", org_row("organizations", initech, two_orgs.alice))
    pg_app.commit()

    alembic_command.downgrade(migrated_db, "0007")
    try:
        assert "search_backfill" not in public_tables(pg_owner)
        assert function_source(pg_owner, "app_search_backfill_status") is None
        pg_owner.rollback()
        set_context(pg_worker, org=acme)
        for ordinal in (1, 2):  # Acme: three passages in all; Globex: one
            insert(
                pg_worker,
                "chunks",
                org_row(
                    "chunks",
                    acme,
                    two_orgs.alice,
                    ordinal=ordinal,
                    knowledge_base_id=two_orgs.acme_kb,
                    document_id=two_orgs.acme_document,
                ),
            )
        pg_worker.commit()  # no lock held by forge_worker while the migration runs
    finally:
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")

    state = pg_worker.execute(
        "SELECT organization_id, remaining, completed_at FROM app_search_backfill_status()"
    ).fetchall()
    pg_worker.rollback()
    assert state == sorted([(acme, 3, None), (globex, 1, None)])
    forced = pg_owner.execute(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class"
        " WHERE oid IN ('chunks'::regclass, 'search_backfill'::regclass) ORDER BY relname"
    ).fetchall()
    pg_owner.rollback()
    assert forced == [("chunks", True, True), ("search_backfill", True, True)]


def test_search_backfill_constraints(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """P9: a count never negative; an end date only once nothing is left."""
    state = TempTable(pg_owner, "search_backfill")
    for row in ({"remaining": 0}, {"remaining": 5}, {"remaining": 0, "completed_at": NOW}):
        assert not state.rejects(Exception, row), row
    for row in ({"remaining": -1}, {"remaining": 2, "completed_at": NOW}):
        assert state.rejects(errors.CheckViolation, row), row


# --- Spec 009: migration 0010 (configured agents, their bases and their shares) ----------------

AGENT_CHECKS: dict[str, tuple[str, list[dict[str, Any]], list[dict[str, Any]]]] = {
    # FR-3: `rag` is the only kind.
    "kind": ("configured_agents", [{"kind": "rag"}], [{"kind": "assistant"}, {"kind": ""}]),
    "name_length": (
        "configured_agents",
        [{"name": "x"}, {"name": "é" * 80}],
        [{"name": ""}, {"name": "   "}, {"name": "x" * 81}],
    ),
    "description_length": (
        "configured_agents",
        [{"description": ""}, {"description": "é" * 300}],
        [{"description": "x" * 301}],
    ),
    "instructions_length": (
        "configured_agents",
        [{"instructions": ""}, {"instructions": "é" * 4000}],
        [{"instructions": "x" * 4001}],
    ),
    # An « ownerless » agent (FR-19), and a conversation whose agent was deleted.
    "configured_agent": (
        "conversations",
        [
            {"agent_name": "configured", "configured_agent_id": uuid.uuid4()},
            {"agent_name": "configured", "configured_agent_id": None},
            {"agent_name": "rag"},
        ],
        [{"agent_name": "rag", "configured_agent_id": uuid.uuid4()}],
    ),
}


@pytest.mark.parametrize("case", sorted(AGENT_CHECKS))
def test_configured_agent_constraints(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection, case: str
) -> None:
    table, accepted, refused = AGENT_CHECKS[case]
    temp = TempTable(pg_owner, table)
    for overrides in accepted:
        assert not temp.rejects(Exception, overrides), overrides
    for overrides in refused:
        with (
            pytest.raises(errors.CheckViolation, match=f"ck_{table}_{case}"),
            pg_owner.transaction(),
        ):
            temp.insert(**overrides)
    if case == "name_length":
        # FR-2: two agents of one organization may have the same name.
        same = {"organization_id": uuid.uuid4(), "name": "Juridique"}
        assert not temp.rejects(Exception, same, same | {"id": uuid.uuid4()})


def linked_conversation(two_orgs: TwoOrgs, conn: psycopg.Connection) -> uuid.UUID:
    """A conversation of Alice with Acme's configured agent, committed."""
    row = org_row(
        "conversations",
        two_orgs.acme,
        two_orgs.alice,
        agent_name="configured",
        configured_agent_id=two_orgs.acme_agent,
    )
    set_context(conn, org=two_orgs.acme, user=two_orgs.alice)
    insert(conn, "conversations", row)
    conn.commit()
    conversation: uuid.UUID = row["id"]
    return conversation


def test_configured_agent_deletions(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> None:
    """Plan « Effet des suppressions », under forge_app's own rights. A deleted base is unplugged,
    the agent and its shares stay; a deleted agent takes its bases and its shares with it; its
    conversations stay, and only their link to the agent becomes null (not their organization).
    Nothing of Globex moves."""
    conversation = linked_conversation(two_orgs, pg_app)

    def left(org: uuid.UUID, user: uuid.UUID) -> dict[str, int]:
        set_context(pg_app, org=org, user=user)
        counts = {}
        for table in sorted(TABLES_ADDED_BY_0010):
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
            row = pg_app.execute(query).fetchone()
            assert row is not None
            counts[table] = row[0]
        pg_app.rollback()
        return counts

    everything = dict.fromkeys(TABLES_ADDED_BY_0010, 1)
    assert left(two_orgs.acme, two_orgs.alice) == everything
    for statement, target, expected in (
        (
            "DELETE FROM knowledge_bases WHERE id = %s",
            two_orgs.acme_kb,
            everything | {"configured_agent_knowledge_bases": 0},
        ),
        (
            "DELETE FROM configured_agents WHERE id = %s",
            two_orgs.acme_agent,
            dict.fromkeys(TABLES_ADDED_BY_0010, 0),
        ),
    ):
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        if target == two_orgs.acme_agent:  # plugged again: the agent itself removes it
            base = org_row("knowledge_bases", two_orgs.acme, two_orgs.alice)
            insert(pg_app, "knowledge_bases", base)
            plugged = org_row(
                "configured_agent_knowledge_bases",
                two_orgs.acme,
                two_orgs.alice,
                agent_id=target,
                knowledge_base_id=base["id"],
            )
            insert(pg_app, "configured_agent_knowledge_bases", plugged)
        assert pg_app.execute(statement, (target,)).rowcount == 1
        pg_app.commit()
        assert left(two_orgs.acme, two_orgs.alice) == expected
        assert left(two_orgs.globex, two_orgs.gina) == everything

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    kept = pg_app.execute(
        "SELECT organization_id, user_id, agent_name, configured_agent_id FROM conversations"
        " WHERE id = %s",
        (conversation,),
    ).fetchall()
    assert kept == [(two_orgs.acme, two_orgs.alice, "configured", None)]
    pg_app.rollback()


def test_0010_downgrade_and_upgrade(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
) -> None:
    """The downgrade of 0010 removes the three tables and the link of the conversations, and only
    that: a conversation with a configured agent stays, under its reserved name; the upgrade
    brings 0010 back, empty."""
    conversation = linked_conversation(two_orgs, pg_app)
    before = table_columns(pg_owner, "public", "conversations")
    indexes = table_indexes(pg_owner, "public", "conversations")
    pg_owner.rollback()

    alembic_command.downgrade(migrated_db, "0009")
    try:
        assert public_tables(pg_owner) == (
            EXPECTED_TABLES
            - TABLES_ADDED_BY_0010
            - TABLES_ADDED_BY_0011
            - TABLES_ADDED_BY_0012
            - TABLES_ADDED_BY_0013
            - TABLES_ADDED_BY_0017
            - TABLES_ADDED_BY_0018
            - TABLES_ADDED_BY_0019
            - TABLES_ADDED_BY_0020
            - TABLES_ADDED_BY_0023
            - TABLES_ADDED_BY_0024
            - TABLES_ADDED_BY_0025
            - TABLES_ADDED_SINCE_0026
        ) | {"alembic_version"}
        columns = table_columns(pg_owner, "public", "conversations")
        # With 0010, what the later migrations added goes too: 0020, 0021, then 0022.
        assert set(before) - set(columns) == {
            "configured_agent_id",
            *("tool_server_id", "had_tool_server"),
            *("title", "title_key", "last_message_at"),
            "unasked_until",
            "trial_agent_id",
            "from_copilot",
            "automatic",  # 0033
            "confidential",  # 0035
        }
        # The index of the agent's conversations, the two of the history (0021), that of the
        # trials (0024).
        assert len(indexes - table_indexes(pg_owner, "public", "conversations")) == 4
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        assert pg_app.execute(
            "SELECT agent_name FROM conversations WHERE id = %s", (conversation,)
        ).fetchall() == [("configured",)]
    finally:
        pg_app.rollback()  # no lock held by forge_app while the migration runs
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")

    assert public_tables(pg_owner) == EXPECTED_TABLES | {"alembic_version"}
    assert table_columns(pg_owner, "public", "conversations") == before
    assert table_indexes(pg_owner, "public", "conversations") == indexes
    pg_owner.rollback()
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert pg_app.execute(
        "SELECT configured_agent_id FROM conversations WHERE id = %s", (conversation,)
    ).fetchall() == [(None,)]
    assert pg_app.execute("SELECT id FROM configured_agents").fetchall() == []
    pg_app.rollback()


# --- Spec 012: migration 0011 (the analyses and their documents) -------------------------------

ANALYSIS_STATUSES = (
    "pending",
    "refused",
    "abandoned",
    "empty",
    "completed",
    "interrupted",
    "failed",
)  # and `running`, the only one that holds a lease
ANALYSIS_CHECKS: dict[str, tuple[str, list[dict[str, Any]], list[dict[str, Any]]]] = {
    "request_length": (
        "analyses",
        [{"request": "x"}, {"request": "é" * 2000}],
        [{"request": ""}, {"request": "x" * 2001}],
    ),
    "understanding_length": (
        "analyses",
        [{"understanding": ""}, {"understanding": "é" * 1000}],
        [{"understanding": "x" * 1001}],
    ),
    "status": (
        "analyses",
        [{"status": status} for status in ANALYSIS_STATUSES],
        [{"status": "approved"}, {"status": ""}],
    ),
    "lease": (
        "analyses",
        [{"status": "running", "lease_expires_at": NOW}],
        [{"status": "running"}, {"status": "completed", "lease_expires_at": NOW}],
    ),
    "searches_used": (
        "analyses",
        [{"searches_used": 0}, {"searches_used": 20}],
        [{"searches_used": -1}, {"searches_used": 21}],
    ),
    "costs": (
        "analyses",
        [{"spent_micros": 0, "max_cost_micros": 0}],
        [{"spent_micros": -1}, {"max_cost_micros": -1}],
    ),
    "limits": (
        "analyses",
        [{"limits": ["documents", "volume", "searches", "duration", "cost"]}],
        # The limit on attempts is never named (FR-12, AC-8).
        [{"limits": ["attempts"]}, {"limits": ["cost", None]}],
    ),
    "reading": (
        "analysis_documents",
        [{"reading": r} for r in ("planned", "removed", "full", "partial", "unread")],
        [{"reading": "denied"}, {"reading": ""}],
    ),
    "counters": (
        "analysis_documents",
        [{"position": 0, "planned_characters": 0, "total_characters": 0}],
        [{"position": -1}, {"planned_characters": -1}, {"total_characters": -1}],
    ),
}


def test_analysis_constraints(
    two_orgs: TwoOrgs, pg_owner: psycopg.Connection, pg_app: psycopg.Connection
) -> None:
    """The closed lists and the bounds; one running analysis per person and organization, one
    plan waiting per conversation; a deleted conversation takes its analyses and their documents
    with it, and nothing of Globex."""
    temporary = {table: TempTable(pg_owner, table) for table in TABLES_ADDED_BY_0011}
    for case, (table, accepted, refused) in ANALYSIS_CHECKS.items():
        for overrides in accepted:
            assert not temporary[table].rejects(Exception, overrides), (case, overrides)
        for overrides in refused:
            with (
                pytest.raises(errors.CheckViolation, match=f"ck_{table}_{case}"),
                pg_owner.transaction(),
            ):
                temporary[table].insert(**overrides)

    analyses = temporary["analyses"]
    mine = {"organization_id": uuid.uuid4(), "user_id": uuid.uuid4()}
    running = mine | {"status": "running", "lease_expires_at": NOW}
    assert analyses.rejects(errors.UniqueViolation, running, running | {"id": uuid.uuid4()})
    for elsewhere in ("organization_id", "user_id"):
        other = running | {"id": uuid.uuid4(), elsewhere: uuid.uuid4()}
        assert not analyses.rejects(Exception, running, other), elsewhere
    # A plan may wait while another analysis runs, one per conversation; the others are history.
    pending = mine | {"conversation_id": uuid.uuid4()}
    second = pending | {"id": uuid.uuid4()}
    assert analyses.rejects(errors.UniqueViolation, pending, second)
    assert not analyses.rejects(Exception, running, pending, second | {"status": "abandoned"})
    assert not analyses.rejects(Exception, pending, second | {"conversation_id": uuid.uuid4()})
    documents = temporary["analysis_documents"]
    planned = {"analysis_id": uuid.uuid4(), "document_id": uuid.uuid4()}
    assert documents.rejects(errors.UniqueViolation, planned, planned | {"position": 1})
    pg_owner.rollback()

    # Cascades: no role of the platform deletes a conversation, so its owner does, FORCE lifted
    # inside this transaction only (rolled back).
    with pg_owner.transaction(force_rollback=True):
        for table in ("conversations", *TABLES_ADDED_BY_0011):
            pg_owner.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        deleted = pg_owner.execute(
            "DELETE FROM conversations WHERE id = %s", (two_orgs.acme_conversation,)
        )
        assert deleted.rowcount == 1
        assert pg_owner.execute("SELECT id FROM analyses").fetchall() == [
            (two_orgs.globex_analysis,)
        ]
        assert pg_owner.execute("SELECT analysis_id FROM analysis_documents").fetchall() == [
            (two_orgs.globex_analysis,)
        ]


def test_0011_downgrade_and_upgrade(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
) -> None:
    """The downgrade of 0011 removes the two tables and nothing else: a conversation with the
    Analyst stays; the upgrade brings them back, empty."""
    analyst = org_row("conversations", two_orgs.acme, two_orgs.alice, agent_name="analyst")
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    insert(pg_app, "conversations", analyst)
    pg_app.commit()

    alembic_command.downgrade(migrated_db, "0010")
    try:
        assert public_tables(pg_owner) == (
            EXPECTED_TABLES
            - TABLES_ADDED_BY_0011
            - TABLES_ADDED_BY_0012
            - TABLES_ADDED_BY_0013
            - TABLES_ADDED_BY_0017
            - TABLES_ADDED_BY_0018
            - TABLES_ADDED_BY_0019
            - TABLES_ADDED_BY_0020
            - TABLES_ADDED_BY_0023
            - TABLES_ADDED_BY_0024
            - TABLES_ADDED_BY_0025
            - TABLES_ADDED_SINCE_0026
        ) | {"alembic_version"}
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        assert pg_app.execute(
            "SELECT id FROM conversations WHERE agent_name = 'analyst'"
        ).fetchall() == [(analyst["id"],)]
    finally:
        pg_app.rollback()  # no lock held by forge_app while the migration runs
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")

    assert public_tables(pg_owner) == EXPECTED_TABLES | {"alembic_version"}
    pg_owner.rollback()
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert pg_app.execute("SELECT id FROM analyses").fetchall() == []
    pg_app.rollback()


# --- Spec 013: migration 0012 (limits, spending, reservations) ----------------------------------

LIMIT_COLUMNS = ("organization_limit_micros", "member_limit_micros", "guest_limit_micros")


def test_existing_organizations_get_default_limits(
    clean_db: None,
    migrated_db: AlembicConfig,
    pg_app: psycopg.Connection,
    pg_owner: psycopg.Connection,
) -> None:
    """AC-2, FR-3, Q3: an organization written at revision 0011 gets 50 $, 10 $ per Member and
    2 $ per Guest, the values the code gives to a new one, and its people no particular limit.
    No DEFAULT is left: an organization without its limits is refused."""
    org = uuid.uuid4()
    rules = {k: v for k, v in organization_rules().items() if k not in LIMIT_COLUMNS}
    legacy = {"id": org, "name": "Legacy", "created_at": NOW, **rules}
    alembic_command.downgrade(migrated_db, "0011")
    try:
        alice = insert_user(pg_app, "Alice")
        set_context(pg_app, org=org, user=alice)
        insert(pg_app, "organizations", legacy)
        insert(pg_app, "memberships", org_row("memberships", org, alice))
        pg_app.commit()  # no lock held by forge_app while the migration runs
    finally:
        pg_app.rollback()
        alembic_command.upgrade(migrated_db, "head")

    set_context(pg_app, org=org, user=alice)
    limits = pg_app.execute(f"SELECT {', '.join(LIMIT_COLUMNS)} FROM organizations").fetchall()
    assert limits == [(50_000_000, 10_000_000, 2_000_000)]
    assert dict(zip(LIMIT_COLUMNS, limits[0], strict=True)) == INITIAL_SPENDING_LIMITS
    assert pg_app.execute("SELECT spending_limit_micros FROM memberships").fetchall() == [(None,)]
    pg_app.rollback()

    defaults = pg_owner.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public'"
        " AND column_name LIKE '%%_micros' AND column_default IS NOT NULL"
    ).fetchall()
    pg_owner.rollback()
    assert defaults == []
    other = uuid.uuid4()
    set_context(pg_app, org=other, user=alice)
    with pytest.raises(errors.NotNullViolation, match="limit_micros"):
        insert(pg_app, "organizations", legacy | {"id": other})
    pg_app.rollback()


def test_0012_downgrade_and_upgrade(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
) -> None:
    """The downgrade of 0012 removes the three tables, the limits and the function, and nothing
    else; the upgrade brings them back, with nothing spent."""
    before = {
        table: set(table_columns(pg_owner, "public", table))
        for table in ("organizations", "memberships")
    }
    pg_owner.rollback()
    alembic_command.downgrade(migrated_db, "0011")
    try:
        assert public_tables(pg_owner) == (
            EXPECTED_TABLES
            - TABLES_ADDED_BY_0012
            - TABLES_ADDED_BY_0013
            - TABLES_ADDED_BY_0017
            - TABLES_ADDED_BY_0018
            - TABLES_ADDED_BY_0019
            - TABLES_ADDED_BY_0020
            - TABLES_ADDED_BY_0023
            - TABLES_ADDED_BY_0024
            - TABLES_ADDED_BY_0025
            - TABLES_ADDED_SINCE_0026
        ) | {"alembic_version"}
        removed = {
            table: columns - set(table_columns(pg_owner, "public", table))
            for table, columns in before.items()
        }
        assert removed == {
            # `result_export_enabled`: migration 0018, `mail_access`: 0019,
            # `copilot_access`: 0025, the deletion: 0026, `result_files_enabled`: 0031, the web:
            # 0032, the ranks: 0033, `calendar_access`: 0036, the sending of emails: 0038,
            # `copilot_acts`: 0039, `mail_rules`: 0040, `public_data`: 0045.
            "organizations": {
                *LIMIT_COLUMNS,
                "result_export_enabled",
                "mail_access",
                "calendar_access",
                "copilot_access",
                "copilot_acts",
                "mail_rules",
                "result_files_enabled",
                "web_enabled",
                "web_only_listed",
                "web_sites",
                "public_data",
                "fast_model_id",
                "balanced_model_id",
                "strong_model_id",
                "mail_sending",
                "mail_sending_domain",
                "mail_batch_limit",
                "mail_person_limit",
                "mail_organization_limit",
                "deletion_requested_by",
                "deletion_requested_at",
                "deletion_due_at",
                "deletion_started_at",
            },
            "memberships": {"spending_limit_micros"},
        }
        assert function_source(pg_owner, "app_count_platform_spending") is None
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        assert pg_app.execute("SELECT id FROM organizations").fetchall() == [(two_orgs.acme,)]
    finally:
        pg_app.rollback()  # no lock held by forge_app while the migration runs
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")

    assert public_tables(pg_owner) == EXPECTED_TABLES | {"alembic_version"}
    assert function_source(pg_owner, "app_count_platform_spending") is not None
    pg_owner.rollback()
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert pg_app.execute("SELECT user_id FROM person_spending").fetchall() == []
    pg_app.rollback()


SPENDING_CHECKS: dict[str, tuple[str, list[dict[str, Any]], list[dict[str, Any]]]] = {
    "ck_organizations_spending_limits": (
        "organizations",
        [dict.fromkeys(LIMIT_COLUMNS, 0)],
        [{column: -1} for column in LIMIT_COLUMNS],
    ),
    "ck_memberships_spending_limit": (
        "memberships",
        [{"spending_limit_micros": value} for value in (None, 0, 10_000_000)],
        [{"spending_limit_micros": -1}],
    ),
    "ck_person_spending_month": ("person_spending", [], [{"month": date(2026, 11, 2)}]),
    "ck_person_spending_used": (
        "person_spending",
        [{"used_micros": 0}],
        [{"used_micros": -1}],
    ),
    "ck_spending_reservations_month": (
        "spending_reservations",
        [],
        [{"month": date(2026, 11, 30)}],
    ),
    "ck_spending_reservations_amounts": (
        "spending_reservations",
        [
            {"amount_micros": 0},
            # A provider that ignored the maximum output: counted in full.
            {"amount_micros": 1, "spent_micros": 2, "settled_at": NOW},
        ],
        [{"amount_micros": -1}, {"spent_micros": -1, "settled_at": NOW}],
    ),
    "ck_spending_reservations_settled": (
        "spending_reservations",
        [{"spent_micros": 0, "settled_at": NOW}],
        [{"spent_micros": 0}, {"settled_at": NOW}],
    ),
    "ck_platform_spending_month": ("platform_spending", [], [{"month": date(2026, 12, 31)}]),
    "ck_platform_spending_used": (
        "platform_spending",
        [{"used_micros": 0}],
        [{"used_micros": -1}],
    ),
}


def test_spending_constraints(
    two_orgs: TwoOrgs, pg_owner: psycopg.Connection, pg_app: psycopg.Connection
) -> None:
    """No negative amount, the first day of a month only, a reservation settled with its cost;
    one account per person, organization and month, one reservation per identifier; a reservation
    points at an account of the same person, organization and month."""
    temporary = {
        table: TempTable(pg_owner, table)
        for table in {case[0] for case in SPENDING_CHECKS.values()}
    }
    for constraint, (table, accepted, refused) in SPENDING_CHECKS.items():
        for overrides in ({}, *accepted):
            assert not temporary[table].rejects(Exception, overrides), (constraint, overrides)
        for overrides in refused:
            with pytest.raises(errors.CheckViolation, match=constraint), pg_owner.transaction():
                temporary[table].insert(**overrides)

    mine = {"organization_id": uuid.uuid4(), "user_id": uuid.uuid4()}
    account = temporary["person_spending"]
    assert account.rejects(errors.UniqueViolation, mine, mine)
    for other in (
        {"organization_id": uuid.uuid4()},
        {"user_id": uuid.uuid4()},
        {"month": date(2026, 12, 1)},
    ):
        assert not account.rejects(Exception, mine, mine | other), other
    launch = mine | {"id": uuid.uuid4()}
    assert temporary["spending_reservations"].rejects(errors.UniqueViolation, launch, launch)
    assert temporary["platform_spending"].rejects(errors.UniqueViolation, {}, {})
    pg_owner.rollback()

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    without_account = org_row(
        "spending_reservations", two_orgs.acme, two_orgs.alice, month=date(2026, 12, 1)
    )
    with pytest.raises(errors.ForeignKeyViolation, match='table "person_spending"'):
        insert(pg_app, "spending_reservations", without_account)
    pg_app.rollback()


# --- Spec 018: migration 0013 (workflows and their runs) ----------------------------------------

WAITING: dict[str, Any] = {"status": "waiting"}  # the sample run: pending, answers, deadline
RUNNING: dict[str, Any] = {
    "status": "running",
    "pending": None,
    "deadline": None,
    "lease_expires_at": NOW,
}
ENDED: dict[str, Any] = {
    "status": "completed",
    "pending": None,
    "answers": None,
    "deadline": None,
    "finished_at": NOW,
}
STOPPED = RUNNING | {"status": "stopped", "answers": None}  # its end is still to be written
DELETED: dict[str, Any] = {"workflow_id": None, "deleted_workflow_id": uuid.uuid4()}
ENDED_STATUSES = (
    "completed",
    "empty",
    "refused",
    "stopped",
    "expired",
    "failed",
    "interrupted",
)
ENDED_REASONS = (
    "model_unavailable",
    "agent_error",
    "access_lost",
    "model_not_allowed",
    "member_left",
    # Spec 023 (migration 0019, plan P8).
    "mail_disabled",
    "mail_not_authorized",
    "mail_unreachable",
)
RUN_COUNTERS = ("worked_seconds", "approvals", "model_calls", "input_tokens", "output_tokens")
REFERENCE = citation()

WORKFLOW_CHECKS: dict[str, tuple[str, list[dict[str, Any]], list[dict[str, Any]]]] = {
    "ck_workflows_name_length": (
        "workflows",
        [{"name": "x"}, {"name": "é" * 80}],
        [{"name": ""}, {"name": "   "}, {"name": "x" * 81}],
    ),
    "ck_workflows_description_length": (
        "workflows",
        [{"description": "é" * 300}],
        [{"description": "x" * 301}],
    ),
    "ck_workflows_steps": (
        "workflows",
        [{"steps": Jsonb([{}] * count)} for count in (2, 6)],
        [{"steps": Jsonb(steps)} for steps in ([{}], [{}] * 7, {}, None)],
    ),
    "ck_workflow_runs_status": (
        "workflow_runs",
        [ENDED | {"status": status} for status in ENDED_STATUSES],
        [ENDED | {"status": status} for status in ("pending", "")],
    ),
    # Waiting if and only if there is a time limit; the text to approve, below.
    "ck_workflow_runs_deadline": (
        "workflow_runs",
        [WAITING, RUNNING],
        [WAITING | {"deadline": None}, RUNNING | {"deadline": NOW}, ENDED | {"deadline": NOW}],
    ),
    # At work, or stopped until its end is written (spec 020, migration 0016).
    "ck_workflow_runs_lease": (
        "workflow_runs",
        [STOPPED],
        [
            RUNNING | {"lease_expires_at": None},
            WAITING | {"lease_expires_at": NOW},
            ENDED | {"lease_expires_at": NOW},
            STOPPED | {"lease_expires_at": None},
            STOPPED | {"finished_at": NOW},
            STOPPED | {"status": "failed"},
        ],
    ),
    # A run is of one workflow, or of one that was deleted while its end was still to be written.
    "ck_workflow_runs_workflow": (
        "workflow_runs",
        [STOPPED | DELETED, ENDED | DELETED | {"status": "stopped"}],
        [
            {"workflow_id": None},
            STOPPED | {"deleted_workflow_id": uuid.uuid4()},
            WAITING | DELETED,
            RUNNING | DELETED,
            ENDED | DELETED,
        ],
    ),
    # Nothing of what was asked, answered or written is left at the end (FR-34). A JSON null is
    # not « nothing ».
    "ck_workflow_runs_pending": (
        "workflow_runs",
        [],
        [
            ENDED | {"pending": Jsonb({"text": "x"})},
            ENDED | {"pending": Jsonb(None)},
            RUNNING | {"pending": Jsonb({"text": "x"})},
            WAITING | {"pending": None},
            WAITING | {"pending": Jsonb(None)},
        ],
    ),
    "ck_workflow_runs_answers": (
        "workflow_runs",
        [WAITING | {"answers": Jsonb([])}],
        [
            ENDED | {"answers": Jsonb(["x"])},
            ENDED | {"answers": Jsonb(None)},
            WAITING | {"answers": None},
            WAITING | {"answers": Jsonb(None)},
        ],
    ),
    "ck_workflow_runs_ended_reason": (
        "workflow_runs",
        [ENDED | {"status": "failed", "ended_reason": reason} for reason in ENDED_REASONS],
        [
            ENDED | {"status": "failed", "ended_reason": "other"},
            WAITING | {"ended_reason": "access_lost"},
        ],
    ),
    # `finished_at` stays empty until the stream of a stopped run has told its costs.
    "ck_workflow_runs_finished": (
        "workflow_runs",
        [ENDED | {"finished_at": None}],
        [WAITING | {"finished_at": NOW}, RUNNING | {"finished_at": NOW}],
    ),
    "ck_workflow_runs_steps": (
        "workflow_runs",
        [],
        [{"steps": Jsonb(steps)} for steps in ([{}], [{}] * 7, {})],
    ),
    # Closed list of blocks: an audit entry copies them (R1).
    "ck_workflow_runs_blocks": (
        "workflow_runs",
        [{"blocks": ["ask", "search", "approve", "read", "write"]}],
        [
            {"blocks": ["search", "code"]},
            {"blocks": ["search", None]},
            {"blocks": ["write"]},
            {"blocks": ["write"] * 7},
        ],
    ),
    "ck_workflow_runs_limits": (
        "workflow_runs",
        [{"limits": ["documents", "volume", "duration", "cost"]}],
        [{"limits": ["attempts"]}, {"limits": [None]}],
    ),
    # Spec 023 (migration 0019, plan P3): a run on the mail has no base.
    "ck_workflow_runs_knowledge_bases": (
        "workflow_runs",
        [{"knowledge_base_ids": [uuid.uuid4()] * 10}, {"source": "mail", "knowledge_base_ids": []}],
        [
            {"knowledge_base_ids": []},
            {"knowledge_base_ids": [uuid.uuid4()] * 11},
            {"knowledge_base_ids": [None]},
            {"source": "mail", "knowledge_base_ids": [uuid.uuid4()]},
        ],
    ),
    "ck_workflow_runs_source": (
        "workflow_runs",
        [],
        [{"source": source, "knowledge_base_ids": []} for source in ("gmail", "Mail", "")],
    ),
    # Numbers only, none for a run on bases, kept among those found.
    "ck_workflow_runs_emails": (
        "workflow_runs",
        [
            {"source": "mail", "knowledge_base_ids": [], "emails_found": 0},
            {"source": "mail", "knowledge_base_ids": [], "emails_found": 20, "emails_kept": 20},
        ],
        [
            {"emails_found": 3},
            {"source": "mail", "knowledge_base_ids": [], "emails_found": -1},
            {"source": "mail", "knowledge_base_ids": [], "emails_kept": 1},
            {"source": "mail", "knowledge_base_ids": [], "emails_found": 2, "emails_kept": 3},
        ],
    ),
    "ck_workflow_runs_step_index": (
        "workflow_runs",
        [{"step_index": 0}, {"step_index": 5}],
        [{"step_index": -1}, {"step_index": 6}],
    ),
    "ck_workflow_runs_costs": (
        "workflow_runs",
        [{"spent_micros": 0, "max_cost_micros": 0}],
        [{"spent_micros": -1}, {"max_cost_micros": -1}],
    ),
    "ck_workflow_runs_counters": (
        "workflow_runs",
        [dict.fromkeys(RUN_COUNTERS, 0), dict.fromkeys(RUN_COUNTERS[2:])],
        [{column: -1} for column in RUN_COUNTERS],
    ),
    # References only: neither a passage nor a document name (FR-34).
    # Spec 023 (plan P6): a source of the mail also carries an opaque id and an encrypted
    # reference.
    "ck_workflow_runs_citations": (
        "workflow_runs",
        [
            {"citations": Jsonb([REFERENCE])},
            {"citations": Jsonb([REFERENCE | {"email_id": str(uuid.uuid4()), "ref": "gAAAAA"}])},
        ],
        [
            {"citations": Jsonb(None)},
            {"citations": Jsonb(["x"])},
            {"citations": Jsonb([REFERENCE | {"text": "x"}])},
            {"citations": Jsonb([REFERENCE | {"address": {"document_name": "x"}}])},
        ],
    ),
}


def test_workflow_run_constraints(
    two_orgs: TwoOrgs, pg_owner: psycopg.Connection, pg_app: psycopg.Connection
) -> None:
    """The closed lists, the bounds and what each status holds; one run at work per person and
    organization, however many wait; a base plugged once; a deleted workflow takes its bases and
    its runs with it, a deleted base is unplugged, and nothing of Globex moves."""
    temporary = {table: TempTable(pg_owner, table) for table in TABLES_ADDED_BY_0013}
    for constraint, (table, accepted, refused) in WORKFLOW_CHECKS.items():
        for overrides in accepted:
            assert not temporary[table].rejects(Exception, overrides), (constraint, overrides)
        for overrides in refused:
            with pytest.raises(errors.CheckViolation, match=constraint), pg_owner.transaction():
                temporary[table].insert(**overrides)

    runs = temporary["workflow_runs"]
    mine = {"organization_id": uuid.uuid4(), "user_id": uuid.uuid4()}
    running = mine | RUNNING
    assert runs.rejects(errors.UniqueViolation, running, running | {"id": uuid.uuid4()})
    for elsewhere in ("organization_id", "user_id"):
        other = running | {"id": uuid.uuid4(), elsewhere: uuid.uuid4()}
        assert not runs.rejects(Exception, running, other), elsewhere
    waiting = [mine | WAITING | {"id": uuid.uuid4()} for _ in range(3)]
    assert not runs.rejects(Exception, running, *waiting)
    plugged = {"workflow_id": uuid.uuid4(), "knowledge_base_id": uuid.uuid4()}
    assert temporary["workflow_knowledge_bases"].rejects(errors.UniqueViolation, plugged, plugged)
    pg_owner.rollback()

    def left(org: uuid.UUID, user: uuid.UUID) -> dict[str, int]:
        set_context(pg_app, org=org, user=user)
        counts = {}
        for table in TABLES_ADDED_BY_0013:
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
            row = pg_app.execute(query).fetchone()
            assert row is not None
            counts[table] = row[0]
        pg_app.rollback()
        return counts

    everything = dict.fromkeys(TABLES_ADDED_BY_0013, 1)
    for table, target, expected in (
        ("knowledge_bases", two_orgs.acme_kb, everything | {"workflow_knowledge_bases": 0}),
        ("workflows", two_orgs.acme_workflow, dict.fromkeys(TABLES_ADDED_BY_0013, 0)),
    ):
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        delete = sql.SQL("DELETE FROM {} WHERE id = %s").format(sql.Identifier(table))
        assert pg_app.execute(delete, (target,)).rowcount == 1
        pg_app.commit()
        assert left(two_orgs.acme, two_orgs.alice) == expected
        assert left(two_orgs.globex, two_orgs.gina) == everything


def test_0013_downgrade_and_upgrade(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
) -> None:
    """The downgrade of 0013 removes the three tables, the two functions and every right of
    forge_expiry, and keeps the audit entries of a workflow and the spending; the upgrade brings
    0013 back, empty."""
    functions = ("app_expire_workflow_run", "app_end_member_workflow_runs")

    def rights() -> list[Any]:
        """What forge_expiry holds: grants on tables, columns and functions, policies, objects."""
        found = pg_owner.execute(
            """
            SELECT c.relname, x.privilege_type FROM pg_class c
              CROSS JOIN LATERAL aclexplode(c.relacl) x
             WHERE x.grantee = 'forge_expiry'::regrole
            UNION ALL SELECT c.relname || '.' || a.attname, x.privilege_type
              FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
              CROSS JOIN LATERAL aclexplode(a.attacl) x
             WHERE x.grantee = 'forge_expiry'::regrole
            UNION ALL SELECT p.proname, x.privilege_type FROM pg_proc p
              CROSS JOIN LATERAL aclexplode(p.proacl) x
             WHERE x.grantee = 'forge_expiry'::regrole
            UNION ALL SELECT c.relname, p.polname FROM pg_policy p
              JOIN pg_class c ON c.oid = p.polrelid
             WHERE 'forge_expiry'::regrole = ANY (p.polroles)
            UNION ALL SELECT proname, 'owner' FROM pg_proc
             WHERE proowner = 'forge_expiry'::regrole
            ORDER BY 1, 2
            """
        ).fetchall()
        pg_owner.rollback()
        return found

    audit = org_row(
        "audit_events", two_orgs.acme, two_orgs.alice, target_type="workflow", target_id="w"
    )
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    insert(pg_app, "audit_events", audit)
    pg_app.commit()
    before = rights()
    assert before != []

    alembic_command.downgrade(migrated_db, "0012")
    try:
        assert public_tables(pg_owner) == (
            EXPECTED_TABLES
            - TABLES_ADDED_BY_0013
            - TABLES_ADDED_BY_0017
            - TABLES_ADDED_BY_0018
            - TABLES_ADDED_BY_0019
            - TABLES_ADDED_BY_0020
            - TABLES_ADDED_BY_0023
            - TABLES_ADDED_BY_0024
            - TABLES_ADDED_BY_0025
            - TABLES_ADDED_SINCE_0026
        ) | {"alembic_version"}
        for name in functions:
            assert function_source(pg_owner, name) is None
        assert function_source(pg_owner, "app_count_platform_spending") is not None
        assert rights() == []
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        assert pg_app.execute(
            "SELECT target_type FROM audit_events WHERE target_id = 'w'"
        ).fetchall() == [("workflow",)]
        assert pg_app.execute("SELECT used_micros FROM person_spending").fetchall() == [(320_000,)]
        with pytest.raises(errors.CheckViolation, match="ck_audit_events_target_type"):
            insert(pg_app, "audit_events", audit | {"target_id": "w2"})
    finally:
        pg_app.rollback()  # no lock held by forge_app while the migration runs
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")

    assert public_tables(pg_owner) == EXPECTED_TABLES | {"alembic_version"}
    assert rights() == before
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert pg_app.execute("SELECT id FROM workflows").fetchall() == []
    insert(pg_app, "audit_events", audit | {"target_id": "w2"})
    pg_app.rollback()


# --- Spec 018, T018: migration 0014 (an expiry passes over what failed) --------------------------


def test_0014_downgrade_and_upgrade(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
) -> None:
    """0014 replaces one function: the old signature is gone, and no right is left behind. Its
    downgrade gives back the very function of 0013, with its rights. No row moves, either way."""

    def functions() -> list[Any]:
        """The functions of forge_expiry: text, settings, owner and rights; then the rights left on
        the schema."""
        found = pg_owner.execute(
            "SELECT oid::regprocedure::text, pg_get_functiondef(oid), proacl::text"
            " FROM pg_proc WHERE proowner = 'forge_expiry'::regrole"
            " UNION ALL SELECT 'public', '',"
            " has_schema_privilege('forge_expiry', 'public', 'CREATE')::text ORDER BY 1"
        ).fetchall()
        pg_owner.rollback()
        return found

    def rows() -> list[Any]:
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        found = [
            pg_app.execute(sql.SQL("SELECT * FROM {}").format(sql.Identifier(table))).fetchall()
            for table in (*sorted(TABLES_ADDED_BY_0013), "spending_reservations", "person_spending")
        ]
        pg_app.rollback()
        return found

    def expiry() -> list[str]:
        return [name for name, *_ in functions() if name.startswith("app_expire_workflow_run")]

    newest = functions()
    try:
        alembic_command.downgrade(migrated_db, "0014")  # 0016 adds a column to `workflow_runs`
        latest, kept = functions(), rows()
        assert all(kept)
        assert expiry() == ["app_expire_workflow_run(timestamp with time zone,integer)"]
        alembic_command.downgrade(migrated_db, "0013")
        restored = functions()
        assert expiry() == ["app_expire_workflow_run(timestamp with time zone)"]
        assert rows() == kept
        alembic_command.upgrade(migrated_db, "0014")
        assert (functions(), rows()) == (latest, kept)

        alembic_command.downgrade(migrated_db, "0012")
        alembic_command.upgrade(migrated_db, "0013")
        assert functions() == restored
    finally:
        pg_app.rollback()  # no lock held by forge_app while the migration runs
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")
    assert functions() == newest


# --- Fix of spec 006: migration 0015 (one mounted folder per claim) ------------------------------


def test_0015_downgrade_and_upgrade(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """0015 replaces the text of one function, both ways: its signature, its settings, its owner
    and its rights stay, and forge_dispatcher keeps no right on the schema."""

    def claim() -> tuple[str, list[Any]]:
        source, *rest = pg_owner.execute(
            "SELECT prosrc, oid::regprocedure::text, prosecdef, proconfig, provolatile::text,"
            " pg_get_function_result(oid), proowner::regrole::text, proacl::text,"
            " has_schema_privilege('forge_dispatcher', 'public', 'CREATE')"
            " FROM pg_proc WHERE proname = 'app_claim_drive_mount'"
        ).fetchall()[0]
        pg_owner.rollback()
        return source, rest

    latest, kept = claim()
    assert "AS MATERIALIZED" in latest
    assert (kept[1], kept[5], kept[7]) == (True, "forge_dispatcher", False)
    try:
        alembic_command.downgrade(migrated_db, "0014")
        previous, rest = claim()
        assert "MATERIALIZED" not in previous and rest == kept
    finally:
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")
    assert claim() == (latest, kept)


# --- Spec 020, T001: migration 0016 (the end of the runs cut by a crash) -------------------------


def test_0016_downgrade_and_upgrade(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
) -> None:
    """A run already stopped, its end still to be written, gets the time after which no stream of
    it can be open, by the rule of the 018. The downgrade gives back the very functions, rights and
    constraints of 0015, forgets that time, and erases the runs of deleted workflows only."""

    def expiry() -> list[Any]:
        """What forge_expiry holds and what guards the runs: functions, rights, policies, table."""
        found = pg_owner.execute(
            """
            SELECT oid::regprocedure::text, pg_get_functiondef(oid) || coalesce(proacl::text, '')
              FROM pg_proc WHERE proowner = 'forge_expiry'::regrole
            UNION ALL SELECT 'schema',
              has_schema_privilege('forge_expiry', 'public', 'CREATE')::text
            UNION ALL SELECT 'table', c.relacl::text || c.relrowsecurity || c.relforcerowsecurity
              FROM pg_class c WHERE c.oid = 'workflow_runs'::regclass
            UNION ALL SELECT a.attname, a.attnotnull || coalesce(a.attacl::text, '')
              FROM pg_attribute a WHERE a.attrelid = 'workflow_runs'::regclass
               AND a.attnum > 0 AND NOT a.attisdropped
            UNION ALL SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint
             WHERE conrelid = 'workflow_runs'::regclass
            UNION ALL SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'workflow_runs'
            UNION ALL SELECT polname, polcmd::text || pg_get_expr(polqual, polrelid) FROM pg_policy
             WHERE polrelid = 'workflow_runs'::regclass
            ORDER BY 1, 2
            """
        ).fetchall()
        pg_owner.rollback()
        return found

    def runs() -> dict[uuid.UUID, Any]:
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        found = pg_app.execute("SELECT id, lease_expires_at, status FROM workflow_runs").fetchall()
        pg_app.rollback()
        return {run: (lease, status) for run, lease, status in found}

    def add(**values: Any) -> uuid.UUID:
        row = org_row(
            "workflow_runs",
            two_orgs.acme,
            two_orgs.alice,
            workflow_id=two_orgs.acme_workflow,
            **values,
        )
        if not with_deleted:
            del row["deleted_workflow_id"]
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        insert(pg_app, "workflow_runs", row)
        pg_app.commit()
        added: uuid.UUID = row["id"]
        return added

    with_deleted = False
    newest, waiting = expiry(), two_orgs.acme_run
    try:
        alembic_command.downgrade(migrated_db, "0016")  # 0017 changes a key of `workflow_runs`
        latest = expiry()
        alembic_command.downgrade(migrated_db, "0015")
        previous = expiry()
        stopped = add(**STOPPED | {"lease_expires_at": None, "approvals": 1})
        ended = add(**ENDED)
        at_work = add(**RUNNING)

        alembic_command.upgrade(migrated_db, "0016")
        assert expiry() == latest
        lease = NOW + timedelta(hours=24, minutes=36)
        assert runs() == {
            waiting: (None, "waiting"),
            stopped: (lease, "stopped"),
            ended: (None, "completed"),
            at_work: (NOW, "running"),
        }

        with_deleted = True
        detached = add(**STOPPED)
        pg_owner.execute("SET LOCAL ROLE forge_expiry")
        pg_owner.execute(
            "UPDATE workflow_runs SET workflow_id = NULL, deleted_workflow_id = %s WHERE id = %s",
            (uuid.uuid4(), detached),
        )
        pg_owner.commit()
        alembic_command.downgrade(migrated_db, "0015")
        assert expiry() == previous
        assert runs() == {
            waiting: (None, "waiting"),
            stopped: (None, "stopped"),
            ended: (None, "completed"),
            at_work: (NOW, "running"),
        }

        # Those of 0015, and not only the same after a round trip.
        alembic_command.downgrade(migrated_db, "0012")
        alembic_command.upgrade(migrated_db, "0015")
        assert expiry() == previous
    finally:
        pg_app.rollback()  # no lock held by forge_app while the migration runs
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")
    assert expiry() == newest


# --- Spec 020, T008: migration 0017 (sharing) ----------------------------------------------------

WORKFLOW_TABLES = ("workflow_knowledge_bases", "workflow_runs", "workflows")


def test_0017_downgrade_and_upgrade(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
) -> None:
    """AC-1 (spec 020): the workflows that exist stay private, each with a number of its own, and
    keep their bases and their runs. The downgrade gives back the very tables of 0016: a base is
    plugged under the name of the owner again; the shares, and the runs of anyone but the owner,
    are lost."""
    acme, alice = two_orgs.acme, two_orgs.alice

    def schema() -> list[Any]:
        """The columns, rights, constraints, indexes and policies of the three tables of 0013."""
        found = pg_owner.execute(
            """
            WITH t AS (SELECT oid, relname FROM pg_class WHERE oid = ANY (%s::regclass[]))
            SELECT relname, 'table', c.relacl::text || c.relrowsecurity || c.relforcerowsecurity
              FROM t JOIN pg_class c USING (oid, relname)
            UNION ALL SELECT relname, a.attname, format_type(a.atttypid, a.atttypmod)
                || a.attnotnull || a.atthasdef || coalesce(nullif(a.attacl::text, '{}'), '')
              FROM t JOIN pg_attribute a ON a.attrelid = t.oid
             WHERE a.attnum > 0 AND NOT a.attisdropped
            UNION ALL SELECT relname, conname, pg_get_constraintdef(c.oid)
              FROM t JOIN pg_constraint c ON c.conrelid = t.oid
            UNION ALL SELECT relname, i.indexname, i.indexdef
              FROM t JOIN pg_indexes i ON i.tablename = t.relname
            UNION ALL SELECT relname, polname, polroles::regrole[]::text
                || pg_get_expr(polqual, polrelid) || pg_get_expr(polwithcheck, polrelid)
              FROM t JOIN pg_policy p ON p.polrelid = t.oid
            ORDER BY 1, 2, 3
            """,
            (list(WORKFLOW_TABLES),),
        ).fetchall()
        pg_owner.rollback()
        return found

    def rows(statement: str, org: uuid.UUID = acme, user: uuid.UUID = alice) -> list[Any]:
        set_context(pg_app, org=org, user=user)
        found = pg_app.execute(statement).fetchall()  # type: ignore[call-overload]
        pg_app.rollback()
        return list(found)

    bob = insert_user(pg_app, "Bob")
    set_context(pg_app, org=acme, user=bob)
    insert(pg_app, "memberships", org_row("memberships", acme, bob, role="member"))
    bobs = org_row("workflow_runs", acme, bob, workflow_id=two_orgs.acme_workflow)
    insert(pg_app, "workflow_runs", bobs)
    second = org_row("workflows", acme, bob, shared_with_organization=True)
    insert(pg_app, "workflows", second)
    pg_app.commit()

    newest = schema()
    kept = "SELECT id, name, steps, owner_user_id FROM workflows ORDER BY id"
    links = "SELECT workflow_id, knowledge_base_id FROM workflow_knowledge_bases"
    try:
        alembic_command.downgrade(migrated_db, "0017")  # 0018 adds a key to `workflow_runs`
        latest = schema()
        workflows, plugged = rows(kept), rows(links)
        assert (len(workflows), len(plugged)) == (2, 1)
        alembic_command.downgrade(migrated_db, "0016")
        previous = schema()
        assert rows("SELECT id FROM workflow_runs", user=bob) == []
        assert rows("SELECT id FROM workflow_runs") == [(two_orgs.acme_run,)]
        owners = "SELECT owner_user_id FROM workflow_knowledge_bases"
        assert rows(owners) == [(alice,)]
        assert rows(owners, two_orgs.globex, two_orgs.gina) == [(two_orgs.gina,)]

        alembic_command.upgrade(migrated_db, "0017")
        assert schema() == latest
        assert (rows(kept), rows(links)) == (workflows, plugged)
        assert rows("SELECT id FROM workflow_runs") == [(two_orgs.acme_run,)]
        assert rows("SELECT user_id FROM workflow_shares") == []
        assert rows("SELECT DISTINCT shared_with_organization FROM workflows") == [(False,)]
        assert rows("SELECT count(DISTINCT revision) FROM workflows") == [(2,)]

        # Those of 0016, and not only the same after a round trip.
        alembic_command.downgrade(migrated_db, "0012")
        alembic_command.upgrade(migrated_db, "0016")
        assert schema() == previous
    finally:
        pg_app.rollback()  # no lock held by forge_app while the migration runs
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")
    assert schema() == newest


# --- Spec 022, T001: migration 0018 (sending a result to Google) ---------------------------------


def test_result_export_constraints(
    migrated_db: AlembicConfig, pg_owner: psycopg.Connection
) -> None:
    """Closed lists (plan P2, P3, P6): the purpose of an authorization in progress, `read` unless
    told; the statuses of the authorization to send, those of the Drive connection; the kind and
    the outcome of a sending, an outcome always with its date. One sending per confirmation, one
    authorization per person (FR-6). Sending is allowed by default (FR-14)."""
    requests = TempTable(pg_owner, "drive_authorization_requests")
    for purpose in ("read", "export"):
        assert not requests.rejects(Exception, {"purpose": purpose}), purpose
    for purpose in ("write", "Export", ""):
        assert requests.rejects(errors.CheckViolation, {"purpose": purpose}), purpose
    requests.insert()
    assert pg_owner.execute("SELECT purpose FROM tmp_drive_authorization_requests").fetchall() == [
        ("read",)
    ]

    connections = TempTable(pg_owner, "drive_export_connections")
    for status in ("connected", "reconnect_required"):
        assert not connections.rejects(Exception, {"status": status}), status
    for status in ("active", "not_connected", ""):
        assert connections.rejects(errors.CheckViolation, {"status": status}), status
    user = {"user_id": uuid.uuid4()}
    assert connections.rejects(errors.UniqueViolation, user, user)

    exports = TempTable(pg_owner, "result_exports")
    for kind in ("document", "spreadsheet"):
        assert not exports.rejects(Exception, {"kind": kind}), kind
    assert exports.rejects(errors.CheckViolation, {"kind": "pdf"})
    for outcome in ("created", "refused", "unreachable", "uncertain"):
        assert not exports.rejects(Exception, {"outcome": outcome, "finished_at": NOW}), outcome
    for refused in (
        {"outcome": "done", "finished_at": NOW},
        {"outcome": "created"},
        {"finished_at": NOW},
        {"outcome": "created", "finished_at": NOW - timedelta(seconds=1)},
    ):
        assert exports.rejects(errors.CheckViolation, refused), refused
    confirmation = {"confirmation_id": uuid.uuid4()}
    assert exports.rejects(
        errors.UniqueViolation, confirmation, confirmation | {"id": uuid.uuid4()}
    )

    organizations = TempTable(pg_owner, "organizations")
    organizations.insert()
    assert pg_owner.execute("SELECT result_export_enabled FROM tmp_organizations").fetchall() == [
        (True,)
    ]
    pg_owner.rollback()


def test_0018_downgrade_and_upgrade(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
) -> None:
    """The organizations that exist may send (Q6), and forge_app may change that (it holds UPDATE
    on `organizations` since 0002); an authorization in progress of the 006 is for reading. The
    downgrade removes the two tables, the two columns and the key, and only them; the upgrade
    gives back the very same schema."""
    acme, alice = two_orgs.acme, two_orgs.alice
    touched = ("organizations", "drive_authorization_requests", "workflow_runs")

    def schema() -> list[Any]:
        found = pg_owner.execute(
            """
            WITH t AS (SELECT oid, relname FROM pg_class WHERE oid = ANY (%s::regclass[]))
            SELECT relname, 'table', c.relacl::text || c.relrowsecurity || c.relforcerowsecurity
              FROM t JOIN pg_class c USING (oid, relname)
            UNION ALL SELECT relname, a.attname, format_type(a.atttypid, a.atttypmod)
                || a.attnotnull || a.atthasdef || coalesce(nullif(a.attacl::text, '{}'), '')
              FROM t JOIN pg_attribute a ON a.attrelid = t.oid
             WHERE a.attnum > 0 AND NOT a.attisdropped
            UNION ALL SELECT relname, conname, pg_get_constraintdef(c.oid)
              FROM t JOIN pg_constraint c ON c.conrelid = t.oid
            UNION ALL SELECT relname, i.indexname, i.indexdef
              FROM t JOIN pg_indexes i ON i.tablename = t.relname
            ORDER BY 1, 2, 3
            """,
            (list(touched),),
        ).fetchall()
        pg_owner.rollback()
        return found

    def enabled() -> list[Any]:
        set_context(pg_app, org=acme, user=alice)
        found = pg_app.execute("SELECT result_export_enabled FROM organizations").fetchall()
        pg_app.rollback()
        return found

    newest = schema()
    assert enabled() == [(True,)]
    set_context(pg_app, org=acme, user=alice)
    assert pg_app.execute("UPDATE organizations SET result_export_enabled = false").rowcount == 1
    pg_app.rollback()
    try:
        alembic_command.downgrade(migrated_db, "0017")
        assert public_tables(pg_owner) == (
            EXPECTED_TABLES
            - TABLES_ADDED_BY_0018
            - TABLES_ADDED_BY_0019
            - TABLES_ADDED_BY_0020
            - TABLES_ADDED_BY_0023
            - TABLES_ADDED_BY_0024
            - TABLES_ADDED_BY_0025
            - TABLES_ADDED_SINCE_0026
        ) | {"alembic_version"}
        pg_owner.rollback()
        set_context(pg_app, user=alice)
        insert(
            pg_app,
            "drive_authorization_requests",
            personal_row("drive_authorization_requests", alice),
        )
        pg_app.commit()

        alembic_command.upgrade(migrated_db, "head")
        assert schema() == newest
        assert enabled() == [(True,)]
        set_context(pg_app, user=alice)
        purposes = pg_app.execute("SELECT purpose FROM drive_authorization_requests").fetchall()
        assert purposes == [("read",)]
        pg_app.rollback()
    finally:
        pg_app.rollback()  # no lock held by forge_app while the migration runs
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")


# --- Spec 023, T001: migration 0019 (reading one's mail) -----------------------------------------


def test_mail_reading_constraints(migrated_db: AlembicConfig, pg_owner: psycopg.Connection) -> None:
    """Closed lists (plan P1, P2): an authorization in progress may be for the mail; the statuses
    of the authorization to read the mail, those of the Drive connection, one per person; the
    setting of an organization, cut by default (Q7); a run is on bases unless told."""
    requests = TempTable(pg_owner, "drive_authorization_requests")
    for purpose in ("read", "export", "mail", "calendar", "send"):
        assert not requests.rejects(Exception, {"purpose": purpose}), purpose
    for purpose in ("gmail", "Mail", ""):
        assert requests.rejects(errors.CheckViolation, {"purpose": purpose}), purpose

    connections = TempTable(pg_owner, "gmail_connections")
    for status in ("connected", "reconnect_required"):
        assert not connections.rejects(Exception, {"status": status}), status
    for status in ("active", "none", ""):
        assert connections.rejects(errors.CheckViolation, {"status": status}), status
    user = {"user_id": uuid.uuid4()}
    assert connections.rejects(errors.UniqueViolation, user, user)

    organizations = TempTable(pg_owner, "organizations")
    for mode in ("off", "standard", "confidential"):
        assert not organizations.rejects(Exception, {"mail_access": mode}), mode
    for mode in ("on", "Off", ""):
        assert organizations.rejects(errors.CheckViolation, {"mail_access": mode}), mode
    organizations.insert()
    assert pg_owner.execute("SELECT mail_access FROM tmp_organizations").fetchall() == [("off",)]

    runs = TempTable(pg_owner, "workflow_runs")
    row = base_row("workflow_runs")
    del row["id"]
    runs.insert(**row)
    found = pg_owner.execute("SELECT source, emails_found, emails_kept FROM tmp_workflow_runs")
    assert found.fetchall() == [("bases", None, None)]
    pg_owner.rollback()


def test_0019_downgrade_and_upgrade(
    two_orgs: TwoOrgs,
    migrated_db: AlembicConfig,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
) -> None:
    """The organizations that exist do not read the mail (Q7), and forge_app may change that; the
    runs that exist are on bases. The downgrade removes the table, the columns and the purpose,
    the runs on the mail and the requests for it, and gives back the very functions, rights and
    constraints of 0018; the upgrade gives back the very same schema."""
    acme, alice = two_orgs.acme, two_orgs.alice
    touched = (
        "organizations",
        "drive_authorization_requests",
        "workflow_runs",
        "drive_export_connections",
    )

    def schema() -> list[Any]:
        """Tables, columns, rights, constraints, indexes and policies of what 0019 touches; the
        functions of forge_expiry, their text, their result and their rights."""
        found = pg_owner.execute(
            """
            WITH t AS (SELECT oid, relname FROM pg_class WHERE oid = ANY (%s::regclass[]))
            SELECT relname, 'table', c.relacl::text || c.relrowsecurity || c.relforcerowsecurity
              FROM t JOIN pg_class c USING (oid, relname)
            UNION ALL SELECT relname, a.attname, format_type(a.atttypid, a.atttypmod)
                || a.attnotnull || a.atthasdef || coalesce(nullif(a.attacl::text, '{}'), '')
              FROM t JOIN pg_attribute a ON a.attrelid = t.oid
             WHERE a.attnum > 0 AND NOT a.attisdropped
            UNION ALL SELECT relname, conname, pg_get_constraintdef(c.oid)
              FROM t JOIN pg_constraint c ON c.conrelid = t.oid
            UNION ALL SELECT relname, i.indexname, i.indexdef
              FROM t JOIN pg_indexes i ON i.tablename = t.relname
            UNION ALL SELECT relname, polname, polroles::regrole[]::text
                || pg_get_expr(polqual, polrelid) || pg_get_expr(polwithcheck, polrelid)
              FROM t JOIN pg_policy p ON p.polrelid = t.oid
            UNION ALL SELECT 'function', oid::regprocedure::text,
                pg_get_functiondef(oid) || coalesce(proacl::text, '')
              FROM pg_proc WHERE proowner = 'forge_expiry'::regrole
            UNION ALL SELECT 'schema', 'forge_expiry',
                has_schema_privilege('forge_expiry', 'public', 'CREATE')::text
            ORDER BY 1, 2, 3
            """,
            (list(touched),),
        ).fetchall()
        pg_owner.rollback()
        return found

    def rows(statement: str) -> list[Any]:
        set_context(pg_app, org=acme, user=alice)
        found = pg_app.execute(statement).fetchall()  # type: ignore[call-overload]
        pg_app.rollback()
        return list(found)

    newest = schema()
    assert rows("SELECT mail_access FROM organizations") == [("off",)]
    assert rows("SELECT source FROM workflow_runs") == [("bases",)]
    set_context(pg_app, org=acme, user=alice)
    assert pg_app.execute("UPDATE organizations SET mail_access = 'standard'").rowcount == 1
    pg_app.rollback()

    # What goes down: a run on the mail (its sending with it), an authorization to read the mail
    # and a request for one.
    mail_run = org_row(
        "workflow_runs",
        acme,
        alice,
        workflow_id=two_orgs.acme_workflow,
        source="mail",
        knowledge_base_ids=[],
        emails_found=4,
    )
    set_context(pg_app, org=acme, user=alice)
    insert(pg_app, "workflow_runs", mail_run)
    insert(pg_app, "result_exports", org_row("result_exports", acme, alice, run_id=mail_run["id"]))
    insert(pg_app, "gmail_connections", personal_row("gmail_connections", alice))
    for purpose in ("read", "mail"):
        request = personal_row("drive_authorization_requests", alice, purpose=purpose)
        insert(pg_app, "drive_authorization_requests", request)
    pg_app.commit()
    try:
        alembic_command.downgrade(migrated_db, "0018")
        assert public_tables(pg_owner) == (
            EXPECTED_TABLES
            - TABLES_ADDED_BY_0019
            - TABLES_ADDED_BY_0020
            - TABLES_ADDED_BY_0023
            - TABLES_ADDED_BY_0024
            - TABLES_ADDED_BY_0025
            - TABLES_ADDED_SINCE_0026
        ) | {"alembic_version"}
        pg_owner.rollback()
        latest = schema()
        assert rows("SELECT id FROM workflow_runs") == [(two_orgs.acme_run,)]
        assert rows("SELECT run_id FROM result_exports") == [(two_orgs.acme_run,)]
        assert rows("SELECT purpose FROM drive_authorization_requests") == [("read",)]

        alembic_command.upgrade(migrated_db, "head")
        assert schema() == newest
        assert rows("SELECT mail_access FROM organizations") == [("off",)]
        assert rows("SELECT id, source FROM workflow_runs") == [(two_orgs.acme_run, "bases")]

        # Those of 0018, and not only the same after a round trip.
        alembic_command.downgrade(migrated_db, "0017")
        alembic_command.upgrade(migrated_db, "0018")
        assert schema() == latest
    finally:
        pg_app.rollback()  # no lock held by forge_app while the migration runs
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")
    assert schema() == newest


def test_0020_downgrade_and_upgrade(migrated_db, pg_owner):
    added = {"tool_servers", "tool_server_tools", "tool_confirmations"}
    assert added <= public_tables(pg_owner)
    pg_owner.rollback()
    try:
        alembic_command.downgrade(migrated_db, "0019")
        assert not added.intersection(public_tables(pg_owner))
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "0020")
        assert added <= public_tables(pg_owner)
    finally:
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")


def test_0021_legacy_dates_and_downgrade(migrated_db, pg_owner, pg_app, two_orgs):
    old = datetime(2026, 1, 1, tzinfo=UTC)
    latest = old + timedelta(days=1)
    pg_owner.rollback()
    pg_app.rollback()
    alembic_command.downgrade(migrated_db, "0020")
    try:
        assert "last_message_at" not in table_columns(pg_owner, "public", "conversations")
        pg_owner.rollback()
        ids = {}
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        for agent in ("rag", "configured", "assistant", "analyst", "empty"):
            row = org_row(
                "conversations",
                two_orgs.acme,
                two_orgs.alice,
                agent_name=agent if agent != "empty" else "rag",
                created_at=old,
            )
            del row["last_message_at"]
            insert(pg_app, "conversations", row)
            ids[agent] = row["id"]
        for agent in ("rag", "configured"):
            for seq, when in enumerate((old, latest)):
                insert(
                    pg_app,
                    "conversation_messages",
                    org_row(
                        "conversation_messages",
                        two_orgs.acme,
                        two_orgs.alice,
                        conversation_id=ids[agent],
                        seq=seq,
                        role="user",
                        outcome=None,
                        citations=Jsonb([]),
                        created_at=when,
                    ),
                )
        insert(
            pg_app,
            "analyses",
            org_row(
                "analyses",
                two_orgs.acme,
                two_orgs.alice,
                conversation_id=ids["analyst"],
                created_at=latest,
            ),
        )
        orphan = org_row("checkpoints", two_orgs.acme, two_orgs.alice)
        insert(pg_app, "checkpoints", orphan)
        pg_app.commit()

        start = pg_owner.execute("SELECT clock_timestamp()").fetchone()[0]
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "0021")
        end = pg_owner.execute("SELECT clock_timestamp()").fetchone()[0]
        assert pg_owner.execute(
            "SELECT bool_and(relforcerowsecurity) FROM pg_class WHERE relname = ANY(%s)",
            (["conversations", "conversation_messages", "analyses", *CHECKPOINT_TABLES],),
        ).fetchone() == (True,)
        pg_owner.rollback()
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        rows = dict(pg_app.execute("SELECT id, last_message_at FROM conversations").fetchall())
        for agent in ("rag", "configured", "analyst"):
            assert rows[ids[agent]] == latest
        for agent in ("assistant", "empty"):
            assert start <= rows[ids[agent]] <= end
        assert pg_app.execute(
            "SELECT count(*) FROM checkpoints WHERE thread_id = %s", (orphan["thread_id"],)
        ).fetchone() == (0,)
        pg_app.rollback()
        alembic_command.downgrade(migrated_db, "0020")
        assert "conversation_id" not in table_columns(pg_owner, "public", "checkpoints")
        assert "title" not in table_columns(pg_owner, "public", "conversations")
        pg_owner.rollback()
    finally:
        pg_app.rollback()
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")


def test_0022_attachments_and_downgrade(migrated_db, pg_owner, pg_app, two_orgs):
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    conversation = org_row("conversations", two_orgs.acme, two_orgs.alice, agent_name="rag")
    insert(pg_app, "conversations", conversation)
    item = org_row(
        "documents",
        two_orgs.acme,
        two_orgs.alice,
        knowledge_base_id=None,
        conversation_id=conversation["id"],
        attachment_level="confidential",
    )
    insert(pg_app, "documents", item)
    pg_app.commit()
    pg_owner.rollback()
    try:
        alembic_command.downgrade(migrated_db, "0021")
        assert "conversation_id" not in table_columns(pg_owner, "public", "documents")
        assert "conversation_id" not in table_columns(pg_owner, "public", "chunks")
        pg_owner.rollback()
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        assert (
            pg_app.execute("SELECT id FROM documents WHERE id = %s", (item["id"],)).fetchone()
            is None
        )
        assert pg_app.execute(
            "SELECT id FROM documents WHERE knowledge_base_id IS NOT NULL"
        ).fetchall()
        pg_app.rollback()
    finally:
        pg_app.rollback()
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")


def test_0023_previews_and_downgrade(migrated_db, pg_owner, pg_app, pg_worker, two_orgs):
    """Spec 028: the previews, their count and their jobs go; the documents stay."""
    set_context(pg_worker, org=two_orgs.acme)
    # One job per document: that of Acme becomes a job of previews.
    pg_worker.execute("UPDATE ingestion_jobs SET kind = 'previews'")
    pg_worker.commit()
    pg_owner.rollback()
    try:
        alembic_command.downgrade(migrated_db, "0022")
        assert public_tables(pg_owner) == (
            EXPECTED_TABLES
            - TABLES_ADDED_BY_0023
            - TABLES_ADDED_BY_0024
            - TABLES_ADDED_BY_0025
            - TABLES_ADDED_SINCE_0026
        ) | {"alembic_version"}
        columns = table_columns(pg_owner, "public", "documents")
        assert not {"preview_bytes", "previews_made_at"} & set(columns)
        pg_owner.rollback()
        for org, jobs in ((two_orgs.acme, 0), (two_orgs.globex, 1)):
            set_context(pg_worker, org=org)
            assert pg_worker.execute("SELECT count(*) FROM documents").fetchone() == (1,)
            assert pg_worker.execute("SELECT count(*) FROM ingestion_jobs").fetchone() == (jobs,)
            pg_worker.rollback()
        set_context(pg_worker, org=two_orgs.globex)
        with pytest.raises(errors.CheckViolation):
            pg_worker.execute("UPDATE ingestion_jobs SET kind = 'previews'")
        pg_worker.rollback()
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        assert pg_app.execute("SELECT app_organization_attachment_bytes()").fetchone() == (0,)
    finally:
        pg_worker.rollback()
        pg_app.rollback()
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")
    assert public_tables(pg_owner) == EXPECTED_TABLES | {"alembic_version"}


def test_0024_agent_versions_and_downgrade(migrated_db, pg_owner, pg_app, two_orgs):
    """Spec 015 (AC-1): an agent of before is its version 1; going back deletes the trials, never
    an ordinary conversation nor the agent."""
    pg_owner.rollback()
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    trial = org_row(
        "conversations",
        two_orgs.acme,
        two_orgs.alice,
        agent_name="configured",
        trial_agent_id=two_orgs.acme_agent,
    )
    insert(pg_app, "conversations", trial)
    pg_app.commit()
    try:
        alembic_command.downgrade(migrated_db, "0023")
        assert public_tables(pg_owner) == (
            EXPECTED_TABLES - TABLES_ADDED_BY_0024 - TABLES_ADDED_BY_0025 - TABLES_ADDED_SINCE_0026
        ) | {"alembic_version"}
        pg_owner.rollback()
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        assert pg_app.execute("SELECT id FROM conversations").fetchall() == [
            (two_orgs.acme_conversation,)
        ]
        pg_app.execute("UPDATE configured_agents SET instructions = 'Sois bref.'")
        pg_app.commit()
    finally:
        pg_app.rollback()
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert pg_app.execute(
        "SELECT agent_id, number, name, instructions, knowledge_base_ids, suggested_questions,"
        " changed_fields FROM configured_agent_versions"
    ).fetchall() == [
        (two_orgs.acme_agent, 1, "Juridique", "Sois bref.", [two_orgs.acme_kb], [], [])
    ]
    assert pg_app.execute(
        "SELECT version, suggested_questions FROM configured_agents"
    ).fetchall() == [(1, [])]
    assert pg_app.execute("SELECT count(*) FROM configured_agent_drafts").fetchone() == (0,)
    pg_app.rollback()


def test_0025_page_of_a_message(two_orgs, pg_app):
    """Spec 042 (FR-23): of a page, its site and its level only, with a question; a citation of
    the page holds nothing else."""

    def written(**overrides) -> bool:
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        row = org_row(
            "conversation_messages",
            two_orgs.acme,
            two_orgs.alice,
            conversation_id=two_orgs.acme_conversation,
            seq=40,
            **overrides,
        )
        try:
            insert(pg_app, "conversation_messages", row)
        except errors.CheckViolation:
            return False
        finally:
            pg_app.rollback()
        return True

    question = {"role": "user", "outcome": None, "citations": Jsonb([])}
    assert written(**question, page_site="ecole.example.com", page_level="confidential")
    assert written(**question, page_site="localhost:5173", page_level="standard")
    for page in (
        {"page_site": "ecole.example.com"},
        {"page_level": "standard"},
        {"page_site": "ecole.example.com", "page_level": "secret"},
        {"page_site": "ecole.example.com/eleve?id=1", "page_level": "standard"},
        {"page_site": "a" * 254, "page_level": "standard"},
    ):
        assert not written(**question, **page), page
    assert not written(page_site="ecole.example.com", page_level="standard")  # an answer

    assert written(citations=Jsonb([]), outcome="unsourced")
    assert written(citations=Jsonb([{"n": 1, "page": True}, REFERENCE | {"n": 2}]))
    for refused in (
        {"n": 1, "page": False},
        {"n": 1, "page": "un extrait"},
        {"n": 1, "page": ["un extrait"]},
        {"n": 1, "page": True, "text": "un extrait"},
        REFERENCE | {"page": True},
    ):
        assert not written(citations=Jsonb([refused])), refused


def test_0025_downgrade_and_upgrade(migrated_db, pg_owner, pg_app, two_orgs):
    """Going back is refused while an answer about a page exists: the old rules know none."""
    pg_owner.rollback()
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    for seq, overrides in enumerate(
        ({"outcome": "unsourced"}, {"citations": Jsonb([{"n": 1, "page": True}])}), start=50
    ):
        insert(
            pg_app,
            "conversation_messages",
            org_row(
                "conversation_messages",
                two_orgs.acme,
                two_orgs.alice,
                conversation_id=two_orgs.acme_conversation,
                seq=seq,
                **overrides,
            ),
        )
        pg_app.commit()
        with pytest.raises(Exception, match="answers about a page exist"):
            alembic_command.downgrade(migrated_db, "0024")
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        pg_app.execute("DELETE FROM conversations")
        insert(
            pg_app,
            "conversations",
            org_row("conversations", two_orgs.acme, two_orgs.alice, id=two_orgs.acme_conversation),
        )
        pg_app.commit()
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    pg_app.rollback()
    try:
        alembic_command.downgrade(migrated_db, "0024")
        assert public_tables(pg_owner) == (
            EXPECTED_TABLES - TABLES_ADDED_BY_0025 - TABLES_ADDED_SINCE_0026
        ) | {"alembic_version"}
        for table, column in (
            ("conversations", "from_copilot"),
            ("conversation_messages", "page_site"),
            ("organizations", "copilot_access"),
        ):
            assert column not in table_columns(pg_owner, "public", table)
        pg_owner.rollback()
    finally:
        pg_app.rollback()
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert pg_app.execute("SELECT copilot_access FROM organizations").fetchall() == [("off",)]
    pg_app.rollback()


def test_0026_downgrade_and_upgrade(migrated_db, pg_owner, pg_app, two_orgs):
    """Going back is refused while a deletion is asked: the old code would open the organization."""
    pg_owner.rollback()
    suspend(pg_app, two_orgs.acme, two_orgs.alice)
    with pytest.raises(Exception, match="about to be deleted"):
        alembic_command.downgrade(migrated_db, "0025")
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    pg_app.execute(
        "UPDATE organizations SET deletion_requested_by = NULL, deletion_requested_at = NULL,"
        " deletion_due_at = NULL"
    )
    pg_app.commit()
    try:
        alembic_command.downgrade(migrated_db, "0025")
        assert public_tables(pg_owner) == (EXPECTED_TABLES - TABLES_ADDED_SINCE_0026) | {
            "alembic_version"
        }
        assert "deletion_due_at" not in table_columns(pg_owner, "public", "organizations")
        left = pg_owner.execute(
            "SELECT count(*) FROM pg_policy WHERE 'forge_eraser'::regrole = ANY (polroles)"
        ).fetchone()
        assert left == (0,)
        pg_owner.rollback()
        # The API writes the settings of an organization as before.
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        pg_app.execute("UPDATE organizations SET name = 'Acme'")
        assert len(pg_app.execute("SELECT * FROM app_my_memberships()").fetchall()[0]) == 3
    finally:
        pg_app.rollback()
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")


def test_deletion_constraints(migrated_db, pg_owner):
    orgs = TempTable(pg_owner, "organizations")
    later = NOW + timedelta(days=14)
    asked = {
        "deletion_requested_by": uuid.uuid4(),
        "deletion_requested_at": NOW,
        "deletion_due_at": later,
    }
    assert not orgs.rejects(Exception, asked)
    assert not orgs.rejects(Exception, asked | {"deletion_started_at": later})
    for bad in (
        *({**asked, column: None} for column in asked),
        asked | {"deletion_due_at": NOW},
        {"deletion_started_at": later},
    ):
        assert orgs.rejects(errors.CheckViolation, bad), bad


def test_0027_downgrade_and_upgrade(migrated_db, pg_owner, pg_app, two_orgs):
    """The support access goes, its role keeps no right, and an organization is still erased."""
    pg_owner.rollback()
    due = suspend(pg_app, two_orgs.acme, two_orgs.alice)
    with connect_test_database("TEST_DATABASE_WORKER_URL") as worker:
        try:
            alembic_command.downgrade(migrated_db, "0026")
            assert public_tables(pg_owner) == (EXPECTED_TABLES - TABLES_ADDED_SINCE_0027) | {
                "alembic_version"
            }
            left = pg_owner.execute(
                "SELECT count(*) FROM pg_policy WHERE 'forge_support'::regrole = ANY (polroles)"
            ).fetchone()
            assert left == (0,)
            pg_owner.rollback()
            erased = "SELECT failure FROM app_erase_organization(%s, '{}')"
            assert worker.execute(erased, (due,)).fetchone() == (None,)
            worker.rollback()
        finally:
            worker.rollback()
            pg_owner.rollback()
            alembic_command.upgrade(migrated_db, "head")


def test_support_constraints(migrated_db, pg_owner):
    requests = TempTable(pg_owner, "support_requests")
    opened = {"status": "open", "decided_at": NOW, "decided_by": uuid.uuid4()}
    ended = {"status": "ended", "ended_at": NOW, "end_reason": "unanswered"}
    for good in ({}, opened, opened | ended | {"end_reason": "stopped"}, ended):
        assert not requests.rejects(Exception, good), good
    assert not requests.rejects(Exception, ended | {"organization_id": None})
    for bad in (
        {"reason": "Trop peu"},
        {"reason": "x" * 301},
        {"hours": 48},
        {"status": "open"},
        opened | {"organization_id": None},
        ended | {"end_reason": None},
        ended | {"end_reason": "autre"},
        {"decided_at": NOW, "decided_by": uuid.uuid4()},
    ):
        assert requests.rejects(errors.CheckViolation, bad), bad


# --- Spec 033: migration 0028 (the Missions) ---------------------------------------------------


def test_mission_constraints(migrated_db, pg_owner):
    """The closed lists and the bounds; one running Mission per person and organization, one that
    waits per conversation."""
    missions = TempTable(pg_owner, "missions")
    running = {"status": "running", "lease_expires_at": NOW}
    for good in (
        *({"status": s} for s in ("asking", "simple", "impossible", "refused", "abandoned")),
        *({"status": s} for s in ("completed", "interrupted", "failed")),
        running,
        {"request": "é" * 2000, "full_request": "é" * 8000},
        {"task_states": ["waiting", "running", "done", "failed", "skipped", "avoided"]},
        {"task_states": ["done"] * 16},
        *({"ending": ending} for ending in ("complete", "incomplete", "failed")),
        {"findings": Jsonb([{"item": 0, "cause": "form"}]), "revisions": Jsonb([{}, {}])},
        {"limits": ["documents", "volume", "duration", "cost"], "label": "private_confidential"},
        {"calculations": Jsonb([{}] * 8)},
    ):
        assert not missions.rejects(Exception, good), good
    for bad in (
        {"status": "approved"},
        {"status": "running"},
        {"status": "completed", "lease_expires_at": NOW},
        {"request": ""},
        {"request": "x" * 2001},
        {"full_request": "x" * 8001},
        {"task_states": ["waiting"] * 17},
        {"ending": "done"},
        {"findings": Jsonb({})},
        {"revisions": Jsonb([{}, {}, {}])},
        {"calculations": Jsonb({})},
        {"calculations": Jsonb([{}] * 9)},
        {"calculations": Jsonb(["x" * 200_001])},
        {"task_states": ["approved"]},
        {"plan": Jsonb([])},
        {"readings": Jsonb({})},
        {"limits": ["searches"]},
        {"label": "secret"},
    ):
        assert missions.rejects(errors.CheckViolation, bad), bad
    mine = {"organization_id": uuid.uuid4(), "user_id": uuid.uuid4()}
    assert missions.rejects(
        errors.UniqueViolation, mine | running, mine | running | {"id": uuid.uuid4()}
    )
    waiting = mine | {"conversation_id": uuid.uuid4()}
    second = waiting | {"id": uuid.uuid4(), "status": "asking"}
    assert missions.rejects(errors.UniqueViolation, waiting, second)
    assert not missions.rejects(Exception, waiting, mine | running, second | {"status": "refused"})


def test_0028_downgrade_and_upgrade(migrated_db, pg_owner):
    """The table goes, and the support sheet names the agents it knew."""
    named = (
        "SELECT position('mission' in pg_get_functiondef(p.oid)) > 0 FROM pg_proc AS p"
        " WHERE p.proname = 'app_read_support_sheet'"
    )
    assert pg_owner.execute(named).fetchone() == (True,)
    pg_owner.rollback()
    try:
        alembic_command.downgrade(migrated_db, "0027")
        assert public_tables(pg_owner) == (EXPECTED_TABLES - TABLES_ADDED_SINCE_0028) | {
            "alembic_version"
        }
        assert pg_owner.execute(named).fetchone() == (False,)
    finally:
        pg_owner.rollback()
        alembic_command.upgrade(migrated_db, "head")
    assert pg_owner.execute(named).fetchone() == (True,)
    pg_owner.rollback()


# --- Spec 034: migration 0029 (their revisions, and how their result was judged) ----------------


def test_0029_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """The Missions stay: those of eight tasks at most, without a state that nobody knew."""
    acme, alice = two_orgs.acme, two_orgs.alice
    states = [*["done"] * 7, "avoided", "done", "done"]
    set_context(pg_app, user=alice, org=acme)
    pg_app.execute("UPDATE missions SET task_states = %s, ending = 'complete'", [states])
    pg_app.commit()
    try:
        alembic_command.downgrade(migrated_db, "0028")
        set_context(pg_app, user=alice, org=acme)
        read = pg_app.execute("SELECT task_states FROM missions").fetchall()
        assert read == [([*["done"] * 7, "skipped"],)]
    finally:
        pg_app.rollback()
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=alice, org=acme)
    kept = pg_app.execute("SELECT ending, findings, revisions FROM missions").fetchall()
    assert kept == [(None, [], [])]
    pg_app.rollback()


# --- Spec 035: migration 0030 (the calculations of their result) --------------------------------


def test_0030_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """The Missions stay, without what gave their calculations again."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, user=alice, org=acme)
    pg_app.execute("UPDATE missions SET calculations = '[{}]'")
    pg_app.commit()
    try:
        alembic_command.downgrade(migrated_db, "0029")
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=alice, org=acme)
    assert pg_app.execute("SELECT calculations FROM missions").fetchall() == [([],)]
    pg_app.rollback()


# --- Spec 036: migration 0031 (the files made from a result) -----------------------------------


def test_0031_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """Allowed by default; the support sheet knows the setting with the column, and only then."""
    acme, alice = two_orgs.acme, two_orgs.alice

    def sheet():
        found = pg_owner.execute(
            "SELECT pg_get_functiondef(p.oid), r.rolname FROM pg_proc p"
            " JOIN pg_roles r ON r.oid = p.proowner WHERE proname = 'app_read_support_sheet'"
        ).fetchone()
        pg_owner.rollback()
        return found

    newest = sheet()
    assert "o.result_files_enabled" in newest[0] and newest[1] == "forge_support"
    set_context(pg_app, user=alice, org=acme)
    pg_app.execute("UPDATE organizations SET result_files_enabled = false")
    pg_app.commit()
    try:
        alembic_command.downgrade(migrated_db, "0030")
        before = sheet()
        assert "result_files_enabled" not in before[0] and before[1] == "forge_support"
        assert "'mail_access', o.mail_access" in before[0]
    finally:
        alembic_command.upgrade(migrated_db, "head")
    assert sheet() == newest
    set_context(pg_app, user=alice, org=acme)
    kept = pg_app.execute("SELECT result_files_enabled FROM organizations").fetchall()
    assert kept == [(True,)]
    pg_app.rollback()


# --- Spec 037: migration 0032 (the web) ---------------------------------------------------------


def test_0032_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """Off by default; the support sheet says whether it is on, never the sites; what is about to
    leave is only kept while a Mission runs."""
    acme, alice = two_orgs.acme, two_orgs.alice

    def sheet():
        found = pg_owner.execute(
            "SELECT pg_get_functiondef(p.oid), r.rolname FROM pg_proc p"
            " JOIN pg_roles r ON r.oid = p.proowner WHERE proname = 'app_read_support_sheet'"
        ).fetchone()
        pg_owner.rollback()
        return found

    newest = sheet()
    assert "o.web_enabled" in newest[0] and newest[1] == "forge_support"
    assert "web_sites" not in newest[0]
    set_context(pg_app, user=alice, org=acme)
    pg_app.execute("UPDATE organizations SET web_enabled = true, web_sites = '{interdit.fr}'")
    pg_app.commit()
    try:
        alembic_command.downgrade(migrated_db, "0031")
        before = sheet()
        assert "web_enabled" not in before[0] and before[1] == "forge_support"
        assert "'mail_access', o.mail_access" in before[0]
    finally:
        alembic_command.upgrade(migrated_db, "head")
    assert sheet() == newest
    set_context(pg_app, user=alice, org=acme)
    kept = pg_app.execute("SELECT web_enabled, web_only_listed, web_sites FROM organizations")
    assert kept.fetchall() == [(False, False, [])]
    for wrong in ("'{Majuscule.fr}'", "'{a/b}'", "ARRAY[NULL]::text[]"):
        with pytest.raises(psycopg.errors.CheckViolation), pg_app.transaction():
            pg_app.execute(f"UPDATE organizations SET web_sites = {wrong}")
    pg_app.rollback()


# --- Spec 038: migration 0033 (the strength of the models) --------------------------------------


def test_0033_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """No rank at first; only an allowed model has one; what existed is not automatic."""
    acme, alice = two_orgs.acme, two_orgs.alice
    ranks = "SELECT fast_model_id, balanced_model_id, strong_model_id FROM organizations"
    set_context(pg_app, user=alice, org=acme)
    pg_app.execute("UPDATE organizations SET fast_model_id = default_model_id")
    pg_app.commit()
    try:
        alembic_command.downgrade(migrated_db, "0032")
        assert "automatic" not in table_columns(pg_owner, "public", "conversations")
        assert "models" not in table_columns(pg_owner, "public", "missions")
        pg_owner.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=alice, org=acme)
    assert pg_app.execute(ranks).fetchall() == [(None, None, None)]
    for rank in ("fast", "balanced", "strong"):
        with pytest.raises(psycopg.errors.CheckViolation), pg_app.transaction():
            pg_app.execute(f"UPDATE organizations SET {rank}_model_id = 'x:not-allowed'")
    pg_app.rollback()


# --- Spec 039: migration 0034 (a Mission kept as a method) --------------------------------------


def test_method_constraints(migrated_db, pg_owner):
    """A workflow has steps or a frozen plan, never both nor none."""
    workflows, missions = TempTable(pg_owner, "workflows"), TempTable(pg_owner, "missions")
    method = {"steps": Jsonb([]), "method": Jsonb({"plan": {}})}
    assert not workflows.rejects(Exception, method)
    for bad in (
        {"steps": Jsonb([])},
        {"method": Jsonb({"plan": {}})},
        method | {"method": Jsonb([])},
        method | {"method": Jsonb({"plan": "x" * 100_001})},
    ):
        assert workflows.rejects(errors.CheckViolation, bad), bad
    received = {"from_method": "received", "method_id": uuid.uuid4()}
    for good in (received, received | {"method_id": None}, {"executed": Jsonb({})}):
        assert not missions.rejects(Exception, good), good
    for bad in (
        received | {"from_method": None},
        received | {"from_method": "shared"},
        {"executed": Jsonb([])},
    ):
        assert missions.rejects(errors.CheckViolation, bad), bad


def test_0034_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """The methods go, the workflows stay."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, user=alice, org=acme)
    workflow = org_row("workflows", acme, alice)
    insert(pg_app, "workflows", workflow)
    method = org_row("workflows", acme, alice, steps=Jsonb([]), method=Jsonb({}))
    insert(pg_app, "workflows", method)
    pg_app.commit()
    try:
        alembic_command.downgrade(migrated_db, "0033")
        assert "method" not in table_columns(pg_owner, "public", "workflows")
        assert not {"executed", "method_id"} & set(table_columns(pg_owner, "public", "missions"))
        pg_owner.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=alice, org=acme)
    left = {row[0] for row in pg_app.execute("SELECT id FROM workflows").fetchall()}
    assert workflow["id"] in left and method["id"] not in left


# --- Spec 040: migration 0035 (one discussion, a mode for each message) --------------------------


def test_discussion_constraints(migrated_db, pg_owner):
    """What gave an answer is said on the answer alone; an action, and nothing else, has its own."""
    messages, analyses = (
        TempTable(pg_owner, "conversation_messages"),
        TempTable(pg_owner, "analyses"),
    )
    answer = {"role": "assistant", "outcome": "unsourced", "mode": "direct", "model_id": "x"}
    opened = answer | {"mode": "action", "action": Jsonb({"kind": "find"})}
    for good in (answer, opened, answer | {"mode": "agent", "configured_agent_id": uuid.uuid4()}):
        assert not messages.rejects(Exception, good), good
    for bad in (
        answer | {"mode": "other"},
        answer | {"mode": None},
        answer | {"configured_agent_id": uuid.uuid4()},
        opened | {"mode": "direct"},
        opened | {"action": None},
        opened | {"action": Jsonb([])},
        opened | {"action": Jsonb({"kind": "x" * 1_001})},
        {"role": "user", "outcome": None, "mode": "direct"},
    ):
        assert messages.rejects(errors.CheckViolation, bad), bad
    assert not analyses.rejects(Exception, {"model_id": "x", "automatic": False})
    assert analyses.rejects(errors.CheckViolation, {"model_id": "x"})


def test_a_confidential_discussion_stays_so(two_orgs, migrated_db, pg_app):
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, user=alice, org=acme)
    row = org_row("conversations", acme, alice, agent_name="forge")
    insert(pg_app, "conversations", row)
    change = "UPDATE conversations SET confidential = %s WHERE id = %s"
    for value in (False, True, True):
        pg_app.execute(change, (value, row["id"]))
    with pytest.raises(errors.CheckViolation), pg_app.transaction():
        pg_app.execute(change, (False, row["id"]))
    pg_app.rollback()


def test_0035_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """The discussions with « Forge » go, the other conversations stay."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, user=alice, org=acme)
    forge = org_row("conversations", acme, alice, agent_name="forge", confidential=True)
    rag = org_row("conversations", acme, alice, agent_name="rag")
    insert(pg_app, "conversations", forge)
    insert(pg_app, "conversations", rag)
    pg_app.commit()
    try:
        alembic_command.downgrade(migrated_db, "0034")
        assert "confidential" not in table_columns(pg_owner, "public", "conversations")
        assert "mode" not in table_columns(pg_owner, "public", "conversation_messages")
        pg_owner.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=alice, org=acme)
    left = {row[0] for row in pg_app.execute("SELECT id FROM conversations").fetchall()}
    assert rag["id"] in left and forge["id"] not in left


# --- Spec 029: migration 0036 (reading one's calendar) -------------------------------------------


def test_calendar_reading_constraints(migrated_db, pg_owner):
    connections = TempTable(pg_owner, "calendar_connections")
    assert not connections.rejects(Exception, {"status": "reconnect_required"})
    assert connections.rejects(errors.CheckViolation, {"status": "active"})
    user = {"user_id": uuid.uuid4()}
    assert connections.rejects(errors.UniqueViolation, user, user)

    organizations = TempTable(pg_owner, "organizations")
    assert not organizations.rejects(Exception, {"calendar_access": "confidential"})
    assert organizations.rejects(errors.CheckViolation, {"calendar_access": "on"})

    runs = TempTable(pg_owner, "workflow_runs")
    row = base_row("workflow_runs")
    del row["id"]
    calendar = row | {"source": "calendar", "knowledge_base_ids": []}
    for good in (calendar, calendar | {"emails_found": 3, "emails_kept": 2}):
        assert not runs.rejects(Exception, good), good
    for bad in (
        calendar | {"source": "agenda"},
        calendar | {"knowledge_base_ids": row["knowledge_base_ids"]},
        calendar | {"emails_found": 1, "emails_kept": 2},
        row | {"emails_found": 1},
    ):
        assert runs.rejects(errors.CheckViolation, bad), bad


def test_0036_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """Off by default. The runs on a calendar and the requests for it go; the rest stays, and the
    support sheet comes back as it was."""
    acme, alice = two_orgs.acme, two_orgs.alice

    def sheet():
        found = pg_owner.execute(
            "SELECT pg_get_functiondef(p.oid), r.rolname FROM pg_proc p"
            " JOIN pg_roles r ON r.oid = p.proowner WHERE proname = 'app_read_support_sheet'"
        ).fetchone()
        pg_owner.rollback()
        return found

    newest = sheet()
    assert "o.calendar_access" in newest[0] and newest[1] == "forge_support"
    set_context(pg_app, user=alice, org=acme)
    run = org_row(
        "workflow_runs",
        acme,
        alice,
        workflow_id=two_orgs.acme_workflow,
        source="calendar",
        knowledge_base_ids=[],
        emails_found=4,
    )
    insert(pg_app, "workflow_runs", run)
    insert(pg_app, "calendar_connections", personal_row("calendar_connections", alice))
    for purpose in ("mail", "calendar"):
        request = personal_row("drive_authorization_requests", alice, purpose=purpose)
        insert(pg_app, "drive_authorization_requests", request)
    pg_app.execute("UPDATE organizations SET calendar_access = 'standard'")
    pg_app.commit()
    try:
        alembic_command.downgrade(migrated_db, "0035")
        before = sheet()
        assert "calendar_access" not in before[0] and before[1] == "forge_support"
        assert "calendar_access" not in table_columns(pg_owner, "public", "organizations")
        assert "calendar_connections" not in public_tables(pg_owner)
        pg_owner.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    assert sheet() == newest
    set_context(pg_app, user=alice, org=acme)
    assert pg_app.execute("SELECT calendar_access FROM organizations").fetchall() == [("off",)]
    assert pg_app.execute("SELECT id FROM workflow_runs").fetchall() == [(two_orgs.acme_run,)]
    left = pg_app.execute("SELECT purpose FROM drive_authorization_requests").fetchall()
    assert ("mail",) in left and ("calendar",) not in left
    pg_app.rollback()


# --- Spec 044: migration 0037 (the services of a Mission) ----------------------------------------


def test_mission_services_constraints(migrated_db, pg_owner):
    missions, exports = TempTable(pg_owner, "missions"), TempTable(pg_owner, "result_exports")
    assert not missions.rejects(Exception, {"outside": Jsonb({"items": []})})
    for bad in (Jsonb([]), Jsonb({"items": "x" * 20_000_000})):
        assert missions.rejects(errors.CheckViolation, {"outside": bad})
    of_mission = {"run_id": None, "mission_id": uuid.uuid4()}
    assert not exports.rejects(Exception, of_mission)
    for bad in ({"run_id": None}, {"mission_id": uuid.uuid4()}):  # neither, both
        assert exports.rejects(errors.CheckViolation, bad), bad


def test_0037_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """What a Mission sent goes with it, and with the migration; the workflows' stay. One never
    names a Mission of another organization."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, user=alice, org=acme)
    mission = pg_app.execute("SELECT id FROM missions").fetchone()[0]
    before = {row[0] for row in pg_app.execute("SELECT id FROM result_exports").fetchall()}
    sent = org_row("result_exports", acme, alice, run_id=None, mission_id=mission)
    insert(pg_app, "result_exports", sent)
    pg_app.commit()
    set_context(pg_app, user=two_orgs.gina, org=two_orgs.globex)
    with pytest.raises(errors.ForeignKeyViolation), pg_app.transaction():
        stolen = org_row(
            "result_exports", two_orgs.globex, two_orgs.gina, run_id=None, mission_id=mission
        )
        insert(pg_app, "result_exports", stolen)
    pg_app.rollback()
    try:
        alembic_command.downgrade(migrated_db, "0036")
        assert "outside" not in table_columns(pg_owner, "public", "missions")
        assert "mission_id" not in table_columns(pg_owner, "public", "result_exports")
        pg_owner.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=alice, org=acme)
    left = {row[0] for row in pg_app.execute("SELECT id FROM result_exports").fetchall()}
    assert before and left == before
    pg_app.rollback()


# --- Spec 041: migration 0038 (sending emails) ---------------------------------------------------


def test_mail_sending_constraints(migrated_db, pg_owner):
    """The content exists only while it may still leave; a reason, only when stopped; the limits
    of an organization never exceed those of Forge."""
    batches = TempTable(pg_owner, "email_batches")
    over = {"content": None, "ended_at": NOW}
    sending = {"status": "sending", "confirmed_at": NOW}
    good = (
        {},
        sending | {"current": 2, "claimed_at": NOW, "states": ["sent", "sending"]},
        over | {"status": "expired"},
        over | {"status": "finished", "confirmed_at": NOW},
        over | {"status": "stopped", "confirmed_at": NOW, "reason": "uncertain"},
    )
    for row in good:
        assert not batches.rejects(Exception, row), row
    for row in (
        {"content": None},
        {"status": "expired", "ended_at": NOW},  # its content is still there
        {"status": "finished", "confirmed_at": NOW, "ended_at": NOW},
        over | {"status": "stopped", "confirmed_at": NOW},
        over | {"status": "stopped", "confirmed_at": NOW, "reason": "tired"},
        {"reason": "person"},
        {"status": "sending"},
        {"current": 1, "claimed_at": NOW},
        sending | {"current": 3, "claimed_at": NOW},
        sending | {"current": 1},
        {"states": []},
        {"states": ["ready"] * 31},
        {"states": ["read"]},
        {"content": b"x" * 1_000_001},
    ):
        assert batches.rejects(errors.CheckViolation, row), row

    organizations = TempTable(pg_owner, "organizations")
    for row in (
        {"mail_sending": "any"},
        {"mail_sending": "domain", "mail_sending_domain": "acme.fr"},
        {"mail_batch_limit": 1, "mail_person_limit": 1, "mail_organization_limit": 1},
    ):
        assert not organizations.rejects(Exception, row), row
    for row in (
        {"mail_sending": "on"},
        {"mail_sending": "domain"},
        {"mail_sending_domain": "acme.fr/x"},
        {"mail_batch_limit": 31},
        {"mail_person_limit": 51},
        {"mail_organization_limit": 201},
        {"mail_batch_limit": 0},
    ):
        assert organizations.rejects(errors.CheckViolation, row), row
    organizations.insert()
    setting = "SELECT mail_sending, mail_batch_limit, mail_person_limit, mail_organization_limit"
    found = pg_owner.execute(f"{setting} FROM tmp_organizations").fetchall()
    assert found == [("off", 30, 50, 200)]


def test_0038_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    acme, alice = two_orgs.acme, two_orgs.alice

    def sheet():
        found = pg_owner.execute(
            "SELECT pg_get_functiondef(p.oid), r.rolname FROM pg_proc p"
            " JOIN pg_roles r ON r.oid = p.proowner WHERE proname = 'app_read_support_sheet'"
        ).fetchone()
        pg_owner.rollback()
        return found

    newest = sheet()
    assert "o.mail_sending" in newest[0] and newest[1] == "forge_support"
    set_context(pg_app, user=alice, org=acme)
    for purpose in ("calendar", "send"):
        request = personal_row("drive_authorization_requests", alice, purpose=purpose)
        insert(pg_app, "drive_authorization_requests", request)
    pg_app.commit()
    try:
        alembic_command.downgrade(migrated_db, "0037")
        before = sheet()
        assert "mail_sending" not in before[0] and before[1] == "forge_support"
        assert not {
            name
            for name in table_columns(pg_owner, "public", "organizations")
            if name.startswith(("mail_sending", "mail_batch", "mail_person", "mail_organization"))
        }
        assert not TABLES_ADDED_BY_0038 & set(public_tables(pg_owner))
        assert (
            pg_owner.execute(
                "SELECT 1 FROM pg_proc WHERE proname = 'app_expire_email_batch'"
            ).fetchone()
            is None
        )
        pg_owner.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    assert sheet() == newest
    set_context(pg_app, user=alice, org=acme)
    left = pg_app.execute("SELECT purpose FROM drive_authorization_requests").fetchall()
    assert ("calendar",) in left and ("send",) not in left
    pg_app.rollback()


# --- Spec 043: migration 0039 (the copilot acts on the page) -------------------------------------


def test_0039_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """Off for the organizations and the links of before; what was done on a page is never lost by
    going back."""
    acme, alice = two_orgs.acme, two_orgs.alice
    alembic_command.downgrade(migrated_db, "0038")
    try:
        assert "copilot_acts" not in table_columns(pg_owner, "public", "organizations")
        assert "may_act" not in table_columns(pg_owner, "public", "copilot_links")
        assert not TABLES_ADDED_BY_0039 & set(public_tables(pg_owner))
        pg_owner.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=alice, org=acme)
    assert pg_app.execute("SELECT copilot_acts FROM organizations").fetchall() == [(False,)]
    pg_app.rollback()
    [rule] = pg_owner.execute(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
        " WHERE conname = 'ck_conversation_messages_outcome'"
    ).fetchone()
    assert "'acted'" in rule
    sites = TempTable(pg_owner, "copilot_action_sites")
    assert not sites.rejects(Exception, {"site": "127.0.0.1:8080"})
    for wrong in ("", "Acme.fr", "acme.fr/x", "a" * 254):
        assert sites.rejects(errors.CheckViolation, {"site": wrong}), wrong


# --- Spec 045: migration 0040 (emails that leave by a rule) --------------------------------------


def test_email_rule_constraints(migrated_db, pg_owner):
    """FR-2, FR-11: thirty emails, seven days and ninety days, whatever the application says; a
    reason, of its own list, only once the rule is over."""
    rules = TempTable(pg_owner, "email_rules")
    suspended = {"status": "suspended", "ended_at": NOW}
    ended = {"status": "ended", "ended_at": NOW}
    for row in (
        {},
        {"per_sending": 1, "per_day": 1, "every_days": 30, "last_counts": [1]},
        suspended | {"reason": "numbers"},
        ended | {"reason": "date"},
        ended | {"reason": "authorization"},
    ):
        assert not rules.rejects(Exception, row), row
    for row in (
        {"per_sending": 31},
        {"per_sending": 0},
        {"per_day": 31},
        {"every_days": 6},
        {"ends_at": NOW + timedelta(days=90, seconds=1)},
        {"ends_at": NOW},
        {"last_counts": []},
        {"last_counts": [1, 2, 3, 4]},
        {"last_counts": [0]},
        {"sent_total": -1},
        {"status": "draft"},
        {"reason": "person"},
        {"ended_at": NOW},
        suspended,
        suspended | {"reason": "person"},
        ended | {"reason": "numbers"},
        {"status": "ended", "reason": "person"},
    ):
        assert rules.rejects(errors.CheckViolation, row), row


def test_0040_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """Off for the organizations of before. Two batches for one Mission, one of each kind and no
    more; going back takes those of the rules away and leaves the ordinary ones."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, user=alice, org=acme)
    [mission] = pg_app.execute("SELECT id FROM missions").fetchone()
    by_rule = {"mission_id": mission, "rule_id": uuid.uuid4()}
    insert(pg_app, "email_batches", org_row("email_batches", acme, alice, **by_rule))
    for again in (by_rule, {"mission_id": mission}):
        with pytest.raises(errors.UniqueViolation), pg_app.transaction():
            insert(pg_app, "email_batches", org_row("email_batches", acme, alice, **again))
    pg_app.commit()
    alembic_command.downgrade(migrated_db, "0039")
    try:
        assert "mail_rules" not in table_columns(pg_owner, "public", "organizations")
        assert not {"rule_id", "recipient"} & set(
            table_columns(pg_owner, "public", "email_sendings")
        )
        assert not TABLES_ADDED_BY_0040 & set(public_tables(pg_owner))
        [expiry] = pg_owner.execute(
            "SELECT pg_get_functiondef(oid) FROM pg_proc WHERE proname = 'app_expire_email_batch'"
        ).fetchone()
        assert "recipient" not in expiry
        pg_owner.rollback()
        set_context(pg_app, user=alice, org=acme)
        assert pg_app.execute("SELECT count(*) FROM email_batches").fetchone() == (1,)
        pg_app.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=alice, org=acme)
    assert pg_app.execute("SELECT mail_rules FROM organizations").fetchall() == [(False,)]
    pg_app.rollback()


def test_0041_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """The documents of before are indexed ones, without an end; going back takes the files read at
    once away, and them only."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, user=alice, org=acme)
    [end] = pg_app.execute("SELECT now() + interval '1 day'").fetchone()
    attached = {
        "knowledge_base_id": None,
        "conversation_id": two_orgs.acme_conversation,
        "attachment_level": "standard",
    }
    now = org_row("documents", acme, alice, **attached, reading="immediate", expires_at=end)
    kept = org_row("documents", acme, alice, **attached, name_key="kept", sha256="e" * 64)
    for row in (now, kept):
        insert(pg_app, "documents", row)
    pg_app.commit()
    alembic_command.downgrade(migrated_db, "0040")
    try:
        assert not {"reading", "expires_at"} & set(table_columns(pg_owner, "public", "documents"))
        assert function_source(pg_owner, "app_expire_attachments") is None
        pg_owner.rollback()
        set_context(pg_app, user=alice, org=acme)
        found = pg_app.execute("SELECT id FROM documents WHERE conversation_id IS NOT NULL")
        assert found.fetchall() == [(kept["id"],)]
        pg_app.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=alice, org=acme)
    assert pg_app.execute("SELECT DISTINCT reading, expires_at FROM documents").fetchall() == [
        ("indexed", None)
    ]
    pg_app.rollback()


def test_0043_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """Going back takes the unfinished assistants away, and no agent."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, user=alice, org=acme)
    before = pg_app.execute("SELECT id FROM configured_agents ORDER BY id").fetchall()
    pg_app.rollback()
    alembic_command.downgrade(migrated_db, "0042")
    try:
        assert not TABLES_ADDED_BY_0043 & set(public_tables(pg_owner))
        assert function_source(pg_owner, "app_expire_agent_guides") is None
        pg_owner.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=alice, org=acme)
    assert pg_app.execute("SELECT id FROM configured_agents ORDER BY id").fetchall() == before
    pg_app.rollback()


def test_0044_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """Going back takes the favorites away, and no agent."""
    set_context(pg_app, user=two_orgs.alice, org=two_orgs.acme)
    before = pg_app.execute("SELECT id FROM configured_agents ORDER BY id").fetchall()
    pg_app.rollback()
    alembic_command.downgrade(migrated_db, "0043")
    try:
        assert not TABLES_ADDED_BY_0044 & set(public_tables(pg_owner))
        pg_owner.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=two_orgs.alice, org=two_orgs.acme)
    assert pg_app.execute("SELECT id FROM configured_agents ORDER BY id").fetchall() == before
    pg_app.rollback()


def test_0045_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """Going back takes the setting and the origins away, and no document; an origin is an object,
    never on a Drive document (spec 051)."""
    set_context(pg_app, user=two_orgs.alice, org=two_orgs.acme)
    assert pg_app.execute("SELECT public_data FROM organizations").fetchall() == [(True,)]
    pg_app.execute("UPDATE organizations SET public_data = false")
    before = pg_app.execute("SELECT id FROM documents ORDER BY id").fetchall()
    pg_app.rollback()
    rule = pg_owner.execute(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'ck_documents_origin'"
    ).fetchone()
    assert "drive_item_id IS NULL" in rule[0] and "'object'" in rule[0]
    pg_owner.rollback()
    alembic_command.downgrade(migrated_db, "0044")
    try:
        columns = pg_owner.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE column_name IN ('public_data', 'origin') AND table_schema = 'public'"
        ).fetchall()
        assert columns == []
        pg_owner.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=two_orgs.alice, org=two_orgs.acme)
    assert pg_app.execute("SELECT id FROM documents ORDER BY id").fetchall() == before
    pg_app.rollback()


# --- Spec 052: migration 0046 (databases of the organization) ------------------------------------


def test_data_source_constraints(migrated_db, pg_owner):
    """Closed lists, a password that is there, and at least one column for an opened table."""
    sources = TempTable(pg_owner, "data_sources")
    assert not sources.rejects(Exception, {"kind": "supabase", "audience": "members"})
    for row in (
        {"kind": "mysql"},
        {"level": "public"},
        {"audience": "guests"},
        {"port": 0},
        {"port": 65536},
        {"password_ciphertext": b""},
    ):
        assert sources.rejects(errors.CheckViolation, row), row
    assert sources.rejects(errors.NotNullViolation, {"password_ciphertext": None})
    opened = TempTable(pg_owner, "data_source_tables")
    one = {"name": "n", "kind": "number"}
    assert not opened.rejects(Exception, {"columns": Jsonb([one] * 40)})
    for columns in ([], [one] * 41, one):
        assert opened.rejects(errors.CheckViolation, {"columns": Jsonb(columns)}), columns


def test_0046_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """Going back takes the databases away, and no entry of the journal about them."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, user=alice, org=acme)
    audit = org_row("audit_events", acme, alice, target_type="data_source", target_id="d")
    insert(pg_app, "audit_events", audit)
    pg_app.commit()
    alembic_command.downgrade(migrated_db, "0045")
    try:
        assert not TABLES_ADDED_BY_0046 & set(public_tables(pg_owner))
        pg_owner.rollback()
        set_context(pg_app, user=alice, org=acme)
        with pytest.raises(errors.CheckViolation, match="ck_audit_events_target_type"):
            insert(pg_app, "audit_events", audit)
        pg_app.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=alice, org=acme)
    assert pg_app.execute("SELECT count(*) FROM data_sources").fetchone() == (0,)
    kept = "SELECT count(*) FROM audit_events WHERE target_type = 'data_source'"
    assert pg_app.execute(kept).fetchone() == (1,)
    pg_app.rollback()


def test_0048_downgrade_and_upgrade(two_orgs, migrated_db, pg_owner, pg_app):
    """Going back keeps the servers, without what is said of their tests."""
    now = datetime.now(UTC)
    server = {"id": uuid.uuid4(), "organization_id": two_orgs.acme, "name": "Tools"}
    server |= {"url": "https://tools.example.com/mcp", "host": "tools.example.com"}
    server |= {"level": "standard", "created_at": now, "updated_at": now}
    set_context(pg_app, user=two_orgs.alice, org=two_orgs.acme)
    insert(pg_app, "tool_servers", server)
    pg_app.commit()
    set_context(pg_app, user=two_orgs.alice, org=two_orgs.acme)
    servers = "SELECT id, name, url, host, level FROM tool_servers"
    before = pg_app.execute(servers).fetchall()
    pg_app.rollback()
    alembic_command.downgrade(migrated_db, "0047")
    try:
        assert not TABLES_ADDED_BY_0048 & set(public_tables(pg_owner))
        assert "test_outcome" not in table_columns(pg_owner, "public", "tool_servers")
        pg_owner.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=two_orgs.alice, org=two_orgs.acme)
    assert pg_app.execute(servers).fetchall() == before
    kept = pg_app.execute("SELECT disabled, test_outcome FROM tool_servers").fetchall()
    assert set(kept) == {(False, None)}
    pg_app.rollback()


def test_a_person_who_leaves_loses_the_databases_chosen_for_them(two_orgs, pg_owner, pg_app):
    carole = insert_user(pg_app, "Carole")
    set_context(pg_app, user=two_orgs.alice, org=two_orgs.acme)
    insert(pg_app, "memberships", org_row("memberships", two_orgs.acme, carole, role="member"))
    pg_app.execute(
        "INSERT INTO data_source_people (organization_id, source_id, user_id) "
        "SELECT organization_id, id, %s FROM data_sources",
        (carole,),
    )
    chosen = "SELECT user_id FROM data_source_people ORDER BY user_id = %s"
    assert pg_app.execute(chosen, (carole,)).fetchall() == [(two_orgs.alice,), (carole,)]
    pg_app.execute("DELETE FROM memberships WHERE user_id = %s", (carole,))
    assert pg_app.execute(chosen, (carole,)).fetchall() == [(two_orgs.alice,)]
    pg_app.rollback()
