"""The connections of the people to the tool servers, in the database (spec 056, AC-4, AC-11)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from alembic import command as alembic_command
from psycopg import errors

from tests.db.conftest import TwoOrgs, insert, insert_user, org_row, set_context
from tests.db.test_migrations import TABLES_ADDED_BY_0049, public_tables, table_columns

NOW = datetime(2027, 1, 2, tzinfo=UTC)
OWNED = ("tool_server_connections", "tool_server_authorizations")


def rows_of(org: uuid.UUID, user: uuid.UUID, server: uuid.UUID) -> dict[str, dict[str, Any]]:
    mine = {"organization_id": org, "server_id": server, "user_id": user}
    return {
        "tool_server_connections": mine
        | {"connection_id": uuid.uuid4(), "tokens_ciphertext": b"sealed", "status": "connected"}
        | {"granted_at": NOW, "updated_at": NOW},
        "tool_server_authorizations": mine
        | {"token_hash": uuid.uuid4().bytes, "session_token_hash": b"session"}
        | {"state": "state", "code_verifier": "verifier"}
        | {"created_at": NOW, "expires_at": NOW + timedelta(minutes=10)},
    }


def server_of(org: uuid.UUID, **values: Any) -> dict[str, Any]:
    address = {"url": "https://tools.example.com/mcp", "host": "tools.example.com"}
    row = {"id": uuid.uuid4(), "organization_id": org, "name": "Tools", "level": "standard"}
    return row | address | {"created_at": NOW, "updated_at": NOW, "sign_in": "person"} | values


def login_of(org: uuid.UUID, server: uuid.UUID, **values: Any) -> dict[str, Any]:
    login = "https://login.example.com"
    return {
        "organization_id": org,
        "server_id": server,
        "issuer": login,
        "resource": "https://tools.example.com/mcp",
        "authorization_url": f"{login}/authorize",
        "token_url": f"{login}/token",
        "scopes": "read",
        "says_issuer": True,
        "client_id": "client",
        "auth_method": "none",
        "created_at": NOW,
    } | values


@pytest.fixture
def server(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> uuid.UUID:
    """Of Acme, with the connection of Alice, in a transaction that is rolled back."""
    set_context(pg_app, user=two_orgs.alice, org=two_orgs.acme)
    row = server_of(two_orgs.acme)
    insert(pg_app, "tool_servers", row)
    insert(pg_app, "tool_server_logins", login_of(two_orgs.acme, row["id"]))
    for table, mine in rows_of(two_orgs.acme, two_orgs.alice, row["id"]).items():
        insert(pg_app, table, mine)
    found: uuid.UUID = row["id"]
    return found


def count(connection: psycopg.Connection, table: str) -> int:
    row = connection.execute(f"SELECT count(*) FROM {table}").fetchone()  # type: ignore[arg-type]
    assert row is not None
    found: int = row[0]
    return found


def test_a_connection_is_seen_by_its_person_in_its_organization_only(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, server: uuid.UUID
) -> None:
    acme, alice = two_orgs.acme, two_orgs.alice
    assert [count(pg_app, table) for table in OWNED] == [1, 1]
    carole = insert_user(pg_app, "Carole")
    insert(pg_app, "memberships", org_row("memberships", acme, carole, role="admin"))
    for user, org in ((carole, acme), (alice, two_orgs.globex), (two_orgs.gina, two_orgs.globex)):
        set_context(pg_app, user=user, org=org)
        for table in OWNED:
            assert count(pg_app, table) == 0
            assert pg_app.execute(f"DELETE FROM {table}").rowcount == 0  # type: ignore[arg-type]
        assert pg_app.execute("UPDATE tool_server_connections SET status = status").rowcount == 0
    set_context(pg_app, user=carole, org=acme)
    assert count(pg_app, "tool_server_logins") == 1
    for table, row in rows_of(acme, alice, server).items():  # in the name of another
        with pytest.raises(errors.InsufficientPrivilege), pg_app.transaction():
            insert(pg_app, table, row)
    set_context(pg_app, user=two_orgs.gina, org=two_orgs.globex)
    assert count(pg_app, "tool_server_logins") == 0
    with pytest.raises(errors.InsufficientPrivilege), pg_app.transaction():
        insert(pg_app, "tool_server_logins", login_of(acme, server))
    pg_app.rollback()


@pytest.mark.parametrize("column", ["user_id", "organization_id", "server_id"])
def test_nobody_changes_whose_it_is(
    pg_app: psycopg.Connection, server: uuid.UUID, column: str
) -> None:
    with pytest.raises(errors.InsufficientPrivilege):
        pg_app.execute(f"UPDATE tool_server_connections SET {column} = {column}")  # type: ignore[arg-type]
    pg_app.rollback()


def test_a_login_is_never_rewritten(pg_app: psycopg.Connection, server: uuid.UUID) -> None:
    for statement in (
        "UPDATE tool_server_logins SET token_url = 'https://evil.example.com'",
        "DELETE FROM tool_server_logins",
        "UPDATE tool_servers SET sign_in = 'shared'",
    ):
        with pytest.raises(errors.InsufficientPrivilege), pg_app.transaction():
            pg_app.execute(statement)  # type: ignore[arg-type]
    pg_app.rollback()


def test_it_goes_with_the_person_and_with_the_server(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, server: uuid.UUID
) -> None:
    acme = two_orgs.acme
    carole = insert_user(pg_app, "Carole")
    insert(pg_app, "memberships", org_row("memberships", acme, carole, role="member"))
    set_context(pg_app, user=carole, org=acme)
    for table, row in rows_of(acme, carole, server).items():
        insert(pg_app, table, row)
    pg_app.execute("DELETE FROM memberships WHERE user_id = %s", (carole,))
    assert [count(pg_app, table) for table in OWNED] == [0, 0]
    set_context(pg_app, user=two_orgs.alice, org=acme)
    assert [count(pg_app, table) for table in OWNED] == [1, 1]
    pg_app.execute("DELETE FROM tool_servers")
    assert [count(pg_app, table) for table in (*OWNED, "tool_server_logins")] == [0, 0, 0]
    pg_app.rollback()


def test_only_whole_rows(two_orgs: TwoOrgs, pg_app: psycopg.Connection, server: uuid.UUID) -> None:
    acme = two_orgs.acme
    for row in (
        server_of(acme, secret_ciphertext=b"sealed"),  # both ways
        server_of(acme, sign_in="other"),
    ):
        with pytest.raises(errors.CheckViolation), pg_app.transaction():
            insert(pg_app, "tool_servers", row)
    other = server_of(acme)
    insert(pg_app, "tool_servers", other)
    for values in (
        {"auth_method": "client_secret_post"},
        {"client_secret_ciphertext": b"sealed"},
        {"auth_method": "private_key_jwt", "client_secret_ciphertext": b"sealed"},
    ):
        with pytest.raises(errors.CheckViolation), pg_app.transaction():
            insert(pg_app, "tool_server_logins", login_of(acme, other["id"], **values))
    with pytest.raises(errors.CheckViolation), pg_app.transaction():
        pg_app.execute("UPDATE tool_server_connections SET status = 'other'")
    pg_app.rollback()


def test_0049_downgrade_and_upgrade(
    two_orgs: TwoOrgs, migrated_db: Any, pg_owner: psycopg.Connection, pg_app: psycopg.Connection
) -> None:
    """Going back takes the servers that need the account of each person, and no other."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, user=alice, org=acme)
    shared = server_of(acme, sign_in="shared", secret_ciphertext=b"sealed")
    insert(pg_app, "tool_servers", shared)
    insert(pg_app, "tool_servers", server_of(acme))
    pg_app.commit()
    alembic_command.downgrade(migrated_db, "0048")
    try:
        assert not TABLES_ADDED_BY_0049 & set(public_tables(pg_owner))
        assert "sign_in" not in table_columns(pg_owner, "public", "tool_servers")
        pg_owner.rollback()
    finally:
        alembic_command.upgrade(migrated_db, "head")
    set_context(pg_app, user=alice, org=acme)
    left = pg_app.execute("SELECT id, sign_in, secret_ciphertext FROM tool_servers").fetchall()
    assert left == [(shared["id"], "shared", b"sealed")]
    pg_app.rollback()
