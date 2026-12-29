"""What deletes a conversation deletes its files (spec 017, T010; FR-21, FR-22, FR-23; AC-12,
AC-14)."""

import asyncio
import os
from collections.abc import Callable
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import NullPool

from app.core.aio import selector_loop_factory
from app.ingestion.conversation_expiry import expire_batch
from tests.api.test_documents_upload import stored_files
from tests.api.test_members import remove
from tests.attachment_helpers import add, attached, read
from tests.conftest import create_test_worker_engine, read_every_context
from tests.factories import World
from tests.ingestion.test_worker import _sweep

MARKER = "UNIQUE_ATTACHED_SECRET_52871"


def everything(world: World) -> str:
    """Every row of Acme: as Carole, then as the worker, which no person's filter limits."""
    return str(read_every_context([(world.carole.id, world.carole.email, world.acme)]))


def counts(world: World) -> dict[str, int]:
    return {
        table: world.worker_query(world.acme, f"SELECT count(*) AS n FROM {table}")[0]["n"]
        for table in ("documents", "chunks", "ingestion_jobs")
    }


def sweep(world: World) -> int:
    """The sweep of orphans, two hours later (the files are as old as the clock says)."""
    for file in stored_files(world):
        os.utime(file, (world.now.timestamp(),) * 2)
    world.clock.advance(hours=2)
    return asyncio.run(_sweep(world), loop_factory=selector_loop_factory)


def expire(world: World) -> int:
    async def run() -> int:
        engine = create_test_worker_engine(poolclass=NullPool)
        try:
            return await expire_batch(engine, now=world.now, retention_days=365)
        finally:
            await engine.dispose()

    return asyncio.run(run(), loop_factory=selector_loop_factory)


@pytest.mark.parametrize("whole", [False, True], ids=["the file", "its conversation"])
def test_delete_one_leaves_nothing(world: World, whole: bool) -> None:
    """AC-12: no word, no passage, no vector, no original."""
    client = world.client_as(world.carole, world.acme)
    thread, file = attached(world, client, MARKER, f"{MARKER}.txt")
    assert everything(world).count(MARKER) > 1
    assert counts(world) == {"documents": 1, "chunks": 1, "ingestion_jobs": 0}
    path = f"/api/conversations/{thread}"

    assert client.delete(path if whole else f"{path}/attachments/{file}").status_code == 204

    left = everything(world)
    assert MARKER not in left
    assert str(file) not in left
    assert counts(world) == {"documents": 0, "chunks": 0, "ingestion_jobs": 0}
    assert stored_files(world) == []


def _delete_each(world: World, client: TestClient, threads: list[str]) -> None:
    for thread in threads:
        assert client.delete(f"/api/conversations/{thread}").status_code == 204


def _delete_all(world: World, client: TestClient, threads: list[str]) -> None:
    deleted = client.delete("/api/conversations")
    assert (deleted.status_code, deleted.json()) == (200, {"deleted": len(threads)})


def _expire(world: World, client: TestClient, threads: list[str]) -> None:
    world.clock.advance(days=366)
    assert expire(world) == len(threads) + 1  # Alice's too


def _leave(world: World, client: TestClient, threads: list[str]) -> None:
    assert client.post("/api/organization/leave").status_code == 204


def _removed(world: World, client: TestClient, threads: list[str]) -> None:
    assert remove(world, world.bob, world.carole.id).status_code == 204


@pytest.mark.parametrize(
    ("cause", "swept"),
    [(_delete_each, 0), (_delete_all, 0), (_expire, 3), (_leave, 2), (_removed, 2)],
    ids=["deleted", "all deleted", "expired", "left", "removed"],
)
def test_each_cause(
    world: World, cause: Callable[[World, TestClient, list[str]], None], swept: int
) -> None:
    """AC-14: whatever ends the conversations, all their files go in the same moment, read or
    not; the originals too, or at the next sweep. The files of others are untouched."""
    client = world.client_as(world.carole, world.acme)
    first, _ = attached(world, client, MARKER)
    waiting = add(client, b"Not read yet.")["conversation"]["id"]
    others = add(world.client_as(world.alice, world.acme), b"Alice's file.")
    kept = UUID(others["attachment"]["id"])

    cause(world, client, [first, waiting])

    assert MARKER not in everything(world)
    rows = world.worker_query(world.acme, "SELECT id FROM documents")
    expired = cause is _expire
    assert [row["id"] for row in rows] == ([] if expired else [kept])
    assert counts(world)["chunks"] == 0
    assert len(stored_files(world)) == swept + (0 if expired else 1)
    assert sweep(world) == swept
    assert [file.name for file in stored_files(world)] == ([] if expired else [str(kept)])


def test_original_in_use_is_swept(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-22: an original that could not be erased is out of reach at once, then swept."""
    assert world.store is not None
    client = world.client_as(world.carole, world.acme)
    added = add(client, MARKER.encode())
    path = f"/api/conversations/{added['conversation']['id']}"
    original = f"{path}/attachments/{added['attachment']['id']}/original"
    assert client.get(original).status_code == 200
    with monkeypatch.context() as patched:
        patched.setattr(world.store, "delete", lambda org, document: "locked")
        assert client.delete(path).status_code == 204
    assert len(stored_files(world)) == 1
    assert client.get(original).status_code == 404
    assert sweep(world) == 1
    assert stored_files(world) == []


def test_base_or_agent_deleted_keeps_the_files(world: World) -> None:
    """FR-23: the files belong to the conversation, not to its bases nor to its agent."""
    base = world.kb("Dossiers", world.acme, members={world.alice: "owner", world.carole: "reader"})
    agent = world.agent(world.alice, [base], shared_with=[world.carole])
    carole = world.client_as(world.carole, world.acme)
    alice = world.client_as(world.alice, world.acme)
    added = [
        add(carole, b"With rag.", knowledge_base_ids=[str(base.id)]),
        add(carole, b"With an agent.", path=f"/api/configured-agents/{agent.id}/attachments"),
    ]
    contents = {b"With rag.": "With rag.", b"With an agent.": "With an agent."}
    assert read(world, contents) == 2
    for path in (f"/api/configured-agents/{agent.id}", f"/api/knowledge-bases/{base.id}"):
        assert alice.delete(path).status_code in (200, 204)
        for one, content in zip(added, contents, strict=True):
            files = f"/api/conversations/{one['conversation']['id']}/attachments"
            listed = carole.get(files).json()["attachments"]
            assert [(file["id"], file["status"]) for file in listed] == [
                (one["attachment"]["id"], "indexed")
            ]
            original = carole.get(f"{files}/{one['attachment']['id']}/original")
            assert (original.status_code, original.content) == (200, content)
    assert counts(world)["chunks"] == 2
