"""The four functions of the support access (spec 031, plan P3, ADR-0028): a wrong code answers as
a right one, `forge_support` reaches the columns of the sheet only, of the organizations that
accepted the current person only, and no part of the sheet is read without a line in their log."""

import uuid
from datetime import datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import errors

from tests.db.conftest import (
    NOW,
    TwoOrgs,
    insert,
    insert_support_request,
    insert_user,
    org_row,
    set_context,
    suspend,
)

REQUEST = "SELECT app_request_support(%s, %s, %s, 'omar@forge.test', 'Documents bloqués', 24, %s)"
MINE = "SELECT * FROM app_my_support_requests()"
SHEET = "SELECT outcome, sheet FROM app_read_support_sheet(%s, %s, %s)"
END = "SELECT app_end_support_accesses(%s, %s)"
PARTS = ("organization", "settings", "documents", "drive", "errors", "spending")
UNKNOWN = "Z" * 26
READ_TABLES = (
    "organizations",
    "memberships",
    "knowledge_bases",
    "documents",
    "drive_mounts",
    "person_spending",
    "audit_events",
)


@pytest.fixture
def omar(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> uuid.UUID:
    """The operator: an account, a member of no organization."""
    user = insert_user(pg_app, "Omar")
    pg_app.commit()
    return user


def accepted(org: uuid.UUID, operator: uuid.UUID, by: uuid.UUID, **overrides: Any) -> uuid.UUID:
    row = {
        "status": "open",
        "decided_at": NOW,
        "decided_by": by,
        "expires_at": NOW + timedelta(hours=24),
    }
    return insert_support_request(org, operator, **(row | overrides))


def ask(
    conn: psycopg.Connection, operator: uuid.UUID, code: str, *, at: datetime = NOW
) -> tuple[uuid.UUID, str]:
    set_context(conn, user=operator)
    request = uuid.uuid4()
    code_hash = uuid.uuid5(uuid.NAMESPACE_OID, code).hex * 2
    row = conn.execute(REQUEST, (request, code, code_hash, at)).fetchone()
    conn.commit()
    assert row is not None
    return request, row[0]


def read(
    conn: psycopg.Connection,
    operator: uuid.UUID,
    request: uuid.UUID,
    part: str = "organization",
    *,
    at: datetime = NOW,
) -> tuple[str, Any]:
    set_context(conn, user=operator)
    row = conn.execute(SHEET, (request, part, at)).fetchone()
    conn.commit()
    assert row is not None
    return row[0], row[1]


def code_of(conn: psycopg.Connection, org: uuid.UUID, member: uuid.UUID) -> str:
    set_context(conn, org=org, user=member)
    row = conn.execute("SELECT code FROM support_codes").fetchone()
    conn.commit()
    assert row is not None
    code: str = row[0]
    return code


def told(conn: psycopg.Connection, org: uuid.UUID, member: uuid.UUID) -> list[tuple[Any, ...]]:
    set_context(conn, org=org, user=member)
    rows = conn.execute(
        "SELECT action, actor_user_id, details FROM audit_events"
        " WHERE action LIKE 'support.%' ORDER BY id"
    ).fetchall()
    conn.commit()
    return rows


def test_a_wrong_code_leaves_what_a_right_one_leaves(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, omar: uuid.UUID
) -> None:
    acme, globex, alice, gina = two_orgs.acme, two_orgs.globex, two_orgs.alice, two_orgs.gina
    codes = {"right": code_of(pg_app, acme, alice), "suspended": code_of(pg_app, globex, gina)}
    suspend(pg_app, globex, gina)
    set_context(pg_app, org=acme, user=alice)
    insert(pg_app, "memberships", org_row("memberships", acme, omar))
    pg_app.commit()

    assert ask(pg_app, omar, codes["right"])[1] == "unknown", "a member needs no support access"
    set_context(pg_app, org=acme, user=alice)
    pg_app.execute("DELETE FROM memberships WHERE user_id = %s", (omar,))
    pg_app.commit()

    later = NOW + timedelta(hours=2)
    assert ask(pg_app, omar, codes["right"], at=later)[1] == "already_open", "the same code typed"
    assert ask(pg_app, omar, codes["suspended"], at=later)[1] == "unknown"
    assert ask(pg_app, omar, UNKNOWN, at=later)[1] == "unknown"
    assert ask(pg_app, omar, UNKNOWN, at=later)[1] == "already_open", "a wrong one answers alike"
    assert told(pg_app, acme, alice) == [] == told(pg_app, globex, gina)

    # A week later, the first is over: the code leads to Acme, and nothing shows it.
    week = NOW + timedelta(days=8)
    assert ask(pg_app, omar, codes["right"], at=week)[1] == "sent"
    assert ask(pg_app, omar, "Y" * 26, at=week)[1] == "unknown"
    set_context(pg_app, user=omar)
    rows = pg_app.execute(MINE).fetchall()
    pg_app.commit()
    sent, unknown = (row[1:] for row in rows[:2])
    assert sent == unknown
    assert [row[1:] for row in rows[2:]] == [
        ("Documents bloqués", 24, "ended", at, at + timedelta(days=7), "unanswered")
        for at in (later, later, NOW)
    ]
    assert told(pg_app, acme, alice) == [("support.requested", omar, {"hours": 24})]

    # The new code of Acme does not open a second request there.
    set_context(pg_app, org=acme, user=alice)
    pg_app.execute("UPDATE support_codes SET code = %s", ("X" * 26,))
    pg_app.commit()
    assert ask(pg_app, omar, "X" * 26, at=week)[1] == "unknown"


def test_ten_requests_an_hour_whatever_the_codes(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, omar: uuid.UUID
) -> None:
    code = code_of(pg_app, two_orgs.acme, two_orgs.alice)
    for i in range(10):
        assert ask(pg_app, omar, f"{i}" * 26)[1] == "unknown"
    assert ask(pg_app, omar, code)[1] == "too_many"
    assert ask(pg_app, two_orgs.gina, code)[1] == "sent", "each operator has their own count"
    assert ask(pg_app, omar, code, at=NOW + timedelta(hours=1))[1] == "sent"


def test_only_an_accepted_and_open_request_is_read(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, omar: uuid.UUID
) -> None:
    acme, globex, alice, gina = two_orgs.acme, two_orgs.globex, two_orgs.alice, two_orgs.gina
    opened = accepted(acme, omar, alice)
    pending = insert_support_request(globex, omar)
    refused = insert_support_request(
        globex, omar, status="refused", decided_at=NOW, decided_by=gina
    )
    stopped = accepted(
        globex, omar, gina, status="ended", ended_at=NOW, ended_by=gina, end_reason="stopped"
    )
    for request in (pending, refused, uuid.uuid4()):
        assert read(pg_app, omar, request) == ("missing", None)
    assert read(pg_app, gina, opened) == ("missing", None), "the access of somebody else"
    assert read(pg_app, omar, opened, "conversations") == ("missing", None)
    assert read(pg_app, omar, stopped) == ("ended", None)
    assert read(pg_app, omar, opened, at=NOW + timedelta(hours=24)) == ("ended", None)
    assert told(pg_app, acme, alice) == [] == told(pg_app, globex, gina)

    for part in PARTS:
        outcome, sheet = read(pg_app, omar, opened, part)
        assert outcome == "read" and sheet, part
    assert told(pg_app, acme, alice) == [("support.viewed", omar, {"part": p}) for p in PARTS]
    assert read(pg_app, omar, opened)[1]["name"] == "Acme"

    # A member again, or a suspended organization: the access is over at once.
    set_context(pg_app, org=acme, user=alice)
    insert(pg_app, "memberships", org_row("memberships", acme, omar))
    pg_app.commit()
    assert read(pg_app, omar, opened) == ("ended", None)
    set_context(pg_app, org=acme, user=alice)
    pg_app.execute("DELETE FROM memberships WHERE user_id = %s", (omar,))
    pg_app.commit()
    assert read(pg_app, omar, opened)[0] == "read"
    suspend(pg_app, acme, alice)
    assert read(pg_app, omar, opened) == ("ended", None)


def test_forge_support_reaches_nothing_else(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_owner: psycopg.Connection, omar: uuid.UUID
) -> None:
    """AC-9: under the identity of the functions, without any filter of theirs."""

    def reached(user: uuid.UUID) -> dict[str, set[uuid.UUID]]:
        set_context(pg_owner, user=user)
        pg_owner.execute("SET ROLE forge_support")
        rows = {}
        for table in READ_TABLES:
            column = "id" if table == "organizations" else "organization_id"
            rows[table] = {row[0] for row in pg_owner.execute(f"SELECT {column} FROM {table}")}
        pg_owner.rollback()
        return rows

    insert_support_request(two_orgs.acme, omar)
    insert_support_request(
        two_orgs.globex, omar, status="refused", decided_at=NOW, decided_by=two_orgs.gina
    )
    assert reached(omar) == {table: set() for table in READ_TABLES}, "asked is not accepted"

    accepted(
        two_orgs.acme, omar, two_orgs.alice, status="ended", ended_at=NOW, end_reason="expired"
    )
    assert reached(omar) == {table: set() for table in READ_TABLES}, "over is over"

    accepted(two_orgs.globex, omar, two_orgs.gina)
    assert reached(omar) == {table: {two_orgs.globex} for table in READ_TABLES}
    # Somebody else's access opens nothing: a person sees their own memberships, as everywhere.
    assert reached(two_orgs.alice) == {table: set() for table in READ_TABLES} | {
        "memberships": {two_orgs.acme}
    }

    for forbidden in (
        "SELECT name FROM knowledge_bases",
        "SELECT name FROM documents",
        "SELECT user_id, used_micros FROM person_spending",
        "SELECT actor_user_id FROM audit_events",
        "SELECT folder_name FROM drive_mounts",
        "SELECT 1 FROM users",
        "SELECT 1 FROM conversations",
        "SELECT 1 FROM conversation_messages",
        "SELECT 1 FROM chunks",
        "SELECT 1 FROM configured_agents",
        "SELECT 1 FROM workflows",
        "UPDATE organizations SET name = 'x'",
        "DELETE FROM support_requests",
        "UPDATE support_requests SET expires_at = now()",
    ):
        set_context(pg_owner, user=omar)
        pg_owner.execute("SET ROLE forge_support")
        with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
            pg_owner.execute(forbidden)
        pg_owner.rollback()

    # The log only ever receives lines about the support access.
    set_context(pg_owner, user=omar)
    pg_owner.execute("SET ROLE forge_support")
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        pg_owner.execute(
            "INSERT INTO audit_events (organization_id, occurred_at, actor_user_id, action,"
            " target_type, target_id, outcome, details)"
            " VALUES (%s, now(), %s, 'member.removed', 'organization', '', 'success', '{}')",
            (two_orgs.globex, omar),
        )
    pg_owner.rollback()


def test_what_is_over_is_ended_and_told(
    two_orgs: TwoOrgs,
    pg_app: psycopg.Connection,
    pg_worker: psycopg.Connection,
    pg_owner: psycopg.Connection,
    omar: uuid.UUID,
) -> None:
    acme, globex, alice, gina = two_orgs.acme, two_orgs.globex, two_orgs.alice, two_orgs.gina
    nina = insert_user(pg_app, "Nina")
    pg_app.commit()
    opened = accepted(acme, omar, alice)
    removed = accepted(globex, nina, gina, operator_email="nina@forge.test")
    nowhere = insert_support_request(None, omar)
    # The two rows of `two_orgs`, unanswered, are of omar@forge.test as well.
    operators = ["omar@forge.test", "nina@forge.test"]

    def end(at: datetime, designated: list[str] | None) -> int:
        row = pg_worker.execute(END, (at, designated)).fetchone()
        pg_worker.commit()
        assert row is not None
        return int(row[0])

    def state(request: uuid.UUID) -> Any:
        pg_owner.execute("SET ROLE forge_support")
        row = pg_owner.execute(
            "SELECT status, ended_at, end_reason FROM support_requests WHERE id = %s", (request,)
        ).fetchone()
        pg_owner.rollback()
        return row

    assert end(NOW, operators) == 0
    assert end(NOW, None) == 0
    assert end(NOW, operators[:1]) == 1
    assert state(removed) == ("ended", NOW, "operator_removed")
    day, week = NOW + timedelta(hours=24), NOW + timedelta(days=7)
    assert end(day + timedelta(minutes=3), operators) == 1
    assert state(opened) == ("ended", day, "expired"), "at its time, not at the worker's"
    assert end(week, operators) == 3
    assert state(nowhere) == ("ended", week, "unanswered")
    assert end(week, []) == 0

    def lines(reason: str, operator: uuid.UUID) -> list[tuple[Any, ...]]:
        return [("support.ended", None, {"reason": reason, "user_id": str(operator)})]

    assert told(pg_app, acme, alice) == lines("expired", omar)
    assert told(pg_app, globex, gina) == lines("operator_removed", nina)


def test_a_function_refuses_without_a_person(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    with pytest.raises(errors.RaiseException, match="no current user"):
        pg_app.execute(REQUEST, (uuid.uuid4(), UNKNOWN, "c" * 64, NOW))
    pg_app.rollback()
    assert pg_app.execute(MINE).fetchall() == []
    assert pg_app.execute(SHEET, (uuid.uuid4(), "settings", NOW)).fetchone() == ("missing", None)
    pg_app.rollback()
    with pytest.raises(errors.InsufficientPrivilege):
        pg_app.execute(END, (NOW, []))
    pg_app.rollback()
