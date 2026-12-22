"""The documents of a base after the upload (spec 004, T029; plan « Contrat API », « Dépôt et
contrôles » (download), « Suppression réelle »; AC-29, AC-40, AC-45, AC-59, FR-28, FR-34 to FR-36,
FR-60, R1).

GET    /api/knowledge-bases/{kb_id}/documents                         -> `DocumentPage` (`kb:read`)
DELETE /api/knowledge-bases/{kb_id}/documents/{document_id}           -> 204 (`kb:write`)
GET    /api/knowledge-bases/{kb_id}/documents/{document_id}/original  -> the file (`kb:read`)

Fixture `kb_world`: « Contrats » (Acme: Carole owner, Eve reader), « RH » (Acme: Alice owner),
« Ventes » (Globex: Gina owner). Documents are written as the platform writes them
(`world.document`, `world.indexed_document`), their originals put in `world.store` (this test's
`tmp_path`) by `world.original`.
"""

import base64
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth.dependencies import Principal
from app.core.authz import (
    KbContext,
    KnowledgeBaseRole,
    OrgContext,
    Role,
    kb_permissions_for,
    permissions_for,
)
from app.services import documents
from tests.conftest import RequestDbFactory
from tests.factories import KnowledgeBase, Person, World
from tests.fakes import files, zips
from tests.fakes.encrypted_pdf import encrypted_pdf
from tests.fakes.models import FakeModels
from tests.fakes.reader import FakeReader
from tests.ingestion.conftest import run_worker_until_idle

DOCUMENT_NOT_FOUND = {"code": "document_not_found", "message": "Document not found."}
STATUSES = ("pending", "processing", "indexed", "error")

ATTACHMENT_HEADERS = {
    "content-type": "application/octet-stream",
    "x-content-type-options": "nosniff",
    "content-security-policy": "sandbox; default-src 'none'",
    "cache-control": "no-store",
}


def documents_path(kb: KnowledgeBase) -> str:
    return f"/api/knowledge-bases/{kb.id}/documents"


def document_path(kb: KnowledgeBase, document: uuid.UUID) -> str:
    return f"{documents_path(kb)}/{document}"


def original_path(kb: KnowledgeBase, document: uuid.UUID) -> str:
    return f"{document_path(kb, document)}/original"


def list_page(client: TestClient, kb: KnowledgeBase, **params: Any) -> httpx.Response:
    return client.get(documents_path(kb), params=params)


def entries_since(world: World, org: uuid.UUID, before: list[dict[str, Any]]) -> list[Any]:
    return [
        (
            e["actor_user_id"],
            e["action"],
            e["outcome"],
            e["target_type"],
            e["target_id"],
            e["details"],
        )
        for e in world.audit(org)[len(before) :]
    ]


def carole(world: World) -> TestClient:
    """Carole, base Owner of « Contrats » (`kb:write`), in Acme."""
    return world.client_as(world.carole, world.acme)


def eve(world: World) -> TestClient:
    """Eve, Reader of « Contrats » (`kb:read`), in Acme."""
    return world.client_as(world.eve, world.acme)


# --- the list (FR-28) -----------------------------------------------------------------------------


def test_list_paginated_recent_first_with_counts(kb_world: World) -> None:
    """FR-28: a member of the base sees its documents, newest first (ties by id), page by page
    through an opaque cursor, each with its status and, in error, its reason from the closed list;
    the counts by status are the base's, on every page. The documents of another base of Acme and
    of Globex never appear, nor are they counted."""
    world = kb_world
    made: list[tuple[datetime, uuid.UUID, str]] = []
    plan = [
        ("a.pdf", "pending", None),
        ("b.docx", "processing", None),
        ("c.pdf", "indexed", None),
        ("d.pdf", "error", "password_protected"),
        ("e.png", "pending", None),
        ("f.txt", "error", "no_text"),
        ("g.md", "indexed", None),
    ]
    for index, (name, status, reason) in enumerate(plan):
        if index not in (2, 5):  # c and f share the instant of b and e: ties by id
            world.clock.advance(seconds=1)
        made.append((world.now, world.document(world.contrats, name, status, reason), name))
    world.document(world.rh, "salaires.pdf", "error", "unreadable")
    world.document(world.ventes, "offre.pdf")
    expected = [
        (document, name)
        for _, document, name in sorted(made, key=lambda m: (-m[0].timestamp(), m[1]))
    ]
    reasons = {name: reason for name, _, reason in plan}
    statuses = {name: status for name, status, _ in plan}
    client = eve(world)

    # Pages of 3 end after each pair of ties; pages of 2 cut through the pair (e, f): the cursor
    # must resume inside a group of documents of the same instant, without loss nor repeat.
    for limit, pages in ((3, 3), (2, 4)):
        seen: list[tuple[uuid.UUID, str]] = []
        cursors: list[str | None] = []
        params: dict[str, Any] = {"limit": limit}
        while True:
            response = list_page(client, world.contrats, **params)
            assert response.status_code == 200, response.text
            page = response.json()
            assert page["counts"] == {"pending": 2, "processing": 1, "indexed": 2, "error": 2}
            assert len(page["items"]) <= limit
            for item in page["items"]:
                seen.append((uuid.UUID(item["id"]), item["name"]))
                assert item["status"] == statuses[item["name"]]
                assert item["error_reason"] == reasons[item["name"]]
            cursors.append(page["next_before"])
            if page["next_before"] is None:
                break
            params = {"limit": limit, "before": page["next_before"]}

        assert seen == expected, limit
        assert len(cursors) == pages and cursors[-1] is None, limit
    whole = list_page(client, world.contrats).json()  # default limit (50): one page
    assert [(uuid.UUID(i["id"]), i["name"]) for i in whole["items"]] == expected
    assert whole["next_before"] is None


def test_list_of_an_empty_base_counts_zero(kb_world: World) -> None:
    world = kb_world
    response = list_page(eve(world), world.contrats)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [],
        "next_before": None,
        "counts": dict.fromkeys(STATUSES, 0),
    }


def test_list_shows_the_document_fields(kb_world: World) -> None:
    """The item is the `Document` of the upload's answer: name as given, type, size, status,
    reason, number of pages, dates."""
    world = kb_world
    content = files.pdf(40, pages=2)
    indexed = world.indexed_document(
        world.contrats, ["Article 1", "Article 2"], name="<b>Contrat</b>.pdf", content=content
    )
    [item] = list_page(eve(world), world.contrats).json()["items"]
    assert item == {
        "id": str(indexed.id),
        "name": "<b>Contrat</b>.pdf",
        "media_type": "pdf",
        "size_bytes": len(content),
        "status": "indexed",
        "error_reason": None,
        "page_count": 1,
        "created_at": item["created_at"],
        "indexed_at": item["indexed_at"],
        "source": "upload",
    }
    assert datetime.fromisoformat(item["created_at"]) == world.now
    assert datetime.fromisoformat(item["indexed_at"]) == world.now


def naive_cursor() -> str:
    raw = f"2026-11-24T12:00:00|{uuid.uuid4()}".encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"before": "not-a-cursor"},
        {"before": "MjAyNi0xMS0yNFQxMjowMDowMHxub3QtYS11dWlk"},  # "2026-11-24T12:00:00|not-a-uuid"
        # A valid id, but an instant without time zone.
        {"before": naive_cursor()},
        {"before": "x" * 300},
    ],
    ids=["limit_0", "limit_101", "garbage", "bad_uuid", "naive_instant", "too_long"],
)
def test_list_parameters_are_validated(kb_world: World, params: dict[str, Any]) -> None:
    world = kb_world
    response = list_page(eve(world), world.contrats, **params)
    assert response.status_code == 422, response.text


def test_list_limit_bounds_are_accepted(kb_world: World) -> None:
    world = kb_world
    world.document(world.contrats, "a.pdf")
    for limit in (1, 100):
        response = list_page(eve(world), world.contrats, limit=limit)
        assert response.status_code == 200, response.text
        assert len(response.json()["items"]) == 1


# --- download (FR-60, AC-45, AC-59) ---------------------------------------------------------------


def assert_attachment(response: httpx.Response, name: str, content: bytes) -> None:
    """Plan « Contrat API »: always an attachment, never rendered; the name percent-encoded."""
    assert response.status_code == 200, response.text
    assert response.content == content
    for header, value in ATTACHMENT_HEADERS.items():
        assert response.headers[header] == value, header
    disposition = response.headers["content-disposition"]
    assert disposition == f"attachment; filename*=UTF-8''{quote(name, safe='')}"
    # One parameter only: the name's `"` and `;` are encoded, the type stays `attachment`.
    assert [part.split("=")[0].strip() for part in disposition.split(";")] == [
        "attachment",
        "filename*",
    ]


SCRIPTED_HTML = b"<html><body><script>fetch('/api/organization')</script>Rapport</body></html>"
SCRIPTED_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(document.cookie)</script></svg>'
)


@pytest.mark.parametrize(
    ("name", "content", "media_type"),
    [
        ('Rapport "été"; inline.html', SCRIPTED_HTML, "html"),
        # R1: FR-15 refuses SVG at the upload; the original is put by fixture (a row of a closed
        # type, an SVG body): the headers hold for any original whatever its type.
        ("schéma.svg", SCRIPTED_SVG, "png"),
    ],
    ids=["html", "svg"],
)
def test_download_is_attachment_never_rendered(
    kb_world: World, name: str, content: bytes, media_type: str
) -> None:
    """AC-59 (FR-60): an HTML original and an SVG image holding a script are delivered as files to
    save, never as a page of the application: `application/octet-stream`, `attachment` with the
    name percent-encoded (a `"` or `;` in the name cannot break the header), `nosniff`, a
    sandboxing CSP, `no-store`."""
    world = kb_world
    document = world.document(world.contrats, name, content=content, media_type=media_type)
    world.original(document)

    response = eve(world).get(original_path(world.contrats, document))

    assert_attachment(response, name, content)


def test_error_original_downloadable(kb_world: World) -> None:
    """AC-45, first part (FR-36): a password-protected PDF « in error » keeps its original, which
    Eve (Reader) downloads."""
    world = kb_world
    content = files.pdf(41) + b"%encrypted"
    document = world.document(
        world.contrats, "protege.pdf", "error", "password_protected", content=content
    )
    world.original(document)

    response = eve(world).get(original_path(world.contrats, document))

    assert_attachment(response, "protege.pdf", content)


def test_error_original_downloadable_unless_dangerous(kb_world: World) -> None:
    """AC-45 complete (FR-26, FR-36), through the worker (its prechecks judge both files): a
    password-protected PDF in error keeps its original, which Eve downloads; the DOCX bomb of
    AC-30 in error has no original any more: its download answers as a missing document."""
    world = kb_world
    locked_content = encrypted_pdf(46)
    bomb_content = zips.with_extra_entries(files.docx(47), 10_001)
    locked = world.document(world.contrats, "protege.pdf", content=locked_content)
    world.original(locked)
    bomb = world.document(world.contrats, "piege.docx", content=bomb_content)
    world.original(bomb)

    assert run_worker_until_idle(world, reader=FakeReader({})) == 2

    listed = {
        i["id"]: (i["status"], i["error_reason"])
        for i in list_page(eve(world), world.contrats).json()["items"]
    }
    assert listed == {
        str(locked): ("error", "password_protected"),
        str(bomb): ("error", "dangerous_content"),
    }
    assert_attachment(
        eve(world).get(original_path(world.contrats, locked)), "protege.pdf", locked_content
    )
    response = eve(world).get(original_path(world.contrats, bomb))
    assert (response.status_code, response.json()) == (404, DOCUMENT_NOT_FOUND)


def test_missing_original_is_not_found(kb_world: World) -> None:
    """Plan « Contrat API »: an original destroyed (dangerous content, FR-26) or not on disk
    answers as a document that does not exist."""
    world = kb_world
    document = world.document(world.contrats, "piege.docx", "error", "dangerous_content")

    response = eve(world).get(original_path(world.contrats, document))

    assert (response.status_code, response.json()) == (404, DOCUMENT_NOT_FOUND)


def test_download_writes_nothing(kb_world: World) -> None:
    """Reading an original is not an audited action (FR-66) and changes nothing."""
    world = kb_world
    document = world.document(world.contrats, "contrat.pdf", content=files.pdf(42))
    world.original(document)
    before = world.audit(world.acme)

    assert eve(world).get(original_path(world.contrats, document)).status_code == 200
    assert world.audit(world.acme) == before


# --- deletion (FR-34, FR-35, AC-40) ---------------------------------------------------------------


def unfiltered_ids(world: World, org: uuid.UUID) -> dict[str, set[uuid.UUID]]:
    """Every document id found in the organization's data, read WITHOUT any filter (RLS shows the
    organization's rows), as the API (`forge_app`) and as the worker (`forge_worker`)."""
    app = {
        "documents": {r["id"] for r in world.query(org, "SELECT id FROM documents")},
        "chunks": {r["document_id"] for r in world.query(org, "SELECT document_id FROM chunks")},
    }
    worker = {
        "worker.documents": {r["id"] for r in world.worker_query(org, "SELECT id FROM documents")},
        "worker.chunks": {
            r["document_id"] for r in world.worker_query(org, "SELECT document_id FROM chunks")
        },
        "worker.ingestion_jobs": {
            r["document_id"]
            for r in world.worker_query(org, "SELECT document_id FROM ingestion_jobs")
        },
    }
    return app | worker


def chunk_texts(world: World, org: uuid.UUID) -> set[str]:
    return {r["text"] for r in world.worker_query(org, "SELECT text FROM chunks")}


def test_delete_is_real_and_immediate(kb_world: World) -> None:
    """AC-40 (FR-34, FR-35, FR-66), storage and database: Carole deletes D, indexed: the original
    is gone, no row of D remains (documents, passages and their vectors, job) in an unfiltered
    read as `forge_app` and as `forge_worker`, its download and a second deletion answer as a
    document that does not exist, and `document.deleted` is audited by id, type and size, never by
    name. A pending document (with its job) is deleted the same way; the other documents stay.
    T040: D came out of the direct search before, never after (AC-40, search side). T048: after,
    D is in no RAG conversation either: neither in the context the model receives nor in the
    citations, even when the model cites D's passages (AC-40, RAG side)."""
    world = kb_world
    content = files.pdf(43)
    d_document = world.indexed_document(
        world.contrats,
        ["Clause Zorglub de confidentialité", "Pénalités Zorglub"],
        name="Contrat-Zorglub.pdf",
        content=content,
    )
    d = d_document.id
    pending = world.document(world.contrats, "Annexe-Zorglub.docx", content=files.docx(43))
    kept_document = world.indexed_document(world.contrats, ["Autre contrat"], name="autre.pdf")
    kept = kept_document.id
    for document in (d, pending, kept):
        world.original(document)
    assert world.store is not None
    before = world.audit(world.acme)
    client = carole(world)
    search = {"query": "Clause Zorglub", "knowledge_base_ids": [str(world.contrats.id)]}
    found = client.post("/api/knowledge-bases/search", json=search)
    assert str(d) in {hit["document_id"] for hit in found.json()["hits"]}, found.text

    responses = [client.delete(document_path(world.contrats, doc)) for doc in (d, pending)]

    assert [(r.status_code, r.content) for r in responses] == [(204, b""), (204, b"")]
    assert not world.store.exists(world.acme, d)
    assert not world.store.exists(world.acme, pending)
    assert world.store.exists(world.acme, kept)
    for table, ids in unfiltered_ids(world, world.acme).items():
        assert d not in ids and pending not in ids, table
    assert unfiltered_ids(world, world.acme)["chunks"] == {kept}
    assert not any("Zorglub" in text for text in chunk_texts(world, world.acme))
    for request in (client.get, client.delete):
        path = document_path(world.contrats, d)
        response = request(path + "/original" if request == client.get else path)
        assert (response.status_code, response.json()) == (404, DOCUMENT_NOT_FOUND)
    listed = list_page(client, world.contrats).json()
    assert [item["id"] for item in listed["items"]] == [str(kept)]
    assert listed["counts"] == {"pending": 0, "processing": 0, "indexed": 1, "error": 0}
    searched = client.post("/api/knowledge-bases/search", json=search)
    assert searched.status_code == 200, searched.text
    assert [hit["document_id"] for hit in searched.json()["hits"]] == [str(kept)]
    assert "Zorglub" not in searched.text
    cites = " ".join(f"[{chunk.hex[:8]}]" for chunk in (*d_document.chunks, *kept_document.chunks))
    models = FakeModels(default=[f"Clause {cites}."])
    asked = world.client_as(world.carole, world.acme, models=models).post(
        "/api/agents/rag/invoke",
        json={"message": "Quelle clause ?", "knowledge_base_ids": [str(world.contrats.id)]},
    )
    assert asked.status_code == 200, asked.text
    assert [c["document_id"] for c in asked.json()["rag"]["citations"]] == [str(kept)]
    assert asked.json()["output"] == "Clause [1]."
    [given] = models.received
    assert not any("Zorglub" in str(message.content) for message in given)
    assert "Zorglub" not in asked.text and str(d) not in asked.text

    kb = str(world.contrats.id)
    deletions = [e for e in entries_since(world, world.acme, before) if e[1] == "document.deleted"]
    assert deletions == [
        (
            world.carole.id,
            "document.deleted",
            "success",
            "document",
            str(document),
            {
                "document_id": str(document),
                "knowledge_base_id": kb,
                "media_type": media_type,
                "size_bytes": size,
            },
        )
        for document, media_type, size in (
            (d, "pdf", len(content)),
            (pending, "docx", len(files.docx(43))),
        )
    ]
    assert "Zorglub" not in repr(world.audit(world.acme))


@pytest.mark.parametrize("status", ["processing", "error"])
def test_delete_whatever_the_status(kb_world: World, status: str) -> None:
    """FR-34: a document is deleted whatever its status."""
    world = kb_world
    reason = "unreadable" if status == "error" else None
    document = world.document(world.contrats, "x.pdf", status, reason)
    world.original(document)

    response = carole(world).delete(document_path(world.contrats, document))

    assert response.status_code == 204, response.text
    assert world.query(world.acme, "SELECT id FROM documents") == []
    assert world.worker_query(world.acme, "SELECT document_id FROM ingestion_jobs") == []


def test_delete_without_original_on_disk(kb_world: World) -> None:
    """A document whose original is already gone (destroyed as dangerous) is still deleted."""
    world = kb_world
    document = world.document(world.contrats, "piege.docx", "error", "dangerous_content")

    response = carole(world).delete(document_path(world.contrats, document))

    assert response.status_code == 204, response.text
    assert world.query(world.acme, "SELECT id FROM documents") == []


def test_delete_commits_before_the_file_is_touched(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan « Suppression réelle »: the row is deleted and committed BEFORE the original: when the
    file is deleted, no other connection sees the document any more."""
    world = kb_world
    document = world.document(world.contrats, "contrat.pdf")
    world.original(document)
    assert world.store is not None
    seen_at_file_deletion: list[list[dict[str, Any]]] = []
    real_delete = world.store.delete

    def delete(organization_id: uuid.UUID, document_id: uuid.UUID) -> Any:
        seen_at_file_deletion.append(world.query(world.acme, "SELECT id FROM documents"))
        return real_delete(organization_id, document_id)

    monkeypatch.setattr(world.store, "delete", delete)
    response = carole(world).delete(document_path(world.contrats, document))

    assert response.status_code == 204, response.text
    assert seen_at_file_deletion == [[]]


def test_locked_file_deleted_later(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Plan « Suppression réelle »: an original still open elsewhere (Windows: a download or the
    reading child) cannot be deleted: the deletion is effective anyway (204, row gone, audited,
    nothing downloadable), the locked file is logged by ids only (`forge.storage`) and left in
    place; once released, the deletion of the orphan (the worker's sweep, T036) removes it."""
    world = kb_world
    document = world.document(world.contrats, "Verrou-Zorglub.pdf", content=files.pdf(44))
    path = world.original(document)
    assert world.store is not None
    world.store._sleep = lambda _seconds: None  # type: ignore[method-assign]
    real_unlink = Path.unlink
    attempts: list[Path] = []

    def locked_unlink(self: Path, missing_ok: bool = False) -> None:
        if self == path:
            attempts.append(self)
            raise PermissionError(32, "The process cannot access the file")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", locked_unlink)
    caplog.set_level(logging.DEBUG)
    before = world.audit(world.acme)
    client = carole(world)

    response = client.delete(document_path(world.contrats, document))

    assert response.status_code == 204, response.text
    assert len(attempts) == 3
    assert path.is_file()  # left for the sweep of orphans
    assert world.query(world.acme, "SELECT id FROM documents") == []
    assert [e[1] for e in entries_since(world, world.acme, before)] == ["document.deleted"]
    download = client.get(original_path(world.contrats, document))
    assert (download.status_code, download.json()) == (404, DOCUMENT_NOT_FOUND)
    locked = [r for r in caplog.records if r.name == "forge.storage"]
    assert [r.levelno for r in locked] == [logging.WARNING]
    message = locked[0].getMessage()
    assert message == (
        f"original_delete_locked organization_id={world.acme} document_id={document}"
    )
    assert all("Zorglub" not in r.getMessage() for r in caplog.records)

    monkeypatch.setattr(Path, "unlink", real_unlink)  # the file is released
    assert world.store.delete(world.acme, document) == "deleted"
    assert not path.exists()


# --- documents of elsewhere (AC-29) ---------------------------------------------------------------


def request_for(client: TestClient, action: str, kb: KnowledgeBase, document: uuid.UUID) -> Any:
    if action == "download":
        return client.get(original_path(kb, document))
    return client.delete(document_path(kb, document))


@pytest.mark.parametrize("action", ["download", "delete"])
def test_other_org_document_is_nonexistent(kb_world: World, action: str) -> None:
    """AC-29 (FR-22, FR-64): Carole, with the id of a document of « Ventes » (Globex), gets the
    same answer as for a document that does not exist; the document and its original stay."""
    world = kb_world
    ventes = world.document(world.ventes, "offre.pdf", content=files.pdf(45))
    world.original(ventes)
    client = carole(world)

    crossed = request_for(client, action, world.contrats, ventes)
    unknown = request_for(client, action, world.contrats, uuid.uuid4())

    assert (crossed.status_code, crossed.json()) == (404, DOCUMENT_NOT_FOUND)
    assert (unknown.status_code, unknown.json()) == (404, DOCUMENT_NOT_FOUND)
    assert world.store is not None and world.store.exists(world.globex, ventes)
    assert [r["id"] for r in world.query(world.globex, "SELECT id FROM documents")] == [ventes]


def test_document_of_other_base_is_nonexistent(kb_world: World) -> None:
    """Plan « Réponses de refus »: a document of « RH » (Acme), asked through the path of
    « Contrats », answers as a document that does not exist, for the listing too; it stays."""
    world = kb_world
    rh = world.document(world.rh, "salaires.pdf", content=files.pdf(46))
    world.original(rh)
    client = carole(world)

    for action in ("download", "delete"):
        response = request_for(client, action, world.contrats, rh)
        assert (response.status_code, response.json()) == (404, DOCUMENT_NOT_FOUND), action
    assert list_page(client, world.contrats).json()["items"] == []
    assert world.store is not None and world.store.exists(world.acme, rh)
    assert [r["id"] for r in world.query(world.acme, "SELECT id FROM documents")] == [rh]


@pytest.mark.parametrize("action", ["list", "download", "delete"])
def test_non_member_gets_the_base_gate(kb_world: World, action: str) -> None:
    """A Member of Acme who is not a member of « RH » gets the answer of a base that does not
    exist (the gate, step 4), whatever the document."""
    world = kb_world
    rh = world.document(world.rh, "salaires.pdf")
    client = carole(world)
    if action == "list":
        response = list_page(client, world.rh)
    else:
        response = request_for(client, action, world.rh, rh)
    assert response.status_code == 404
    assert response.json()["code"] == "knowledge_base_not_found"


# --- constitution X: explicit filter on the organization, in addition to RLS ----------------------


def _contexts(world: World, person: Person) -> tuple[KbContext, KbContext]:
    """« Contrats » as Carole's base Owner context, with Acme active, then as if Globex were."""
    principal = Principal(
        user_id=person.id,
        email=person.email,
        email_normalized=person.email,
        name=person.name,
        picture_url=None,
        csrf_token=person.csrf_token,
        session_token_hash=b"",
    )
    member = permissions_for(Role.MEMBER)
    contexts = []
    for org, name in ((world.acme, "Acme"), (world.globex, "Globex")):
        contexts.append(
            KbContext(
                org=OrgContext(principal, org, name, Role.MEMBER, member),
                knowledge_base_id=world.contrats.id,
                name="Contrats",
                level="standard",
                role=KnowledgeBaseRole.OWNER,
                permissions=kb_permissions_for(KnowledgeBaseRole.OWNER),
                access="member",
            )
        )
    return contexts[0], contexts[1]


async def test_document_queries_filter_the_organization_explicitly(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """Constitution X: the list, the counts, the original's lookup and the deletion filter the
    organization explicitly. Under Acme's RLS context, the same base asked as if Globex were active
    gives nothing (RLS alone would let Acme's rows through), and deletes nothing."""
    world = kb_world
    document = world.document(world.contrats, "contrat.pdf")
    own, crossed = _contexts(world, world.carole)
    async with request_db_factory() as db:
        await db.set_user(world.carole.id, world.carole.email)
        await db.set_organization(world.acme)
        crossed_page = await documents.list_documents(db, crossed, before=None, limit=50)
        own_page = await documents.list_documents(db, own, before=None, limit=50)
        crossed_find = await documents.find_document(db, crossed, document)
        own_find = await documents.find_document(db, own, document)
        with pytest.raises(Exception) as refused:
            await documents.delete_document(db, crossed, document, now=world.now)
    assert getattr(refused.value, "code", None) == "document_not_found"
    assert crossed_page.items == [] and set(crossed_page.counts.values()) == {0}
    assert [item.id for item in own_page.items] == [document]
    assert own_page.counts["pending"] == 1
    assert crossed_find is None
    assert own_find is not None and own_find.id == document
    assert [r["id"] for r in world.query(world.acme, "SELECT id FROM documents")] == [document]
