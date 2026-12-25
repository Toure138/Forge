"""Synchronizing the mounted Drive folders (spec 006, T032 to T036; FR-17 to FR-36; plan
« Synchronisation »).

The real worker on `forge_test`, with the fake Drive and the test clock. Fixture `drive_world`:
Carole, Owner of « Contrats », can mount « Contrats partagés ». `world.sync()` synchronizes the
due mounts without reading any content: their documents stay « pending ».
"""

import asyncio
import hashlib
import logging
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from sqlalchemy.pool import NullPool

from app.core.aio import selector_loop_factory
from app.db.context import request_transaction
from app.ingestion import drive_mirror
from app.ingestion.drive_mirror import Delete, Folder, Leave, Put
from app.services import search
from tests.api.test_documents_upload import DUPLICATE_NAME, upload
from tests.api.test_drive_mounts import listed
from tests.conftest import create_test_engine
from tests.corpus.drive.generate_corpus import ACCOUNTS, LEGAL_GROUP, TRAPPED_NAMES
from tests.factories import Mount, Person, World
from tests.fakes import files
from tests.fakes.drive import (
    DOCUMENT,
    FORM,
    SHORTCUT,
    DriveItem,
    DriveRequest,
    FakeDrive,
    not_found,
)
from tests.fakes.reader import FakeReader, simple_document
from tests.ingestion.conftest import run_worker_until_idle, worker_session

# --- T032: the loop and the holder ---


def test_worker_runs_without_drive_configuration(
    drive_world: World, fake_drive: FakeDrive, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-8: no mount is taken and Google is asked nothing; it is logged once, and the uploaded
    documents are still indexed."""
    world = drive_world
    world.connect_drive(world.carole)
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    content = files.pdf(1)
    document = world.document(world.contrats, "Dépôt.pdf", content=content)
    world.original(document)
    reader = FakeReader({hashlib.sha256(content).hexdigest(): simple_document()})
    caplog.set_level(logging.DEBUG, logger="forge.drive")

    with worker_session(world, reader=reader, settings={"drive_token_encryption_key": None}) as w:
        assert w.until_idle() == 1
        assert not w.process_one()

    row = world.mounts(world.acme)[mount.id]
    assert (row["sync_lease_token"], row["sync_requested_at"]) == (None, world.now)
    assert fake_drive.requests == []
    messages = [r.getMessage() for r in caplog.records if r.name == "forge.drive"]
    assert len(messages) == 1 and messages[0].startswith("drive_unavailable")


def test_holder_connection_is_read_under_worker_rls(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-7, FR-23: each folder is read with the connection of its own holder, read under the
    organization of the mount; the connection of someone who holds none never serves."""
    world = drive_world
    globex_folder = fake_drive.add_folder("Dossier Globex", owner=world.gina.email)
    for person in (world.carole, world.eve, world.gina):
        world.connect_drive(person)
    acme = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    globex = world.mount(world.ventes, globex_folder, world.gina)

    assert world.sync() == 2

    assert {(r.account, r.file_id) for r in fake_drive.requests if r.operation == "files.get"} == {
        (world.carole.email, acme.folder_id),
        (world.gina.email, globex.folder_id),
    }
    assert fake_drive.requests_by(world.eve.email) == []


# --- T033: the first walk, its scope and the copied shares ---


def items_of(world: World, mount: Mount) -> dict[str, dict[str, Any]]:
    """The mirror of the folder, by Drive identifier."""
    org = mount.knowledge_base.organization_id
    rows = world.worker_query(
        org, "SELECT * FROM drive_items WHERE organization_id = %s AND mount_id = %s", org, mount.id
    )
    return {row["file_id"]: row for row in rows}


def documents_of(world: World, mount: Mount) -> dict[str, dict[str, Any]]:
    """The documents of the mount and the state of their job, by Drive identifier."""
    org = mount.knowledge_base.organization_id
    rows = world.worker_query(
        org,
        "SELECT i.file_id, d.*, j.id AS job_id FROM documents d"
        " JOIN drive_items i ON i.id = d.drive_item_id"
        " LEFT JOIN ingestion_jobs j ON j.document_id = d.id"
        " WHERE d.organization_id = %s AND i.mount_id = %s",
        org,
        mount.id,
    )
    return {row["file_id"]: row for row in rows}


def completed(world: World) -> dict[str, Any]:
    """The details of the last `drive_mount.sync_completed` of Acme."""
    details = [
        e["details"] for e in world.audit(world.acme) if e["action"] == "drive_mount.sync_completed"
    ]
    last: dict[str, Any] = details[-1]
    return last


def carole_mounts(world: World, folder: DriveItem) -> Mount:
    world.connect_drive(world.carole)
    return world.mount(world.contrats, folder, world.carole)


def reconcile(world: World) -> None:
    """The mounts of Acme are due for a whole walk, as after a refused page token."""
    world.execute(
        world.acme,
        "UPDATE drive_mounts SET reconcile_pending = true, page_token = NULL,"
        " sync_requested_at = %s",
        world.now,
    )


def read_contents(fake_drive: FakeDrive) -> list[DriveRequest]:
    return [r for r in fake_drive.requests if r.operation in ("files.media", "files.export")]


def test_first_sync_mirrors_the_folder(
    drive_world: World, fake_drive: FakeDrive, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-10: the whole tree is copied, sub-folders included; each file of an accepted type has a
    « pending » document and a job; no content is read yet."""
    world, drive = drive_world, drive_world.drive
    caplog.set_level(logging.DEBUG)
    mount = carole_mounts(world, drive.shared_folder)

    assert world.sync() == 1

    shared, archives = drive.shared_folder.name, drive.archives.name
    top = [drive.framework_contract, drive.amendment, drive.badges, drive.tariffs]
    expected = {
        drive.shared_folder.id: ("folder", None, 0, shared, []),
        drive.archives.id: ("folder", mount.folder_id, 1, archives, [shared]),
        drive.old_contract.id: (
            *("file", drive.archives.id, 2),
            *(drive.old_contract.name, [shared, archives]),
        ),
        **{f.id: ("file", mount.folder_id, 1, f.name, [shared]) for f in top},
    }
    items = items_of(world, mount)
    keys = ("kind", "parent_file_id", "depth", "name", "path")
    assert {file_id: tuple(row[k] for k in keys) for file_id, row in items.items()} == expected
    contract = items[drive.framework_contract.id]
    assert contract["remote_version"] == drive.framework_contract.md5
    assert contract["indexed_version"] is None
    assert {row["skip_reason"] for row in items.values()} == {None}

    documents = documents_of(world, mount)
    assert {file_id: (d["name"], d["media_type"]) for file_id, d in documents.items()} == {
        drive.framework_contract.id: ("Contrat-cadre.pdf", "pdf"),
        drive.old_contract.id: ("Ancien-contrat.pdf", "pdf"),
        drive.amendment.id: ("Avenant confidentiel", "docx"),
        drive.badges.id: ("Procédure badges", "docx"),
        drive.tariffs.id: ("Tarifs", "xlsx"),
    }
    assert {(d["status"], d["uploaded_by"]) for d in documents.values()} == {("pending", None)}
    assert {d["knowledge_base_id"] for d in documents.values()} == {world.contrats.id}
    assert all(d["job_id"] for d in documents.values())

    operations = [r.operation for r in fake_drive.requests]
    assert operations.index("changes.getStartPageToken") < operations.index("files.list")
    assert {r.account for r in fake_drive.requests} == {world.carole.email}
    assert read_contents(fake_drive) == [] and fake_drive.writes == []

    row = world.mounts(world.acme)[mount.id]
    assert (row["reconcile_pending"], row["reconcile_generation"]) == (False, 1)
    assert row["page_token"] and row["sync_lease_token"] is None and row["limit_reached"] is None
    assert (row["last_success_at"], row["sync_requested_at"]) == (world.now, None)
    assert row["next_sync_at"] > world.now

    assert completed(world) == {
        "knowledge_base_id": str(world.contrats.id),
        **{"added": 5, "modified": 0, "moved": 0, "shares_updated": 0, "deleted": 0},
        "in_error": 0,
        **{"ignored_unsupported_format": 0, "ignored_file_type_mismatch": 0},
        **{"ignored_file_too_large": 0, "ignored_export_failed": 0},
    }
    written = "\n".join(f"{r.getMessage()} {r.__dict__!r}" for r in caplog.records)
    written += repr(world.audit(world.acme))
    names = ["Contrats partagés", "Archives", "Contrat-cadre", "juridique@", world.eve.email]
    secrets = world.fake_google.issued_secrets()
    assert not [text for text in (*names, *secrets) if text in written]


SHARES: dict[str, tuple[dict[str, Any], set[str], bool]] = {
    "utilisateurs": ({"user": "Eve@Acme.example"}, {"eve@acme.example"}, False),
    "groupe": ({"group": LEGAL_GROUP}, set(), True),
    "domaine": ({"domain": "acme.example"}, set(), True),
    "lien": ({"anyone": True}, set(), True),
    "liste_invisible": ({}, set(), True),
}


@pytest.mark.parametrize("case", SHARES)
def test_copied_acl(drive_world: World, fake_drive: FakeDrive, case: str) -> None:
    """FR-36: the accounts named by the shares are copied; a group, a domain, the link or a list
    the holder cannot see makes the rights « uncertain »."""
    world = drive_world
    share, emails, uncertain = SHARES[case]
    folder = world.drive.private_folder
    if case == "liste_invisible":  # a folder of someone else, that Carole may only read
        folder = fake_drive.add_folder("Dossier du partenaire", owner=ACCOUNTS["partner"])
        fake_drive.share(folder.id, user=world.carole.email)
    file = fake_drive.add_file("Note.pdf", parent=folder.id, content=files.pdf(2))
    if share:
        fake_drive.share(file.id, **share)
        emails = emails | {world.carole.email}
    mount = carole_mounts(world, folder)

    world.sync()

    item = items_of(world, mount)[file.id]
    assert (set(item["acl_emails"]), item["acl_uncertain"]) == (emails, uncertain)


REFUSALS: dict[str, tuple[dict[str, Any], str]] = {
    "natif_non_retenu": ({"name": "Sondage", "mime_type": FORM}, "unsupported_format"),
    "extension": ({"name": "outil.exe", "content": files.exe()}, "unsupported_format"),
    "taille": ({"name": "Gros.pdf", "size": 100 * 1024 * 1024 + 1}, "file_too_large"),
}


@pytest.mark.parametrize("case", REFUSALS)
def test_metadata_refusals_are_ignored_without_download(
    drive_world: World, fake_drive: FakeDrive, case: str
) -> None:
    """AC-30: what the metadata already tell is refused before any download: counted with its
    reason, no document. Its shares are copied all the same (FR-61)."""
    world = drive_world
    file, reason = REFUSALS[case]
    refused = fake_drive.add_file(parent=world.drive.private_folder.id, **file)
    mount = carole_mounts(world, world.drive.private_folder)

    world.sync()

    item = items_of(world, mount)[refused.id]
    assert (item["skip_reason"], item["acl_emails"]) == (reason, [world.carole.email])
    assert documents_of(world, mount) == {}
    assert read_contents(fake_drive) == []
    assert (completed(world)["added"], completed(world)[f"ignored_{reason}"]) == (0, 1)


def test_shortcuts_are_not_followed(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-34, FR-33: neither the shortcuts nor their targets are read, recorded or counted."""
    world, folder = drive_world, drive_world.drive.private_folder
    elsewhere = fake_drive.add_folder("Ailleurs", owner=world.carole.email)
    target = fake_drive.add_file("Cible.pdf", parent=elsewhere.id, content=files.pdf(3))
    fake_drive.add_shortcut("Vers un fichier.pdf", target.id, parent=folder.id)
    fake_drive.add_shortcut("Vers un dossier", elsewhere.id, parent=folder.id)
    mount = carole_mounts(world, folder)

    world.sync()

    assert set(items_of(world, mount)) == {folder.id}
    assert documents_of(world, mount) == {}
    assert not [
        r
        for r in fake_drive.requests
        if r.file_id in (target.id, elsewhere.id) or elsewhere.id in r.params.get("q", "")
    ]
    assert [n for key, n in completed(world).items() if key != "knowledge_base_id" and n] == []


def test_names_are_truncated_and_stored_as_data(drive_world: World, fake_drive: FakeDrive) -> None:
    """FR-31: a name of Drive is untrusted: cut at 255 characters (its type read before), without
    the characters the database refuses, and otherwise kept as it is."""
    world, folder = drive_world, drive_world.drive.private_folder
    content = files.pdf(4)
    long = fake_drive.add_file("n" * 300 + ".pdf", parent=folder.id, content=content)
    nul = fake_drive.add_file("a\x00b.pdf", parent=folder.id, content=content)
    trap = fake_drive.add_file(TRAPPED_NAMES[0], parent=folder.id, content=content)
    unnamed = fake_drive.add_file("\x00", parent=folder.id, mime_type=DOCUMENT)
    trapped_folder = fake_drive.add_folder("../" + "f" * 300, parent=folder.id)
    inside = fake_drive.add_file("x.pdf", parent=trapped_folder.id, content=content)
    mount = carole_mounts(world, folder)

    world.sync()

    documents = documents_of(world, mount)
    assert documents[long.id]["name"] == "n" * 255
    assert documents[nul.id]["name"] == "ab.pdf"
    assert documents[trap.id]["name"] == TRAPPED_NAMES[0]
    assert documents[unnamed.id]["name"] == unnamed.id
    assert items_of(world, mount)[inside.id]["path"] == [folder.name, "../" + "f" * 252]


def test_reconciliation_removes_what_left_the_folder(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-20: what a whole walk no longer finds is deleted for good, with its document, at its
    end; a file that moved inside the folder keeps its document."""
    world, drive = drive_world, drive_world.drive
    mount = carole_mounts(world, drive.shared_folder)
    world.sync()
    before = documents_of(world, mount)
    fake_drive.trash(drive.tariffs.id)
    fake_drive.move(drive.framework_contract.id, drive.archives.id)
    reconcile(world)

    world.sync()

    after = documents_of(world, mount)
    assert set(after) == set(before) - {drive.tariffs.id}
    assert after[drive.framework_contract.id]["id"] == before[drive.framework_contract.id]["id"]
    moved = items_of(world, mount)[drive.framework_contract.id]
    assert moved["path"] == [drive.shared_folder.name, drive.archives.name]
    assert (completed(world)["deleted"], completed(world)["moved"]) == (1, 1)
    (entry,) = (e for e in world.audit(world.acme) if e["action"] == "drive_document.deleted")
    assert entry["details"] == {
        "document_id": str(before[drive.tariffs.id]["id"]),
        "mount_id": str(mount.id),
        "reason": "out_of_scope",
    }


def test_folder_lost_during_the_walk_deletes_nothing(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-17: the holder loses the folder while it is walked; the empty lists Google then gives
    are not taken for deletions: the mount is suspended, its documents stay."""
    world, drive = drive_world, drive_world.drive
    mount = carole_mounts(world, drive.shared_folder)
    world.sync()
    before = documents_of(world, mount)
    reconcile(world)

    def lose(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/changes/startPageToken"):
            fake_drive.revoke_access(drive.shared_folder.id, world.carole.email)
        return fake_drive.handler(request)

    world.sync(drive_handler=lose)

    assert documents_of(world, mount) == before
    row = world.mounts(world.acme)[mount.id]
    assert (row["state"], row["suspension_reason"]) == ("suspended", "holder_lost_folder_access")


def test_lost_lease_abandons_the_synchronization(drive_world: World, fake_drive: FakeDrive) -> None:
    """FR-17, immediacy: the API suspends the mount while Google answers; nothing of the answer
    is written, nothing more is asked, and the suspension stands."""
    world = drive_world
    mount = carole_mounts(world, world.drive.shared_folder)

    def suspend(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/drive/v3/files"):
            world.execute(
                world.acme,
                "UPDATE drive_mounts SET state = 'suspended', purge_at = %s, suspended_at = %s,"
                " suspension_reason = 'holder_not_editor', sync_requested_at = NULL,"
                " sync_lease_token = NULL, sync_lease_expires_at = NULL",
                world.now + timedelta(days=30),
                world.now,
            )
        return fake_drive.handler(request)

    assert world.sync(drive_handler=suspend) == 1

    assert documents_of(world, mount) == {}
    assert [r.operation for r in fake_drive.requests].count("files.list") == 1
    assert world.mounts(world.acme)[mount.id]["state"] == "suspended"
    assert world.audit(world.acme) == []


# --- T034: where a mounted folder may be ---


def test_shared_drive_and_computers_folders_are_synchronized(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-34: a folder of a shared drive, whose shares are asked for file by file, and a folder of
    « Computers » are synchronized and indexed like any other."""
    world = drive_world
    shared_drive = fake_drive.add_shared_drive(
        "Équipe", members={world.carole.email: "organizer", world.eve.email: "reader"}
    )
    shared = fake_drive.add_folder("Dossier d'équipe", parent=shared_drive.id)
    computer = fake_drive.add_computer(world.carole.email, "Poste de Carole")
    contents = [files.pdf(1), files.pdf(2)]
    team, backup = (
        fake_drive.add_file(f"{i}.pdf", parent=folder.id, content=contents[i])
        for i, folder in enumerate((shared, computer))
    )
    world.connect_drive(world.carole)
    mounts = [world.mount(world.contrats, folder, world.carole) for folder in (shared, computer)]
    answers = {hashlib.sha256(c).hexdigest(): simple_document() for c in contents}

    run_worker_until_idle(world, reader=FakeReader(answers))

    for mount, file in zip(mounts, (team, backup), strict=True):
        (document,) = documents_of(world, mount).values()
        assert (document["file_id"], document["status"]) == (file.id, "indexed")
    item = items_of(world, mounts[0])[team.id]
    assert item["acl_emails"] == sorted([world.carole.email, world.eve.email])
    assert item["acl_uncertain"] is False
    assert {
        r.params.get("driveId")
        for r in fake_drive.requests
        if r.operation in ("files.list", "changes.getStartPageToken")
    } == {shared_drive.id, None}


# --- T036: limits and homonyms ---


def limit_reached(world: World, mount: Mount) -> str | None:
    """What the members of the base are shown (FR-12)."""
    base = mount.knowledge_base
    client = world.client_as(world.carole, base.organization_id)
    (shown,) = client.get(f"/api/knowledge-bases/{base.id}/drive-mounts").json()["mounts"]
    limit: str | None = shown["limit_reached"]
    return limit


def nested(fake_drive: FakeDrive, parent: DriveItem, levels: int) -> DriveItem:
    """A folder `levels` levels below `parent`."""
    for level in range(1, levels + 1):
        parent = fake_drive.add_folder(f"Niveau {level}", parent=parent.id)
    return parent


def test_file_count_limit(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-29, FR-30: a folder of five files under a limit of five is whole; the sixth is not
    added, nothing is deleted, and the mount says why."""
    world, folder = drive_world, drive_world.drive.private_folder
    contents = [files.pdf(i) for i in range(6)]
    answers = {hashlib.sha256(c).hexdigest(): simple_document() for c in contents}
    limit = {"drive_max_files_per_mount": 5}
    for i in range(5):
        fake_drive.add_file(f"{i}.pdf", parent=folder.id, content=contents[i])
    mount = carole_mounts(world, folder)
    run_worker_until_idle(world, reader=FakeReader(answers), settings=limit)
    five = documents_of(world, mount)
    assert [d["status"] for d in five.values()] == ["indexed"] * 5
    assert limit_reached(world, mount) is None

    # In a sub-folder: it is the whole mount that is counted.
    sub = fake_drive.add_folder("Sous-dossier", parent=folder.id)
    fake_drive.add_file("5.pdf", parent=sub.id, content=contents[5])
    world.clock.advance(days=1)
    world.renew_sessions()
    run_worker_until_idle(world, reader=FakeReader(answers), settings=limit)

    assert documents_of(world, mount) == five
    assert limit_reached(world, mount) == "files"


@pytest.mark.parametrize("level", [20, 21])
def test_depth_limit(drive_world: World, fake_drive: FakeDrive, level: int) -> None:
    """AC-29: a file at the 20th level of sub-folders is recorded; at the 21st, its folder is not
    listed, and the mount says why."""
    world, folder = drive_world, drive_world.drive.private_folder
    deepest = nested(fake_drive, folder, level)
    fake_drive.add_file("Profond.pdf", parent=deepest.id, content=files.pdf(1))
    mount = carole_mounts(world, folder)

    world.sync()

    assert len(documents_of(world, mount)) == (1 if level == 20 else 0)
    assert limit_reached(world, mount) == (None if level == 20 else "depth")
    asked = [r for r in fake_drive.requests if deepest.id in r.params.get("q", "")]
    assert len(asked) == (1 if level == 20 else 0)


def test_operator_limit_applies(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-29, FR-30: the limits are the operator's; lowered afterwards, they delete nothing of
    what is already in the base, and raised again, they no longer show."""
    world, folder = drive_world, drive_world.drive.private_folder
    deep = nested(fake_drive, folder, 3)
    for i, parent in enumerate((folder, deep)):
        fake_drive.add_file(f"{i}.pdf", parent=parent.id, content=files.pdf(i))
    mount = carole_mounts(world, folder)
    world.sync(drive_max_folder_depth=3)
    before = documents_of(world, mount)
    assert (len(before), limit_reached(world, mount)) == (2, None)

    for limits, shown in (
        ({"drive_max_folder_depth": 1}, "depth"),
        ({"drive_max_folder_depth": 1, "drive_max_files_per_mount": 1}, "depth"),
        ({}, None),
    ):
        reconcile(world)
        world.sync(**limits)
        assert documents_of(world, mount) == before
        assert limit_reached(world, mount) == shown


def test_drive_homonyms_and_identical_contents_coexist(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-27, FR-29: a file of Drive is its identifier, not its name nor its content: two
    « Note.pdf » with the same content, told apart by their path, live next to an uploaded one;
    a second upload is still refused (AC-28 of spec 004)."""
    world, drive, content = drive_world, drive_world.drive, files.pdf(1)
    sub = fake_drive.add_folder("Archives", parent=drive.private_folder.id)
    notes = [
        fake_drive.add_file("Note.pdf", parent=parent.id, content=content)
        for parent in (drive.private_folder, sub)
    ]
    mount = carole_mounts(world, drive.private_folder)
    carole = world.client_as(world.carole, world.acme)
    reader = FakeReader({hashlib.sha256(content).hexdigest(): simple_document()})

    run_worker_until_idle(world, reader=reader)
    uploaded = upload(carole, world.contrats, "Note.pdf", content)
    assert uploaded.status_code == 201, uploaded.text
    run_worker_until_idle(world, reader=reader)
    world.clock.advance(days=1)
    run_worker_until_idle(world, reader=reader)

    rows = world.worker_query(world.acme, "SELECT name, status, sha256 FROM documents")
    digest = hashlib.sha256(content).hexdigest()
    assert rows == [{"name": "Note.pdf", "status": "indexed", "sha256": digest}] * 3
    items = items_of(world, mount)
    root = drive.private_folder.name
    assert [items[note.id]["path"] for note in notes] == [[root], [root, "Archives"]]
    world.renew_sessions()
    carole = world.client_as(world.carole, world.acme)
    again = upload(carole, world.contrats, "Note.pdf", content)
    assert (again.status_code, again.json()) == (409, DUPLICATE_NAME)


# --- T037: the changes journal ---

FOLDER_A = Folder("folder-aaaa", "A", 1, ("Racine",))
FOLDER_B = Folder("folder-bbbb", "B", 1, ("Racine",))


def google_file(**changed: Any) -> dict[str, Any]:
    """A file of A as the journal gives it."""
    permission = {"type": "user", "emailAddress": "eve@acme.example", "role": "reader"}
    file = {
        **{"id": "file-000001", "name": "Note.pdf", "mimeType": "application/pdf"},
        **{"parents": [FOLDER_A.file_id], "trashed": False, "size": "10", "md5Checksum": "v1"},
        "permissions": [permission],
    }
    return file | changed


def recorded(**changed: Any) -> SimpleNamespace:
    """The row of that file, up to date."""
    row = {
        **{"file_id": "file-000001", "kind": "file", "name": "Note.pdf", "skip_reason": None},
        **{"mime_type": "application/pdf", "size_bytes": 10, "remote_version": "v1"},
        **{"parent_file_id": FOLDER_A.file_id, "depth": 2, "path": ["Racine", "A"]},
        **{"acl_emails": ["eve@acme.example"], "acl_uncertain": False},
    }
    return SimpleNamespace(**(row | changed))


@pytest.mark.parametrize(
    ("change", "known", "expected"),
    [
        ({"file": google_file()}, False, {"add"}),
        ({"file": google_file(md5Checksum="v2")}, True, {"content"}),
        ({"file": google_file(name="Autre.pdf")}, True, {"place"}),
        ({"file": google_file(parents=[FOLDER_B.file_id])}, True, {"place"}),
        ({"file": google_file(permissions=[{"type": "anyone"}])}, True, {"shares"}),
        ({"file": google_file(trashed=True)}, True, Delete("file-000001")),
        ({"removed": True}, True, Leave("file-000001")),
        ({"file": google_file(parents=["folder-zzzz"])}, True, Leave("file-000001")),
        ({"removed": True}, False, None),
        ({"file": google_file(mimeType=SHORTCUT)}, False, None),
        ({"file": google_file(parents=["folder-zzzz"])}, False, None),
    ],
    ids=[
        *("ajout", "contenu", "nom", "deplacement", "partages", "corbeille", "suppression"),
        *("sortie", "removed", "raccourci", "hors_perimetre"),
    ],
)
def test_change_actions_are_pure(change: dict[str, Any], known: bool, expected: Any) -> None:
    """Step 4 of the plan: what a change of the journal asks for, without any reading of a file
    for a new name, a new place or new shares."""
    folders = {folder.file_id: folder for folder in (FOLDER_A, FOLDER_B)}
    action = drive_mirror.action_for(
        {"fileId": "file-000001", "removed": False} | change,
        known=known,
        folders=folders,
        max_file_bytes=1_000,
    )
    if not isinstance(action, Put):
        assert action == expected
        return
    assert "file" in change
    shares = drive_mirror.copied_shares(change["file"]["permissions"])
    entry = drive_mirror.replace(action.entry, shares=shares)
    row = recorded() if known else None
    assert drive_mirror.effects(row, entry, folders[action.parents[0]]) == expected


def due_tomorrow(world: World) -> None:
    """The next daily synchronization."""
    world.clock.advance(days=1)
    world.renew_sessions()


def test_only_content_changes_are_read(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-19: of ten files, one has a new content, another a new name, a third other shares: only
    the first is asked for, read and embedded; the seven others are not rewritten."""
    world, folder = drive_world, drive_world.drive.private_folder
    contents = [files.pdf(i) for i in range(11)]
    answers = {
        hashlib.sha256(c).hexdigest(): simple_document(f"{i}") for i, c in enumerate(contents)
    }
    items = [
        fake_drive.add_file(f"{i}.pdf", parent=folder.id, content=contents[i]) for i in range(10)
    ]
    edited, renamed, shared, *others = items
    mount = carole_mounts(world, folder)
    run_worker_until_idle(world, reader=FakeReader(answers))
    before, rows = documents_of(world, mount), items_of(world, mount)
    due_tomorrow(world)
    fake_drive.set_content(edited.id, contents[10])
    fake_drive.rename(renamed.id, "Nouveau nom.pdf")
    fake_drive.share(shared.id, user=world.frank.email)
    fake_drive.clear_requests()

    reader = FakeReader(answers)
    run_worker_until_idle(world, reader=reader)

    assert [digest for digest, _ in reader.calls] == [hashlib.sha256(contents[10]).hexdigest()]
    assert [r.file_id for r in read_contents(fake_drive)] == [edited.id]
    assert "files.list" not in {r.operation for r in fake_drive.requests}
    after, updated = documents_of(world, mount), items_of(world, mount)
    assert after[edited.id]["indexed_at"] == world.now
    assert after[renamed.id]["name"] == "Nouveau nom.pdf"
    assert after[renamed.id]["indexed_at"] == before[renamed.id]["indexed_at"]
    assert world.frank.email in updated[shared.id]["acl_emails"]
    assert after[shared.id] == before[shared.id]
    for other in others:
        assert (after[other.id], updated[other.id]) == (before[other.id], rows[other.id])
    done = completed(world)
    assert [done[key] for key in ("added", "modified", "moved", "shares_updated", "deleted")] == [
        *(0, 1, 1, 1, 0)
    ]


def test_sync_follows_additions_deletions_moves_and_lost_access(
    drive_world: World, fake_drive: FakeDrive, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-21, FR-56: what left the folder leaves the base for good, with the closed reason the
    journal tells; a file that moved inside it stays the same document."""
    world, folder = drive_world, drive_world.drive.private_folder
    caplog.set_level(logging.DEBUG)
    contents = [files.pdf(i) for i in range(9)]
    answers = {hashlib.sha256(c).hexdigest(): simple_document() for c in contents}
    archives = fake_drive.add_folder("Archives", parent=folder.id)
    outside = fake_drive.add_folder("Ailleurs", owner=world.carole.email)
    trashed, deleted, gone, moved, lost, kept = (
        fake_drive.add_file(f"ZEBULON-{i}.pdf", parent=folder.id, content=contents[i])
        for i in range(6)
    )
    mount = carole_mounts(world, folder)
    run_worker_until_idle(world, reader=FakeReader(answers))
    before = documents_of(world, mount)
    due_tomorrow(world)
    added = fake_drive.add_file("Ajout.pdf", parent=folder.id, content=contents[6])
    below = fake_drive.add_file("Dessous.pdf", parent=archives.id, content=contents[7])
    new_folder = fake_drive.add_folder("Nouveau", parent=archives.id)
    deep = fake_drive.add_file("Profond.pdf", parent=new_folder.id, content=contents[8])
    fake_drive.trash(trashed.id)
    fake_drive.delete(deleted.id)
    fake_drive.move(gone.id, outside.id)
    fake_drive.move(moved.id, archives.id)
    fake_drive.revoke_access(lost.id, world.carole.email)

    reader = FakeReader(answers)
    run_worker_until_idle(world, reader=reader)

    after = documents_of(world, mount)
    assert set(after) == {f.id for f in (moved, kept, added, below, deep)}
    assert {d["status"] for d in after.values()} == {"indexed"}
    assert len(reader.calls) == 3
    assert after[moved.id]["id"] == before[moved.id]["id"]
    assert after[moved.id]["indexed_at"] == before[moved.id]["indexed_at"]
    assert items_of(world, mount)[moved.id]["path"] == [folder.name, "Archives"]
    assert items_of(world, mount)[deep.id]["path"] == [folder.name, "Archives", "Nouveau"]
    chunks = world.worker_query(world.acme, "SELECT DISTINCT document_id FROM chunks")
    assert {c["document_id"] for c in chunks} == {d["id"] for d in after.values()}

    audit = world.audit(world.acme)
    reasons = {
        e["details"]["document_id"]: e["details"]["reason"]
        for e in audit
        if e["action"] == "drive_document.deleted"
    }
    assert reasons == {
        str(before[trashed.id]["id"]): "removed_in_drive",
        **{str(before[f.id]["id"]): "out_of_scope" for f in (deleted, gone, lost)},
    }
    done = completed(world)
    assert (done["added"], done["moved"], done["deleted"]) == (3, 1, 4)
    written = repr(audit) + "".join(f"{r.getMessage()} {r.__dict__!r}" for r in caplog.records)
    assert not [name for name in ("ZEBULON", "Archives", "Ailleurs") if name in written]


def test_folder_changes_follow_the_whole_subtree(drive_world: World, fake_drive: FakeDrive) -> None:
    """FR-20: folders renamed, moved, crossed, brought in, taken out. Each file keeps its document
    and is not read again as long as it stays somewhere in the folder, whatever the order in
    which the journal tells it."""
    world, folder = drive_world, drive_world.drive.private_folder
    outer = fake_drive.add_folder("Dehors", parent=folder.id)
    inner = fake_drive.add_folder("Dedans", parent=outer.id)
    leaving = fake_drive.add_folder("Partant", parent=folder.id)
    note, other, left = (
        fake_drive.add_file(f"{i}.pdf", parent=parent.id, content=files.pdf(i))
        for i, parent in enumerate((inner, outer, leaving))
    )
    elsewhere = fake_drive.add_folder("Ailleurs", owner=world.carole.email)
    coming = fake_drive.add_folder("Entrant", parent=elsewhere.id)
    came = fake_drive.add_file("3.pdf", parent=coming.id, content=files.pdf(3))
    mount = carole_mounts(world, folder)
    world.sync()
    before = documents_of(world, mount)

    due_tomorrow(world)
    # « Dedans » now holds « Dehors », itself in a new folder; the journal tells « Dehors » first.
    fake_drive.move(inner.id, folder.id)
    fake_drive.move(outer.id, inner.id)
    new = fake_drive.add_folder("Nouveau", parent=folder.id)
    fake_drive.move(inner.id, new.id)
    fake_drive.rename(folder.id, "Privé renommé")
    fake_drive.move(leaving.id, elsewhere.id)
    fake_drive.move(coming.id, folder.id)

    for page_size in (None, 1):  # the whole journal at once, then change by change
        if page_size:
            due_tomorrow(world)
            fake_drive.move(inner.id, folder.id)
            fake_drive.rename(new.id, "Encore")
            fake_drive.move(new.id, inner.id)
            fake_drive.move(outer.id, new.id)
            fake_drive.rename(inner.id, "Dedans 2")
        world.sync(drive_handler=paged(fake_drive, page_size))
        after = documents_of(world, mount)
        assert set(after) == {note.id, other.id, came.id}
        assert after[note.id]["id"] == before[note.id]["id"]
        assert after[other.id]["id"] == before[other.id]["id"]
        for item_id, row in items_of(world, mount).items():
            chain = [f.name for f in reversed(fake_drive.ancestors(fake_drive.item(item_id)))]
            assert row["path"] == chain[1:], item_id  # without « My Drive »
            assert row["depth"] == len(row["path"])
    assert left.id not in items_of(world, mount)


def paged(fake_drive: FakeDrive, size: int | None) -> Any:
    """The fake Drive, its lists cut in pages of `size`."""

    def handler(request: httpx.Request) -> httpx.Response:
        if size is not None and "pageSize" in request.url.params:
            url = request.url.copy_set_param("pageSize", str(size))
            request = httpx.Request(request.method, url, headers=request.headers)
        return fake_drive.handler(request)

    return handler


def test_folder_lost_while_changes_are_read_deletes_nothing(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-17: the folder itself is lost, or put in the trash, once it was opened: the journal then
    tells the end of every file. The mount is suspended, its documents stay."""
    world, folder = drive_world, drive_world.drive.shared_folder
    mount = carole_mounts(world, folder)
    world.sync()
    before = documents_of(world, mount)
    due_tomorrow(world)

    def lose(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/changes"):
            fake_drive.trash(folder.id)
            fake_drive.revoke_access(drive_world.drive.archives.id, world.carole.email)
        return fake_drive.handler(request)

    world.sync(drive_handler=lose)

    assert documents_of(world, mount) == before
    row = world.mounts(world.acme)[mount.id]
    assert (row["state"], row["suspension_reason"]) == ("suspended", "holder_lost_folder_access")


def test_freed_place_under_the_file_limit_is_used(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-30: a file left out by the limit is in no later change: once a place is free, the folder
    is walked again and the file is added."""
    world, folder = drive_world, drive_world.drive.private_folder
    first, second, third = (
        fake_drive.add_file(f"{i}.pdf", parent=folder.id, content=files.pdf(i)) for i in range(3)
    )
    mount = carole_mounts(world, folder)
    world.sync(drive_max_files_per_mount=2)
    assert (set(documents_of(world, mount)), limit_reached(world, mount)) == (
        {first.id, second.id},
        "files",
    )
    due_tomorrow(world)
    fake_drive.trash(first.id)

    assert world.sync(drive_max_files_per_mount=2) == 1

    assert set(documents_of(world, mount)) == {second.id, third.id}
    assert limit_reached(world, mount) is None


def test_sub_folder_refused_after_its_first_page_leaves_whole(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-20: Google refuses the second page of a sub-folder: what its first page gave, sub-folders
    included, leaves with it, even though this walk saw it."""
    world, folder = drive_world, drive_world.drive.private_folder
    kept = fake_drive.add_file("Reste.pdf", parent=folder.id, content=files.pdf(0))
    sub = fake_drive.add_folder("Perdu", parent=folder.id)
    below = fake_drive.add_folder("0 dessous", parent=sub.id)
    for i, parent in enumerate((below, sub, sub), start=1):
        fake_drive.add_file(f"{i}.pdf", parent=parent.id, content=files.pdf(i))
    mount = carole_mounts(world, folder)
    world.sync()
    assert len(documents_of(world, mount)) == 4
    reconcile(world)
    one_by_one = paged(fake_drive, 1)

    def refuse(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if sub.id in params.get("q", "") and params.get("pageToken") == "page-2":
            return not_found(sub.id)
        answer: httpx.Response = one_by_one(request)
        return answer

    world.sync(drive_handler=refuse)

    assert set(documents_of(world, mount)) == {kept.id}
    assert set(items_of(world, mount)) == {folder.id, kept.id}


# --- T038: idempotence, resuming ---


def whole_state(world: World, mount: Mount) -> dict[str, list[dict[str, Any]]]:
    """Every row of the mirror, of the documents and of their passages; not the generation, which
    only tells which walk saw a file last."""
    org = mount.knowledge_base.organization_id
    state = {
        table: world.worker_query(org, f"SELECT * FROM {table} ORDER BY id")
        for table in ("drive_items", "documents", "chunks", "ingestion_jobs")
    }
    for row in state["drive_items"]:
        del row["seen_generation"]
    return state


@pytest.mark.parametrize("walk", [False, True], ids=["changements", "parcours"])
def test_sync_without_changes_reads_and_writes_nothing(
    drive_world: World, fake_drive: FakeDrive, walk: bool
) -> None:
    """AC-20: a second synchronization finds everything as it is, by the journal or by a whole
    walk: no content asked for, no vector, no row changed."""
    world, folder = drive_world, drive_world.drive.private_folder
    sub = fake_drive.add_folder("Sous-dossier", parent=folder.id)
    contents = [files.pdf(i) for i in range(3)]
    for i, (parent, content) in enumerate(zip((folder, folder, sub), contents, strict=True)):
        fake_drive.add_file(f"{i}.pdf", parent=parent.id, content=content)
    fake_drive.add_file("ignoré.exe", parent=sub.id, content=files.exe())
    mount = carole_mounts(world, folder)
    answers = {hashlib.sha256(c).hexdigest(): simple_document() for c in contents}
    run_worker_until_idle(world, reader=FakeReader(answers))
    before = whole_state(world, mount)
    assert len(before["chunks"]) == 3
    due_tomorrow(world)
    if walk:
        reconcile(world)
    fake_drive.clear_requests()

    reader = FakeReader({})
    assert run_worker_until_idle(world, reader=reader) == 1  # the mount, no content

    assert (reader.calls, read_contents(fake_drive)) == ([], [])
    assert whole_state(world, mount) == before
    done = completed(world)
    assert not any(done[key] for key in ("added", "modified", "moved", "shares_updated", "deleted"))


class Killed(BaseException):
    """The worker is stopped right there: nothing of it runs any more."""


@pytest.mark.parametrize("stage", ["parcours", "changements", "contenu"])
def test_interrupted_sync_resumes_without_duplicates(
    drive_world: World, fake_drive: FakeDrive, stage: str
) -> None:
    """AC-20: the worker dies at the third page of a walk, at the third page of changes, or in the
    middle of the contents: the next one goes on, and nothing is lost, doubled or read twice."""
    world, folder = drive_world, drive_world.drive.private_folder
    sub = fake_drive.add_folder("Sous-dossier", parent=folder.id)
    contents = [files.pdf(i) for i in range(7)]
    answers = {hashlib.sha256(c).hexdigest(): simple_document(f"{c!r}") for c in contents}
    items = [
        fake_drive.add_file(f"{i}.pdf", parent=(folder, sub)[i % 2].id, content=contents[i])
        for i in range(4)
    ]
    mount = carole_mounts(world, folder)
    pages = paged(fake_drive, 1)
    first, second = FakeReader(answers), FakeReader(answers)
    read = 4
    if stage == "changements":
        run_worker_until_idle(world, reader=FakeReader(answers), drive_handler=pages)
        due_tomorrow(world)
        fake_drive.trash(items.pop(0).id)
        fake_drive.set_content(items[0].id, contents[4])
        items += [
            fake_drive.add_file(f"{i}.pdf", parent=sub.id, content=contents[i]) for i in (5, 6)
        ]
        read = 3
    operation = {"parcours": "/files", "changements": "/changes", "contenu": "media"}[stage]
    asked = 0

    def dies(request: httpx.Request) -> httpx.Response:
        nonlocal asked
        told = request.url.params.get("alt") or request.url.path
        asked += told.endswith(operation)
        if asked == 3:
            raise Killed()
        answer: httpx.Response = pages(request)
        return answer

    with pytest.raises(Killed):
        run_worker_until_idle(world, reader=first, drive_handler=dies)
    world.clock.advance(hours=1)  # the leases are over
    run_worker_until_idle(world, reader=second, drive_handler=pages)

    documents = documents_of(world, mount)
    assert {i: d["status"] for i, d in documents.items()} == {f.id: "indexed" for f in items}
    assert len(first.calls) + len(second.calls) == read
    state = whole_state(world, mount)
    assert len(state["chunks"]) == len(items)
    assert state["ingestion_jobs"] == []
    deletions = [e for e in world.audit(world.acme) if e["action"] == "drive_document.deleted"]
    assert len(deletions) == (stage == "changements")
    # A synchronization without interruption finds nothing to change.
    reconcile(world)
    run_worker_until_idle(world, reader=FakeReader({}))
    assert whole_state(world, mount) == state


def test_refused_page_token_triggers_reconciliation(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """P7: Google no longer knows the token of the journal: the whole folder is walked, from a new
    token, and only what changed is written."""
    world, folder = drive_world, drive_world.drive.private_folder
    kept, gone = (
        fake_drive.add_file(f"{i}.pdf", parent=folder.id, content=files.pdf(i)) for i in range(2)
    )
    mount = carole_mounts(world, folder)
    world.sync()
    before = documents_of(world, mount)
    old_token = world.mounts(world.acme)[mount.id]["page_token"]
    due_tomorrow(world)
    fake_drive.trash(gone.id)
    added = fake_drive.add_file("2.pdf", parent=folder.id, content=files.pdf(2))
    fake_drive.expire_page_tokens()

    assert world.sync() == 1

    after = documents_of(world, mount)
    assert set(after) == {kept.id, added.id}
    assert after[kept.id]["id"] == before[kept.id]["id"]
    row = world.mounts(world.acme)[mount.id]
    assert (row["state"], row["reconcile_pending"]) == ("active", False)
    assert row["page_token"] not in (None, old_token)
    assert row["last_success_at"] == world.now


# --- T040: failures and quotas of Google ---


def delays(world: World) -> list[dict[str, Any]]:
    audit = world.audit(world.acme)
    return [e["details"] for e in audit if e["action"] == "drive_mount.sync_delayed"]


def test_quota_and_outage_delay_without_loss(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-26, FR-28: quota exceeded at the second page of changes, then Google unreachable: nothing
    is deleted, what was written stays with its page token, and the mount waits longer each time.
    Then the synchronization goes on from there, and the delay starts again from its beginning."""
    world, folder = drive_world, drive_world.drive.private_folder
    gone, kept = (
        fake_drive.add_file(f"{i}.pdf", parent=folder.id, content=files.pdf(i)) for i in range(2)
    )
    mount = carole_mounts(world, folder)
    world.sync()
    assert delays(world) == []
    due_tomorrow(world)
    added = fake_drive.add_file("2.pdf", parent=folder.id, content=files.pdf(2))
    fake_drive.trash(gone.id)
    pages, asked = paged(fake_drive, 1), 0

    def over_quota(request: httpx.Request) -> httpx.Response:
        nonlocal asked
        asked += request.url.path.endswith("/changes")
        if asked == 2:
            fake_drive.fail("quota_429", times=1)
        answer: httpx.Response = pages(request)
        return answer

    assert world.sync(drive_handler=over_quota) == 1

    def check(count: int, minutes: int) -> None:
        row = world.mounts(world.acme)[mount.id]
        assert (row["state"], row["delay_count"]) == ("active", count)
        assert row["delayed_until"] == world.now + timedelta(minutes=minutes)
        assert (row["sync_lease_token"], row["page_token"]) == (None, token)
        assert set(documents_of(world, mount)) == {gone.id, kept.id, added.id}
        assert len(delays(world)) == count
        fake_drive.clear_requests()
        assert world.sync() == 0  # not before the delay
        assert fake_drive.requests == []

    token = world.mounts(world.acme)[mount.id]["page_token"]
    check(1, 5)
    details = delays(world)[0]
    assert details["knowledge_base_id"] == str(world.contrats.id)
    assert (details["added"], details["deleted"], details["in_error"]) == (1, 0, 0)

    world.clock.advance(minutes=5)
    fake_drive.fail("network")
    assert world.sync() == 1
    check(2, 10)

    fake_drive.clear_faults()
    world.clock.advance(minutes=10)
    assert world.sync() == 1
    assert set(documents_of(world, mount)) == {kept.id, added.id}
    row = world.mounts(world.acme)[mount.id]
    assert (row["delayed_until"], row["delay_count"]) == (None, 0)
    assert row["last_success_at"] == world.now
    assert completed(world)["deleted"] == 1


@pytest.mark.parametrize("reason", ["dailyLimitExceeded", "accessNotConfigured", None])
@pytest.mark.parametrize("place", ["dossier_branche", "sous_dossier"])
def test_quota_or_setting_of_google_is_no_loss_of_access(
    drive_world: World, fake_drive: FakeDrive, place: str, reason: str | None
) -> None:
    """T078 (AC-26, FR-28): the daily quota is spent, or an administrator changes a setting: Google
    answers 403 for the folder, or for one inside. The synchronization is delayed; the mount is not
    suspended, and no document leaves the base. Google answers again: up to date."""
    world, folder = drive_world, drive_world.drive.private_folder
    inside = fake_drive.add_folder("Sous-dossier", parent=folder.id)
    kept = [
        fake_drive.add_file(f"{i}.pdf", parent=parent.id, content=files.pdf(i))
        for i, parent in enumerate((folder, inside))
    ]
    mount = carole_mounts(world, folder)
    world.sync()
    due_tomorrow(world)
    kept.append(fake_drive.add_file("2.pdf", parent=folder.id, content=files.pdf(2)))
    fake_drive.expire_page_tokens()  # the whole folder is walked again
    if place == "dossier_branche":
        fake_drive.fail("refused", operation="files.get", file_id=folder.id, reason=reason)

    def google(request: httpx.Request) -> httpx.Response:
        if place == "sous_dossier" and inside.id in request.url.params.get("q", ""):
            fake_drive.fail("refused", reason=reason, times=1)
        return fake_drive.handler(request)

    assert world.sync(drive_handler=google) == 1

    row = world.mounts(world.acme)[mount.id]
    assert (row["state"], row["suspension_reason"], row["purge_at"]) == ("active", None, None)
    assert row["delayed_until"] == world.now + timedelta(minutes=5)
    assert set(documents_of(world, mount)) >= {item.id for item in kept[:2]}
    assert len(delays(world)) == 1

    fake_drive.clear_faults()
    world.clock.advance(minutes=5)
    assert world.sync() == 1
    row = world.mounts(world.acme)[mount.id]
    assert (row["delayed_until"], row["last_success_at"]) == (None, world.now)
    assert set(documents_of(world, mount)) == {item.id for item in kept}


def test_delayed_status_shows_retry_at(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-26 (FR-24): during the first synchronization already, Eve sees « delayed » and when Google
    is asked again; then « up to date »."""
    world, folder = drive_world, drive_world.drive.private_folder
    carole_mounts(world, folder)
    fake_drive.fail("server_error", operation="files.list", times=1)
    world.sync()
    eve = world.client_as(world.eve, world.acme)

    (shown,) = listed(eve, world.contrats)
    assert (shown["status"], shown["last_success_at"]) == ("delayed", None)
    assert datetime.fromisoformat(shown["retry_at"]) == world.now + timedelta(minutes=5)

    world.clock.advance(minutes=5)
    world.sync()
    (shown,) = listed(eve, world.contrats)
    assert (shown["status"], shown["retry_at"]) == ("up_to_date", None)


# --- T043: what a person may find of the synchronized files ---


def texts_found_by(world: World, person: Person, query: str) -> set[str]:
    """The passages of « Contrats » that the search lets out for `person`, whose Drive account is
    connected; before any live check."""

    async def run() -> set[str]:
        engine = create_test_engine(poolclass=NullPool)
        try:
            async with request_transaction(engine) as db:
                await db.set_user(person.id, person.email)
                await db.set_organization(world.acme)
                vector = world.embedder.embed_query(query)
                found = await search.search(
                    db,
                    person.id,
                    [world.contrats.id],
                    vector,
                    world.embedder.model_id,
                    20,
                    query_text=query,
                    drive=search.DriveReader(person.email),
                )
                return {passage.text for passage in found}
        finally:
            await engine.dispose()

    with asyncio.Runner(loop_factory=selector_loop_factory) as runner:
        return runner.run(run())


def test_external_owner_file_is_indexed_under_intersection(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-34: a file of the folder that belongs to an account outside Acme is indexed like the
    others, and only comes out for whom it is shared with."""
    world, folder = drive_world, drive_world.drive.private_folder
    content = files.pdf(1)
    note = fake_drive.add_file(
        "Note partenaire.pdf", parent=folder.id, owner="ext@partenaire.example", content=content
    )
    mount = carole_mounts(world, folder)
    reader = FakeReader({hashlib.sha256(content).hexdigest(): simple_document("Note externe")})
    run_worker_until_idle(world, reader=reader)

    assert documents_of(world, mount)[note.id]["status"] == "indexed"
    assert texts_found_by(world, world.carole, "Note externe") == {"Note externe"}
    assert texts_found_by(world, world.eve, "Note externe") == set()

    due_tomorrow(world)
    fake_drive.share(note.id, user=world.eve.email)
    run_worker_until_idle(world, reader=reader)
    assert texts_found_by(world, world.eve, "Note externe") == {"Note externe"}
    assert len(reader.calls) == 1
