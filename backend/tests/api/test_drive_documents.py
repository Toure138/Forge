"""The documents of a mounted Drive folder, seen from the platform (spec 006, T034, T052, T053;
FR-15, FR-30, FR-49, FR-61)."""

import uuid
from typing import Any

import pytest

from app.ingestion.reader import ReadError
from tests.api.test_documents_upload import upload
from tests.api.test_drive_intersection import checks_of, index_drive, nobody_file, spec_files
from tests.factories import Mount, Person, SeededFile, World
from tests.fakes import files
from tests.fakes.drive import FakeDrive
from tests.fakes.google import FakeGoogle
from tests.fakes.reader import FakeReader, simple_document
from tests.ingestion.conftest import run_worker_until_idle
from tests.ingestion.test_drive_content import kept_files, sha256, states
from tests.ingestion.test_drive_sync import carole_mounts, documents_of


@pytest.mark.parametrize("case", ["indexe", "en_erreur"])
def test_no_copy_of_drive_files_remains(
    drive_world: World, fake_drive: FakeDrive, case: str
) -> None:
    """AC-48: once the file is read, or refused by the reader, no copy of it is left anywhere on
    the platform, and its original cannot be downloaded."""
    world, folder = drive_world, drive_world.drive.private_folder
    content = files.pdf(1)
    item = fake_drive.add_file("Note.pdf", parent=folder.id, content=content)
    mount = carole_mounts(world, folder)
    answer = simple_document() if case == "indexe" else ReadError("password_protected")

    run_worker_until_idle(world, reader=FakeReader({sha256(content): answer}))

    expected = ("indexed", None) if case == "indexe" else ("error", "password_protected")
    assert states(world, mount) == {item.id: expected}
    assert kept_files(world) == []
    carole = world.client_as(world.carole, world.acme)
    document = documents_of(world, mount)[item.id]["id"]
    original = f"/api/knowledge-bases/{world.contrats.id}/documents/{document}/original"
    assert carole.get(original).status_code == 404


# --- T052: the uploaded documents, the deletion, the original, the quota ---


def documents_url(world: World) -> str:
    return f"/api/knowledge-bases/{world.contrats.id}/documents"


def test_document_list_holds_uploads_only(drive_world: World) -> None:
    """FR-61 (precision 5): the list of the base holds the uploaded documents only, each marked
    so; the counts too. A Drive document is in neither, even for who can open it."""
    world = drive_world
    world.connect_drive(world.eve)
    uploaded = world.document(world.contrats, "Note interne.pdf", "indexed")
    spec_files(world)

    for person in (world.carole, world.eve):
        page = world.client_as(person, world.acme).get(documents_url(world)).json()
        assert [(d["id"], d["source"]) for d in page["items"]] == [(str(uploaded), "upload")]
        assert page["counts"] == {"pending": 0, "processing": 0, "indexed": 1, "error": 0}
        assert page["next_before"] is None


def test_drive_document_cannot_be_deleted_individually(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-16, FR-15: whoever may open « Tarifs » is told that a Drive document is not deleted from
    Forge; whoever may not (Frank, Editor, connected; or not connected) gets the answer of an
    unknown document; Eve, Reader, is refused as before. Nothing is deleted, nothing but the
    refusal of the permission is audited, and each is asked with their own token."""
    world = drive_world
    for person in (world.carole, world.frank):
        world.connect_drive(person)
    world.execute(
        world.acme,
        "UPDATE knowledge_base_members SET role = 'editor' WHERE user_id = %s",
        world.frank.id,
    )
    tariffs = nobody_file(world, fake_drive, "Tarifs partagés.pdf")  # the SQL lets all through
    indexed = index_drive(world, [(tariffs, "Montant ZORGLUB des tarifs")])
    url = f"{documents_url(world)}/{indexed.documents[tariffs.id]}"
    unknown = f"{documents_url(world)}/{uuid.uuid4()}"
    before = world.audit(world.acme)
    fake_drive.clear_requests()

    carole = world.client_as(world.carole, world.acme)
    refused = carole.delete(url)
    assert refused.status_code == 409
    assert refused.json()["code"] == "drive_document_not_deletable"
    assert "Tarifs" not in refused.text
    frank = world.client_as(world.frank, world.acme)
    hidden = frank.delete(url)
    assert (hidden.status_code, hidden.json()) == (404, frank.delete(unknown).json())
    assert checks_of(fake_drive) == [
        (world.carole.email, tariffs.id),
        (world.frank.email, tariffs.id),
    ]
    world.forget_drive(world.carole)
    hidden = carole.delete(url)
    assert (hidden.status_code, hidden.json()) == (404, carole.delete(unknown).json())

    assert world.audit(world.acme) == before
    rows = world.query(world.acme, "SELECT id FROM documents WHERE drive_item_id IS NOT NULL")
    assert [row["id"] for row in rows] == [indexed.documents[tariffs.id]]
    assert world.client_as(world.eve, world.acme).delete(url).status_code == 403


def test_drive_original_download_is_refused(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-48, FR-49 (precision 7): the original of a Drive document answers as an unknown document,
    for everybody, without asking Google; even if a file of that name were on the disk."""
    world = drive_world
    world.connect_drive(world.carole)
    indexed = spec_files(world)
    document = indexed.documents[world.drive.framework_contract.id]
    assert world.store is not None
    staging = world.store.new_staging_path()
    staging.write_bytes(b"Contrat-cadre")
    world.store.put_from_staging(staging, world.acme, document)
    fake_drive.clear_requests()

    client = world.client_as(world.carole, world.acme)
    response = client.get(f"{documents_url(world)}/{document}/original")
    unknown = client.get(f"{documents_url(world)}/{uuid.uuid4()}/original")

    assert (response.status_code, response.json()) == (404, unknown.json())
    assert checks_of(fake_drive) == []


def test_drive_documents_do_not_use_storage_quota(drive_world: World) -> None:
    """AC-29, FR-30: the quota of the organization counts the stored originals: Drive documents,
    of which no copy is kept, take nothing of it."""
    world = drive_world
    indexed = spec_files(world)
    content = files.pdf(1)
    world.worker_execute(
        world.acme,
        "UPDATE documents SET size_bytes = %s WHERE id = ANY(%s)",
        len(content),
        list(indexed.documents.values()),
    )
    client = world.client_as(
        world.carole,
        world.acme,
        settings={
            "organization_storage_quota_bytes": len(content),
            "attachment_personal_quota_bytes": len(content),
        },
    )

    assert upload(client, world.contrats, "Note.pdf", content).status_code == 201
    full = upload(client, world.contrats, "Autre.pdf", files.pdf(2))
    assert (full.status_code, full.json()["code"]) == (409, "storage_full")


# --- T053: the files of a mount, the link « open in Drive » ---


def files_url(world: World, mount: Mount) -> str:
    return f"/api/knowledge-bases/{world.contrats.id}/drive-mounts/{mount.id}/files"


def files_page(world: World, person: Person, mount: Mount, **params: int) -> dict[str, Any]:
    response = world.client_as(person, world.acme).get(files_url(world, mount), params=params)
    assert response.status_code == 200, response.text
    page: dict[str, Any] = response.json()
    return page


def mounts_seen(world: World, person: Person) -> list[tuple[str, int]]:
    """The mounts of « Contrats » as `person` sees them: folder and indexed files."""
    url = f"/api/knowledge-bases/{world.contrats.id}/drive-mounts"
    mounts = world.client_as(person, world.acme).get(url).json()["mounts"]
    return [(m["folder_name"], m["counts"]["indexed"]) for m in mounts]


def test_drive_file_list_obeys_intersection(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-49, FR-61: Eve sees the four files she may open, with path and status, not the
    amendment; Bob (Reader added as administrator, nothing shared with him) and Frank see no name.
    All see the folder's name and the counters. The checks are made with each one's own token and
    serve five minutes."""
    world, d = drive_world, drive_world.drive
    world.add_kb_member(world.contrats, world.bob, "reader")
    for person in (world.eve, world.bob, world.frank):
        world.connect_drive(person)
    indexed = spec_files(world)
    fake_drive.clear_requests()

    page = files_page(world, world.eve, indexed.mount)

    shared = ["Contrats partagés"]
    seen = [(f["name"], f["path"], f["status"], f["document_id"]) for f in page["files"]]
    assert seen == [
        (item.name, path, "indexed", str(indexed.documents[item.id]))
        for item, path in (
            (d.framework_contract, shared),
            (d.badges, shared),
            (d.tariffs, shared),
            (d.old_contract, [*shared, "Archives"]),
        )
    ]
    assert (page["next_offset"], page["drive_notice"]) == (None, None)
    # The amendment, whose copied rights name Carole only, is not even asked about.
    visible = [(world.eve.email, i.id) for i in (d.framework_contract, d.badges, d.tariffs)]
    assert sorted(checks_of(fake_drive)) == sorted([*visible, (world.eve.email, d.old_contract.id)])
    assert "Avenant" not in str(page)

    fake_drive.clear_requests()
    assert files_page(world, world.eve, indexed.mount) == page
    assert checks_of(fake_drive) == []  # within five minutes
    world.clock.advance(minutes=5, seconds=1)
    fake_drive.unshare(d.tariffs.id, world.eve.email)
    names = [f["name"] for f in files_page(world, world.eve, indexed.mount)["files"]]
    assert names == [d.framework_contract.name, d.badges.name, d.old_contract.name]

    for person in (world.bob, world.frank):
        page = files_page(world, person, indexed.mount)
        assert page == {"files": [], "next_offset": None, "drive_notice": None}
    for person in (world.eve, world.bob, world.frank):
        assert mounts_seen(world, person) == [("Contrats partagés", 5)]


@pytest.mark.parametrize("state", ["non_connecte", "a_renouveler", "non_configure"])
def test_drive_file_list_needs_a_usable_connection(
    drive_world: World, fake_drive: FakeDrive, state: str
) -> None:
    """FR-35, FR-43: without a usable connection, no name, and the reason."""
    world = drive_world
    if state != "non_connecte":
        status = "reconnect_required" if state == "a_renouveler" else "connected"
        world.connect_drive(world.eve, status=status)
    indexed = spec_files(world)
    fake_drive.clear_requests()
    settings = {"drive_token_encryption_key": None} if state == "non_configure" else {}
    client = world.client_as(world.eve, world.acme, settings=settings)

    page = client.get(files_url(world, indexed.mount)).json()

    notice = {
        "non_connecte": "drive_not_connected",
        "a_renouveler": "drive_reconnect_required",
        "non_configure": "drive_unavailable",
    }[state]
    assert page == {"files": [], "next_offset": None, "drive_notice": notice}
    assert fake_drive.requests == []


@pytest.mark.parametrize("readable", [True, False], ids=["fichier_lisible", "rien_pour_elle"])
def test_drive_file_list_sees_an_access_withdrawn_at_google(
    drive_world: World, fake_google: FakeGoogle, readable: bool
) -> None:
    """AC-7, FR-43 (T077): Eve withdrew the access in her Google account while the application holds
    her access token: her list is empty and says to renew the connection, whether or not a file was
    for her; a file is not opened either."""
    world = drive_world
    world.connect_drive(world.eve)
    item = world.drive.framework_contract if readable else world.drive.amendment
    indexed = index_drive(world, [(item, "Texte")])
    eve = world.client_as(world.eve, world.acme)
    before = eve.get(files_url(world, indexed.mount)).json()
    assert (len(before["files"]), before["drive_notice"]) == (int(readable), None)

    fake_google.revoke_grants_of(world.google_account(world.eve))
    world.clock.advance(minutes=5, seconds=1)

    after = eve.get(files_url(world, indexed.mount))
    assert (after.status_code, after.json()) == (
        200,
        {"files": [], "next_offset": None, "drive_notice": "drive_reconnect_required"},
    )


def test_drive_file_list_pages_by_position(drive_world: World, fake_drive: FakeDrive) -> None:
    """FR-41, FR-61 (P14): a page reads 20 files at most and asks Google as many times at most;
    `next_offset` advances by the files read, whether shown or not, and names nothing; an ignored
    file and one in error follow the same rule."""
    world = drive_world
    world.connect_drive(world.eve)
    folder = world.drive.shared_folder
    mount = world.mount(world.contrats, folder, world.carole)
    for n in range(23):
        item = fake_drive.add_file(f"Fichier {n:02}.pdf", parent=folder.id)
        if n % 2 == 0:
            fake_drive.share(item.id, user=world.eve.email)
        status, reason = {
            2: ("ignored", "unsupported_format"),
            3: ("ignored", "export_failed"),
            4: ("error", "password_protected"),
            5: ("error", "no_text"),
        }.get(n, ("indexed", None))
        world.seed_drive_documents(
            mount, SeededFile(item.name, status=status, reason=reason, file=item)
        )
    fake_drive.clear_requests()

    first = files_page(world, world.eve, mount)

    assert [f["name"] for f in first["files"]] == [f"Fichier {n:02}.pdf" for n in range(0, 20, 2)]
    assert first["next_offset"] == 20
    assert len(checks_of(fake_drive)) == 20
    ignored, error = first["files"][1], first["files"][2]
    assert (ignored["status"], ignored["skip_reason"], ignored["document_id"]) == (
        "ignored",
        "unsupported_format",
        None,
    )
    assert (error["status"], error["error_reason"]) == ("error", "password_protected")

    last = files_page(world, world.eve, mount, offset=20)
    assert [f["name"] for f in last["files"]] == ["Fichier 20.pdf", "Fichier 22.pdf"]
    assert last["next_offset"] is None

    client = world.client_as(world.eve, world.acme)
    for params in ({"limit": 21}, {"limit": 0}, {"offset": -1}):
        assert client.get(files_url(world, mount), params=params).status_code == 422


def test_drive_file_list_of_another_base_or_for_a_non_member(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-46: the mount is looked for in the base of the path only; who does not read the base
    gets the refusal of the base, and Google is asked nothing."""
    world = drive_world
    for person in (world.carole, world.alice):
        world.connect_drive(person)
    other = world.kb("Privée", world.acme, "standard", members={world.carole: "owner"})
    indexed = spec_files(world)
    fake_drive.clear_requests()
    carole = world.client_as(world.carole, world.acme)
    path = f"/api/knowledge-bases/{other.id}/drive-mounts"

    wrong = carole.get(f"{path}/{indexed.mount.id}/files")
    unknown = carole.get(f"{path}/{uuid.uuid4()}/files")

    assert (wrong.status_code, wrong.json()["code"]) == (404, "drive_mount_not_found")
    assert wrong.json() == unknown.json()
    refused = world.client_as(world.alice, world.acme).get(files_url(world, indexed.mount))
    assert (refused.status_code, refused.json()["code"]) == (403, "not_a_knowledge_base_member")
    assert checks_of(fake_drive) == []


def link_url(world: World, document: uuid.UUID) -> str:
    return f"{documents_url(world)}/{document}/drive-link"


@pytest.mark.parametrize("who", ["eve", "frank"])
def test_open_in_drive_after_live_check(
    drive_world: World, fake_drive: FakeDrive, who: str
) -> None:
    """AC-48, FR-49: a live check with the person's own token; Eve gets the identifier of the file,
    Frank « access removed », without it; never an address."""
    world = drive_world
    person = world.people[who]
    world.connect_drive(person)
    item = world.drive.framework_contract
    fake_drive.share(item.id, group="direction@acme.example")  # the SQL lets Frank through
    indexed = spec_files(world)
    fake_drive.clear_requests()

    response = world.client_as(person, world.acme).get(link_url(world, indexed.documents[item.id]))

    assert response.status_code == 200
    assert response.json() == (
        {"status": "available", "file_id": item.id}
        if who == "eve"
        else {"status": "access_removed", "file_id": None}
    )
    assert "http" not in response.text
    assert checks_of(fake_drive) == [(person.email, item.id)]


def test_drive_link_of_what_is_not_mine(drive_world: World, fake_drive: FakeDrive) -> None:
    """FR-35, FR-49: copied rights that do not name the reader, or no connection: « access
    removed » without asking Google; an uploaded, unknown or another base's document: 404."""
    world = drive_world
    world.connect_drive(world.eve)
    uploaded = world.document(world.contrats, "Note interne.pdf", "indexed")
    elsewhere = world.document(world.rh, "Salaires.pdf", "indexed")
    indexed = spec_files(world)
    fake_drive.clear_requests()
    eve = world.client_as(world.eve, world.acme)
    removed = {"status": "access_removed", "file_id": None}

    amendment = indexed.documents[world.drive.amendment.id]
    assert eve.get(link_url(world, amendment)).json() == removed
    frank = world.client_as(world.frank, world.acme)
    contract = indexed.documents[world.drive.framework_contract.id]
    assert frank.get(link_url(world, contract)).json() == removed
    unknown = eve.get(link_url(world, uuid.uuid4()))
    assert (unknown.status_code, unknown.json()["code"]) == (404, "document_not_found")
    for document in (uploaded, elsewhere):
        response = eve.get(link_url(world, document))
        assert (response.status_code, response.json()) == (404, unknown.json())
    assert checks_of(fake_drive) == []


def test_drive_link_after_a_withdrawn_share(drive_world: World, fake_drive: FakeDrive) -> None:
    """Spec 026, FR-9, AC-8: Eve opened the file, then its owner takes the share back. Once the
    answer of Google is no longer kept, after 5 minutes: « access removed », nothing else."""
    world = drive_world
    world.connect_drive(world.eve)
    item = world.drive.framework_contract
    indexed = spec_files(world)
    eve = world.client_as(world.eve, world.acme)
    url = link_url(world, indexed.documents[item.id])
    assert eve.get(url).json() == {"status": "available", "file_id": item.id}

    fake_drive.unshare(item.id, world.eve.email)
    world.clock.advance(minutes=5, seconds=1)
    response = eve.get(url)

    assert response.status_code == 200
    assert response.json() == {"status": "access_removed", "file_id": None}
    assert item.id not in response.text and item.name not in response.text
