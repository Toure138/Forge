"""The regular tasks (spec 063, migration 0052): what the database itself refuses, and who takes the
one that is due (AC-4, AC-8)."""

import uuid
from datetime import timedelta

import psycopg
import pytest
from psycopg import errors
from psycopg.types.json import Jsonb

from tests.conftest import connect_test_database
from tests.db.conftest import NOW, TwoOrgs, insert, insert_user, org_row, set_context

CLAIM = "SELECT * FROM app_claim_regular_task(%s)"
DUE = NOW + timedelta(days=30)


def due(orgs: TwoOrgs, **values: object) -> dict[str, object]:
    return org_row("regular_tasks", orgs.acme, orgs.alice, **values)


@pytest.fixture
def alice(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> psycopg.Connection:
    """Nothing else is due, in either organization."""
    for org, user in ((two_orgs.globex, two_orgs.gina), (two_orgs.acme, two_orgs.alice)):
        set_context(pg_app, org=org, user=user)
        pg_app.execute("DELETE FROM regular_tasks")
    return pg_app


def test_what_makes_no_sense_is_refused(two_orgs: TwoOrgs, alice: psycopg.Connection) -> None:
    one = due(two_orgs)
    insert(alice, "regular_tasks", one)
    with pytest.raises(errors.UniqueViolation), alice.transaction():  # one Mission, one task
        insert(alice, "regular_tasks", due(two_orgs, first_mission_id=one["first_mission_id"]))
    for wrong in (
        {"cadence": "hourly"},
        {"weekday": None},
        {"weekday": 7},
        {"month_day": 3},
        {"at_minute": 1440},
        {"status": "paused"},
        {"reason": "person"},
        {"status": "paused", "reason": "because"},
        {"terms": "short"},
        {"max_cost_micros": -1},
        {"plan": Jsonb([])},
        {"request": ""},
        {"request": "a" * 8_001},
    ):
        with pytest.raises(errors.CheckViolation), alice.transaction():
            insert(alice, "regular_tasks", due(two_orgs, **wrong))
    alice.rollback()


def test_the_one_that_is_due_is_taken_once(two_orgs: TwoOrgs, alice: psycopg.Connection) -> None:
    late, later = (due(two_orgs, next_at=DUE - timedelta(hours=hours)) for hours in (2, 1))
    insert(alice, "regular_tasks", late)
    insert(alice, "regular_tasks", later)
    insert(alice, "regular_tasks", due(two_orgs, next_at=DUE + timedelta(seconds=1)))
    paused = due(two_orgs, next_at=NOW, status="paused", reason="person")
    insert(alice, "regular_tasks", paused)
    alice.commit()
    other = connect_test_database("TEST_DATABASE_URL")
    try:
        # Without any context: it tells identifiers, the latest first, each one once.
        taken = [other.execute(CLAIM, (DUE,)).fetchone() for _ in range(3)]
        assert taken[:2] == [(two_orgs.acme, two_orgs.alice, one["id"]) for one in (late, later)]
        assert taken[2] is None
        # A server that stopped there: another one takes it ten minutes later.
        again = other.execute(CLAIM, (DUE + timedelta(minutes=9),)).fetchone()
        assert again is not None and again[2] not in (late["id"], later["id"])
        assert other.execute(CLAIM, (DUE + timedelta(minutes=10),)).fetchone() == taken[0]
        # Nothing else of it is told without the context of its person.
        assert other.execute("SELECT count(*) FROM regular_tasks").fetchone() == (0,)
    finally:
        other.rollback()
        other.close()
        set_context(alice, org=two_orgs.acme, user=two_orgs.alice)
        alice.execute("DELETE FROM regular_tasks")
        alice.commit()


def test_two_servers_do_not_take_the_same_one(two_orgs: TwoOrgs, alice: psycopg.Connection) -> None:
    insert(alice, "regular_tasks", due(two_orgs, next_at=DUE))
    alice.commit()
    one, two = (connect_test_database("TEST_DATABASE_URL") for _ in range(2))
    try:
        assert one.execute(CLAIM, (DUE,)).fetchone() is not None
        assert two.execute(CLAIM, (DUE,)).fetchone() is None  # without waiting for the first
    finally:
        for connection in (one, two):
            connection.rollback()
            connection.close()
        set_context(alice, org=two_orgs.acme, user=two_orgs.alice)
        alice.execute("DELETE FROM regular_tasks")
        alice.commit()


def test_it_goes_with_its_person_and_its_missions_stay(
    two_orgs: TwoOrgs, alice: psycopg.Connection
) -> None:
    carole = insert_user(alice, "Carole")
    set_context(alice, org=two_orgs.acme, user=carole)
    insert(alice, "memberships", org_row("memberships", two_orgs.acme, carole, role="member"))
    talk = org_row("conversations", two_orgs.acme, carole)
    insert(alice, "conversations", talk)
    tasks = [org_row("regular_tasks", two_orgs.acme, carole) for _ in range(2)]
    for task in tasks:
        insert(alice, "regular_tasks", task)
    mission = org_row("missions", two_orgs.acme, carole, conversation_id=talk["id"])
    insert(alice, "missions", mission | {"regular_task_id": tasks[0]["id"]})
    other = org_row("conversations", two_orgs.acme, carole)
    insert(alice, "conversations", other)
    with pytest.raises(errors.ForeignKeyViolation), alice.transaction():
        unknown = org_row("missions", two_orgs.acme, carole, conversation_id=other["id"])
        insert(alice, "missions", unknown | {"regular_task_id": uuid.uuid4()})
    alice.execute("DELETE FROM regular_tasks WHERE id = %s", (tasks[0]["id"],))
    assert alice.execute("SELECT regular_task_id FROM missions").fetchall() == [(None,)]
    alice.execute("DELETE FROM conversations")
    alice.execute("DELETE FROM memberships WHERE user_id = %s", (carole,))
    assert alice.execute("SELECT count(*) FROM regular_tasks").fetchone() == (0,)
    alice.rollback()
