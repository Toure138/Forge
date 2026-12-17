"""Synchronizing the mounted Drive folders (spec 006, T032 to T036; FR-17 to FR-36; plan
« Synchronisation »).

The real worker on `forge_test`, with the fake Drive and the test clock. Fixture `drive_world`:
Carole, Owner of « Contrats », can mount « Contrats partagés ». `world.sync()` synchronizes the
due mounts without reading any content: their documents stay « pending ».
"""

import hashlib
import logging
from datetime import timedelta
from typing import Any

import httpx
import pytest

from tests.api.test_documents_upload import DUPLICATE_NAME, upload
from tests.corpus.drive.generate_corpus import ACCOUNTS, LEGAL_GROUP, TRAPPED_NAMES
from tests.factories import Mount, World
from tests.fakes import files
from tests.fakes.drive import DOCUMENT, FORM, DriveItem, DriveRequest, FakeDrive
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
