"""The base roles on the write and manage actions (spec 004, T030; FR-5, AC-7, AC-8, FR-66).

A Reader (Eve, « Contrats ») may neither write nor manage; an Editor writes (upload, deletion of a
document) but does not manage (members, name, level, deletion of the base). Each refusal is a
403 `permission_denied` from the gate (`require_kb`), with no effect (no file kept, no document
created or deleted, nothing changed) and audited `permission.denied` in Acme's log, with the
permission and the base.

Fixture `kb_world`: « Contrats » (Acme: Carole owner, Eve reader), « RH » (Acme: Alice owner),
« Ventes » (Globex: Gina owner).
"""

import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from fastapi.testclient import TestClient

from tests.factories import World
from tests.fakes import files

PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}


def base_path(world: World) -> str:
    return f"/api/knowledge-bases/{world.contrats.id}"


def upload(client: TestClient, world: World, name: str, data: bytes) -> httpx.Response:
    return client.post(
        f"{base_path(world)}/documents",
        content=data,
        headers={
            "Content-Type": "application/octet-stream",
            "X-File-Name": quote(name, safe=""),
            "X-Upload-Batch-Size": "1",
        },
    )


def stored_files(world: World) -> list[Path]:
    assert world.store is not None
    roots = (world.store.root, world.store.staging)
    return sorted(p for root in roots if root.exists() for p in root.rglob("*") if p.is_file())


def state(world: World) -> dict[str, Any]:
    """Everything a refused action could have changed: the base, its members, its documents and
    their jobs, the files of the store."""
    org, kb = world.acme, world.contrats.id
    return {
        "base": world.query(
            org, "SELECT name, level FROM knowledge_bases WHERE organization_id = %s", org
        ),
        "members": world.query(
            org,
            "SELECT knowledge_base_id, user_id, role, added_as_admin_at"
            " FROM knowledge_base_members WHERE organization_id = %s"
            " ORDER BY knowledge_base_id, user_id",
            org,
        ),
        "documents": world.query(
            org,
            "SELECT id, name, status FROM documents WHERE knowledge_base_id = %s ORDER BY id",
            kb,
        ),
        "jobs": world.worker_query(
            org, "SELECT document_id FROM ingestion_jobs ORDER BY document_id"
        ),
        "files": stored_files(world),
    }


def denials_since(world: World, before: list[dict[str, Any]]) -> list[Any]:
    return [
        (
            e["actor_user_id"],
            e["action"],
            e["outcome"],
            e["target_type"],
            e["target_id"],
            e["details"],
        )
        for e in world.audit(world.acme)[len(before) :]
    ]


def denial(world: World, permission: str) -> tuple[Any, ...]:
    kb = str(world.contrats.id)
    return (
        world.eve.id,
        "permission.denied",
        "denied",
        "knowledge_base",
        kb,
        {"permission": permission, "knowledge_base_id": kb},
    )


def manage_attempts(world: World, client: TestClient) -> dict[str, httpx.Response]:
    """Every management action of FR-5 (`kb:manage`), tried by `client` on « Contrats »."""
    path = base_path(world)
    return {
        "add_member": client.post(
            f"{path}/members", json={"email": world.bob.email, "role": "reader"}
        ),
        "change_own_role": client.put(f"{path}/members/{world.eve.id}", json={"role": "owner"}),
        "change_other_role": client.put(
            f"{path}/members/{world.carole.id}", json={"role": "reader"}
        ),
        "remove_member": client.delete(f"{path}/members/{world.carole.id}"),
        "rename": client.patch(path, json={"name": "Contrats renommés"}),
        "level": client.put(f"{path}/level", json={"level": "confidential"}),
        "delete_base": client.delete(path),
    }


def test_reader_write_attempts_change_nothing_and_are_audited(kb_world: World) -> None:
    """AC-7 (FR-5, FR-66): Eve, Reader of « Contrats », tries to upload a file, to delete a
    document, to rename the base, to change its level, to add a member and to change her own role
    (and the other management actions): each request is refused (403), no file is kept, no
    document is created nor deleted, nothing changes, and each refusal is in Acme's log."""
    world = kb_world
    document = world.document(world.contrats, "contrat.pdf", content=files.pdf(60))
    world.original(document)
    eve = world.client_as(world.eve, world.acme)
    before_state = state(world)
    before_audit = world.audit(world.acme)

    writes = {
        "upload": upload(eve, world, "nouveau.pdf", files.pdf(61)),
        "delete_document": eve.delete(f"{base_path(world)}/documents/{document}"),
    }
    manages = manage_attempts(world, eve)

    for action, response in (writes | manages).items():
        assert (response.status_code, response.json()) == (403, PERMISSION_DENIED), action
    assert state(world) == before_state
    assert denials_since(world, before_audit) == [denial(world, "kb:write")] * len(writes) + [
        denial(world, "kb:manage")
    ] * len(manages)
    # Reading stays allowed (FR-5): the list and the original.
    assert eve.get(f"{base_path(world)}/documents").status_code == 200
    assert eve.get(f"{base_path(world)}/documents/{document}/original").status_code == 200


def test_editor_uploads_but_cannot_manage(kb_world: World) -> None:
    """AC-8 (FR-5): Eve, now Editor of « Contrats », is refused every management action (members,
    name, level, deletion of the base), each refusal audited and without effect; her upload goes
    through, and she deletes a document."""
    world = kb_world
    world.execute(
        world.acme,
        "UPDATE knowledge_base_members SET role = 'editor' WHERE knowledge_base_id = %s"
        " AND user_id = %s",
        world.contrats.id,
        world.eve.id,
    )
    document = world.document(world.contrats, "ancien.pdf", content=files.pdf(62))
    world.original(document)
    eve = world.client_as(world.eve, world.acme)
    before_state = state(world)
    before_audit = world.audit(world.acme)

    manages = manage_attempts(world, eve)

    for action, response in manages.items():
        assert (response.status_code, response.json()) == (403, PERMISSION_DENIED), action
    assert state(world) == before_state
    assert denials_since(world, before_audit) == [denial(world, "kb:manage")] * len(manages)

    uploaded = upload(eve, world, "nouveau.pdf", files.pdf(63))
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["status"] == "pending"
    deleted = eve.delete(f"{base_path(world)}/documents/{document}")
    assert deleted.status_code == 204, deleted.text
    names = [row["name"] for row in state(world)["documents"]]
    assert names == ["nouveau.pdf"]
    assert world.store is not None and not world.store.exists(world.acme, document)
    assert world.store.exists(world.acme, uuid.UUID(uploaded.json()["id"]))
