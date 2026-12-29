"""The three functions that erase an organization (spec 030, plan P5, ADR-0025): `forge_eraser`
sees the condemned organizations only, reads no content, and the worker alone calls it."""

import uuid
from datetime import datetime, timedelta

import psycopg
import pytest
from psycopg import errors

from tests.db.conftest import NOW, ORG_TABLES, TwoOrgs, insert, org_row, set_context, suspend

ERASE = "SELECT * FROM app_erase_organization(%s, %s)"
FINISH = "SELECT app_finish_erasure(%s, %s)"


def erase_all(conn: psycopg.Connection, now: datetime) -> list[tuple[uuid.UUID, bool]]:
    """Every batch, each in its transaction, until there is nothing left to do."""
    done: list[tuple[uuid.UUID, bool]] = []
    for _ in range(100):
        row = conn.execute(ERASE, (now, [])).fetchone()
        conn.commit()
        if row is None:
            return done
        done.append((row[0], row[1]))
        if row[1]:
            return done
    raise AssertionError("the erasure never ends")


def rows_of(conn: psycopg.Connection, org: uuid.UUID) -> dict[str, int]:
    """What is left of `org`, read by the owner of the tables without its RLS (rolled back)."""
    left = {}
    with conn.transaction(force_rollback=True):
        for table, column in ORG_TABLES.items():
            conn.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
            row = conn.execute(
                f"SELECT count(*) FROM {table} WHERE {column} = %s", (org,)
            ).fetchone()
            left[table] = 0 if row is None else row[0]
    return left


def test_erases_the_condemned_organization_alone(
    two_orgs: TwoOrgs,
    pg_app: psycopg.Connection,
    pg_worker: psycopg.Connection,
    pg_owner: psycopg.Connection,
) -> None:
    due = suspend(pg_app, two_orgs.acme, two_orgs.alice)
    globex = rows_of(pg_owner, two_orgs.globex)
    pg_owner.rollback()

    assert erase_all(pg_worker, due - timedelta(seconds=1)) == []  # not before the date
    batches = erase_all(pg_worker, due)
    assert {org for org, _ in batches} == {two_orgs.acme}
    assert batches[-1] == (two_orgs.acme, True)

    # From the first batch on, nothing brings it back: the API cannot touch that date.
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    with pytest.raises(errors.InsufficientPrivilege):
        pg_app.execute("UPDATE organizations SET deletion_started_at = NULL")
    pg_app.rollback()

    assert pg_worker.execute(FINISH, (two_orgs.acme, due)).fetchone() == (True,)
    pg_worker.commit()
    assert set(rows_of(pg_owner, two_orgs.acme).values()) == {0}
    assert rows_of(pg_owner, two_orgs.globex) == globex


def test_finishing_refuses_while_anything_is_left(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """The foreign keys refuse; the runs detached from their workflow, which none holds, are
    checked by the function. An organization that nobody condemned is never finished."""
    assert pg_worker.execute(FINISH, (two_orgs.globex, NOW)).fetchone() is not None
    pg_worker.rollback()
    due = suspend(pg_app, two_orgs.acme, two_orgs.alice)
    pg_worker.execute(ERASE, (due, []))
    pg_worker.commit()
    with pytest.raises(errors.ForeignKeyViolation):
        pg_worker.execute(FINISH, (two_orgs.acme, due))
    pg_worker.rollback()
    erase_all(pg_worker, due)
    # A row written by a request that was late: the erasure takes it, then can finish.
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    insert(pg_app, "invitations", org_row("invitations", two_orgs.acme, two_orgs.alice))
    pg_app.commit()
    with pytest.raises(errors.ForeignKeyViolation):
        pg_worker.execute(FINISH, (two_orgs.acme, due))
    pg_worker.rollback()
    assert erase_all(pg_worker, due) == [(two_orgs.acme, False), (two_orgs.acme, True)]
    assert pg_worker.execute(FINISH, (two_orgs.acme, due)).fetchone() == (True,)


def test_a_failing_organization_is_passed_over(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    due = suspend(pg_app, two_orgs.acme, two_orgs.alice)
    suspend(pg_app, two_orgs.globex, two_orgs.gina, at=NOW + timedelta(hours=1))
    late = due + timedelta(days=1)
    first = pg_worker.execute(ERASE, (late, [])).fetchone()
    second = pg_worker.execute(ERASE, (late, [two_orgs.acme])).fetchone()
    assert first is not None and second is not None
    assert (first[0], second[0]) == (two_orgs.acme, two_orgs.globex)


def test_the_eraser_sees_condemned_organizations_only(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_owner: psycopg.Connection
) -> None:
    """Even a function written wrong could not touch the others: the policies refuse it."""
    pg_owner.execute("SET ROLE forge_eraser")
    seen = pg_owner.execute("SELECT count(*) FROM organizations").fetchone()
    assert seen == (0,)
    pg_owner.rollback()
    suspend(pg_app, two_orgs.acme, two_orgs.alice)
    pg_owner.execute("SET ROLE forge_eraser")
    assert pg_owner.execute("SELECT id FROM organizations").fetchall() == [(two_orgs.acme,)]
    # Suspended, but its erasure has not begun: none of its rows, and none can be deleted.
    assert pg_owner.execute("SELECT count(organization_id) FROM memberships").fetchone() == (0,)
    assert pg_owner.execute("DELETE FROM memberships").rowcount == 0
    pg_owner.execute("UPDATE organizations SET deletion_started_at = deletion_due_at")
    owners = pg_owner.execute("SELECT DISTINCT organization_id FROM audit_events").fetchall()
    assert owners == [(two_orgs.acme,)]
    for unread in ("audit_events.details", "documents.name", "memberships.role"):
        table, column = unread.split(".")
        with pytest.raises(errors.InsufficientPrivilege), pg_owner.transaction():
            pg_owner.execute(f"SELECT {column} FROM {table}")
    pg_owner.rollback()


def test_only_the_worker_calls_and_nobody_reads_the_trace(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    for query, params in (
        (ERASE, (NOW, [])),
        (FINISH, (two_orgs.acme, NOW)),
        ("SELECT app_purge_erasures(%s)", (NOW,)),
    ):
        with pytest.raises(errors.InsufficientPrivilege):
            pg_app.execute(query, params)
        pg_app.rollback()
    for conn in (pg_app, pg_worker):
        for statement in ("SELECT id FROM erased_organizations", "DELETE FROM organizations"):
            with pytest.raises(errors.InsufficientPrivilege):
                conn.execute(statement)
            conn.rollback()


def test_the_trace_is_four_fields_for_a_year(
    two_orgs: TwoOrgs,
    pg_app: psycopg.Connection,
    pg_worker: psycopg.Connection,
    pg_owner: psycopg.Connection,
) -> None:
    due = suspend(pg_app, two_orgs.acme, two_orgs.alice)
    erase_all(pg_worker, due)
    pg_worker.execute(FINISH, (two_orgs.acme, due))
    pg_worker.commit()

    def traces() -> list[tuple[object, ...]]:
        with pg_owner.transaction(force_rollback=True):
            pg_owner.execute("SET ROLE forge_eraser")
            return pg_owner.execute("SELECT * FROM erased_organizations").fetchall()

    assert traces() == [(two_orgs.acme, two_orgs.alice, NOW, due)]
    assert pg_worker.execute("SELECT app_purge_erasures(%s)", (NOW,)).fetchone() == (0,)
    assert pg_worker.execute("SELECT app_purge_erasures(%s)", (due,)).fetchone() == (1,)
    pg_worker.commit()
    assert traces() == []
