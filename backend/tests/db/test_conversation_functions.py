"""Expiry and membership-departure functions (spec 014)."""

from datetime import timedelta

import pytest
from psycopg import errors

from tests.db.conftest import NOW, insert, insert_user, org_row, set_context


def test_expiry_counts_only_due_conversations(two_orgs, pg_app, pg_worker):
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    newer = org_row(
        "conversations", two_orgs.acme, two_orgs.alice, last_message_at=NOW + timedelta(seconds=1)
    )
    insert(pg_app, "conversations", newer)
    pg_app.commit()

    for expected in (1, 1, 0):
        assert pg_worker.execute(
            "SELECT app_expire_conversations(%s, %s, 1)", (NOW, NOW)
        ).fetchone() == (
            expected,
        )
        pg_worker.commit()
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert pg_app.execute("SELECT id FROM conversations").fetchall() == [(newer["id"],)]
    assert pg_app.execute("SELECT count(*) FROM checkpoints").fetchone() == (0,)
    pg_app.rollback()
    set_context(pg_app, org=two_orgs.globex, user=two_orgs.gina)
    assert pg_app.execute("SELECT count(*) FROM conversations").fetchone() == (0,)
    pg_app.rollback()


def test_departure_is_limited_to_nonmember_in_active_org(two_orgs, pg_app):
    carole = insert_user(pg_app, "Carole")
    pg_app.commit()
    for org in (two_orgs.acme, two_orgs.globex):
        set_context(pg_app, org=org, user=carole)
        insert(pg_app, "memberships", org_row("memberships", org, carole, role="member"))
        insert(pg_app, "conversations", org_row("conversations", org, carole))
        pg_app.commit()
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert pg_app.execute("SELECT app_delete_member_conversations(%s)", (carole,)).fetchone() == (
        0,
    )
    assert pg_app.execute("DELETE FROM memberships WHERE user_id = %s", (carole,)).rowcount == 1
    assert pg_app.execute("SELECT app_delete_member_conversations(%s)", (carole,)).fetchone() == (
        1,
    )
    pg_app.commit()
    set_context(pg_app, org=two_orgs.acme, user=carole)
    assert pg_app.execute("SELECT count(*) FROM conversations").fetchone() == (0,)
    pg_app.rollback()
    set_context(pg_app, org=two_orgs.globex, user=carole)
    assert pg_app.execute("SELECT count(*) FROM conversations").fetchone() == (1,)
    pg_app.rollback()


def test_expiry_role_cannot_read_titles_or_content(pg_owner):
    for statement in (
        "SELECT title FROM conversations",
        "SELECT title_key FROM conversations",
        "SELECT content FROM conversation_messages",
        "SELECT checkpoint FROM checkpoints",
        "SELECT blob FROM checkpoint_blobs",
        "SELECT request FROM analyses",
    ):
        with pg_owner.transaction(force_rollback=True):
            pg_owner.execute("SET LOCAL ROLE forge_expiry")
            with pytest.raises(errors.InsufficientPrivilege):
                pg_owner.execute(statement)
    pg_owner.rollback()
