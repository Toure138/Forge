"""The worker and an organization whose deletion is asked (spec 030, FR-5, FR-8; plan P4; AC-4):
nothing of it is taken, what is under way is given back as it was, and goes on once cancelled."""

import logging
import threading
from datetime import timedelta

import httpx
import pytest

from tests.api.test_suspended_routes import DELETION, schedule
from tests.factories import World
from tests.fakes.drive import FakeDrive
from tests.fakes.reader import blocked, simple_document
from tests.ingestion.conftest import run_worker_until_idle, wait_until, worker_in_background
from tests.ingestion.test_drive_sync import carole_mounts, documents_of
from tests.ingestion.test_worker import Script, chunk_rows, job_row, records, status_of


def cancel(world: World) -> None:
    assert world.client_as(world.alice, world.acme).delete(DELETION).status_code == 204


def test_no_job_and_no_folder_is_taken(drive_world: World, fake_drive: FakeDrive) -> None:
    """The document waits, Google is asked nothing; Globex is served. Everything goes on after."""
    world = drive_world
    script = Script(world)
    document = script.add(simple_document("Passage fictif."))
    mount = carole_mounts(world, world.drive.shared_folder)
    other = script.add(simple_document("Passage de Globex."), kb=world.ventes)
    schedule(world)
    asked = len(fake_drive.requests)

    reader = script.reader()
    assert run_worker_until_idle(world, reader=reader, max_jobs=1) == 1
    assert world.sync() == 0
    assert status_of(world, document) == ("pending", None)
    assert len(fake_drive.requests) == asked
    (served,) = world.query(world.globex, "SELECT status FROM documents WHERE id = %s", other)
    assert served["status"] == "indexed"

    cancel(world)
    assert run_worker_until_idle(world, reader=reader, max_jobs=1) == 1
    assert status_of(world, document) == ("indexed", None)
    assert world.sync() == 1
    assert documents_of(world, mount) != {}


@pytest.mark.parametrize("noticed", ["at_write", "at_renewal"])
def test_a_job_at_work_is_given_back(
    kb_world: World, caplog: pytest.LogCaptureFixture, noticed: str
) -> None:
    """Nothing of the document is written; its attempt is not counted, and it is read again once
    the deletion is taken back."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world, script, release = kb_world, Script(kb_world), threading.Event()
    answer = blocked(release, simple_document("Passage fictif Zorglub."))
    document = script.add(answer)
    with worker_in_background(world, reader=script.reader()):
        assert answer.started.wait(10)
        schedule(world)
        if noticed == "at_renewal":
            world.clock.advance(seconds=31)
        else:
            release.set()
        wait_until(lambda: len(records(caplog, "put_off")) == 1)
        release.set()
    assert status_of(world, document) == ("pending", None)
    job = job_row(world, document)
    assert job is not None and (job["attempts"], job["lease_token"]) == (0, None)
    assert chunk_rows(world) == []
    assert records(caplog, "lease_lost") == records(caplog, "failed") == []

    cancel(world)
    assert run_worker_until_idle(world, reader=script.reader()) == 1
    assert status_of(world, document) == ("indexed", None)


def test_a_synchronization_at_work_stops(drive_world: World, fake_drive: FakeDrive) -> None:
    """The deletion is asked while Google lists the folder: nothing is written, nothing more is
    asked."""
    world = drive_world
    mount = carole_mounts(world, world.drive.shared_folder)
    alice = world.client_as(world.alice, world.acme)

    def then(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/drive/v3/files"):
            alice.post(DELETION, json={"name": "Acme"})
        return fake_drive.handler(request)

    world.sync(drive_handler=then)
    assert documents_of(world, mount) == {}
    assert [r.operation for r in fake_drive.requests].count("files.list") == 1
    # A purge that is due is a deletion: it goes on (FR-9).
    world.execute(
        world.acme,
        "UPDATE drive_mounts SET state = 'suspended', purge_at = %s, suspended_at = %s,"
        " suspension_reason = 'holder_not_editor', sync_requested_at = NULL,"
        " sync_lease_token = NULL, sync_lease_expires_at = NULL",
        world.now,
        world.now - timedelta(days=30),
    )
    world.clock.advance(minutes=1)
    assert world.sync() == 1
    assert world.mounts(world.acme) == {}
