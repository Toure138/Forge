"""Bounded functions for private attachments (spec 017, T002)."""

from datetime import timedelta

import psycopg
import pytest

from tests.db.conftest import NOW, TwoOrgs, insert, insert_user, org_row, set_context


def test_organization_attachment_bytes(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> None:
    colleague = insert_user(pg_app, "Bob")
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    insert(pg_app, "memberships", org_row("memberships", two_orgs.acme, colleague, role="member"))
    set_context(pg_app, org=two_orgs.acme, user=colleague)
    own = org_row("conversations", two_orgs.acme, colleague, agent_name="rag")
    insert(pg_app, "conversations", own)
    pg_app.commit()
    for org, person, conversation, size in (
        (two_orgs.acme, two_orgs.alice, two_orgs.acme_conversation, 123),
        (two_orgs.acme, colleague, own["id"], 10),
        (two_orgs.globex, two_orgs.gina, two_orgs.globex_conversation, 456),
    ):
        set_context(pg_app, org=org, user=person)
        insert(
            pg_app,
            "documents",
            org_row(
                "documents",
                org,
                person,
                knowledge_base_id=None,
                conversation_id=conversation,
                attachment_level="standard",
                size_bytes=size,
            ),
        )
        pg_app.commit()
    for org, person, expected in (
        (two_orgs.acme, two_orgs.alice, 133),
        (two_orgs.acme, colleague, 133),
        (two_orgs.globex, two_orgs.gina, 456),
    ):
        set_context(pg_app, org=org, user=person)
        assert pg_app.execute("SELECT app_organization_attachment_bytes()").fetchone() == (
            expected,
        )
        pg_app.rollback()
    assert pg_app.execute("SELECT app_organization_attachment_bytes()").fetchone() == (0,)


def test_attachment_volume_role_cannot_read_private_fields(pg_owner: psycopg.Connection) -> None:
    for column in ("name", "sha256"):
        with pg_owner.transaction(force_rollback=True):
            pg_owner.execute("SET LOCAL ROLE forge_expiry")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                pg_owner.execute(f"SELECT {column} FROM documents")


def test_expire_unasked_conversations(
    two_orgs: TwoOrgs,
    pg_app: psycopg.Connection,
    pg_worker: psycopg.Connection,
) -> None:
    for org, user in ((two_orgs.acme, two_orgs.alice), (two_orgs.globex, two_orgs.gina)):
        set_context(pg_app, org=org, user=user)
        insert(
            pg_app,
            "conversations",
            org_row(
                "conversations",
                org,
                user,
                agent_name="rag",
                last_message_at=NOW,
                unasked_until=NOW,
            ),
        )
        pg_app.commit()
    assert pg_worker.execute(
        "SELECT app_expire_conversations(%s, %s, %s)", (NOW - timedelta(days=365), NOW, 500)
    ).fetchone() == (2,)
    pg_worker.commit()


def test_attachment_job_has_priority(
    two_orgs: TwoOrgs,
    pg_app: psycopg.Connection,
    pg_worker: psycopg.Connection,
) -> None:
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    doc = org_row(
        "documents",
        two_orgs.acme,
        two_orgs.alice,
        knowledge_base_id=None,
        conversation_id=two_orgs.acme_conversation,
        attachment_level="standard",
    )
    insert(pg_app, "documents", doc)
    job = org_row(
        "ingestion_jobs",
        two_orgs.acme,
        two_orgs.alice,
        document_id=doc["id"],
        created_at=NOW + timedelta(seconds=1),
        for_attachment=True,
    )
    insert(pg_app, "ingestion_jobs", job)
    pg_app.commit()
    claimed = pg_worker.execute(
        "SELECT job_id FROM app_claim_ingestion_job(%s, 120, 3)", (NOW + timedelta(seconds=2),)
    ).fetchone()
    assert claimed == (job["id"],)
