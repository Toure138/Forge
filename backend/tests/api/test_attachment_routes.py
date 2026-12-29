"""List, download and delete the files of a conversation (spec 017, T008; FR-12, FR-18, FR-20,
FR-22; AC-7, AC-12)."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from tests.api.test_attachment_checks import headers
from tests.api.test_documents_upload import stored_files
from tests.factories import World

NAME = "Offre <b>Globex</b>.txt"


def add(client: TestClient, content: bytes, name: str = NAME, thread: str | None = None) -> dict:
    path = "/api/agents/rag/attachments"
    if thread is not None:
        path = f"/api/conversations/{thread}/attachments"
    response = client.post(path, content=content, headers=headers(name, len(content)))
    assert response.status_code == 201, response.text
    return response.json()


def worker_sets(world: World, document_id: str, **values: object) -> None:
    changes = ", ".join(f"{column} = %s" for column in values)
    world.worker_execute(
        world.acme,
        f"UPDATE documents SET {changes} WHERE id = %s",
        *values.values(),
        UUID(document_id),
    )


def test_list_with_states_and_volume(world: World) -> None:
    client = world.client_as(world.carole, world.acme)
    first = add(client, b"First file.")
    thread = first["conversation"]["id"]
    world.clock.advance(minutes=1)
    second = add(client, b"Second file.", "second.txt", thread)
    elsewhere = add(client, b"In another conversation.", "third.txt")
    path = f"/api/conversations/{thread}/attachments"

    listed = client.get(path)
    assert listed.status_code == 200, listed.text
    assert listed.json()["attachments"] == [first["attachment"], second["attachment"]]
    # The volume is the person's, over all their conversations.
    sizes = [added["attachment"]["size_bytes"] for added in (first, second, elsewhere)]
    limit = Settings(_env_file=None).attachment_personal_quota_bytes
    assert listed.json()["volume"] == {"used_bytes": sum(sizes), "limit_bytes": limit}

    worker_sets(world, first["attachment"]["id"], status="processing")
    worker_sets(
        world, second["attachment"]["id"], status="error", error_reason="password_protected"
    )
    states = [
        (item["name"], item["status"], item["error_reason"])
        for item in client.get(path).json()["attachments"]
    ]
    assert states == [
        (NAME, "processing", None),
        ("second.txt", "error", "password_protected"),
    ]
    unknown = client.get(f"/api/conversations/{uuid4()}/attachments")
    assert (unknown.status_code, unknown.json()["code"]) == (404, "conversation_not_found")


def test_original_is_always_a_download(world: World) -> None:
    client = world.client_as(world.carole, world.acme)
    content = b"<script>alert(1)</script>"
    added = add(client, content, "page.html")
    base = f"/api/conversations/{added['conversation']['id']}/attachments"
    path = f"{base}/{added['attachment']['id']}/original"

    got = client.get(path)
    assert (got.status_code, got.content) == (200, content)
    assert got.headers["Content-Disposition"].startswith("attachment;")
    assert got.headers["Content-Type"] == "application/octet-stream"
    assert got.headers["X-Content-Type-Options"] == "nosniff"
    assert "no-store" in got.headers["Cache-Control"]
    assert "sandbox" in got.headers["Content-Security-Policy"]

    # Rejected as dangerous: never given back, even if the file could not be destroyed yet.
    worker_sets(world, added["attachment"]["id"], status="error", error_reason="dangerous_content")
    refused = client.get(path)
    assert (refused.status_code, refused.json()["code"]) == (404, "attachment_not_found")
    worker_sets(world, added["attachment"]["id"], status="error", error_reason="timeout")
    assert client.get(path).status_code == 200
    for file in stored_files(world):
        file.unlink()
    gone = client.get(path)
    assert (gone.status_code, gone.json()["code"]) == (404, "attachment_not_found")


def test_delete_gives_the_volume_back(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    client = world.client_as(world.carole, world.acme)
    first = add(client, b"First file.")
    thread = first["conversation"]["id"]
    kept = add(client, b"Second file.", "second.txt", thread)
    base = f"/api/conversations/{thread}/attachments"
    path = f"{base}/{first['attachment']['id']}"
    audit = world.audit(world.acme)

    assert client.delete(path).status_code == 204
    left = client.get(base).json()
    assert left["attachments"] == [kept["attachment"]]
    assert left["volume"]["used_bytes"] == kept["attachment"]["size_bytes"]
    assert [file.name for file in stored_files(world)] == [kept["attachment"]["id"]]
    jobs = world.worker_query(world.acme, "SELECT document_id FROM ingestion_jobs")
    assert [str(job["document_id"]) for job in jobs] == [kept["attachment"]["id"]]
    again = client.delete(path)
    assert (again.status_code, again.json()["code"]) == (404, "attachment_not_found")

    # A file in use on the disk: deleted for everyone, its original left to the sweep.
    assert world.store is not None
    monkeypatch.setattr(type(world.store), "delete", lambda *_: "locked")
    assert client.delete(f"{base}/{kept['attachment']['id']}").status_code == 204
    assert client.get(base).json() == {
        "attachments": [],
        "volume": {"used_bytes": 0, "limit_bytes": left["volume"]["limit_bytes"]},
    }
    assert len(stored_files(world)) == 1
    assert world.audit(world.acme) == audit
