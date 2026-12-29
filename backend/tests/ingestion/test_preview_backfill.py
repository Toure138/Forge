"""The previews of the documents indexed before they existed (spec 028, T010 and T011; FR-10, FR-27;
AC-6)."""

import logging
import threading
import uuid
from typing import Any

import pytest

from app.ingestion import preview_backfill, previews
from tests.attachment_helpers import add, read
from tests.attachment_helpers import reader as reading
from tests.factories import World
from tests.fakes import files
from tests.fakes.drive import FakeDrive
from tests.fakes.reader import FakeReader
from tests.ingestion.conftest import run_worker_until_idle, wait_until, worker_in_background
from tests.ingestion.test_context_backfill import command_settings, counters, jobs_of
from tests.ingestion.test_drive_content import carole_mounts, private_folder
from tests.ingestion.test_preview_ingestion import pages, previews_of, read_again, weight
from tests.ingestion.test_worker import records
from tests.previews import jpeg, pdf, png

NOTHING = FakeReader({})


def run_command(capsys: pytest.CaptureFixture[str], world: World, *args: str) -> dict[str, int]:
    arguments = [*args, "--organization", str(world.acme)]
    assert preview_backfill.main(arguments, settings=command_settings(), clock=world.clock) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "SECRET" not in captured.out
    return counters(captured.out.splitlines())


def old(world: World, name: str, content: bytes, page_count: int = 1) -> uuid.UUID:
    """A document read before spec 028, its original kept."""
    document = world.indexed_document(
        world.contrats, [f"Passage de {name}."], name=name, content=content, page_count=page_count
    )
    world.original(document)
    return document.id


def old_attachment(world: World, content: bytes) -> uuid.UUID:
    client = world.client_as(world.carole, world.acme)
    file = uuid.UUID(add(client, content, "Croquis SECRET.jpg")["attachment"]["id"])
    read(world, {content: "Un croquis."})
    world.worker_execute(world.acme, "DELETE FROM document_previews WHERE document_id = %s", file)
    world.worker_execute(
        world.acme,
        "UPDATE documents SET preview_bytes = 0, previews_made_at = NULL WHERE id = %s",
        file,
    )
    return file


def test_enqueue_and_status(
    drive_world: World, fake_drive: FakeDrive, capsys: pytest.CaptureFixture[str]
) -> None:
    """T010: the illustrated documents of one organization, once; nothing of Drive, nothing that
    has no page to show, nothing that is already in the queue."""
    world = drive_world
    sketch = old_attachment(world, jpeg())
    private_folder(world, fake_drive, {"Drive SECRET.pdf": pdf(1)})
    carole_mounts(world, world.drive.private_folder)
    run_worker_until_idle(world, reader=reading({pdf(1): "Dans Drive."}))
    world.clock.advance(minutes=1)
    photo = old(world, "Photo SECRET.png", png())
    world.clock.advance(minutes=1)
    plan = old(world, "Plan SECRET.pdf", pdf(2), 2)
    old(world, "Note SECRET.docx", files.docx(1))
    busy = old(world, "Relu SECRET.pdf", files.pdf(5))
    read_again(world, busy)
    world.indexed_document(world.ventes, ["Tarif."], name="Tarif SECRET.pdf")

    before = run_command(capsys, world, "status")
    assert before == {
        "Documents illustrés indexés": 4,
        "Aperçus faits": 0,
        "Aperçus à faire": 3,
        "Aperçus en file": 0,
        "Aperçus en cours": 0,
    }
    assert run_command(capsys, world, "enqueue", "--limit", "2")["Documents mis en file"] == 2
    assert run_command(capsys, world, "enqueue")["Documents mis en file"] == 1
    again = run_command(capsys, world, "enqueue")
    assert again["Documents mis en file"] == again["Aperçus à faire"] == 0
    assert again["Aperçus en file"] == 3
    expected = {(sketch, "previews"), (photo, "previews"), (plan, "previews"), (busy, "content")}
    assert set(jobs_of(world, world.acme)) == expected
    assert jobs_of(world, world.globex) == []


def snapshot(world: World) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """All that the backfill must leave as it is."""
    return (
        world.worker_query(world.acme, "SELECT * FROM chunks ORDER BY id"),
        world.worker_query(
            world.acme,
            "SELECT id, status, error_reason, page_count, size_bytes, indexed_at, updated_at"
            " FROM documents ORDER BY id",
        ),
    )


def test_twice_once(
    kb_world: World,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC-6: run twice, each kept original gets its previews once, a lost one none; the index does
    not move; what a person just uploaded is read before."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    sketch = old_attachment(world, jpeg())
    photo, plan = old(world, "Photo.png", png()), old(world, "Plan.pdf", pdf(2), 2)
    lost = old(world, "Perdu.png", png((300, 300)))
    assert world.store is not None
    world.store.delete(world.acme, lost)
    before = snapshot(world)
    run_command(capsys, world, "enqueue")

    made = []
    real = previews.make

    def make(*args: Any, **kwargs: Any) -> previews.PreviewManifest:
        made.append(args[0].name)
        return real(*args, **kwargs)

    monkeypatch.setattr(previews, "make", make)
    assert run_worker_until_idle(world, reader=NOTHING) == 4
    expected = {
        sketch: [("page", 1), ("thumbnail", 1)],
        photo: [("page", 1), ("thumbnail", 1)],
        plan: [("page", 1), ("page", 2)],
        lost: [],
    }
    assert {document: pages(world, document) for document in expected} == expected
    assert snapshot(world) == before
    (record,) = records(caplog, "previews_none")
    assert "reason=original_missing" in record.getMessage()
    assert weight(world, photo) > 0
    kept = {row["id"] for row in previews_of(world)}

    after = run_command(capsys, world, "enqueue")
    assert (after["Documents mis en file"], after["Aperçus faits"]) == (0, 4)
    assert run_worker_until_idle(world, reader=NOTHING) == 0
    assert {row["id"] for row in previews_of(world)} == kept
    assert len(made) == 3

    late = old(world, "Ancien.png", png((200, 100)))
    run_command(capsys, world, "enqueue")
    world.clock.advance(minutes=5)
    new = world.document(world.contrats, "Nouveau.txt", content=b"Nouveau.")
    world.original(new)
    assert run_worker_until_idle(world, reader=reading({b"Nouveau.": "Nouveau."}), max_jobs=1) == 1
    assert jobs_of(world, world.acme) == [(late, "previews")]


def test_read_again_meanwhile(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """The document was indexed again while its previews were made: these are of its former
    content, and are not written."""
    world = kb_world
    photo = old(world, "Photo.png", png())
    world.worker_execute(
        world.acme,
        "INSERT INTO ingestion_jobs (id, organization_id, document_id, attempts, created_at, kind)"
        " VALUES (gen_random_uuid(), %s, %s, 0, %s, 'previews')",
        world.acme,
        photo,
        world.now,
    )
    made, release, real = threading.Event(), threading.Event(), previews.make

    def make(*args: Any, **kwargs: Any) -> previews.PreviewManifest:
        manifest = real(*args, **kwargs)
        made.set()
        assert release.wait(20)
        return manifest

    monkeypatch.setattr(previews, "make", make)
    with worker_in_background(world, reader=NOTHING):
        assert made.wait(20)
        world.worker_execute(
            world.acme,
            "UPDATE documents SET indexed_at = indexed_at + interval '1 second' WHERE id = %s",
            photo,
        )
        release.set()
        wait_until(lambda: jobs_of(world, world.acme) == [])
    assert previews_of(world) == []
