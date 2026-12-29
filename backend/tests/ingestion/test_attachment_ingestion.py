"""The worker reads the files attached to a conversation (spec 017, T009; FR-6, FR-10, FR-11,
FR-20, FR-27; AC-4, AC-7, AC-12)."""

import logging
import threading
from uuid import UUID

import pytest

from tests.api.test_documents_upload import stored_files
from tests.attachment_helpers import add, read, reader
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes import files, zips
from tests.fakes.reader import blocked, simple_document
from tests.ingestion.conftest import wait_until, worker_in_background
from tests.ingestion.test_worker import paragraphs, records

NOTES = b"Private notes about the offer."


def documents(world: World) -> dict[UUID, tuple[str, str | None]]:
    rows = world.worker_query(world.acme, "SELECT id, status, error_reason FROM documents")
    return {row["id"]: (row["status"], row["error_reason"]) for row in rows}


def chunks(world: World) -> list[dict[str, object]]:
    return world.worker_query(world.acme, "SELECT * FROM chunks ORDER BY document_id, ordinal")


def test_read_before_bases(kb_world: World) -> None:
    """AC-7: 500 documents of a base wait since earlier; the file is read first, without any
    model provider (only the local reader and embedder)."""
    world = kb_world
    for n in range(500):
        world.document(world.contrats, f"Document-{n}.pdf")
    world.clock.advance(minutes=5)
    client = world.client_as(world.carole, world.acme)
    added = add(client, NOTES)["attachment"]["id"]

    assert read(world, {NOTES: "Remise de 12 %."}, max_jobs=1) == 1

    assert {state for state in documents(world).items() if state[1][0] != "pending"} == {
        (UUID(added), ("indexed", None))
    }
    assert world.spending(world.acme) == {}


def test_reading_limits(kb_world: World, caplog: pytest.LogCaptureFixture) -> None:
    """AC-4: too large once decompressed, over 200 pages, over ten minutes. A base keeps its own
    limits; a dangerous original is destroyed; the audit log tells nothing (FR-27)."""
    caplog.set_level(logging.DEBUG)
    world = kb_world
    client = world.client_as(world.carole, world.acme)
    release = threading.Event()
    slow = blocked(release, simple_document("Never read."))
    bomb, long, fits, late = (
        zips.docx_bomb(1_073_741_824),
        b"201 pages",
        b"200 pages",
        b"Slow to read",
    )
    audit = world.audit(world.acme)
    first = add(client, bomb, "Piege.docx")
    thread = first["conversation"]["id"]
    ids = {"bomb": UUID(first["attachment"]["id"])}
    for key, content in (("long", long), ("fits", fits), ("late", late)):
        world.clock.advance(seconds=1)
        ids[key] = UUID(add(client, content, f"{key}.txt", thread)["attachment"]["id"])
    in_base = world.document(world.contrats, "Long.pdf", content=files.pdf(1))
    world.original(in_base)

    answers = {
        long: paragraphs(201),
        fits: paragraphs(200),
        late: slow,
        files.pdf(1): paragraphs(201),
    }
    with worker_in_background(world, reader=reader(answers)):
        assert slow.started.wait(10)
        world.clock.advance(minutes=9)
        assert not release.wait(0.3)
        assert documents(world)[ids["late"]] == ("processing", None)
        world.clock.advance(minutes=1, seconds=1)
        wait_until(lambda: documents(world)[ids["late"]] == ("error", "timeout"))
        release.set()
        wait_until(lambda: documents(world)[in_base] == ("indexed", None))

    states = documents(world)
    assert states[ids["bomb"]] == ("error", "dangerous_content")
    assert states[ids["long"]] == ("error", "too_long")
    assert states[ids["fits"]] == ("indexed", None)
    kept = {file.name for file in stored_files(world)}
    assert kept == {str(ids[key]) for key in ("long", "fits", "late")} | {str(in_base)}
    assert world.audit(world.acme) == audit
    assert "Piege" not in caplog.text


def test_passages_carry_their_conversation(kb_world: World) -> None:
    world = kb_world
    client = world.client_as(world.carole, world.acme)
    added = add(client, NOTES)
    base = world.document(world.contrats, "Contrat.pdf", content=files.pdf(1))
    world.original(base)
    assert read(world, {NOTES: "Remise de 12 %.", files.pdf(1): "Clause 4."}) == 2

    places = {
        row["document_id"]: (row["knowledge_base_id"], row["conversation_id"], row["user_id"])
        for row in chunks(world)
    }
    thread = UUID(added["conversation"]["id"])
    assert places == {
        UUID(added["attachment"]["id"]): (None, thread, world.carole.id),
        base: (world.contrats.id, None, None),
    }
    seen = {}
    for person in (world.carole, world.alice):
        set_context(world.conn, org=world.acme, user=person.id)
        seen[person.name] = world.conn.execute(
            "SELECT text FROM chunks WHERE conversation_id IS NOT NULL"
        ).fetchall()
        world.conn.commit()
    assert seen == {world.carole.name: [("Remise de 12 %.",)], world.alice.name: []}


@pytest.mark.parametrize("whole", [False, True], ids=["the file", "its conversation"])
def test_deleted_while_read(kb_world: World, caplog: pytest.LogCaptureFixture, whole: bool) -> None:
    """AC-12: deleted while it is read: nothing is written, the original is gone, and the file
    never comes back."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    client = world.client_as(world.carole, world.acme)
    added = add(client, NOTES)
    path = f"/api/conversations/{added['conversation']['id']}"
    release = threading.Event()
    answer = blocked(release, simple_document("Remise de 12 %."))

    with worker_in_background(world, reader=reader({NOTES: answer})):
        assert answer.started.wait(10)
        target = path if whole else f"{path}/attachments/{added['attachment']['id']}"
        assert client.delete(target).status_code == 204
        release.set()
        wait_until(lambda: len(records(caplog, "abandoned_deleted")) == 1)

    assert documents(world) == {}
    assert chunks(world) == []
    assert world.worker_query(world.acme, "SELECT id FROM ingestion_jobs") == []
    assert stored_files(world) == []
    assert records(caplog, "indexed") == []
    if not whole:
        assert client.get(f"{path}/attachments").json()["attachments"] == []
