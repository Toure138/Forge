"""A mount whose holder can no longer synchronize it (spec 006, T032; FR-17, AC-8, AC-18).

The worker checks the holder before it uses their connection. Here the causes are written straight
in the database or in the fake Google: the worker must find them by itself, even when the API
could not suspend the mount at once. Eve is Editor of « Contrats » and holds « Notes Eve ».
"""

import logging
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from cryptography.fernet import Fernet

from app.agents.rag.citations import short_id
from app.ingestion.drive_sync import ClaimedMount, DriveSync
from tests.api.test_drive_connection import connect, connection_rows
from tests.api.test_drive_mounts import listed, set_base_role
from tests.api.test_rag_agent import CLAUDE
from tests.factories import Mount, SeededFile, SeededItem, World
from tests.fakes.drive import FakeDrive
from tests.fakes.models import FakeModels

RETENTION = timedelta(days=30)


def _remove_from_organization(world: World) -> None:
    for table in ("knowledge_base_members", "memberships"):
        world.execute(
            world.acme,
            f"DELETE FROM {table} WHERE organization_id = %s AND user_id = %s",
            world.acme,
            world.eve.id,
        )


CAUSES: dict[str, tuple[Callable[[World], Any], str]] = {
    "deconnexion": (lambda w: w.forget_drive(w.eve), "holder_connection_unusable"),
    "a_renouveler": (
        lambda w: w.fake_google.revoke_grants_of(w.google_account(w.eve)),
        "holder_connection_unusable",
    ),
    "retrogradee": (
        lambda w: set_base_role(w, w.contrats, w.eve, "reader"),
        "holder_not_editor",
    ),
    "retiree": (_remove_from_organization, "holder_left_organization"),
    "acces_dossier": (
        lambda w: w.fake_drive.revoke_access(w.drive.eve_notes.id, w.eve.email),
        "holder_lost_folder_access",
    ),
    "acces_dossier_403": (  # T078: a frank refusal of the closed list
        lambda w: w.fake_drive.fail(
            "refused", file_id=w.drive.eve_notes.id, reason="insufficientFilePermissions"
        ),
        "holder_lost_folder_access",
    ),
}


def eve_mounts_her_notes(world: World) -> tuple[Mount, SeededItem, SeededItem]:
    """Eve's mount, with an indexed document and one whose content waits."""
    set_base_role(world, world.contrats, world.eve, "editor")
    world.connect_drive(world.eve)
    folder = world.drive.eve_notes
    assert world.fake_drive is not None
    read, unread = (world.fake_drive.add_file(n, parent=folder.id) for n in ("A.pdf", "B.pdf"))
    mount = world.mount(world.contrats, folder, world.eve)
    indexed, waiting = world.seed_drive_documents(
        mount,
        SeededFile(read.name, blocks=("Texte",), file=read),
        SeededFile(unread.name, status="pending", file=unread),
    )
    return mount, indexed, waiting


def waiting_job(world: World, item: SeededItem) -> dict[str, Any]:
    (job,) = world.worker_query(
        world.acme,
        "SELECT * FROM ingestion_jobs WHERE organization_id = %s AND document_id = %s",
        world.acme,
        item.document_id,
    )
    return job


def documents(world: World) -> set[uuid.UUID]:
    return {row["id"] for row in world.query(world.acme, "SELECT id FROM documents")}


def actions(world: World) -> list[str]:
    return [entry["action"] for entry in world.audit(world.acme)]


@pytest.mark.parametrize("cause", CAUSES)
def test_holder_loss_suspends_without_using_the_connection(
    drive_world: World, fake_drive: FakeDrive, caplog: pytest.LogCaptureFixture, cause: str
) -> None:
    """AC-18: the mount is suspended with its reason and its purge date, its content jobs wait for
    that date, its documents stay; the holder's connection served at most to ask for the folder."""
    world = drive_world
    mount, indexed, waiting = eve_mounts_her_notes(world)
    cut, reason = CAUSES[cause]
    cut(world)
    caplog.set_level(logging.DEBUG)

    assert world.sync() == 1

    row = world.mounts(world.acme)[mount.id]
    purge_at = world.now + RETENTION
    assert (row["state"], row["suspension_reason"]) == ("suspended", reason)
    assert (row["suspended_at"], row["purge_at"]) == (world.now, purge_at)
    assert (row["sync_lease_token"], row["sync_requested_at"]) == (None, None)
    assert waiting_job(world, waiting)["available_at"] == purge_at
    assert documents(world) == {indexed.document_id, waiting.document_id}

    asked = [(r.operation, r.file_id) for r in fake_drive.requests_by(world.eve.email)]
    checked = [("files.get", mount.folder_id)] if reason == "holder_lost_folder_access" else []
    assert asked == checked
    assert len(fake_drive.requests) == len(checked)  # nor with anyone else's connection
    if cause == "a_renouveler":
        (connection,) = connection_rows(world, world.eve)
        assert connection["status"] == "reconnect_required"

    (entry,) = world.audit(world.acme)
    assert (entry["action"], entry["actor_user_id"]) == ("drive_mount.suspended", None)
    assert (entry["target_type"], entry["target_id"]) == ("drive_mount", str(mount.id))
    assert entry["details"] == {
        "knowledge_base_id": str(world.contrats.id),
        "holder_id": str(world.eve.id),
        "reason": reason,
    }
    logs = "\n".join(f"{r.getMessage()} {r.__dict__!r}" for r in caplog.records)
    assert not [secret for secret in world.fake_google.issued_secrets() if secret in logs]
    assert "Notes Eve" not in logs and world.eve.email not in logs

    frank = world.client_as(world.frank, world.acme)
    (seen,) = listed(frank, world.contrats)
    assert (seen["status"], seen["suspension_reason"]) == ("suspended", reason)

    # Looked at again the next day: still suspended, with the same dates, and nothing is repeated.
    world.clock.advance(days=1)
    assert world.sync() == 1
    again = world.mounts(world.acme)[mount.id]
    assert (again["suspended_at"], again["purge_at"]) == (row["suspended_at"], purge_at)
    assert again["next_sync_at"] > world.now
    assert actions(world) == ["drive_mount.suspended"]

    # The documents of a suspended mount stay under the intersection (T047): Frank, connected,
    # who cannot open Eve's notes in Drive, gets nothing of them.
    world.renew_sessions()
    world.connect_drive(world.frank)
    models = FakeModels(by_model={CLAUDE: ["[NOT_FOUND]"]})
    frank = world.client_as(world.frank, world.acme, models=models)
    answer = frank.post(
        "/api/agents/rag/invoke",
        json={"message": "Texte", "knowledge_base_ids": [str(world.contrats.id)]},
    )
    assert answer.status_code == 200, answer.text
    chunks = world.worker_query(
        world.acme, "SELECT id FROM chunks WHERE document_id = %s", indexed.document_id
    )
    shown = "\n".join(str(m.content) for call in models.received for m in call)
    assert chunks and not [c for c in chunks if short_id(c["id"]) in shown]


def test_undecryptable_token_is_to_be_renewed(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-8 (worker): the key changed; the connection is « to be renewed », nothing is asked."""
    world = drive_world
    mount, _, _ = eve_mounts_her_notes(world)

    world.sync(drive_token_encryption_key=Fernet.generate_key().decode())

    assert world.mounts(world.acme)[mount.id]["suspension_reason"] == "holder_connection_unusable"
    (connection,) = connection_rows(world, world.eve)
    assert connection["status"] == "reconnect_required"
    assert fake_drive.requests == []


def test_renewal_resumes_sync_on_its_own(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-18: Eve renews her connection; the mount is active again, its jobs can be taken, and its
    folder is read with her new token."""
    world = drive_world
    mount, _, waiting = eve_mounts_her_notes(world)
    world.fake_google.revoke_grants_of(world.google_account(world.eve))
    world.sync()
    world.clock.advance(hours=1)
    eve = world.client_as(world.eve, world.acme)
    assert connect(eve, world.fake_google, world.google_account(world.eve)) == "connected"

    assert world.sync() == 1

    row = world.mounts(world.acme)[mount.id]
    assert (row["state"], row["holder_user_id"]) == ("active", world.eve.id)
    assert (row["suspension_reason"], row["suspended_at"], row["purge_at"]) == (None, None, None)
    assert {r.account for r in fake_drive.requests} == {world.eve.email}
    assert actions(world)[:2] == ["drive_mount.suspended", "drive_mount.resumed"]
    resumed = world.audit(world.acme)[1]
    assert resumed["details"] == {
        "knowledge_base_id": str(world.contrats.id),
        "holder_id": str(world.eve.id),
    }
    assert waiting_job_available(world, waiting)


def waiting_job_available(world: World, item: SeededItem) -> bool:
    available_at = waiting_job(world, item)["available_at"]
    return available_at is None or available_at <= world.now


# --- T042: takeover, purge ---


def test_takeover_makes_new_holder_and_is_audited(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-18: Eve left the organization; Carole takes the mount over: the folder is reconciled with
    her token, never Eve's, which is still valid at Google, and its documents are kept."""
    world = drive_world
    folder = world.drive.eve_notes
    fake_drive.share(folder.id, user=world.carole.email)
    mount, indexed, _ = eve_mounts_her_notes(world)
    _remove_from_organization(world)
    world.sync()
    world.connect_drive(world.carole)
    carole = world.client_as(world.carole, world.acme)
    added = fake_drive.add_file("C.pdf", parent=folder.id)
    fake_drive.clear_requests()

    path = f"/api/knowledge-bases/{world.contrats.id}/drive-mounts/{mount.id}/takeover"
    answer = carole.post(path)
    assert answer.status_code == 200, answer.text
    assert world.sync() == 1

    row = world.mounts(world.acme)[mount.id]
    assert (row["state"], row["holder_user_id"]) == ("active", world.carole.id)
    assert row["last_success_at"] == world.now
    assert {r.account for r in fake_drive.requests} == {world.carole.email}
    assert "files.list" in {r.operation for r in fake_drive.requests}
    assert indexed.document_id in documents(world)
    assert len(documents(world)) == 3  # A, B and C
    assert added.id in {r["file_id"] for r in world.query(world.acme, "SELECT * FROM drive_items")}
    (taken,) = (e for e in world.audit(world.acme) if e["action"] == "drive_mount.taken_over")
    assert taken["actor_user_id"] == world.carole.id
    assert taken["details"] == {
        "knowledge_base_id": str(world.contrats.id),
        "previous_holder_id": str(world.eve.id),
        "holder_id": str(world.carole.id),
    }


def test_suspended_status_shows_the_purge_date(drive_world: World) -> None:
    """AC-18 (FR-17, FR-24): what the worker suspended is shown with the day of its purge, in
    Paris."""
    world = drive_world
    eve_mounts_her_notes(world)
    _remove_from_organization(world)
    world.sync()

    (shown,) = listed(world.client_as(world.frank, world.acme), world.contrats)

    assert (shown["status"], shown["suspension_reason"]) == (
        "suspended",
        "holder_left_organization",
    )
    expected = (world.now + RETENTION).astimezone(ZoneInfo("Europe/Paris")).date()
    assert shown["purge_on"] == expected.isoformat()


def suspended_for_30_days(world: World) -> tuple[Mount, SeededItem, SeededItem]:
    """The mount of Eve, who left; one minute is left before its purge."""
    seeded = eve_mounts_her_notes(world)
    _remove_from_organization(world)
    world.sync()
    world.clock.advance(days=30, minutes=-1)
    world.sync()
    return seeded


def test_suspended_mount_is_purged_after_30_days(
    drive_world: World, fake_drive: FakeDrive, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-18, FR-17: one minute before, everything is there; after 30 days, the mount, its mirror,
    its documents and their passages are gone for good, each one audited. Another mount and a
    deposited document stay. Nothing is asked of Google."""
    world = drive_world
    caplog.set_level(logging.DEBUG)
    kept = world.indexed_document(world.contrats, ["Déposé"]).id
    fake_drive.share(world.drive.shared_folder.id, user=world.carole.email)
    world.connect_drive(world.carole)
    other = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    (other_document,) = world.seed_drive_documents(other, SeededFile("D.pdf", blocks=("Autre",)))
    world.execute(
        world.acme,
        "UPDATE drive_mounts SET sync_requested_at = NULL, next_sync_at = %s WHERE id = %s",
        world.now + timedelta(days=60),
        other.id,
    )
    mount, indexed, waiting = suspended_for_30_days(world)
    purged = {indexed.document_id, waiting.document_id}
    assert purged < documents(world)
    fake_drive.clear_requests()
    world.clock.advance(minutes=1)

    assert world.sync() == 1

    assert set(world.mounts(world.acme)) == {other.id}
    assert documents(world) == {kept, other_document.document_id}
    items = world.query(world.acme, "SELECT mount_id FROM drive_items")
    assert {row["mount_id"] for row in items} == {other.id}
    chunks = world.query(world.acme, "SELECT DISTINCT document_id FROM chunks")
    assert {row["document_id"] for row in chunks} == {kept, other_document.document_id}
    assert world.worker_query(world.acme, "SELECT 1 FROM ingestion_jobs") == []
    assert fake_drive.requests == []

    audit = world.audit(world.acme)
    (entry,) = (e for e in audit if e["action"] == "drive_mount.purged")
    assert (entry["actor_user_id"], entry["target_id"]) == (None, str(mount.id))
    assert entry["details"] == {"knowledge_base_id": str(world.contrats.id), "document_count": 2}
    deleted = [e["details"] for e in audit if e["action"] == "drive_document.deleted"]
    assert deleted == [
        {"document_id": document, "mount_id": str(mount.id), "reason": "purged"}
        for document in sorted(map(str, purged))
    ]
    written = repr(audit) + "".join(f"{r.getMessage()} {r.__dict__!r}" for r in caplog.records)
    assert "mount_purged" in written
    assert not [name for name in ("Notes Eve", "A.pdf", world.eve.email) if name in written]


@pytest.mark.parametrize("meanwhile", ["reprise", "date_reportee", "bail_perdu"])
def test_purge_is_checked_again_under_the_lease(
    drive_world: World, monkeypatch: pytest.MonkeyPatch, meanwhile: str
) -> None:
    """Between the claim and the purge, the mount is taken over, its date moves, or another worker
    has its lease: nothing is deleted."""
    world = drive_world
    mount, _, _ = suspended_for_30_days(world)
    world.clock.advance(minutes=1)
    before = documents(world)
    changes: dict[str, tuple[str, Any]] = {
        "reprise": (
            "state = 'active', suspension_reason = NULL, suspended_at = NULL, purge_at = %s",
            None,
        ),
        "date_reportee": ("purge_at = %s", world.now + timedelta(days=1)),
        "bail_perdu": ("sync_lease_token = %s", uuid.uuid4()),
    }
    claim = DriveSync._claim
    claims = 0

    async def claimed_then_changed(self: DriveSync) -> ClaimedMount | None:
        nonlocal claims
        claimed = await claim(self)
        claims += 1
        if claims == 1:
            assert claimed is not None and claimed.purpose == "purge"
            column, value = changes[meanwhile]
            world.execute(world.acme, f"UPDATE drive_mounts SET {column}", value)
            return claimed
        return None  # only the purge matters here

    monkeypatch.setattr(DriveSync, "_claim", claimed_then_changed)

    assert world.sync() == 1

    assert documents(world) == before
    assert mount.id in world.mounts(world.acme)
    assert "drive_mount.purged" not in actions(world)
    lease = world.mounts(world.acme)[mount.id]["sync_lease_token"]
    assert (lease is not None) == (meanwhile == "bail_perdu")


def test_purge_happens_without_drive_configuration(
    drive_world: World, fake_drive: FakeDrive, caplog: pytest.LogCaptureFixture
) -> None:
    """FR-17 (user's decision of 2026-12-17): the operator took the Drive configuration away; the
    purge, which asks Google nothing, still happens, audited as usual. The other mounts are not
    synchronized, and are left free."""
    world = drive_world
    caplog.set_level(logging.DEBUG)
    fake_drive.share(world.drive.shared_folder.id, user=world.carole.email)
    world.connect_drive(world.carole)
    other = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    mount, indexed, waiting = suspended_for_30_days(world)
    world.clock.advance(minutes=1)
    purged = sorted(str(d) for d in (indexed.document_id, waiting.document_id))
    # Due too, and before the purge: claimed, then given back untouched.
    world.execute(
        world.acme,
        "UPDATE drive_mounts SET sync_requested_at = %s WHERE id = %s",
        world.now - timedelta(days=40),
        other.id,
    )
    before = world.mounts(world.acme)[other.id]

    def no_google(request: Any) -> Any:
        raise AssertionError("Google was asked without Drive configuration")

    without_drive = {"drive_token_encryption_key": None, "drive_handler": no_google}
    caplog.clear()
    assert world.sync(**without_drive) == 1
    assert world.sync(**without_drive) == 0  # no other sweep before ten minutes

    assert set(world.mounts(world.acme)) == {other.id}
    assert world.mounts(world.acme)[other.id] == before
    audit = world.audit(world.acme)
    (entry,) = (e for e in audit if e["action"] == "drive_mount.purged")
    assert entry["details"] == {"knowledge_base_id": str(world.contrats.id), "document_count": 2}
    deleted = [e["details"] for e in audit if e["action"] == "drive_document.deleted"]
    assert deleted == [
        {"document_id": document, "mount_id": str(mount.id), "reason": "purged"}
        for document in purged
    ]
    assert "sync_started" not in " ".join(r.getMessage() for r in caplog.records)
