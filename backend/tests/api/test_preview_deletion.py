"""What deletes a document deletes its previews, whatever the cause (spec 028, T009; FR-9; AC-5)."""

import os
import threading
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest

from app.ingestion import previews
from tests.api.test_attachment_deletion import expire
from tests.api.test_members import remove
from tests.attachment_helpers import add, read
from tests.conftest import read_every_context
from tests.factories import World
from tests.fakes.reader import simple_document
from tests.ingestion.conftest import run_worker_until_idle, wait_until, worker_in_background
from tests.ingestion.test_preview_ingestion import previews_of
from tests.ingestion.test_worker import Script, status_of
from tests.previews import jpeg, png


def _delete_document(world: World, document: uuid.UUID, thread: str) -> None:
    client = world.client_as(world.carole, world.acme)
    path = f"/api/knowledge-bases/{world.contrats.id}/documents/{document}"
    assert client.delete(path).status_code == 204


def _delete_base(world: World, document: uuid.UUID, thread: str) -> None:
    client = world.client_as(world.carole, world.acme)
    assert client.delete(f"/api/knowledge-bases/{world.contrats.id}").status_code == 204


def _delete_file(world: World, file: uuid.UUID, thread: str) -> None:
    client = world.client_as(world.carole, world.acme)
    assert client.delete(f"/api/conversations/{thread}/attachments/{file}").status_code == 204


def _delete_conversation(world: World, file: uuid.UUID, thread: str) -> None:
    client = world.client_as(world.carole, world.acme)
    assert client.delete(f"/api/conversations/{thread}").status_code == 204


def _delete_all(world: World, file: uuid.UUID, thread: str) -> None:
    client = world.client_as(world.carole, world.acme)
    assert client.delete("/api/conversations").json() == {"deleted": 1}


def _expire(world: World, file: uuid.UUID, thread: str) -> None:
    world.clock.advance(days=366)
    assert expire(world) == 1


def _leave(world: World, file: uuid.UUID, thread: str) -> None:
    client = world.client_as(world.carole, world.acme)
    world.execute(world.acme, "DELETE FROM knowledge_base_members")  # no base left without owner
    assert client.post("/api/organization/leave").status_code == 204


def _removed(world: World, file: uuid.UUID, thread: str) -> None:
    assert remove(world, world.bob, world.carole.id).status_code == 204


@pytest.mark.parametrize(
    ("cause", "attached"),
    [
        (_delete_document, False),
        (_delete_base, False),
        (_delete_file, True),
        (_delete_conversation, True),
        (_delete_all, True),
        (_expire, True),
        (_leave, True),
        (_removed, True),
    ],
    ids=["document", "base", "file", "conversation", "all", "expired", "left", "removed"],
)
def test_each_cause(
    kb_world: World, cause: Callable[[World, uuid.UUID, str], None], attached: bool
) -> None:
    world, documents = kb_world, Script(kb_world)
    in_base = documents.add(simple_document(), name="Plan.png", content=png())
    client = world.client_as(world.carole, world.acme)
    added = add(client, jpeg(), "Photo.jpg")
    file = uuid.UUID(added["attachment"]["id"])
    read(world, {png(): "Un plan.", jpeg(): "Une photo."})
    gone = file if attached else in_base
    identifiers = {row["id"] for row in previews_of(world, gone)}
    assert len(identifiers) == 2
    assert all(str(one) in everything(world) for one in identifiers)

    cause(world, gone, added["conversation"]["id"])

    left = everything(world)
    assert attached is False or str(gone) not in left  # the audit log names a document by its id
    assert not [one for one in identifiers if str(one) in left]
    kept = in_base if attached else file
    assert len(previews_of(world, kept)) == 2


def everything(world: World) -> str:
    """Every row of Acme, with no filter: as Carole, then as the worker."""
    return str(read_every_context([(world.carole.id, world.carole.email, world.acme)]))


def test_staging_never_served(kb_world: World) -> None:
    """The directory left by a worker that was stopped has no row to be asked by, and goes after an
    hour."""
    world, documents = kb_world, Script(kb_world)
    documents.add(simple_document(), name="Plan.png", content=png())
    assert world.store is not None
    left: Path = world.store.staging / "previews-0123456789abcdef"
    left.mkdir(parents=True)
    (left / "00001-page.jpg").write_bytes(jpeg())
    run_worker_until_idle(world, reader=documents.reader())
    assert left.name not in everything(world)

    os.utime(left, (world.now.timestamp(),) * 2)
    world.clock.advance(minutes=59)
    assert world.store.purge_staging(world.now) == 0
    world.clock.advance(minutes=2)
    assert world.store.purge_staging(world.now) == 1
    assert list(world.store.staging.iterdir()) == []


def test_deleted_while_made(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Deleted once its previews are made, before they are written: nothing is."""
    world, documents = kb_world, Script(kb_world)
    document = documents.add(simple_document(), name="Plan.png", content=png())
    made, release, real = threading.Event(), threading.Event(), previews.make

    def make(*args: object, **kwargs: object) -> previews.PreviewManifest:
        manifest = real(*args, **kwargs)  # type: ignore[arg-type]
        made.set()
        assert release.wait(20)
        return manifest

    monkeypatch.setattr(previews, "make", make)
    with worker_in_background(world, reader=documents.reader()):
        assert made.wait(20)
        _delete_document(world, document, "")
        release.set()
        assert world.store is not None
        wait_until(lambda: not list(world.store.staging.iterdir()))
    assert status_of(world, document) is None
    assert previews_of(world) == []
