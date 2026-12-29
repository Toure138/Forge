"""Upload to an existing conversation with a fixed model (spec 017, T006)."""

from datetime import timedelta
from uuid import UUID

from tests.api.test_attachment_checks import headers
from tests.api.test_conversations import add_conversation
from tests.api.test_documents_upload import stored_files
from tests.api.test_model_rules import GEMINI, set_rules
from tests.conftest import connect_test_database
from tests.db.conftest import DEFAULT_MODEL_ID, insert, org_row, set_context
from tests.factories import World


def test_attach_to_rag(world: World) -> None:
    thread = add_conversation(world, world.acme, world.carole, "rag")
    client = world.client_as(world.carole, world.acme)
    path = f"/api/conversations/{thread}/attachments"
    content = b"Private notes about the contract."
    audit = world.audit(world.acme)
    response = client.post(path, content=content, headers=headers("notes.txt", len(content)))
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["conversation"]["id"] == str(thread)
    assert result["attachment"]["status"] == "pending"
    assert world.store is not None
    stored = world.store.path_for(world.acme, UUID(result["attachment"]["id"]))
    assert stored.read_bytes() == content
    with connect_test_database("TEST_DATABASE_WORKER_URL") as worker:
        set_context(worker, org=world.acme)
        assert worker.execute(
            "SELECT for_attachment FROM ingestion_jobs WHERE document_id = %s",
            (UUID(result["attachment"]["id"]),),
        ).fetchone() == (True,)
    assert world.audit(world.acme) == audit
    other = world.client_as(world.alice, world.acme)
    assert (
        other.post(path, content=content, headers=headers("notes.txt", len(content))).status_code
        == 404
    )
    assert stored_files(world) == [stored]


def test_duplicates_in_conversation_only(kb_world: World) -> None:
    """AC-5: refused with the name of the file already there; what other conversations and bases
    hold is neither compared nor mentioned."""
    world = kb_world
    content = b"Shared notes about the contract."
    client = world.client_as(world.carole, world.acme)
    in_base = client.post(
        f"/api/knowledge-bases/{world.contrats.id}/documents",
        content=content,
        headers=headers("Notes.txt", len(content)),
    )
    assert in_base.status_code == 201, in_base.text
    paths = [
        f"/api/conversations/{add_conversation(world, world.acme, world.carole, 'rag')}/attachments"
        for _ in range(2)
    ]
    for path in paths:
        added = client.post(path, content=content, headers=headers("Notes.txt", len(content)))
        assert added.status_code == 201, added.text
        assert set(added.json()) == {"conversation", "attachment"}
        existing = {"id": added.json()["attachment"]["id"], "name": "Notes.txt"}
        kept = stored_files(world)
        for name, body, code in (
            ("NOTES.txt", b"Something else.", "duplicate_name"),
            ("copy.txt", content, "duplicate_content"),
        ):
            refused = client.post(path, content=body, headers=headers(name, len(body)))
            assert refused.status_code == 409
            assert refused.json()["code"] == code
            assert refused.json()["existing_document"] == existing
            assert "knowledge base" not in refused.json()["message"]
        assert stored_files(world) == kept


def test_unasked_expiry_and_failed_uploads(world: World) -> None:
    thread = add_conversation(world, world.acme, world.carole, "rag")
    set_context(world.conn, org=world.acme, user=world.carole.id)
    world.conn.execute(
        "UPDATE conversations SET unasked_until = %s WHERE id = %s",
        (world.now + timedelta(hours=1), thread),
    )
    world.conn.commit()
    client = world.client_as(world.carole, world.acme)
    path = f"/api/conversations/{thread}/attachments"
    audit = world.audit(world.acme)
    cases = [("program.pdf", b"MZ executable", 422), ("binary.txt", b"\x00\xff", 422)]
    for name, body, status in cases:
        assert (
            client.post(path, content=body, headers=headers(name, len(body))).status_code == status
        )
    assert (
        client.post(path, content=b"", headers=headers("big.pdf", 21 * 1024 * 1024)).status_code
        == 413
    )
    assert client.post(path, content=b"x", headers=headers("notes.txt", 1, "")).status_code == 422
    assert stored_files(world) == []
    assert world.audit(world.acme) == audit
    assert client.post(path, content=b"notes", headers=headers("notes.txt", 5)).status_code == 201
    set_context(world.conn, org=world.acme, user=world.carole.id)
    assert world.conn.execute(
        "SELECT unasked_until FROM conversations WHERE id = %s", (thread,)
    ).fetchone() == (world.now + timedelta(hours=24),)
    world.conn.commit()


def kept(world: World, thread: UUID) -> tuple[object, ...]:
    """What a refused upload must leave as it was: the files on the disk, the attachments and
    their jobs, and the conversation with its model."""
    set_context(world.conn, org=world.acme, user=world.carole.id)
    documents = world.conn.execute(
        "SELECT id FROM documents WHERE conversation_id = %s ORDER BY id", (thread,)
    ).fetchall()
    conversation = world.conn.execute(
        "SELECT * FROM conversations WHERE id = %s", (thread,)
    ).fetchone()
    world.conn.commit()
    with connect_test_database("TEST_DATABASE_WORKER_URL") as worker:
        set_context(worker, org=world.acme)
        jobs = worker.execute("SELECT id FROM ingestion_jobs ORDER BY id").fetchall()
    return stored_files(world), documents, conversation, jobs


def test_attach_to_configured_and_closed_conversation(kb_world: World) -> None:
    world = kb_world
    agent = world.agent(world.alice, [world.contrats], shared_with=[world.carole])
    set_context(world.conn, org=world.acme, user=world.carole.id)
    row = org_row(
        "conversations",
        world.acme,
        world.carole.id,
        agent_name="configured",
        configured_agent_id=agent.id,
        model_id=DEFAULT_MODEL_ID,
    )
    insert(world.conn, "conversations", row)
    world.conn.commit()
    client = world.client_as(world.carole, world.acme)
    path = f"/api/conversations/{row['id']}/attachments"
    content = b"Private notes."
    assert (
        client.post(path, content=content, headers=headers("notes.txt", len(content))).status_code
        == 201
    )
    before = kept(world, row["id"])
    set_rules(world, world.acme, [GEMINI], GEMINI)
    refused = client.post(path, content=content, headers=headers("other.txt", len(content)))
    assert refused.status_code == 409 and refused.json()["code"] == "conversation_closed"
    assert kept(world, row["id"]) == before
    set_rules(world, world.acme, [DEFAULT_MODEL_ID], DEFAULT_MODEL_ID)
    alice = world.client_as(world.alice, world.acme)
    assert alice.delete(f"/api/configured-agents/{agent.id}").status_code == 204
    refused = client.post(path, content=content, headers=headers("other.txt", len(content)))
    assert refused.status_code == 409 and refused.json()["code"] == "conversation_closed"
    # The deletion of the agent empties the reference to it; nothing else moved.
    files, documents, _, jobs = kept(world, row["id"])
    assert (files, documents, jobs) == (before[0], before[1], before[3])


def test_confidential_file_cannot_change_model(world: World) -> None:
    thread = add_conversation(world, world.acme, world.carole, "rag")
    world.execute(
        world.acme,
        "UPDATE organizations SET confidential_model_ids = %s WHERE id = %s",
        [],
        world.acme,
    )
    before = kept(world, thread)
    client = world.client_as(world.carole, world.acme)
    content = b"Confidential notes."
    response = client.post(
        f"/api/conversations/{thread}/attachments",
        content=content,
        headers=headers("notes.txt", len(content), "confidential"),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "conversation_model_not_confidential"
    assert kept(world, thread) == before
    assert before[0] == [] and before[1] == []
