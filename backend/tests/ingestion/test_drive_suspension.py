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

import pytest
from cryptography.fernet import Fernet

from tests.api.test_drive_connection import connect, connection_rows
from tests.api.test_drive_mounts import listed, set_base_role
from tests.factories import Mount, SeededFile, SeededItem, World
from tests.fakes.drive import FakeDrive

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
    checked = [("files.get", mount.folder_id)] if cause == "acces_dossier" else []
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
