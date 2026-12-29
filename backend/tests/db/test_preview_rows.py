"""Who reads and writes the previews of a document (spec 028, T001; FR-9, FR-18; AC-5, AC-15)."""

import uuid

import psycopg
import pytest
from psycopg import errors

from tests.db.conftest import (
    FAKE_JPEG,
    TwoOrgs,
    drive_document_row,
    insert,
    insert_user,
    org_row,
    set_context,
)


def add_attachment(
    pg_app: psycopg.Connection, pg_worker: psycopg.Connection, two_orgs: TwoOrgs
) -> tuple[uuid.UUID, uuid.UUID]:
    """A file that Alice attached to her conversation, with its preview: their identifiers."""
    acme, alice = two_orgs.acme, two_orgs.alice
    file = org_row(
        "documents",
        acme,
        alice,
        knowledge_base_id=None,
        conversation_id=two_orgs.acme_conversation,
        attachment_level="standard",
    )
    set_context(pg_app, org=acme, user=alice)
    insert(pg_app, "documents", file)
    pg_app.commit()
    preview = org_row("document_previews", acme, alice, document_id=file["id"])
    set_context(pg_worker, org=acme)
    insert(pg_worker, "document_previews", preview)
    pg_worker.commit()
    return file["id"], preview["id"]


def seen(conn: psycopg.Connection, org: uuid.UUID, user: uuid.UUID) -> set[uuid.UUID]:
    """The documents whose previews are read with no filter."""
    set_context(conn, org=org, user=user)
    rows = conn.execute("SELECT document_id FROM document_previews").fetchall()
    conn.rollback()
    return {row[0] for row in rows}


def test_read_like_its_document(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """A preview of a base is read by its organization; that of an attached file, by its author."""
    colleague = insert_user(pg_app, "Bob")
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    insert(pg_app, "memberships", org_row("memberships", two_orgs.acme, colleague, role="admin"))
    pg_app.commit()
    file, preview = add_attachment(pg_app, pg_worker, two_orgs)

    assert seen(pg_app, two_orgs.acme, two_orgs.alice) == {two_orgs.acme_document, file}
    assert seen(pg_app, two_orgs.acme, colleague) == {two_orgs.acme_document}
    assert seen(pg_app, two_orgs.globex, two_orgs.gina) == {two_orgs.globex_document}
    assert seen(pg_app, two_orgs.globex, two_orgs.alice) == {two_orgs.globex_document}
    for org, user in ((two_orgs.acme, colleague), (two_orgs.globex, two_orgs.gina)):
        set_context(pg_app, org=org, user=user)
        found = pg_app.execute("SELECT id FROM document_previews WHERE id = %s", (preview,))
        assert found.fetchone() is None
        pg_app.rollback()


def test_api_writes_nothing(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> None:
    row = org_row(
        "document_previews", two_orgs.acme, two_orgs.alice, document_id=two_orgs.acme_document
    )
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    with pytest.raises(errors.InsufficientPrivilege):
        insert(pg_app, "document_previews", row | {"page": 2})
    pg_app.rollback()
    for statement in ("UPDATE document_previews SET page = 3", "DELETE FROM document_previews"):
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        with pytest.raises(errors.InsufficientPrivilege):
            pg_app.execute(statement)
        pg_app.rollback()


def test_worker_stays_in_its_organization(two_orgs: TwoOrgs, pg_worker: psycopg.Connection) -> None:
    set_context(pg_worker, org=two_orgs.globex)
    rows = pg_worker.execute("SELECT document_id FROM document_previews").fetchall()
    assert rows == [(two_orgs.globex_document,)]
    # Neither a row of another organization, nor one that points at its document.
    row = org_row(
        "document_previews",
        two_orgs.acme,
        two_orgs.alice,
        document_id=two_orgs.acme_document,
        page=2,
    )
    with pytest.raises(errors.InsufficientPrivilege):
        insert(pg_worker, "document_previews", row)
    pg_worker.rollback()
    set_context(pg_worker, org=two_orgs.globex)
    with pytest.raises(errors.ForeignKeyViolation):
        insert(pg_worker, "document_previews", row | {"organization_id": two_orgs.globex})
    pg_worker.rollback()


MIB = 1_048_576


@pytest.mark.parametrize(
    ("change", "accepted"),
    [
        ({"content": FAKE_JPEG[:3] + b"x" * (MIB - 3)}, True),
        ({"content": FAKE_JPEG[:3] + b"x" * (MIB - 2)}, False),
        ({"content": b"\x89PNG\r\n\x1a\n"}, False),
        ({"content": b"<html>"}, False),
        ({"content": b""}, False),
        ({"media_type": "image/png"}, False),
        ({"kind": "original"}, False),
        ({"page": 0}, False),
        ({"width": 1601}, False),
        ({"height": 0}, False),
        ({"kind": "thumbnail", "width": 320, "height": 240}, True),
        ({"kind": "thumbnail", "width": 240, "height": 321}, False),
    ],
)
def test_only_small_jpegs(
    two_orgs: TwoOrgs, pg_worker: psycopg.Connection, change: dict[str, object], accepted: bool
) -> None:
    row = org_row(
        "document_previews",
        two_orgs.acme,
        two_orgs.alice,
        document_id=two_orgs.acme_document,
        page=2,
    )
    set_context(pg_worker, org=two_orgs.acme)
    if accepted:
        insert(pg_worker, "document_previews", row | change)
        size = pg_worker.execute("SELECT size_bytes FROM document_previews WHERE page = 2")
        assert size.fetchone() == (len((row | change)["content"]),)
    else:
        with pytest.raises(errors.CheckViolation):
            insert(pg_worker, "document_previews", row | change)
    pg_worker.rollback()


def test_one_preview_per_page_and_kind(two_orgs: TwoOrgs, pg_worker: psycopg.Connection) -> None:
    row = org_row(
        "document_previews", two_orgs.acme, two_orgs.alice, document_id=two_orgs.acme_document
    )
    set_context(pg_worker, org=two_orgs.acme)
    with pytest.raises(errors.UniqueViolation):
        insert(pg_worker, "document_previews", row)
    pg_worker.rollback()


def test_drive_document_has_none(two_orgs: TwoOrgs, pg_worker: psycopg.Connection) -> None:
    row = drive_document_row(two_orgs.acme, two_orgs.acme_kb, two_orgs.acme_item)
    set_context(pg_worker, org=two_orgs.acme)
    with pytest.raises(errors.CheckViolation):
        insert(pg_worker, "documents", row | {"preview_bytes": 1})
    pg_worker.rollback()


def test_deleted_with_their_document(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """AC-5: with the document (forge_app deletes no preview itself), or its conversation."""
    file, _ = add_attachment(pg_app, pg_worker, two_orgs)
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    pg_app.execute("DELETE FROM documents WHERE id = %s", (two_orgs.acme_document,))
    pg_app.commit()
    assert seen(pg_worker, two_orgs.acme, two_orgs.alice) == {file}
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    pg_app.execute("DELETE FROM conversations WHERE id = %s", (two_orgs.acme_conversation,))
    pg_app.commit()
    assert seen(pg_worker, two_orgs.acme, two_orgs.alice) == set()
    assert seen(pg_worker, two_orgs.globex, two_orgs.gina) == {two_orgs.globex_document}
