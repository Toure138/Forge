"""The functions of the database that count and order the previews (spec 028, T002; FR-8, FR-10;
AC-4, AC-6, AC-15)."""

from datetime import timedelta

import psycopg
import pytest

from tests.db.conftest import NOW, TwoOrgs, insert, org_row, set_context


def test_previews_wait_for_every_reading(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """The oldest job, of previews, is taken after an attached file, the documents and the
    refreshes of a context, whatever their number."""
    acme, alice = two_orgs.acme, two_orgs.alice
    set_context(pg_worker, org=acme)
    pg_worker.execute("DELETE FROM ingestion_jobs")
    pg_worker.commit()
    set_context(pg_worker, org=two_orgs.globex)
    pg_worker.execute("DELETE FROM ingestion_jobs")
    pg_worker.commit()

    def add(kind: str, seconds: int, *, attached: bool = False) -> str:
        where = (
            {
                "knowledge_base_id": None,
                "conversation_id": two_orgs.acme_conversation,
                "attachment_level": "standard",
            }
            if attached
            else {"knowledge_base_id": two_orgs.acme_kb}
        )
        document = org_row("documents", acme, alice, **where)
        set_context(pg_app, org=acme, user=alice)
        insert(pg_app, "documents", document)
        pg_app.commit()
        job = org_row(
            "ingestion_jobs",
            acme,
            alice,
            document_id=document["id"],
            created_at=NOW + timedelta(seconds=seconds),
            kind=kind,
            for_attachment=attached,
        )
        set_context(pg_worker, org=acme)
        insert(pg_worker, "ingestion_jobs", job)
        pg_worker.commit()
        return str(job["id"])

    previews = add("previews", 0)
    # The previews of an attached file wait too: its passages are already there.
    late = add("previews", 1, attached=True)
    context = add("context", 2)
    contents = [add("content", 10 + n) for n in range(20)]
    attached = add("content", 100, attached=True)

    claimed = []
    while True:
        row = pg_worker.execute(
            "SELECT job_id, kind FROM app_claim_ingestion_job(%s, 120, 3)",
            (NOW + timedelta(hours=1),),
        ).fetchone()
        pg_worker.commit()
        if row is None:
            break
        claimed.append(str(row[0]))
    assert claimed == [attached, *contents, context, previews, late]


def test_previews_of_attached_files_are_counted(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    for org, person, conversation, size, previews in (
        (two_orgs.acme, two_orgs.alice, two_orgs.acme_conversation, 100, 23),
        (two_orgs.globex, two_orgs.gina, two_orgs.globex_conversation, 456, 0),
    ):
        set_context(pg_app, org=org, user=person)
        file = org_row(
            "documents",
            org,
            person,
            knowledge_base_id=None,
            conversation_id=conversation,
            attachment_level="standard",
            size_bytes=size,
            preview_bytes=previews,
        )
        insert(pg_app, "documents", file)
        pg_app.commit()
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    assert pg_app.execute("SELECT app_organization_attachment_bytes()").fetchone() == (123,)
    pg_app.rollback()


def test_the_role_that_counts_reads_no_image(pg_owner: psycopg.Connection) -> None:
    for statement in (
        "SELECT name FROM documents",
        "SELECT content FROM document_previews",
        "SELECT id FROM document_previews",
    ):
        with pg_owner.transaction(force_rollback=True):
            pg_owner.execute("SET LOCAL ROLE forge_expiry")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                pg_owner.execute(statement)
