"""An assistant being made in a conversation (spec 049, migration 0043): what the database itself
refuses, whatever the code asks (AC-3, AC-9)."""

import uuid
from datetime import timedelta

import psycopg
import pytest
from psycopg import errors
from psycopg.types.json import Jsonb

from tests.db.conftest import TwoOrgs, insert, org_row, set_context

COUNT = "SELECT count(*) FROM agent_guides"


def mine(orgs: TwoOrgs, **values: object) -> dict[str, object]:
    return org_row("agent_guides", orgs.acme, orgs.alice, **values)


@pytest.fixture
def alice(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> psycopg.Connection:
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    pg_app.execute("DELETE FROM agent_guides")
    return pg_app


def test_one_for_each_person_and_within_its_bounds(
    two_orgs: TwoOrgs, alice: psycopg.Connection
) -> None:
    insert(alice, "agent_guides", mine(two_orgs))
    with pytest.raises(errors.UniqueViolation), alice.transaction():
        insert(alice, "agent_guides", mine(two_orgs))
    alice.execute("DELETE FROM agent_guides")
    for wrong in (
        {"turns": Jsonb({})},
        {"turns": Jsonb([{}] * 9)},
        {"turns": Jsonb(["a" * 60_001])},
        {"draft": Jsonb([])},
        {"agent_id": uuid.uuid4()},  # without what it was made from
    ):
        with pytest.raises(errors.CheckViolation), alice.transaction():
            insert(alice, "agent_guides", mine(two_orgs, **wrong))
    alice.rollback()


def test_past_its_end_nobody_reads_it_and_another_may_start(
    two_orgs: TwoOrgs, alice: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """AC-3: hidden before any sweep, by a statement without a filter; then really gone."""
    [now] = alice.execute("SELECT now()").fetchone() or (None,)
    assert now is not None
    over = {"created_at": now - timedelta(days=31), "expires_at": now - timedelta(days=1)}
    insert(alice, "agent_guides", mine(two_orgs, **over))
    assert alice.execute(COUNT).fetchone() == (0,)
    assert alice.execute("SELECT app_expire_agent_guides()").fetchone() == (1,)
    insert(alice, "agent_guides", mine(two_orgs))
    assert alice.execute(COUNT).fetchone() == (1,)
    alice.commit()
    assert pg_worker.execute("SELECT app_expire_agent_guides()").fetchone() == (0,)
    pg_worker.rollback()
