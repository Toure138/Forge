"""The content of the Drive files (spec 006, T034 and T035; plan « Contenu d'un document Drive »;
FR-21, FR-23, FR-25, FR-31, FR-32, FR-34, FR-49).

The real worker, the fake Drive, the fake reader (which recognizes a content by its SHA-256) and
the fake embedder. `run_worker_until_idle` synchronizes the due mounts, then reads their files.
"""

import hashlib
import io
import logging
import os
import socket
import threading
import zipfile
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from app.ingestion import ooxml_annotations
from app.ingestion.reader import Block, ParsedDocument, ReadError
from app.ingestion.reader_process import ReaderFactory
from app.schemas.search import LocationKind
from tests.corpus.drive import generate_corpus as corpus
from tests.factories import Mount, World
from tests.fakes import files, zips
from tests.fakes.drive import (
    DOCUMENT,
    DOCX,
    DRAWING,
    FORM,
    PPTX,
    PRESENTATION,
    SITE,
    SPREADSHEET,
    XLSX,
    DriveItem,
    FakeDrive,
)
from tests.fakes.reader import Answer, FakeReader, blocked, connects, simple_document
from tests.ingestion.conftest import (
    run_worker_until_idle,
    wait_until,
    worker_in_background,
    worker_session,
)
from tests.ingestion.test_drive_sync import (
    carole_mounts,
    documents_of,
    due_tomorrow,
    items_of,
    read_contents,
    reconcile,
)

NOTHING = FakeReader({})


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def script(*contents: bytes) -> dict[str, Answer]:
    """Each content is read as one passage, « Texte » and its position."""
    return {sha256(c): simple_document(f"Texte {i}") for i, c in enumerate(contents)}


def passages(world: World, mount: Mount) -> dict[str, list[str]]:
    """The passages of the mount, by Drive identifier."""
    rows = world.worker_query(
        world.acme,
        "SELECT i.file_id, c.text FROM chunks c JOIN documents d ON d.id = c.document_id"
        " JOIN drive_items i ON i.id = d.drive_item_id WHERE i.mount_id = %s"
        " ORDER BY i.file_id, c.ordinal",
        mount.id,
    )
    found: dict[str, list[str]] = {}
    for row in rows:
        found.setdefault(row["file_id"], []).append(row["text"])
    return found


def states(world: World, mount: Mount) -> dict[str, tuple[str, str | None]]:
    documents = documents_of(world, mount).items()
    return {file_id: (d["status"], d["error_reason"]) for file_id, d in documents}


def kept_files(world: World) -> list[Path]:
    """Every file of the platform's folders: originals and staging area."""
    assert world.store is not None
    roots = (world.store.root, world.store.staging)
    return [path for root in roots for path in root.rglob("*") if path.is_file()]


def private_folder(
    world: World, fake_drive: FakeDrive, contents: Mapping[str, bytes]
) -> list[DriveItem]:
    folder = world.drive.private_folder.id
    return [fake_drive.add_file(n, parent=folder, content=c) for n, c in contents.items()]


# --- T034: ordinary files ---


def test_first_sync_indexes_every_file(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-10: every file is downloaded with the holder's token, read once and indexed; the next
    day, nothing changed and nothing is read again."""
    world = drive_world
    contents = {"a.pdf": files.pdf(1), "b.docx": files.docx(2), "c.txt": files.txt(3)}
    items = private_folder(world, fake_drive, contents)
    sub = fake_drive.add_folder("Sous-dossier", parent=world.drive.private_folder.id)
    inside = files.pdf(4)
    items.append(fake_drive.add_file("d.pdf", parent=sub.id, content=inside))
    mount = carole_mounts(world, world.drive.private_folder)
    reader = FakeReader(script(*contents.values(), inside))

    assert run_worker_until_idle(world, reader=reader) == 5  # the mount, then four contents

    assert states(world, mount) == {item.id: ("indexed", None) for item in items}
    assert passages(world, mount) == {item.id: [f"Texte {i}"] for i, item in enumerate(items)}
    documents = documents_of(world, mount)
    for item in items:
        assert item.content is not None
        document, row = documents[item.id], items_of(world, mount)[item.id]
        assert document["sha256"] == sha256(item.content)
        assert (document["size_bytes"], document["job_id"]) == (len(item.content), None)
        assert document["indexed_at"] == world.now
        assert row["indexed_version"] == row["remote_version"] == item.md5
    assert {r.file_id for r in read_contents(fake_drive)} == {item.id for item in items}
    assert {r.account for r in fake_drive.requests} == {world.carole.email}

    world.clock.advance(days=1)
    assert run_worker_until_idle(world, reader=reader) == 1  # the mount only
    assert len(reader.calls) == len(read_contents(fake_drive)) == len(items)


def test_refused_files_are_ignored_with_reason(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-30: what an upload would refuse is ignored with its reason and leaves nothing; a bomb is
    in error, « dangerous content »; the valid file is indexed."""
    world, folder = drive_world, drive_world.drive.private_folder.id
    valid = files.pdf(1)
    bomb = zips.docx_bomb(1 << 30)
    contents = {
        **{"Valide.pdf": valid, "Facture.pdf": files.exe(), "Archive.zip": files.zip_archive()},
        **{"Ancien.doc": files.doc(), "Piège.docx": bomb, "Binaire.txt": b"a\x00b"},
    }
    ok, exe, archive, old, trap, binary = private_folder(world, fake_drive, contents)
    large = fake_drive.add_file("Gros.pdf", parent=folder, size=100 * 1024 * 1024 + 1)
    mount = carole_mounts(world, world.drive.private_folder)

    run_worker_until_idle(world, reader=FakeReader(script(valid)))

    reasons = {file_id: row["skip_reason"] for file_id, row in items_of(world, mount).items()}
    assert {file_id: reason for file_id, reason in reasons.items() if reason} == {
        exe.id: "file_type_mismatch",
        binary.id: "file_type_mismatch",
        archive.id: "unsupported_format",
        old.id: "unsupported_format",
        large.id: "file_too_large",
    }
    assert states(world, mount) == {
        ok.id: ("indexed", None),
        trap.id: ("error", "dangerous_content"),
    }
    assert set(passages(world, mount)) == {ok.id}
    assert kept_files(world) == []

    # The same contents the next day: refused once, never asked for again.
    asked = len(read_contents(fake_drive))
    world.clock.advance(days=1)
    run_worker_until_idle(world, reader=NOTHING)
    assert len(read_contents(fake_drive)) == asked
    assert states(world, mount)[trap.id] == ("error", "dangerous_content")


def test_download_is_cut_at_the_size_limit(drive_world: World, fake_drive: FakeDrive) -> None:
    """FR-31: the size Google announces is not trusted: the download stops at the limit."""
    world = drive_world
    content = files.pdf(1) + b"\n" * 5_000
    liar = fake_drive.add_file(
        "Petit.pdf", parent=world.drive.private_folder.id, content=content, size=10
    )
    mount = carole_mounts(world, world.drive.private_folder)

    run_worker_until_idle(world, reader=NOTHING, settings={"upload_max_file_bytes": 2_000})

    assert items_of(world, mount)[liar.id]["skip_reason"] == "file_too_large"
    assert documents_of(world, mount) == {}
    assert kept_files(world) == []


def test_refused_new_version_removes_the_document(
    drive_world: World, fake_drive: FakeDrive, caplog: pytest.LogCaptureFixture
) -> None:
    """FR-25, FR-56: the new version of an indexed file is refused: its document leaves the base
    with its passages, and the log says so, by identifiers and a closed reason."""
    world = drive_world
    caplog.set_level(logging.DEBUG)
    first, kept = files.pdf(1), files.pdf(2)
    names = {"ZEBULON-7731.pdf": first, "Autre.pdf": kept}
    changed, other = private_folder(world, fake_drive, names)
    mount = carole_mounts(world, world.drive.private_folder)
    run_worker_until_idle(world, reader=FakeReader(script(first, kept)))
    document = documents_of(world, mount)[changed.id]["id"]
    fake_drive.set_content(changed.id, files.exe())
    reconcile(world)

    run_worker_until_idle(world, reader=NOTHING)

    assert states(world, mount) == {other.id: ("indexed", None)}
    assert passages(world, mount) == {other.id: ["Texte 1"]}
    assert items_of(world, mount)[changed.id]["skip_reason"] == "file_type_mismatch"
    audit = world.audit(world.acme)
    (entry,) = (e for e in audit if e["action"] == "drive_document.deleted")
    assert (entry["actor_user_id"], entry["target_id"]) == (None, str(mount.id))
    assert entry["details"] == {
        "document_id": str(document),
        "mount_id": str(mount.id),
        "reason": "content_refused",
    }
    written = repr(audit) + "".join(f"{r.getMessage()} {r.__dict__!r}" for r in caplog.records)
    assert "ZEBULON" not in written
    assert not [s for s in world.fake_google.issued_secrets() if s in written]


def test_content_is_not_read_for_a_holder_without_rights(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-17, precision 8: the rights of the holder are checked before every download. Lost after
    the synchronization: the mount is suspended, nothing is asked of Google, and the job waits,
    no attempt consumed; nor is it taken while the mount is suspended."""
    world = drive_world
    (item,) = private_folder(world, fake_drive, {"a.pdf": files.pdf(1)})
    mount = carole_mounts(world, world.drive.private_folder)
    world.sync()
    world.execute(
        world.acme,
        "UPDATE knowledge_base_members SET role = 'reader' WHERE user_id = %s",
        world.carole.id,
    )
    fake_drive.clear_requests()

    assert run_worker_until_idle(world, reader=NOTHING) == 1

    assert fake_drive.requests == []
    row = world.mounts(world.acme)[mount.id]
    assert (row["state"], row["suspension_reason"]) == ("suspended", "holder_not_editor")
    (job,) = world.worker_query(world.acme, "SELECT * FROM ingestion_jobs")
    assert (job["attempts"], job["lease_token"]) == (0, None)
    assert job["available_at"] == row["purge_at"] == world.now + timedelta(days=30)
    assert states(world, mount) == {item.id: ("pending", None)}

    # Suspended by the API, which cannot touch the jobs: the worker puts the job aside.
    world.worker_execute(world.acme, "UPDATE ingestion_jobs SET available_at = NULL")
    assert run_worker_until_idle(world, reader=NOTHING) == 1
    assert fake_drive.requests == []
    (job,) = world.worker_query(world.acme, "SELECT * FROM ingestion_jobs")
    assert (job["attempts"], job["available_at"]) == (0, row["purge_at"])

    # Taken over by Eve, through the API: once she synchronized the folder, its content is read.
    world.execute(
        world.acme,
        "UPDATE knowledge_base_members SET role = 'editor' WHERE user_id = %s",
        world.eve.id,
    )
    fake_drive.share(world.drive.private_folder.id, user=world.eve.email)
    world.connect_drive(world.eve)
    eve = world.client_as(world.eve, world.acme)
    path = f"/api/knowledge-bases/{world.contrats.id}/drive-mounts/{mount.id}/takeover"
    assert eve.post(path).status_code == 200
    assert item.content is not None
    run_worker_until_idle(world, reader=FakeReader(script(item.content)))
    assert states(world, mount) == {item.id: ("indexed", None)}
    assert {r.account for r in fake_drive.requests} == {world.eve.email}


def test_version_changed_during_the_reading_is_read_next(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-21: while a content is read, another worker records a newer version: what was read is
    indexed as the old one, and the job stays for the new one."""
    world = drive_world
    old, new = files.pdf(1), files.pdf(2)
    (item,) = private_folder(world, fake_drive, {"a.pdf": old})
    mount = carole_mounts(world, world.drive.private_folder)
    world.sync()

    def edited_meanwhile(request: httpx.Request) -> httpx.Response:
        answer = fake_drive.handler(request)
        if request.url.params.get("alt") == "media" and item.content == old:
            fake_drive.set_content(item.id, new)
            world.worker_execute(
                world.acme,
                "UPDATE drive_items SET remote_version = %s WHERE file_id = %s",
                item.md5,
                item.id,
            )
        return answer

    reader = FakeReader(script(old, new))
    processed = run_worker_until_idle(world, reader=reader, drive_handler=edited_meanwhile)

    assert (processed, len(reader.calls)) == (2, 2)
    assert passages(world, mount) == {item.id: ["Texte 1"]}
    document, row = documents_of(world, mount)[item.id], items_of(world, mount)[item.id]
    assert (document["status"], document["job_id"]) == ("indexed", None)
    assert row["indexed_version"] == row["remote_version"] == item.md5


def test_reading_a_drive_file_opens_no_connection(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-28 (AC-72 of spec 004): the file is read in the reading child, whose network guard
    refuses and counts the connection the reader tries to open."""
    world = drive_world
    content = files.pdf(1)
    (item,) = private_folder(world, fake_drive, {"a.pdf": content})
    mount = carole_mounts(world, world.drive.private_folder)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(0.5)
        answer = connects(listener.getsockname()[:2], simple_document("Lu."))
        factory = ReaderFactory(
            "tests.fakes.reader:create_scripted", {"script": {sha256(content): answer}}
        )
        with worker_session(world, reader=factory, runner="process") as session:
            session.until_idle()
            reading = session.worker.reader_process
            assert reading is not None and reading.blocked_connections == 1
        with pytest.raises(TimeoutError):
            listener.accept()
    assert states(world, mount) == {item.id: ("indexed", None)}


def test_replacement_never_mixes_versions(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-22, FR-21: while the new version is read, Eve finds the old one only; then the new one
    only. Never both, never none."""
    world = drive_world
    old, new = files.pdf(1), files.pdf(2)
    (item,) = private_folder(world, fake_drive, {"a.pdf": old})
    carole_mounts(world, world.drive.private_folder)
    texts = {
        old: [f"Ancienne clause {i}" for i in range(3)],
        new: [f"Nouvelle clause {i}" for i in range(4)],
    }
    parsed = {
        content: ParsedDocument(
            blocks=tuple(
                block
                for page, text in enumerate(lines, start=1)
                for block in (
                    Block(kind="heading", text=f"Titre {page}", page=page, level=1),
                    Block(kind="paragraph", text=text, page=page),
                )
            ),
            page_count=len(lines),
            location_kind="page",
        )
        for content, lines in texts.items()
    }
    run_worker_until_idle(world, reader=FakeReader({sha256(old): parsed[old]}))
    eve = world.client_as(world.eve, world.acme)

    def found() -> set[str]:
        body = {"query": "clause", "knowledge_base_ids": [str(world.contrats.id)]}
        response = eve.post("/api/knowledge-bases/search", json=body)
        assert response.status_code == 200, response.text
        return {hit["text"] for hit in response.json()["hits"]}

    versions = [found()]
    assert len(versions[0]) == 3 and "Ancienne" in "".join(versions[0])
    fake_drive.set_content(item.id, new)
    due_tomorrow(world)
    eve = world.client_as(world.eve, world.acme)
    release = threading.Event()
    reader = FakeReader({sha256(new): blocked(release, parsed[new])})
    with worker_in_background(world, reader=reader):
        wait_until(lambda: len(reader.calls) == 1)
        assert found() == versions[0]
        release.set()
        wait_until(lambda: versions.append(found()) or versions[-1] != versions[0])

    assert len(versions[-1]) == 4 and "Ancienne" not in "".join(versions[-1])
    assert {frozenset(v) for v in versions} == {frozenset(versions[0]), frozenset(versions[-1])}


def test_unreadable_new_version_removes_old_passages(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-22: the new version asks for a password: the document is in error with that reason, and
    the passages of the old version leave the base."""
    world = drive_world
    old, new = files.pdf(1), files.pdf(2)
    (item,) = private_folder(world, fake_drive, {"a.pdf": old})
    mount = carole_mounts(world, world.drive.private_folder)
    run_worker_until_idle(world, reader=FakeReader(script(old)))
    assert passages(world, mount) == {item.id: ["Texte 0"]}
    fake_drive.set_content(item.id, new)
    due_tomorrow(world)

    reader = FakeReader({sha256(new): ReadError("password_protected")})
    run_worker_until_idle(world, reader=reader)

    assert states(world, mount) == {item.id: ("error", "password_protected")}
    assert passages(world, mount) == {}


def test_google_failure_keeps_old_version_and_delays(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-26, FR-28: Google fails during a download: the old version stays, no attempt is consumed,
    and the whole mount waits: no other content of it asks Google for anything before the delay.
    A file that keeps failing then waits on its own, and the others are read."""
    world = drive_world
    old = [files.pdf(i) for i in range(3)]
    new = [files.pdf(10 + i) for i in range(3)]
    items = private_folder(world, fake_drive, {f"{i}.pdf": c for i, c in enumerate(old)})
    mount = carole_mounts(world, world.drive.private_folder)
    run_worker_until_idle(world, reader=FakeReader(script(*old)))
    for item, content in zip(items, new, strict=True):
        fake_drive.set_content(item.id, content)
    due_tomorrow(world)
    world.sync()
    fake_drive.clear_requests()
    fake_drive.fail("quota_429", operation="files.media", times=1)
    reader = FakeReader({sha256(c): simple_document(f"Nouveau {i}") for i, c in enumerate(new)})

    assert run_worker_until_idle(world, reader=reader) == 1

    assert len(read_contents(fake_drive)) == 1
    retry_at = world.now + timedelta(minutes=5)
    row = world.mounts(world.acme)[mount.id]
    assert (row["state"], row["delayed_until"], row["delay_count"]) == ("active", retry_at, 1)
    jobs = world.worker_query(world.acme, "SELECT * FROM ingestion_jobs")
    assert {job["attempts"] for job in jobs} == {0}
    assert min(job["available_at"] for job in jobs) == retry_at
    assert passages(world, mount) == {f.id: [f"Texte {i}"] for i, f in enumerate(items)}
    (delayed,) = (e for e in world.audit(world.acme) if e["action"] == "drive_mount.sync_delayed")
    assert (delayed["actor_user_id"], delayed["target_id"]) == (None, str(mount.id))
    assert delayed["details"]["knowledge_base_id"] == str(world.contrats.id)

    # A job that could be taken meanwhile does not ask Google either.
    world.worker_execute(world.acme, "UPDATE ingestion_jobs SET available_at = NULL")
    fake_drive.clear_requests()
    assert run_worker_until_idle(world, reader=reader) == 3
    assert (fake_drive.requests, reader.calls) == ([], [])

    # One file keeps failing: the two others are read while it waits.
    failing = fake_drive.fail("server_error", operation="files.media", file_id=items[0].id)
    with worker_session(world, reader=reader) as session:
        for _ in range(12):
            world.clock.advance(minutes=5)
            session.until_idle()
    expected = {items[0].id: ["Texte 0"], items[1].id: ["Nouveau 1"], items[2].id: ["Nouveau 2"]}
    assert passages(world, mount) == expected

    failing.times = 0
    world.clock.advance(hours=6)
    run_worker_until_idle(world, reader=reader)
    assert passages(world, mount) == expected | {items[0].id: ["Nouveau 0"]}
    row = world.mounts(world.acme)[mount.id]
    assert (row["delayed_until"], row["delay_count"]) == (None, 0)


def test_staging_sweep_removes_old_drive_files(drive_world: World) -> None:
    """FR-49: a file left by a worker that was killed is removed when the worker starts, one hour
    after it was written; a recent one may still be read."""
    world = drive_world
    assert world.store is not None
    folder = world.store.staging / "drive" / str(world.acme)
    folder.mkdir(parents=True)
    old, recent = folder / f"{world.acme}.pdf", folder / f"{world.globex}.docx"
    for path, age in ((old, timedelta(hours=1, seconds=1)), (recent, timedelta(minutes=59))):
        path.write_bytes(b"copie")
        written_at = (world.now - age).timestamp()
        os.utime(path, (written_at, written_at))

    with worker_in_background(world, reader=NOTHING):
        wait_until(lambda: not old.exists())

    assert recent.exists()


# --- T035: native files, exported ---


def cleaned(package: bytes) -> str:
    """The SHA-256 of what the reader must be given of an export: no comment, no suggestion."""
    return sha256(ooxml_annotations.strip(package))


def resaved(package: bytes) -> bytes:
    """The same content exported again later: only the properties of the document differ."""
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(package)) as old, zipfile.ZipFile(output, "w") as new:
        for entry in old.infolist():
            data = old.read(entry)
            new.writestr(entry.filename, data.replace(b"2026", b"2031") if _core(entry) else data)
    assert output.getvalue() != package
    return output.getvalue()


def _core(entry: zipfile.ZipInfo) -> bool:
    return entry.filename == "docProps/core.xml"


@pytest.mark.parametrize(
    ("native", "export", "name", "media_type", "kind", "places"),
    [
        (DOCUMENT, DOCX, corpus.BADGES_DOCX, "docx", "none", {"Délais": None}),
        (PRESENTATION, PPTX, corpus.SLIDES_PPTX, "pptx", "slide", {"Un": 1, "Deux": 2, "Trois": 3}),
        (SPREADSHEET, XLSX, corpus.TARIFFS_XLSX, "xlsx", "sheet", {"Tarifs 2026": 1, "Remises": 2}),
    ],
    ids=["document", "presentation", "feuille"],
)
def test_native_files_are_exported_to_ooxml(
    drive_world: World,
    fake_drive: FakeDrive,
    native: str,
    export: str,
    name: str,
    media_type: str,
    kind: LocationKind,
    places: dict[str, int | None],
) -> None:
    """AC-31: asked for in its OOXML format (a spreadsheet never in CSV), then read like an
    ordinary file: each passage has its section, its slide or its sheet, every sheet included."""
    world, package = drive_world, corpus.read(name)
    item = fake_drive.add_file(
        "Natif", parent=world.drive.private_folder.id, mime_type=native, exports={export: package}
    )
    blocks: list[Block] = []
    for title, page in places.items():
        blocks.append(Block("heading", title, level=1, page=page))
        blocks.append(Block("paragraph", f"Contenu fictif de {title}.", page=page))
    parsed = ParsedDocument(tuple(blocks), len([p for p in places.values() if p]), kind)
    mount = carole_mounts(world, world.drive.private_folder)

    run_worker_until_idle(world, reader=FakeReader({cleaned(package): parsed}))

    (asked,) = read_contents(fake_drive)
    assert (asked.operation, asked.params["mimeType"]) == ("files.export", export)
    document = documents_of(world, mount)[item.id]
    assert (document["status"], document["media_type"]) == ("indexed", media_type)
    assert document["size_bytes"] == len(package)
    rows = world.worker_query(world.acme, "SELECT * FROM chunks ORDER BY ordinal")
    assert [(r["location_kind"], r["heading_path"], r["page_start"]) for r in rows] == [
        (kind, [title], page) for title, page in places.items()
    ]
    assert kept_files(world) == []


@pytest.mark.parametrize("native", [FORM, DRAWING, SITE], ids=["formulaire", "dessin", "site"])
def test_other_native_types_are_ignored_without_export(
    drive_world: World, fake_drive: FakeDrive, native: str
) -> None:
    """AC-31, FR-32: « unsupported format », nothing asked of its content."""
    world, folder = drive_world, drive_world.drive.private_folder
    item = fake_drive.add_file("Autre.docx", parent=folder.id, mime_type=native)
    mount = carole_mounts(world, folder)

    run_worker_until_idle(world, reader=NOTHING)

    assert items_of(world, mount)[item.id]["skip_reason"] == "unsupported_format"
    assert (documents_of(world, mount), read_contents(fake_drive)) == ({}, [])


def test_refused_export_is_ignored(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-31: an export Google refuses: « export impossible », asked for once."""
    world, folder = drive_world, drive_world.drive.private_folder
    item = fake_drive.add_file("Trop gros", parent=folder.id, mime_type=DOCUMENT)
    fake_drive.refuse_export(item.id)
    mount = carole_mounts(world, folder)

    run_worker_until_idle(world, reader=NOTHING)
    world.clock.advance(days=1)
    run_worker_until_idle(world, reader=NOTHING)

    assert items_of(world, mount)[item.id]["skip_reason"] == "export_failed"
    assert documents_of(world, mount) == {}
    assert len(read_contents(fake_drive)) == 1


def test_export_comments_never_reach_passages(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-32: the reader, in its child, is given the export without its comments and suggestions
    (it knows no other content). An ordinary DOCX is read as it is."""
    world, package = drive_world, corpus.read(corpus.BADGES_DOCX)
    folder = world.drive.private_folder.id
    with zipfile.ZipFile(io.BytesIO(package)) as raw:
        assert corpus.DOCX_COMMENT in raw.read("word/comments.xml").decode()
    native = fake_drive.add_file(
        "Procédure badges", parent=folder, mime_type=DOCUMENT, exports={DOCX: package}
    )
    ordinary = fake_drive.add_file("Procédure.docx", parent=folder, content=package)
    mount = carole_mounts(world, world.drive.private_folder)
    answers = {cleaned(package): simple_document("Corps."), sha256(package): simple_document("Tel")}
    factory = ReaderFactory("tests.fakes.reader:create_scripted", {"script": answers})

    with worker_session(world, reader=factory, runner="process") as session:
        session.until_idle()

    assert passages(world, mount) == {native.id: ["Corps."], ordinary.id: ["Tel"]}
    assert kept_files(world) == []


def test_unchanged_export_is_not_read_again(drive_world: World, fake_drive: FakeDrive) -> None:
    """FR-19: a native file only has a date: its export is asked for again when it changes, and
    read again only if its parts differ, the properties of the document aside."""
    world, package = drive_world, corpus.read(corpus.BADGES_DOCX)
    item = fake_drive.add_file(
        "Procédure badges",
        parent=world.drive.private_folder.id,
        mime_type=DOCUMENT,
        exports={DOCX: package},
    )
    mount = carole_mounts(world, world.drive.private_folder)
    reader = FakeReader({cleaned(package): simple_document("Avant.")})
    run_worker_until_idle(world, reader=reader)
    before = world.worker_query(world.acme, "SELECT * FROM chunks")

    world.clock.advance(days=1)
    fake_drive.set_export(item.id, DOCX, resaved(package))
    run_worker_until_idle(world, reader=reader)

    assert (len(read_contents(fake_drive)), len(reader.calls)) == (2, 1)
    assert world.worker_query(world.acme, "SELECT * FROM chunks") == before
    row = items_of(world, mount)[item.id]
    assert row["indexed_version"] == row["remote_version"]
    document = documents_of(world, mount)[item.id]
    assert (document["status"], document["job_id"]) == ("indexed", None)

    world.clock.advance(days=1)
    changed = corpus.read(corpus.AMENDMENT_DOCX)
    fake_drive.set_export(item.id, DOCX, changed)
    run_worker_until_idle(world, reader=FakeReader({cleaned(changed): simple_document("Après.")}))
    assert passages(world, mount) == {item.id: ["Après."]}
