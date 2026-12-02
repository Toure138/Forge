"""Alembic migrations against `forge_test`: tables, constraints, indexes, downgrade.

Constraints are checked by behaviour, on TEMP copies of the tables (`LIKE … INCLUDING ALL`
copies CHECK, NOT NULL, unique and partial indexes, but neither foreign keys nor RLS), so these
tests keep working once the organization tables are under FORCE ROW LEVEL SECURITY.
"""

import uuid
from datetime import UTC, datetime, timedelta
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

from app.db.tables import metadata
from tests.conftest import database_url_from_env
from tests.db.conftest import (
    document_row,
    insert,
    insert_user,
    org_row,
    organization_rules,
    set_context,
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
}
NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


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
    """`app/db/tables.py` (used by the code) and the migrations (the real schema) agree."""
    engine = create_engine(
        database_url_from_env("TEST_DATABASE_OWNER_URL"), poolclass=pool.NullPool
    )
    try:
        with engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), metadata)
    finally:
        engine.dispose()
    assert diff == []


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
