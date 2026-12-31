"""`app_expire_email_batch` (spec 041, plan P11, ADR-0034): the worker ends the emails that nobody
confirmed or follows any more, across organizations, and nobody reads them on the way."""

from datetime import datetime, timedelta
from typing import Any

import psycopg
import pytest

from tests.db.conftest import NOW, TwoOrgs, insert, insert_user, org_row, set_context

EXPIRE = "SELECT * FROM app_expire_email_batch(%s, %s)"
EXPIRE_RULE = "SELECT * FROM app_expire_email_rule(%s, %s)"
BATCH = "SELECT status, reason, content, states, current, ended_at FROM email_batches"


def batches(conn: psycopg.Connection, org: Any, user: Any) -> list[tuple[Any, ...]]:
    set_context(conn, org=org, user=user)
    found = conn.execute(BATCH).fetchall()
    conn.rollback()
    return found


def end_all(conn: psycopg.Connection, now: datetime) -> list[tuple[Any, ...]]:
    ended = []
    while row := conn.execute(EXPIRE, (now, 0)).fetchone():
        ended.append(row)
        conn.commit()
    conn.commit()
    return ended


def test_a_batch_that_waits_too_long_ends(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """FR-12, FR-21: not before 24 hours for a draft; ten minutes without news for a batch that is
    leaving, whose current email nobody can tell about. The content is gone in both cases."""
    acme, alice, globex, gina = two_orgs.acme, two_orgs.alice, two_orgs.globex, two_orgs.gina
    set_context(pg_app, org=globex, user=gina)
    pg_app.execute(
        "UPDATE email_batches SET status = 'sending', confirmed_at = %s, current = 2,"
        " claimed_at = %s, states = ARRAY['sent', 'sending', 'ready', 'removed']",
        (NOW, NOW),
    )
    pg_app.commit()
    assert end_all(pg_worker, NOW + timedelta(minutes=9)) == []

    later = NOW + timedelta(minutes=10)
    [row] = end_all(pg_worker, later)
    states = ["sent", "uncertain", "not_sent", "removed"]
    assert row[:2] == (globex, gina) and row[3:] == ("stopped", "abandoned", states, 1)
    assert batches(pg_app, globex, gina) == [
        ("stopped", "abandoned", None, states, None, later),
    ]
    [untouched] = batches(pg_app, acme, alice)
    assert untouched[0] == "draft" and untouched[2] is not None

    assert end_all(pg_worker, NOW + timedelta(hours=23, minutes=59)) == []
    day = NOW + timedelta(hours=24)
    [row] = end_all(pg_worker, day)
    assert row[:2] == (acme, alice) and row[3:5] == ("expired", None)
    assert batches(pg_app, acme, alice) == [
        ("expired", None, None, ["not_sent", "not_sent"], None, day)
    ]


def test_the_lines_of_the_count_last_seven_days(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, org=acme, user=alice)
    recent = org_row("email_sendings", acme, alice, sent_at=NOW + timedelta(hours=1))
    insert(pg_app, "email_sendings", recent)
    pg_app.commit()
    end_all(pg_worker, NOW + timedelta(days=7, minutes=1))
    set_context(pg_app, org=acme, user=alice)
    assert pg_app.execute("SELECT id FROM email_sendings").fetchall() == [(recent["id"],)]
    pg_app.rollback()
    set_context(pg_app, org=two_orgs.globex, user=two_orgs.gina)
    assert pg_app.execute("SELECT id FROM email_sendings").fetchall() == []
    pg_app.rollback()


def test_nobody_reads_the_emails_on_the_way(
    two_orgs: TwoOrgs,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
    pg_worker: psycopg.Connection,
) -> None:
    """The function erases a content it cannot read; the worker has the function and no table; the
    API does not have the function."""
    for statement in (
        "SELECT content FROM email_batches",
        "SELECT mission_id FROM email_batches",
        "UPDATE email_batches SET content = NULL RETURNING content",
        "UPDATE email_batches SET version = 1",
        "DELETE FROM email_batches",
        "SELECT digest FROM email_sendings",
        "SELECT user_id FROM email_sendings",
        "SELECT user_id FROM gmail_send_connections",
        "SELECT content FROM email_rule_contents",
        "SELECT workflow_id FROM email_rules",
        "UPDATE email_rules SET ends_at = ends_at",
        "DELETE FROM email_rules",
    ):
        with pg_owner.transaction(force_rollback=True):
            pg_owner.execute("SET LOCAL ROLE forge_expiry")
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
                pg_owner.execute(statement)  # type: ignore[call-overload]
    pg_owner.rollback()
    for table in ("email_batches", "email_sendings", "email_rules"):
        set_context(pg_worker, org=two_orgs.acme, user=two_orgs.alice)
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
            pg_worker.execute(f"SELECT id FROM {table}")  # type: ignore[call-overload]
        pg_worker.rollback()
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
        pg_app.execute(EXPIRE, (NOW, 0))
    pg_app.rollback()
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
        pg_app.execute(EXPIRE_RULE, (NOW, 0))
    pg_app.rollback()


# --- Spec 045 (migration 0040) ---


def test_a_rule_ends_at_its_date(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """AC-7, plan P8: ninety days, not a second less; what it says is erased with it, and what an
    administrator ended is erased too."""
    acme, alice, globex, gina = two_orgs.acme, two_orgs.alice, two_orgs.globex, two_orgs.gina
    bob = insert_user(pg_app, "Bob")
    set_context(pg_app, org=globex, user=bob)
    pg_app.execute(
        "UPDATE email_rules SET status = 'ended', reason = 'administrator', ended_at = %s", (NOW,)
    )
    pg_app.commit()

    def rules(org: Any, user: Any) -> list[tuple[Any, ...]]:
        set_context(pg_app, org=org, user=user)
        found = pg_app.execute(
            "SELECT r.status, r.reason, r.ended_at, c.content IS NOT NULL FROM email_rules r"
            " LEFT JOIN email_rule_contents c ON c.rule_id = r.id"
        ).fetchall()
        pg_app.rollback()
        return found

    def expired(now: datetime) -> list[tuple[Any, ...]]:
        found = pg_worker.execute(EXPIRE_RULE, (now, 0)).fetchall()
        pg_worker.commit()
        return found

    end = NOW + timedelta(days=90)
    assert rules(globex, gina) == [("ended", "administrator", NOW, True)]
    assert expired(end - timedelta(seconds=1)) == []
    assert rules(globex, gina) == [("ended", "administrator", NOW, False)]
    assert rules(acme, alice) == [("active", None, None, True)]
    [row] = expired(end)
    assert row[:2] == (acme, alice)
    assert rules(acme, alice) == [("ended", "date", end, False)]
    assert expired(end) == []


def test_who_was_written_to_is_remembered_thirty_days(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """Q9: a rule may write to somebody every thirty days at most: their trace waits for it."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_app, org=acme, user=alice)
    insert(pg_app, "email_sendings", org_row("email_sendings", acme, alice, recipient=b"r" * 32))
    pg_app.commit()

    def left(after: timedelta) -> int:
        end_all(pg_worker, NOW + after)
        set_context(pg_app, org=acme, user=alice)
        found = pg_app.execute("SELECT recipient FROM email_sendings").fetchall()
        pg_app.rollback()
        return len(found)

    day = timedelta(days=1)
    assert [left(8 * day), left(30 * day), left(30 * day + timedelta(seconds=1))] == [1, 1, 0]
