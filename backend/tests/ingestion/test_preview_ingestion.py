"""The previews made while a document is read (spec 028, T007 and T008; FR-4, FR-5, FR-7 to FR-9;
AC-1, AC-3, AC-4, AC-5)."""

import logging
import uuid
from pathlib import Path
from typing import Any

import pytest

from app.ingestion.reader import ReadError
from app.ingestion.reader_process import ReaderFactory
from tests.api.test_documents_upload import upload
from tests.attachment_helpers import add, read
from tests.attachment_helpers import reader as reading
from tests.factories import World
from tests.fakes import files
from tests.fakes.drive import FakeDrive
from tests.fakes.reader import simple_document
from tests.ingestion.conftest import run_worker_until_idle, wait_until, worker_in_background
from tests.ingestion.test_drive_content import carole_mounts, private_folder
from tests.ingestion.test_worker import (
    Script,
    chunk_rows,
    document_row,
    paragraphs,
    records,
    status_of,
)
from tests.previews import jpeg, pdf, png, tiff


def previews_of(world: World, document: uuid.UUID | None = None) -> list[dict[str, Any]]:
    """Those of `document`, or all of Acme's, as the worker sees them."""
    rows = world.worker_query(world.acme, "SELECT * FROM document_previews ORDER BY kind, page")
    return [row for row in rows if document in (None, row["document_id"])]


def pages(world: World, document: uuid.UUID) -> list[tuple[str, int]]:
    return [(row["kind"], row["page"]) for row in previews_of(world, document)]


def weight(world: World, document: uuid.UUID) -> int:
    """What the document counts for its previews, checked against them."""
    counted = world.worker_query(
        world.acme, "SELECT preview_bytes FROM documents WHERE id = %s", document
    )[0]["preview_bytes"]
    assert counted == sum(len(bytes(row["content"])) for row in previews_of(world, document))
    return int(counted)


def test_only_illustrated_documents(
    drive_world: World, fake_drive: FakeDrive, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-1: every page of a PDF or of an image, uploaded or attached; nothing for the others,
    nor for a document of Drive."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = drive_world
    documents = Script(world)
    expected = {
        documents.add(paragraphs(3), name="Plan.pdf", content=pdf(3)): [
            ("page", 1),
            ("page", 2),
            ("page", 3),
        ],
        documents.add(paragraphs(2), name="Scan.tiff", content=tiff()): [
            ("page", 1),
            ("page", 2),
            ("thumbnail", 1),
            ("thumbnail", 2),
        ],
    }
    one = [("page", 1), ("thumbnail", 1)]
    expected[documents.add(simple_document(), name="Photo.png", content=png())] = one
    expected[documents.add(simple_document(), name="Photo.jpg", content=jpeg())] = one
    for kind in ("docx", "xlsx", "txt", "html"):
        other = documents.add(
            simple_document(), name=f"Autre.{kind}", content=files.sample(kind, 1)
        )
        expected[other] = []
    assert run_worker_until_idle(world, reader=documents.reader()) == len(expected)
    assert {document: pages(world, document) for document in expected} == expected
    made = {record.args[2]: record.getMessage() for record in records(caplog, "previews_made")}
    assert len(made) == 4
    assert "pages=2 previews=2 thumbnails=2 bytes=" in made["tiff"]
    assert "Plan" not in caplog.text
    for document in expected:
        assert (weight(world, document) > 0) is bool(expected[document])
        assert document_row(world, document)["previews_made_at"] == world.now

    client = world.client_as(world.carole, world.acme)
    photo = png((640, 100))
    attached = add(client, photo, "Photo.png")
    assert read(world, {photo: "Une façade."}) == 1
    assert pages(world, uuid.UUID(attached["attachment"]["id"])) == one

    before = len(previews_of(world))
    in_drive = pdf(2)
    private_folder(world, fake_drive, {"Drive.pdf": in_drive})
    carole_mounts(world, world.drive.private_folder)
    run_worker_until_idle(world, reader=reading({in_drive: "Un plan."}))
    drive = world.worker_query(
        world.acme, "SELECT status, preview_bytes FROM documents WHERE drive_item_id IS NOT NULL"
    )
    assert drive == [{"status": "indexed", "preview_bytes": 0}]
    assert len(previews_of(world)) == before


@pytest.mark.parametrize(
    ("behavior", "reason"),
    [
        ("never_ends", "time_limit"),
        ("crashes", "reader_crashed"),
        ("raises", "failed"),
        ("not_a_jpeg", "invalid_output"),
    ],
)
def test_never_fails_the_document(
    kb_world: World, tmp_path: Path, caplog: pytest.LogCaptureFixture, behavior: str, reason: str
) -> None:
    """AC-3: whatever happens to its previews in the real child, the document is indexed."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world, documents, started = kb_world, Script(kb_world), tmp_path / "started"
    document = documents.add(simple_document("Clause 4."), name="Rapport.png", content=png())
    maker = ReaderFactory(
        "tests.fakes.previews:scripted",
        {"behavior": behavior, "script": documents.answers, "started": started},
    )
    with worker_in_background(world, reader=maker, runner="process"):
        wait_until(started.exists, timeout=30)
        if behavior == "never_ends":
            world.clock.advance(minutes=2, seconds=31)
        wait_until(lambda: status_of(world, document) == ("indexed", None), timeout=30)
        assert world.store is not None
        wait_until(lambda: not list(world.store.staging.iterdir()))
    assert [row["text"] for row in chunk_rows(world, document)] == ["Clause 4."]
    assert previews_of(world) == []
    assert weight(world, document) == 0
    (record,) = records(caplog, "previews_none")
    assert f"reason={reason}" in record.getMessage()
    assert "Rapport" not in caplog.text


@pytest.mark.parametrize("reason", ["no_text", "unreadable", "dangerous_content"])
def test_in_error_has_none(kb_world: World, reason: Any) -> None:
    """FR-7: what cannot be read is not shown, nor what an earlier reading had made."""
    world, documents = kb_world, Script(kb_world)
    document = documents.add(simple_document(), name="Scan.png", content=png())
    run_worker_until_idle(world, reader=documents.reader())
    assert weight(world, document) > 0

    read_again(world, document)
    failing = reading({png(): ReadError(reason)})
    assert run_worker_until_idle(world, reader=failing) == 1
    assert status_of(world, document) == ("error", reason)
    assert (previews_of(world), weight(world, document)) == ([], 0)


def read_again(world: World, document: uuid.UUID) -> None:
    world.worker_execute(
        world.acme,
        "INSERT INTO ingestion_jobs (id, organization_id, document_id, attempts, created_at)"
        " VALUES (%s, %s, %s, 0, %s)",
        uuid.uuid4(),
        world.acme,
        document,
        world.now,
    )


def test_read_again_replaces(kb_world: World) -> None:
    """AC-5: none of the former identifiers is left, and nothing is counted twice."""
    world, documents = kb_world, Script(kb_world)
    document = documents.add(simple_document(), name="Scan.png", content=png())
    run_worker_until_idle(world, reader=documents.reader())
    before, counted = previews_of(world, document), weight(world, document)

    read_again(world, document)
    assert document_row(world, document)["size_bytes"] == len(png())
    size = len(png()) + counted  # its own do not count twice
    exact = {"organization_storage_quota_bytes": size, "attachment_personal_quota_bytes": size}
    assert run_worker_until_idle(world, reader=documents.reader(), settings=exact) == 1
    after = previews_of(world, document)
    assert [(row["kind"], row["page"]) for row in after] == [("page", 1), ("thumbnail", 1)]
    assert {row["id"] for row in before}.isdisjoint(row["id"] for row in after)
    assert weight(world, document) == counted


# --- T008 -------------------------------------------------------------------------------------


def test_storage_counted(kb_world: World, caplog: pytest.LogCaptureFixture) -> None:
    """AC-4: the previews take the storage of the organization, exactly as originals do. When
    they do not fit, the document is ready without them; none is reserved before they are made."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world, first, second = kb_world, png(), jpeg()

    def quota(size: int) -> dict[str, int]:
        return {
            "organization_storage_quota_bytes": size,
            "attachment_personal_quota_bytes": size,
        }

    tight = quota(len(first))
    alone = world.client_as(world.carole, world.acme, settings=tight)
    added = upload(alone, world.contrats, "Un.png", first)
    assert added.status_code == 201, added.text  # its previews are not counted yet
    document = uuid.UUID(added.json()["id"])
    answers = {first: "Un.", second: "Deux."}
    run_worker_until_idle(world, reader=reading(answers), settings=tight)
    assert status_of(world, document) == ("indexed", None)
    assert (previews_of(world), weight(world, document)) == ([], 0)
    (record,) = records(caplog, "previews_none")
    assert "reason=storage_full" in record.getMessage()

    read_again(world, document)
    run_worker_until_idle(world, reader=reading(answers))
    counted = weight(world, document)
    assert counted > 0
    full = len(first) + counted + len(second)
    for size, status in ((full - 1, 409), (full, 201)):
        client = world.client_as(world.carole, world.acme, settings=quota(size))
        response = upload(client, world.contrats, "Deux.jpg", second)
        assert response.status_code == status, response.text
        assert status == 201 or response.json()["code"] == "storage_full"


def test_personal_volume_counted(kb_world: World, caplog: pytest.LogCaptureFixture) -> None:
    """AC-4: those of an attached image take the volume of its author, and nobody else's."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world, image, other = kb_world, png(), jpeg()
    client = world.client_as(world.carole, world.acme)
    body = add(client, image, "Photo.png")
    thread, file = body["conversation"]["id"], uuid.UUID(body["attachment"]["id"])
    tight = {"attachment_personal_quota_bytes": len(image)}
    answers = {image: "Une façade.", other: "Une cour."}

    def used() -> int:
        listed = client.get(f"/api/conversations/{thread}/attachments").json()
        return int(listed["volume"]["used_bytes"])

    read(world, answers, settings=tight)
    assert status_of_file(world, file) == "indexed"
    assert (previews_of(world), used()) == ([], len(image))
    (record,) = records(caplog, "previews_none")
    assert "reason=personal_volume_full" in record.getMessage()

    read_again(world, file)
    read(world, answers)
    counted = weight(world, file)
    assert counted > 0
    assert used() == len(image) + counted
    alice = add(world.client_as(world.alice, world.acme), other, "Cour.jpg")
    read(world, answers, settings={"attachment_personal_quota_bytes": 10 * len(other)})
    assert pages(world, uuid.UUID(alice["attachment"]["id"])) == [("page", 1), ("thumbnail", 1)]
    assert used() == len(image) + counted


def status_of_file(world: World, file: uuid.UUID) -> str:
    rows = world.worker_query(world.acme, "SELECT status FROM documents WHERE id = %s", file)
    return str(rows[0]["status"])
