"""The draft, the versions and the trial of a configured agent in the database (spec 015)."""

import uuid
from datetime import timedelta

import psycopg
import pytest
from psycopg import errors

from tests.db.conftest import NOW, TwoOrgs, insert, insert_user, org_row, set_context


def trial_row(two_orgs: TwoOrgs, person: uuid.UUID, agent: uuid.UUID, **fields: object):
    return org_row(
        "conversations",
        two_orgs.acme,
        person,
        agent_name="configured",
        trial_agent_id=agent,
        **fields,
    )


def conversations(conn: psycopg.Connection, org: uuid.UUID, person: uuid.UUID) -> set[uuid.UUID]:
    conn.rollback()
    set_context(conn, org=org, user=person)
    found = {row[0] for row in conn.execute("SELECT id FROM conversations").fetchall()}
    conn.rollback()
    return found


@pytest.mark.parametrize("statement", ["configured_agent_drafts", "configured_agents"])
def test_deleting_the_draft_deletes_the_trial_of_someone_else(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, statement: str
) -> None:
    """FR-13, FR-24: Alice, who cannot even see the trial of Carole, deletes it with the draft or
    the agent; the ordinary conversations stay."""
    carole = insert_user(pg_app, "Carole")
    pg_app.commit()
    set_context(pg_app, org=two_orgs.acme, user=carole)
    insert(pg_app, "memberships", org_row("memberships", two_orgs.acme, carole, role="member"))
    trial = trial_row(two_orgs, carole, two_orgs.acme_agent)
    insert(pg_app, "conversations", trial)
    message = org_row("conversation_messages", two_orgs.acme, carole, conversation_id=trial["id"])
    insert(pg_app, "conversation_messages", message)
    pg_app.commit()
    assert conversations(pg_app, two_orgs.acme, two_orgs.alice) == {two_orgs.acme_conversation}

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    pg_app.execute(f"DELETE FROM {statement}")
    pg_app.commit()

    assert conversations(pg_app, two_orgs.acme, carole) == set()
    assert conversations(pg_app, two_orgs.acme, two_orgs.alice) == {two_orgs.acme_conversation}
    set_context(pg_app, org=two_orgs.acme, user=carole)
    left = pg_app.execute(
        "SELECT count(*) FROM conversation_messages WHERE conversation_id = %s", (trial["id"],)
    )
    assert left.fetchone() == (0,)
    pg_app.rollback()


def test_a_trial_belongs_to_one_draft_of_its_organization(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    """FR-12, AC-18: one trial per draft; never the draft of another organization, nor an agent
    without a draft, nor a conversation with the published agent; the link never changes."""
    alice, agent = two_orgs.alice, two_orgs.acme_agent
    refused = [
        (errors.ForeignKeyViolation, trial_row(two_orgs, alice, two_orgs.globex_agent)),
        (errors.ForeignKeyViolation, trial_row(two_orgs, alice, uuid.uuid4())),
        (errors.CheckViolation, trial_row(two_orgs, alice, agent, configured_agent_id=agent)),
        (errors.CheckViolation, trial_row(two_orgs, alice, agent) | {"agent_name": "rag"}),
    ]
    for error, row in refused:
        set_context(pg_app, org=two_orgs.acme, user=alice)
        with pytest.raises(error):
            insert(pg_app, "conversations", row)
        pg_app.rollback()
    set_context(pg_app, org=two_orgs.acme, user=alice)
    insert(pg_app, "conversations", trial_row(two_orgs, alice, agent))
    pg_app.commit()
    set_context(pg_app, org=two_orgs.acme, user=alice)
    with pytest.raises(errors.UniqueViolation):
        insert(pg_app, "conversations", trial_row(two_orgs, alice, agent))
    pg_app.rollback()
    set_context(pg_app, org=two_orgs.acme, user=alice)
    with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
        pg_app.execute("UPDATE conversations SET trial_agent_id = NULL")
    pg_app.rollback()


def test_a_trial_expires_after_24_hours(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """FR-13, AC-8: a trial goes 24 hours after its last message, an ordinary conversation not."""
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    trial = trial_row(two_orgs, two_orgs.alice, two_orgs.acme_agent, last_message_at=NOW)
    insert(pg_app, "conversations", trial)
    pg_app.commit()

    def expired(now) -> int:
        row = pg_worker.execute(
            "SELECT app_expire_conversations(%s, %s, 500)", (NOW - timedelta(days=30), now)
        ).fetchone()
        pg_worker.commit()
        return row[0]

    assert expired(NOW + timedelta(hours=23, minutes=59)) == 0
    assert expired(NOW + timedelta(hours=24)) == 1
    assert conversations(pg_app, two_orgs.acme, two_orgs.alice) == {two_orgs.acme_conversation}


def test_a_content_out_of_bounds_is_refused(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> None:
    wrong = (
        {"suggested_questions": ["a", "b", "c", "d", "e"]},
        {"suggested_questions": ["a", None]},
        {"suggested_questions": ["x" * 601]},
        {"knowledge_base_ids": [uuid.uuid4() for _ in range(11)]},
        {"name": " "},
        {"instructions": "x" * 4001},
        {"number": 0},
    )
    for fields in wrong:
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        row = org_row(
            "configured_agent_versions",
            two_orgs.acme,
            two_orgs.alice,
            **({"agent_id": two_orgs.acme_agent, "number": 2} | fields),
        )
        with pytest.raises(errors.CheckViolation):
            insert(pg_app, "configured_agent_versions", row)
        pg_app.rollback()
