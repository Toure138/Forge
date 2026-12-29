"""Upload of a document (spec 004, T027 and T028; plan « Dépôt et contrôles », P4).

`POST /api/knowledge-bases/{kb_id}/documents`: one file per request, raw body read in a stream,
name in `X-File-Name` (UTF-8, percent-encoded), size of the batch in `X-Upload-Batch-Size`,
`Content-Length` required. The gate (`kb:write`), the headers, the name and the extension are
checked before the body is read; the body is streamed to the staging directory with its SHA-256,
its real type checked, then the document and its ingestion job are created in one transaction
(quota of the organization, duplicates in the base), the original renamed into place before the
commit (AC-7, AC-20 to AC-28, FR-14 to FR-22, FR-26, FR-66).

Fixture `kb_world`: « Contrats » (Acme: Carole owner, Eve reader), « RH » (Acme: Alice owner),
« Ventes » (Globex: Gina owner). The originals live in `world.store` (this test's `tmp_path`).

Bodies that must not be held in memory are streamed by `stream_upload`: an `httpx.AsyncClient`
on `httpx.ASGITransport` (which pulls the request body chunk by chunk, unlike `TestClient`, which
reads it whole first), run in the event loop of the test client's application.
"""

import hashlib
import logging
import threading
import tracemalloc
import uuid
import zipfile
from collections.abc import AsyncIterator, Iterable, Iterator
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient
from uvicorn.protocols.utils import get_path_with_query_string

from app.db.context import RequestDb
from app.services import documents
from tests.conftest import TEST_BASE_URL, RequestDbFactory
from tests.factories import KnowledgeBase, World
from tests.fakes import files, zips
from tests.fakes.reader import FakeReader, blocked, simple_document
from tests.ingestion.conftest import wait_until, worker_in_background
from tests.route_requests import RAW_BODY_SAMPLES

MIB = 1 << 20
MAX_FILE = 100 * MIB  # UPLOAD_MAX_FILE_BYTES by default (AC-25)
QUOTA = 10 * 1024 * MIB  # ORGANIZATION_STORAGE_QUOTA_BYTES by default (AC-26)

PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}
KB_NOT_FOUND = {"code": "knowledge_base_not_found", "message": "Knowledge base not found."}
UNSUPPORTED = {"code": "unsupported_format", "message": "This file format is not supported."}
MISMATCH = {
    "code": "file_type_mismatch",
    "message": "The content of the file does not match its format.",
}
INVALID_TEXT = {"code": "invalid_text_file", "message": "The file is not valid text."}
INVALID_NAME = {"code": "invalid_file_name", "message": "Invalid file name."}
TOO_LARGE = {"code": "file_too_large", "message": "The file is larger than the platform limit."}
LENGTH_REQUIRED = {
    "code": "length_required",
    "message": "Content-Length must give the exact size of the file.",
}
STORAGE_FULL = {
    "code": "storage_full",
    "message": "The storage space of your organization is full.",
}
DUPLICATE_NAME = {
    "code": "duplicate_name",
    "message": "A document with this name already exists in this knowledge base.",
}


def too_many_files(limit: int = 500) -> dict[str, str]:
    return {"code": "too_many_files", "message": f"An upload holds at most {limit} files."}


def upload_headers(name: str | None, *, batch: int | str | None = 1) -> dict[str, str]:
    headers = {"Content-Type": "application/octet-stream"}
    if name is not None:
        headers["X-File-Name"] = quote(name, safe="")
    if batch is not None:
        headers["X-Upload-Batch-Size"] = str(batch)
    return headers


def documents_path(kb: KnowledgeBase) -> str:
    return f"/api/knowledge-bases/{kb.id}/documents"


def upload(
    client: TestClient,
    kb: KnowledgeBase,
    name: str | None,
    data: bytes,
    *,
    batch: int | str | None = 1,
) -> httpx.Response:
    """A whole body (`TestClient` sets `Content-Length`)."""
    return client.post(documents_path(kb), content=data, headers=upload_headers(name, batch=batch))


def stream_upload(
    client: TestClient,
    kb: KnowledgeBase,
    name: str,
    chunks: Iterable[bytes],
    *,
    length: int | str | None,
    pulled: list[int] | None = None,
    app: Any = None,
    during: Any = None,
) -> httpx.Response:
    """Upload `chunks` as a stream: never joined, pulled by the application one at a time
    (`pulled` records the size of each chunk pulled). `length=None` sends no `Content-Length`.
    `during(http)`, if given, runs (awaited) once the first chunk has been pulled."""

    async def run() -> httpx.Response:
        transport = httpx.ASGITransport(app=app or client.app)
        async with httpx.AsyncClient(transport=transport, base_url=TEST_BASE_URL) as http:
            http.headers.update(client.headers)
            http.headers["Cookie"] = _cookie_header(client)

            async def body() -> AsyncIterator[bytes]:
                for index, chunk in enumerate(chunks):
                    if pulled is not None:
                        pulled.append(len(chunk))
                    yield chunk
                    if index == 0 and during is not None:
                        await during(http)

            headers = upload_headers(name)
            if length is not None:
                headers["Content-Length"] = str(length)
            return await http.post(documents_path(kb), content=body(), headers=headers)

    assert client.portal is not None
    response: httpx.Response = client.portal.call(run)
    return response


def stored_files(world: World) -> list[Path]:
    """Every file of the store: originals and staging area."""
    assert world.store is not None
    roots = (world.store.root, world.store.staging)
    return sorted(
        path for root in roots if root.exists() for path in root.rglob("*") if path.is_file()
    )


def document_rows(world: World, org: uuid.UUID) -> list[dict[str, Any]]:
    return world.query(org, "SELECT * FROM documents WHERE organization_id = %s ORDER BY id", org)


def job_rows(world: World, org: uuid.UUID) -> list[dict[str, Any]]:
    """The ingestion jobs, read as the worker (`forge_app` may only insert them)."""
    return world.worker_query(
        org, "SELECT * FROM ingestion_jobs WHERE organization_id = %s ORDER BY document_id", org
    )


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


def assert_nothing_kept(world: World, org: uuid.UUID) -> None:
    """No original, no staging file, no document, no job (« rien n'en est conservé »)."""
    assert stored_files(world) == []
    assert document_rows(world, org) == []
    assert job_rows(world, org) == []


def pdf_of_size(size: int, seed: int = 0) -> bytes:
    """A PDF (valid signature) padded with spaces to exactly `size` bytes."""
    head = files.pdf(seed)
    assert len(head) <= size
    return head + b" " * (size - len(head))


def editor(world: World) -> TestClient:
    """Carole, base Owner of « Contrats » (`kb:write`), in Acme."""
    return world.client_as(world.carole, world.acme)


# --- T027: before the body (AC-7, AC-24, AC-25) ---------------------------------------------------


def test_reader_upload_refused_before_body_read(kb_world: World) -> None:
    """AC-7 (FR-5): Eve, Reader of « Contrats », cannot upload: 403 audited with the base, and not
    a byte of the body is read, nothing is kept."""
    world = kb_world
    before = world.audit(world.acme)
    eve = world.client_as(world.eve, world.acme)
    pulled: list[int] = []

    response = stream_upload(
        eve, world.contrats, "contrat.pdf", [files.pdf(1)], length=len(files.pdf(1)), pulled=pulled
    )

    assert (response.status_code, response.json()) == (403, PERMISSION_DENIED)
    assert pulled == []
    assert_nothing_kept(world, world.acme)
    kb = str(world.contrats.id)
    assert entries_since(world, world.acme, before) == [
        (
            world.eve.id,
            "permission.denied",
            "denied",
            "knowledge_base",
            kb,
            {"permission": "kb:write", "knowledge_base_id": kb},
        )
    ]


@pytest.mark.parametrize("extension", ["zip", "doc", "xls", "ppt"])
def test_unsupported_formats_rejected(kb_world: World, extension: str) -> None:
    """AC-24 (FR-15): ZIP and the old binary Office formats: 415, nothing kept."""
    world = kb_world
    response = upload(editor(world), world.contrats, f"archive.{extension}", files.docx(1))
    assert (response.status_code, response.json()) == (415, UNSUPPORTED)
    assert_nothing_kept(world, world.acme)


@pytest.mark.parametrize("size", [MAX_FILE, MAX_FILE + 1], ids=["100MiB", "100MiB+1"])
def test_file_size_boundary(kb_world: World, size: int) -> None:
    """AC-25 (FR-17): 100 MiB exactly is accepted, one byte more is refused (413) BEFORE the body
    is read: nothing of it is kept, even partly. The body is generated chunk by chunk and never
    held in memory, neither by the test nor by the application (traced allocations)."""
    world = kb_world
    carole = editor(world)
    head = pdf_of_size(MIB, 2)
    filler = b" " * MIB

    def chunks() -> Iterator[bytes]:
        yield head
        for _ in range(MAX_FILE // MIB - 1):
            yield filler
        if size > MAX_FILE:
            yield b" "

    pulled: list[int] = []
    tracemalloc.start()
    try:
        response = stream_upload(
            carole, world.contrats, "gros.pdf", chunks(), length=size, pulled=pulled
        )
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    try:
        if size > MAX_FILE:
            assert (response.status_code, response.json()) == (413, TOO_LARGE)
            assert pulled == []
            assert_nothing_kept(world, world.acme)
        else:
            assert response.status_code == 201, response.text
            assert response.json()["size_bytes"] == MAX_FILE
            assert sum(pulled) == MAX_FILE
            assert peak < 16 * MIB, f"{peak} bytes allocated at the peak"
            document = uuid.UUID(response.json()["id"])
            assert world.store is not None
            original = world.store.path_for(world.acme, document)
            assert original.stat().st_size == MAX_FILE
            expected = hashlib.sha256(head)
            for _ in range(MAX_FILE // MIB - 1):
                expected.update(filler)
            assert document_rows(world, world.acme)[0]["sha256"] == expected.hexdigest()
    finally:
        for path in stored_files(world):  # 100 MiB: not left for pytest's temporary directories
            path.unlink()


def test_body_longer_than_announced_is_cut(kb_world: World) -> None:
    """AC-25 (« même partiellement »): a body longer than its `Content-Length` is cut as soon as it
    exceeds it: 413, the staging file deleted, nothing kept."""
    world = kb_world
    pulled: list[int] = []
    chunk = pdf_of_size(1_000, 3)
    response = stream_upload(
        editor(world),
        world.contrats,
        "menteur.pdf",
        [chunk, chunk, chunk],
        length=1_000,
        pulled=pulled,
    )
    assert (response.status_code, response.json()) == (413, TOO_LARGE)
    assert pulled == [1_000, 1_000]  # the third chunk is never pulled
    assert_nothing_kept(world, world.acme)


@pytest.mark.parametrize(
    "length",
    [None, "abc", "-1", "1e3", "2000"],
    ids=["missing", "text", "negative", "float", "body_shorter"],
)
def test_length_required(kb_world: World, length: str | None) -> None:
    """`Content-Length` is required (411) and must give the exact size: absent, not a number, or
    larger than the body actually sent -> 411, nothing kept."""
    world = kb_world
    response = stream_upload(
        editor(world), world.contrats, "court.pdf", [pdf_of_size(1_000, 4)], length=length
    )
    assert (response.status_code, response.json()) == (411, LENGTH_REQUIRED)
    assert_nothing_kept(world, world.acme)


@pytest.mark.parametrize("batch", [500, 501])
def test_batch_size_boundary(kb_world: World, batch: int) -> None:
    """AC-25 (FR-17, R2): a batch declared of 500 files is accepted, 501 refused (422) before
    anything is read."""
    world = kb_world
    response = upload(editor(world), world.contrats, "lot.pdf", files.pdf(5), batch=batch)
    if batch == 500:
        assert response.status_code == 201, response.text
    else:
        assert (response.status_code, response.json()) == (422, too_many_files())
        assert_nothing_kept(world, world.acme)


@pytest.mark.parametrize("batch", ["0", "-3", "deux", ""])
def test_invalid_batch_size_rejected(kb_world: World, batch: str) -> None:
    world = kb_world
    response = upload(editor(world), world.contrats, "lot.pdf", files.pdf(5), batch=batch)
    assert (response.status_code, response.json()) == (422, too_many_files())
    assert_nothing_kept(world, world.acme)


def test_missing_batch_size_is_a_single_file(kb_world: World) -> None:
    world = kb_world
    response = upload(editor(world), world.contrats, "seul.pdf", files.pdf(5), batch=None)
    assert response.status_code == 201, response.text


def test_operator_limit_applies(kb_world: World) -> None:
    """AC-25: values changed by the operator are the ones applied (file size, batch size)."""
    world = kb_world
    carole = world.client_as(
        world.carole,
        world.acme,
        settings={
            "upload_max_file_bytes": 2_000,
            "upload_max_files": 3,
            "attachment_max_file_bytes": 2_000,
        },
    )
    too_big = upload(carole, world.contrats, "a.pdf", pdf_of_size(2_001, 6))
    fits = upload(carole, world.contrats, "b.pdf", pdf_of_size(2_000, 6))
    batch_too_big = upload(carole, world.contrats, "c.pdf", pdf_of_size(1_000, 7), batch=4)
    batch_fits = upload(carole, world.contrats, "d.pdf", pdf_of_size(1_000, 7), batch=3)

    assert (too_big.status_code, too_big.json()) == (413, TOO_LARGE)
    assert fits.status_code == 201, fits.text
    assert (batch_too_big.status_code, batch_too_big.json()) == (422, too_many_files(3))
    assert batch_fits.status_code == 201, batch_fits.text


@pytest.mark.parametrize(
    "raw_header",
    [
        quote("contrat\x01.pdf", safe=""),
        quote("contrat\u202efdp.pdf", safe=""),
        quote("x" * 252 + ".pdf", safe=""),
        None,
        "%FF%FE.pdf",
        "contraté.pdf",
    ],
    ids=["c0", "bidi", "too_long", "missing", "not_utf8", "not_percent_encoded"],
)
def test_invalid_file_name_rejected(kb_world: World, raw_header: str | None) -> None:
    """FR-19, R11: a name with a control character, a bidirectional control or of more than 255
    characters is refused (422), as is a missing or badly encoded `X-File-Name`; nothing kept."""
    world = kb_world
    headers = upload_headers(None)
    if raw_header is not None:
        headers["X-File-Name"] = raw_header
    response = editor(world).post(
        documents_path(world.contrats),
        content=files.pdf(8),
        headers={k: v.encode("latin-1") if k == "X-File-Name" else v for k, v in headers.items()},  # type: ignore[misc]
    )
    assert (response.status_code, response.json()) == (422, INVALID_NAME)
    assert_nothing_kept(world, world.acme)


@pytest.mark.parametrize(
    ("name", "reason", "media_type"),
    [
        ("Contrat-Zorglub\x01.pdf", "file_name_control_character", "pdf"),
        ("Rapport\x85Zorglub.docx", "file_name_control_character", "docx"),
        # Displayed « photo-Zorglubexe.png »: an executable disguised as an image (R11).
        ("photo-Zorglub\u202egnp.exe", "file_name_bidi_control", None),
        ("Zorglub\u2066.pdf", "file_name_bidi_control", "pdf"),
    ],
    ids=["c0", "c1", "bidi_disguised_exe", "bidi_isolate"],
)
def test_unsafe_file_name_refusal_is_audited(
    kb_world: World, name: str, reason: str, media_type: str | None
) -> None:
    """FR-66 (« dépôt refusé pour raison de sécurité »), R11: a name refused for its control or
    bidirectional control characters is audited `document.upload_rejected`, with an explicit
    reason, the base, the announced type (that of the extension, None if not supported) and the
    announced size; never the name. Nothing of the body is read, nothing kept."""
    world = kb_world
    before = world.audit(world.acme)
    data = files.pdf(13)
    pulled: list[int] = []

    response = stream_upload(
        editor(world), world.contrats, name, [data], length=len(data), pulled=pulled
    )

    assert (response.status_code, response.json()) == (422, INVALID_NAME)
    assert pulled == []
    assert_nothing_kept(world, world.acme)
    kb = str(world.contrats.id)
    assert entries_since(world, world.acme, before) == [
        (
            world.carole.id,
            "document.upload_rejected",
            "denied",
            "knowledge_base",
            kb,
            {
                "knowledge_base_id": kb,
                "reason": reason,
                "media_type": media_type,
                "size_bytes": len(data),
            },
        )
    ]
    assert "Zorglub" not in repr(world.audit(world.acme))


@pytest.mark.parametrize(
    "raw_header",
    [quote("Zorglub" + "x" * 245 + ".pdf", safe=""), None, "", "%FF%FE.pdf", "Zorglub-é.pdf"],
    ids=["too_long", "missing", "empty", "not_utf8", "not_percent_encoded"],
)
def test_harmless_name_refusals_are_not_audited(kb_world: World, raw_header: str | None) -> None:
    """A name merely too long, absent, empty or badly encoded is refused (422) but is no security
    refusal: nothing in the audit log."""
    world = kb_world
    before = world.audit(world.acme)
    headers = upload_headers(None)
    if raw_header is not None:
        headers["X-File-Name"] = raw_header
    response = editor(world).post(
        documents_path(world.contrats),
        content=files.pdf(14),
        headers={k: v.encode("latin-1") if k == "X-File-Name" else v for k, v in headers.items()},  # type: ignore[misc]
    )
    assert (response.status_code, response.json()) == (422, INVALID_NAME)
    assert_nothing_kept(world, world.acme)
    assert world.audit(world.acme) == before


def test_name_of_255_characters_is_accepted(kb_world: World) -> None:
    world = kb_world
    name = "é" * 251 + ".pdf"
    response = upload(editor(world), world.contrats, name, files.pdf(9))
    assert response.status_code == 201, response.text
    assert response.json()["name"] == name


# --- T027: the real type (AC-22, AC-23) -----------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "data", "media_type"),
    [
        ("contrat.pdf", files.exe(1), "pdf"),
        ("contrat.docx", files.pdf(1), "docx"),
    ],
    ids=["exe_as_pdf", "pdf_as_docx"],
)
def test_real_type_mismatch_rejected_and_audited(
    kb_world: World, name: str, data: bytes, media_type: str
) -> None:
    """AC-22 (FR-16, FR-66): refused (422), no original, no document; the audit log notes an
    upload refused for a security reason: reason, announced type and size, never the name."""
    world = kb_world
    before = world.audit(world.acme)
    response = upload(editor(world), world.contrats, name, data)

    assert (response.status_code, response.json()) == (422, MISMATCH)
    assert_nothing_kept(world, world.acme)
    kb = str(world.contrats.id)
    entries = entries_since(world, world.acme, before)
    assert entries == [
        (
            world.carole.id,
            "document.upload_rejected",
            "denied",
            "knowledge_base",
            kb,
            {
                "knowledge_base_id": kb,
                "reason": "file_type_mismatch",
                "media_type": media_type,
                "size_bytes": len(data),
            },
        )
    ]
    assert "contrat" not in repr(world.audit(world.acme))


def test_binary_text_file_rejected(kb_world: World) -> None:
    """AC-23 (FR-16): « notes.txt » holding binary bytes is refused, and audited."""
    world = kb_world
    before = world.audit(world.acme)
    data = b"Notes de r\xe9union\x00\x01\x02 binaires"
    response = upload(editor(world), world.contrats, "notes.txt", data)

    assert (response.status_code, response.json()) == (422, INVALID_TEXT)
    assert_nothing_kept(world, world.acme)
    [entry] = entries_since(world, world.acme, before)
    assert entry[1:3] == ("document.upload_rejected", "denied")
    assert entry[5] == {
        "knowledge_base_id": str(world.contrats.id),
        "reason": "invalid_text_file",
        "media_type": "txt",
        "size_bytes": len(data),
    }


@pytest.mark.parametrize(
    ("data", "max_entries"),
    [
        pytest.param(zips.forged(1, 0xFFFF_FFFE), 10_000, id="huge_directory"),
        pytest.param(zips.with_long_names(files.docx(11), 20, 1_000), 30, id="honest_long_names"),
    ],
)
def test_oversized_zip_directory_accepted_for_the_worker(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, data: bytes, max_entries: int
) -> None:
    """Correction after T018 (FR-26, AC-30): a package whose central directory is announced too
    large is never opened by the API; it is accepted (« en attente ») on its ZIP signature, and
    the worker's precheck will refuse it as `dangerous_content` and destroy it."""
    world = kb_world
    carole = world.client_as(
        world.carole, world.acme, settings={"read_max_archive_entries": max_entries}
    )

    def refuse(self: zipfile.ZipFile, *args: object, **kwargs: object) -> None:
        raise AssertionError("ZipFile opened by the API")

    monkeypatch.setattr(zipfile.ZipFile, "__init__", refuse)
    response = upload(carole, world.contrats, "paquet.docx", data)

    assert response.status_code == 201, response.text
    assert response.json()["status"] == "pending"


def test_file_name_not_in_access_log(kb_world: World, caplog: pytest.LogCaptureFixture) -> None:
    """P4: the name travels in a header, never in the URL: the access log line (built from the
    path and the query string, as uvicorn does) and every log record of the upload ignore it."""
    world = kb_world
    name = "Rapport-Zorglub-confidentiel.pdf"
    carole = editor(world)
    scopes: list[dict[str, Any]] = []

    async def capture(scope: Any, receive: Any, send: Any) -> None:
        scopes.append(scope)
        await carole.app(scope, receive, send)

    caplog.set_level(logging.DEBUG)
    response = stream_upload(
        carole, world.contrats, name, [files.pdf(12)], length=len(files.pdf(12)), app=capture
    )

    assert response.status_code == 201, response.text
    [scope] = scopes
    access_line = logging.LogRecord(  # as uvicorn's access logger formats it
        "uvicorn.access",
        logging.INFO,
        __file__,
        0,
        '%s - "%s %s HTTP/%s" %d',
        (
            "127.0.0.1:50000",
            scope["method"],
            get_path_with_query_string(scope),
            scope["http_version"],
            response.status_code,
        ),
        None,
    ).getMessage()
    for secret in ("Zorglub", quote(name, safe="")):
        assert secret not in access_line
        assert all(secret not in record.getMessage() for record in caplog.records)


# --- T028: the document and its job (AC-20, AC-21, AC-26 to AC-28) --------------------------------


def test_upload_creates_pending_document_and_job_in_same_transaction(kb_world: World) -> None:
    """AC-20 (reception; FR-14, FR-20, FR-22, FR-66): a text PDF, a DOCX and a PNG: 201, each a
    `pending` document with its ingestion job, its original under `<organization>/<document>`,
    and one `document.uploaded` entry by id, type and size, without the name."""
    world = kb_world
    before = world.audit(world.acme)
    carole = editor(world)
    sent = {
        "Contrat-Zorglub.pdf": (files.pdf(20), "pdf"),
        "Annexe-Zorglub.docx": (files.docx(20), "docx"),
        "Schema-Zorglub.png": (files.png(20), "png"),
    }

    responses = {
        name: upload(carole, world.contrats, name, data) for name, (data, _) in sent.items()
    }

    assert world.store is not None
    expected_entries = []
    for name, response in responses.items():
        data, media_type = sent[name]
        assert response.status_code == 201, response.text
        body = response.json()
        document = uuid.UUID(body["id"])
        assert datetime.fromisoformat(body.pop("created_at")) == world.now
        assert body == {
            "id": str(document),
            "name": name,
            "media_type": media_type,
            "size_bytes": len(data),
            "status": "pending",
            "error_reason": None,
            "page_count": None,
            "indexed_at": None,
            "source": "upload",
        }
        assert world.store.path_for(world.acme, document).read_bytes() == data
        expected_entries.append(
            (
                world.carole.id,
                "document.uploaded",
                "success",
                "document",
                str(document),
                {
                    "document_id": str(document),
                    "knowledge_base_id": str(world.contrats.id),
                    "media_type": media_type,
                    "size_bytes": len(data),
                },
            )
        )
    rows = {row["name"]: row for row in document_rows(world, world.acme)}
    assert set(rows) == set(sent)
    for name, row in rows.items():
        data, media_type = sent[name]
        assert row["knowledge_base_id"] == world.contrats.id
        assert row["name_key"] == name.lower()
        assert row["sha256"] == hashlib.sha256(data).hexdigest()
        assert (row["status"], row["error_reason"], row["page_count"]) == ("pending", None, None)
        assert row["uploaded_by"] == world.carole.id
    jobs = job_rows(world, world.acme)
    assert {job["document_id"] for job in jobs} == {row["id"] for row in rows.values()}
    assert all(
        (job["attempts"], job["lease_token"], job["lease_expires_at"]) == (0, None, None)
        for job in jobs
    )
    assert entries_since(world, world.acme, before) == expected_entries
    assert "Zorglub" not in repr(world.audit(world.acme))
    assert world.store.staging.exists() is False or list(world.store.staging.iterdir()) == []


def test_upload_answers_before_reading_then_indexed(kb_world: World) -> None:
    """AC-20 (indexing; FR-20, T032): the worker running, its fake reader blocked on the first
    document it reads: the PDF, the DOCX and the PNG are all answered 201 `pending` while that
    reading is blocked; once the reader is released and the worker has passed, the three are
    `indexed` with their passages."""
    world = kb_world
    carole = editor(world)
    release = threading.Event()
    sent = {
        "Contrat-Zorglub.pdf": files.pdf(21),
        "Annexe-Zorglub.docx": files.docx(21),
        "Schema-Zorglub.png": files.png(21),
    }
    answers = {
        name: blocked(release, simple_document(f"Passage fictif de {name.split('-')[0]}."))
        for name in sent
    }
    reader = FakeReader(
        {hashlib.sha256(data).hexdigest(): answers[name] for name, data in sent.items()}
    )

    with worker_in_background(world, reader=reader):
        first = upload(carole, world.contrats, "Contrat-Zorglub.pdf", sent["Contrat-Zorglub.pdf"])
        assert answers["Contrat-Zorglub.pdf"].started.wait(10)  # the worker reads it, blocked
        others = [
            upload(carole, world.contrats, name, sent[name])
            for name in ("Annexe-Zorglub.docx", "Schema-Zorglub.png")
        ]
        responses = [first, *others]
        assert [(r.status_code, r.json()["status"]) for r in responses] == [(201, "pending")] * 3
        assert not release.is_set() and len(reader.calls) == 1
        release.set()

        def all_indexed() -> bool:
            listed = carole.get(documents_path(world.contrats)).json()
            return listed["counts"]["indexed"] == 3

        wait_until(all_indexed)

    listed = carole.get(documents_path(world.contrats)).json()
    assert {(d["name"], d["status"], d["error_reason"]) for d in listed["items"]} == {
        (name, "indexed", None) for name in sent
    }
    for response in responses:
        document = response.json()["id"]
        passages = world.query(
            world.acme,
            "SELECT text FROM chunks WHERE organization_id = %s AND document_id = %s",
            world.acme,
            uuid.UUID(document),
        )
        assert len(passages) == 1
    assert job_rows(world, world.acme) == []


def test_failure_after_the_inserts_leaves_nothing(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-20 (same operation): the document, its job and its audit entry are written in one
    transaction: a failure after the inserts leaves none of them, nor any file."""
    world = kb_world
    before = world.audit(world.acme)

    async def failing_record(*args: Any, **kwargs: Any) -> int:
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(documents.audit, "record", failing_record)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        upload(editor(world), world.contrats, "contrat.pdf", files.pdf(21))
    assert_nothing_kept(world, world.acme)
    assert world.audit(world.acme) == before


def test_commit_failure_removes_moved_file(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan step 9: the original is renamed into place BEFORE the commit; if the commit fails,
    the moved file is deleted: neither a row nor a file remains."""
    world = kb_world
    assert world.store is not None
    originals = world.store.root
    real_transaction = documents.organization_transaction
    moved: list[bool] = []

    @asynccontextmanager
    async def commit_fails(*args: Any, **kwargs: Any) -> AsyncIterator[RequestDb]:
        async with real_transaction(*args, **kwargs) as db:
            yield db
            moved.append(any(path.is_file() for path in originals.rglob("*")))
            raise RuntimeError("commit failed")

    monkeypatch.setattr(documents, "organization_transaction", commit_fails)
    with pytest.raises(RuntimeError, match="commit failed"):
        upload(editor(world), world.contrats, "contrat.pdf", files.pdf(22))
    assert moved == [True]  # the original was in place when the commit was attempted
    assert_nothing_kept(world, world.acme)


def test_storage_quota_full_and_other_org_unaffected(kb_world: World) -> None:
    """AC-26 (FR-17, FR-18): Acme's originals take 10 GiB minus 1 MiB: a 2 MiB file is refused
    (409 `storage_full`, nothing kept); 1 MiB exactly still fits; Gina uploads in Globex."""
    world = kb_world
    occupy(world, world.rh, QUOTA - MIB)
    carole = editor(world)

    refused = upload(carole, world.contrats, "deux-mo.pdf", pdf_of_size(2 * MIB, 23))
    assert (refused.status_code, refused.json()) == (409, STORAGE_FULL)
    assert len(document_rows(world, world.acme)) == 1
    assert stored_files(world) == []

    fits = upload(carole, world.contrats, "un-mo.pdf", pdf_of_size(MIB, 24))
    assert fits.status_code == 201, fits.text
    full = upload(carole, world.contrats, "un-octet.txt", b"x")
    assert (full.status_code, full.json()) == (409, STORAGE_FULL)

    gina = world.client_as(world.gina, world.globex)
    globex = upload(gina, world.ventes, "deux-mo.pdf", pdf_of_size(2 * MIB, 23))
    assert globex.status_code == 201, globex.text


async def test_quota_sum_filters_the_organization_explicitly(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """Constitution X (after T028): the storage used by an organization is summed with an
    explicit filter on it, in addition to RLS. Under Acme's RLS context, asking for Globex's sum
    gives 0 (RLS alone would give Acme's)."""
    world = kb_world
    occupy(world, world.rh, 7 * MIB)
    occupy(world, world.ventes, 3 * MIB)
    async with request_db_factory() as db:
        await db.set_user(world.carole.id, world.carole.email)
        await db.set_organization(world.acme)
        own = await documents.used_storage(db, world.acme)
        crossed = await documents.used_storage(db, world.globex)
    assert (own, crossed) == (7 * MIB, 0)


def occupy(world: World, kb: KnowledgeBase, size: int) -> None:
    """A document row of `kb` whose original takes `size` bytes (no file: only the sum counts)."""
    now = world.now
    world.execute(
        kb.organization_id,
        "INSERT INTO documents (id, organization_id, knowledge_base_id, name, name_key,"
        " media_type, size_bytes, sha256, status, uploaded_by, created_at, updated_at)"
        " VALUES (%s, %s, %s, 'occupant.pdf', 'occupant.pdf', 'pdf', %s, %s, 'pending', %s, %s,"
        " %s)",
        uuid.uuid4(),
        kb.organization_id,
        kb.id,
        size,
        "0" * 64,
        kb.created_by,
        now,
        now,
    )


def test_duplicate_name_and_content_rules(kb_world: World) -> None:
    """AC-28 (FR-21, R10): in « Contrats », the same name (case and NFC aside) is refused, and the
    same content under another name is refused with the existing document's name; in another base
    of Acme, or in Globex, the same content is accepted without any mention of « Contrats »."""
    world = kb_world
    carole = editor(world)
    content = files.pdf(25)
    first = upload(carole, world.contrats, "contrat-a.pdf", content)
    assert first.status_code == 201, first.text
    existing = first.json()["id"]

    same_name = upload(carole, world.contrats, "contrat-a.pdf", files.pdf(26))
    same_name_other_case = upload(carole, world.contrats, "CONTRAT-A.PDF", files.pdf(27))
    same_content = upload(carole, world.contrats, "copie.pdf", content)

    assert (same_name.status_code, same_name.json()) == (409, DUPLICATE_NAME)
    assert (same_name_other_case.status_code, same_name_other_case.json()) == (409, DUPLICATE_NAME)
    assert (same_content.status_code, same_content.json()) == (
        409,
        {
            "code": "duplicate_content",
            "message": "A document with the same content already exists in this knowledge base.",
            "existing_document": {"id": existing, "name": "contrat-a.pdf"},
        },
    )
    assert len(document_rows(world, world.acme)) == 1

    alice = world.client_as(world.alice, world.acme)
    gina = world.client_as(world.gina, world.globex)
    for response in (
        upload(alice, world.rh, "copie.pdf", content),
        upload(gina, world.ventes, "contrat-a.pdf", content),
    ):
        assert response.status_code == 201, response.text
        assert str(world.contrats.id) not in response.text and existing not in response.text
    assert stored_files(world) == sorted(
        [
            world.store.path_for(row["organization_id"], row["id"])  # type: ignore[union-attr]
            for org in (world.acme, world.globex)
            for row in document_rows(world, org)
        ]
    )


@pytest.mark.parametrize("name", ["../../config.pdf", "<img src=x onerror=alert(1)>.pdf"])
def test_hostile_names_stored_by_id_only(kb_world: World, tmp_path: Path, name: str) -> None:
    """AC-27 (FR-19, FR-22): accepted, the name kept as given (data, neither a path nor markup),
    the original only under `<organization>/<document>` of the store: nothing anywhere else."""
    world = kb_world
    response = upload(editor(world), world.contrats, name, files.pdf(28))

    assert response.status_code == 201, response.text
    assert response.json()["name"] == name
    document = uuid.UUID(response.json()["id"])
    assert world.store is not None
    original = world.store.path_for(world.acme, document)
    assert original == world.store.root / str(world.acme) / str(document)
    written = sorted(path for path in tmp_path.rglob("*") if path.is_file())
    assert written == [original]
    assert document_rows(world, world.acme)[0]["name"] == name


def test_folder_of_20_files_reports_each_file(kb_world: World) -> None:
    """AC-21 (FR-14): a folder of 20 files, sent one per request as the interface does, among them
    an executable renamed as a PDF: 19 documents created, the trapped file refused with its
    reason, each file with its own result."""
    world = kb_world
    carole = editor(world)
    kinds = ("pdf", "png", "jpeg", "tiff", "docx", "pptx", "xlsx", "txt", "md", "csv", "html")
    folder = [
        (f"dossier/{index:02d}{files.EXTENSIONS[kind]}", files.sample(kind, 100 + index))
        for index, kind in enumerate(kinds * 2)
    ][:19]
    folder.insert(10, ("dossier/piege.pdf", files.exe(100)))

    results = {name: upload(carole, world.contrats, name, data, batch=20) for name, data in folder}

    assert len(results) == 20
    refused = {name: r.json() for name, r in results.items() if r.status_code != 201}
    assert refused == {"dossier/piege.pdf": MISMATCH}
    assert results["dossier/piege.pdf"].status_code == 422
    created = {r.json()["name"] for r in results.values() if r.status_code == 201}
    assert created == {name for name, _ in folder} - {"dossier/piege.pdf"}
    assert {row["name"] for row in document_rows(world, world.acme)} == created
    assert len(job_rows(world, world.acme)) == 19


# --- Requests and locks around the body -----------------------------------------------------------


def test_session_not_locked_while_the_body_is_read(kb_world: World) -> None:
    """No connection, transaction nor lock is held while the body is received (it may take
    minutes): another request of the same session, sent during the upload, is answered at once
    (the session row, updated by every request, would otherwise stay locked)."""
    world = kb_world
    answered: list[int] = []

    async def other_request(http: httpx.AsyncClient) -> None:
        with anyio.fail_after(10):
            answered.append((await http.get("/api/knowledge-bases")).status_code)

    data = pdf_of_size(2_000, 29)
    response = stream_upload(
        editor(world),
        world.contrats,
        "lent.pdf",
        [data[:1_000], data[1_000:]],
        length=len(data),
        during=other_request,
    )
    assert answered == [200]
    assert response.status_code == 201, response.text


def test_access_lost_during_the_upload_is_refused(kb_world: World) -> None:
    """The right to write is checked again in the transaction that creates the document: Eve,
    Editor of « Contrats », removed from it while her file is being received, gets the answer of
    a base she cannot see; nothing is kept."""
    world = kb_world
    world.execute(
        world.acme,
        "UPDATE knowledge_base_members SET role = 'editor' WHERE knowledge_base_id = %s"
        " AND user_id = %s",
        world.contrats.id,
        world.eve.id,
    )
    eve = world.client_as(world.eve, world.acme)

    async def removed(http: httpx.AsyncClient) -> None:
        world.execute(
            world.acme,
            "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
            world.contrats.id,
            world.eve.id,
        )

    data = pdf_of_size(2_000, 30)
    response = stream_upload(
        eve,
        world.contrats,
        "retire.pdf",
        [data[:1_000], data[1_000:]],
        length=len(data),
        during=removed,
    )
    assert (response.status_code, response.json()) == (404, KB_NOT_FOUND)
    assert_nothing_kept(world, world.acme)


def disconnecting_upload(world: World, client: TestClient, name: str) -> list[Any]:
    """An upload whose browser goes away after the first half of the body (`http.disconnect`),
    driven at the ASGI level; returns the messages the application sent. Any exception escaping
    the application fails the test (Starlette would answer 500 and log a trace)."""
    data = pdf_of_size(2_000, 31)
    messages = iter(
        [
            {"type": "http.request", "body": data[:1_000], "more_body": True},
            {"type": "http.disconnect"},
        ]
    )
    sent: list[Any] = []

    async def run() -> None:
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "https",
            "path": documents_path(world.contrats),
            "raw_path": documents_path(world.contrats).encode(),
            "query_string": b"",
            "root_path": "",
            "server": ("testserver", 443),
            "client": ("127.0.0.1", 50000),
            "headers": [
                (b"host", b"testserver"),
                (b"cookie", f"{_cookie_header(client)}".encode()),
                (b"x-csrf-token", client.headers["X-CSRF-Token"].encode()),
                (b"x-organization-id", str(world.acme).encode()),
                (b"x-file-name", quote(name, safe="").encode()),
                (b"content-length", str(len(data)).encode()),
            ],
        }

        async def receive() -> Any:
            return next(messages)

        async def send(message: Any) -> None:
            sent.append(message)

        await client.app(scope, receive, send)

    assert client.portal is not None
    client.portal.call(run)
    return sent


def test_client_disconnect_leaves_no_staging_file(kb_world: World) -> None:
    """A browser that goes away mid-upload leaves nothing behind."""
    world = kb_world
    disconnecting_upload(world, editor(world), "parti.pdf")
    assert_nothing_kept(world, world.acme)


def test_client_disconnect_is_not_a_server_error(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """After T028: a disconnection during the transfer is no server error. Nothing escapes the
    application (no 500, no trace), the answer is the one of a body shorter than announced (411,
    never read by anyone), nothing is created nor audited, and the event is logged at INFO level
    with ids only, never the name."""
    world = kb_world
    before = world.audit(world.acme)
    caplog.set_level(logging.DEBUG)

    sent = disconnecting_upload(world, editor(world), "Parti-Zorglub.pdf")

    start = next(m for m in sent if m["type"] == "http.response.start")
    assert start["status"] == 411
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []
    [record] = [r for r in caplog.records if r.name == "forge.documents"]
    assert record.levelno == logging.INFO
    assert record.getMessage() == (
        f"upload_client_disconnected organization_id={world.acme}"
        f" knowledge_base_id={world.contrats.id}"
    )
    assert all("Zorglub" not in r.getMessage() for r in caplog.records)
    assert_nothing_kept(world, world.acme)
    assert world.audit(world.acme) == before


def _cookie_header(client: TestClient) -> str:
    return "; ".join(f"{name}={value}" for name, value in client.cookies.items())


def test_sweep_sample_is_a_valid_upload(kb_world: World) -> None:
    """The raw sample the 401 and CSRF sweeps send (`tests/route_requests.py`) is a valid upload:
    their refusals never depend on a malformed request."""
    world = kb_world
    headers, content = RAW_BODY_SAMPLES["upload_document"]
    response = editor(world).post(documents_path(world.contrats), content=content, headers=headers)
    assert response.status_code == 201, response.text
