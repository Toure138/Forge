"""A file read at once and forgotten (spec 047, migration 0041): what the database itself refuses,
whatever the code asks."""

import uuid
from datetime import timedelta

import psycopg
import pytest
from psycopg import errors

from tests.db.conftest import TwoOrgs, insert, insert_chunk, insert_user, org_row, set_context

SOON = "now() + interval '1 hour'"


def attach(
    conn: psycopg.Connection, orgs: TwoOrgs, *, hours: float = 1, **values: object
) -> uuid.UUID:
    """An immediate file of Alice, that ends in `hours`, in her conversation."""
    ends = conn.execute("SELECT now() + %s", (timedelta(hours=hours),)).fetchone()
    assert ends is not None
    row = org_row(
        "documents",
        orgs.acme,
        orgs.alice,
        knowledge_base_id=None,
        conversation_id=orgs.acme_conversation,
        attachment_level="standard",
        status="indexed",
        reading="immediate",
        expires_at=ends[0],
        **values,
    )
    insert(conn, "documents", row)
    return uuid.UUID(str(row["id"]))


def passage(conn: psycopg.Connection, orgs: TwoOrgs, document: uuid.UUID, **values: object) -> None:
    given: dict[str, object] = {
        "id": uuid.uuid4(),
        "organization_id": orgs.acme,
        "conversation_id": orgs.acme_conversation,
        "user_id": orgs.alice,
        "document_id": document,
        "ordinal": 0,
        "text": "Préavis de trois mois.",
        "heading_path": [],
        "location_kind": "none",
        "token_count": 4,
        "created_at": conn.execute("SELECT now()").fetchone()[0],  # type: ignore[index]
    }
    insert_chunk(conn, given | values)


def test_the_application_writes_only_its_own_passages_without_a_vector(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection
) -> None:
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    document = attach(pg_app, two_orgs)
    passage(pg_app, two_orgs, document)
    base = two_orgs.acme_kb
    with pytest.raises(errors.InsufficientPrivilege), pg_app.transaction():
        passage(pg_app, two_orgs, document, knowledge_base_id=base)
    with pytest.raises(errors.InsufficientPrivilege), pg_app.transaction():
        passage(pg_app, two_orgs, document, ordinal=1, embedding_model="m@1")
    colleague = uuid.uuid4()
    with pytest.raises(errors.InsufficientPrivilege), pg_app.transaction():
        passage(pg_app, two_orgs, document, ordinal=1, user_id=colleague)
    pg_app.rollback()


def test_a_passage_of_a_base_always_has_its_vector(
    two_orgs: TwoOrgs, pg_worker: psycopg.Connection
) -> None:
    set_context(pg_worker, org=two_orgs.acme)
    row = org_row("chunks", two_orgs.acme, two_orgs.alice, ordinal=7)
    row |= {"embedding": None, "embedding_model": None}
    with pytest.raises(errors.CheckViolation, match="ck_chunks_vector"):
        insert_chunk(pg_worker, row)
    pg_worker.rollback()


@pytest.mark.parametrize(
    "wrong",
    [
        {"expires_at": None},
        {"reading": "indexed"},
        {"reading": "later"},
    ],
)
def test_an_immediate_file_has_an_end(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, wrong: dict[str, object]
) -> None:
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    row = org_row(
        "documents",
        two_orgs.acme,
        two_orgs.alice,
        knowledge_base_id=None,
        conversation_id=two_orgs.acme_conversation,
        attachment_level="standard",
        reading="immediate",
        expires_at=pg_app.execute(f"SELECT {SOON}").fetchone()[0],  # type: ignore[index]
    )
    with pytest.raises(errors.CheckViolation, match="ck_documents_reading"):
        insert(pg_app, "documents", row | wrong)
    pg_app.rollback()


def test_past_its_end_nobody_reads_it_and_it_can_be_attached_again(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """AC-6, AC-9: refused before any sweep, by a statement without a filter."""
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    over = attach(pg_app, two_orgs, hours=-1, name_key="a.txt", sha256="a" * 64)
    passage(pg_app, two_orgs, over)
    kept = attach(pg_app, two_orgs, name_key="b.txt", sha256="b" * 64)
    pg_app.commit()

    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    mine = "SELECT id FROM documents WHERE conversation_id IS NOT NULL"
    assert pg_app.execute(mine).fetchall() == [(kept,)]
    assert pg_app.execute("SELECT app_expire_attachments(500)").fetchone() == (1,)
    attach(pg_app, two_orgs, name_key="a.txt", sha256="a" * 64)
    pg_app.commit()

    set_context(pg_worker, org=two_orgs.acme)
    left = pg_worker.execute("SELECT id FROM chunks WHERE document_id = %s", (over,)).fetchall()
    assert left == []
    assert pg_worker.execute("SELECT app_expire_attachments(500)").fetchone() == (0,)
    pg_worker.rollback()


def test_another_person_sees_nothing_of_it(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> None:
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    passage(pg_app, two_orgs, attach(pg_app, two_orgs))
    pg_app.commit()
    colleague = insert_user(pg_app, "Bob")
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    insert(pg_app, "memberships", org_row("memberships", two_orgs.acme, colleague, role="admin"))
    pg_app.commit()
    for org, person in ((two_orgs.acme, colleague), (two_orgs.globex, two_orgs.gina)):
        set_context(pg_app, org=org, user=person)
        for table in ("documents", "chunks"):
            seen = pg_app.execute(f"SELECT id FROM {table} WHERE conversation_id IS NOT NULL")
            assert seen.fetchall() == []
        pg_app.rollback()


def test_the_role_that_expires_reads_no_content(pg_owner: psycopg.Connection) -> None:
    for column in ("name", "sha256", "uploaded_by"):
        with pg_owner.transaction(force_rollback=True):
            pg_owner.execute("SET LOCAL ROLE forge_expiry")
            with pytest.raises(errors.InsufficientPrivilege):
                pg_owner.execute(f"SELECT {column} FROM documents")
