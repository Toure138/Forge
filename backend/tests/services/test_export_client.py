"""The Google client of the sending of a result (spec 022, T011; plan P5; FR-4, FR-23, FR-24,
AC-3 client side, AC-13 client side).

`GoogleExport` creates a Doc (an HTML written by Forge, uploaded and converted by Drive) or a Sheet
(an Excel file, converted too), and nothing else. It talks to the fake Drive
(`tests/fakes/drive.py`) through `GoogleOnlyTransport` over an `httpx.MockTransport`: nothing leaves
the process. Each call is sent once, never again, and ends in one of four closed outcomes.
"""

import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from email import message_from_bytes, policy

import httpx
import pytest

from app.drive import export
from app.drive.export import GoogleExport
from app.drive.transport import GOOGLE_HOSTS, GoogleOnlyTransport
from app.services.export_content import Sent, spreadsheet_of
from app.services.spreadsheet_file import spreadsheet_file
from tests.fakes.clock import FakeClock
from tests.fakes.drive import DOCUMENT, SPREADSHEET, XLSX, FakeDrive, sheets_of
from tests.fakes.google import DRIVE_FILE, USERINFO_EMAIL, FakeGoogle, GoogleAccount

CAROLE = GoogleAccount(sub="100000000000000000003", email="carole@acme.example", name="Carole")
HTML = "<html><body><h1>Bilan</h1><p>Texte</p></body></html>"
TABS = spreadsheet_of(Sent("| A | B |\n|---|---|\n| x | 1 |", frozenset(), False)).sheets
WORKBOOK = spreadsheet_file(TABS)


@dataclass
class Setup:
    google: FakeGoogle
    drive: FakeDrive
    token: str
    sent: list[httpx.Request]
    export: GoogleExport


async def _setup(handler: Callable[[httpx.Request], httpx.Response] | None = None) -> Setup:
    google = FakeGoogle(FakeClock())
    drive = FakeDrive(google)
    token = google.issue_access_token(google.grant(CAROLE, ("openid", USERINFO_EMAIL, DRIVE_FILE)))
    sent: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return (handler or drive.handler)(request)

    http = httpx.AsyncClient(transport=GoogleOnlyTransport(httpx.MockTransport(record)))
    return Setup(google, drive, token, sent, GoogleExport(http))


@pytest.fixture
async def setup() -> AsyncIterator[Setup]:
    found = await _setup()
    yield found
    await found.export.aclose()


async def test_document_is_an_html_upload_converted_to_a_doc(setup: Setup) -> None:
    done = await setup.export.create_document(setup.token, "Bilan de l'année", HTML)

    (created,) = setup.drive.created
    assert (done.outcome, done.token_refused) == ("created", False)
    assert done.url == f"https://docs.google.com/document/d/{created.file_id}/edit"
    assert (created.kind, created.title, created.html) == ("document", "Bilan de l'année", HTML)
    (request,) = setup.sent
    assert request.method == "POST"
    assert str(request.url).startswith("https://www.googleapis.com/upload/drive/v3/files?")
    assert request.url.params["uploadType"] == "multipart"
    raw = b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n"
    metadata, content = message_from_bytes(
        raw + request.content, policy=policy.default
    ).iter_parts()
    assert json.loads(metadata.get_payload(decode=True)) == {
        "name": "Bilan de l'année",
        "mimeType": DOCUMENT,
    }
    assert content.get_content_type() == "text/html"
    assert "parents" not in metadata.get_payload()  # no folder is chosen (FR-4)


async def test_spreadsheet_is_an_excel_file_converted_to_a_sheet(setup: Setup) -> None:
    """ADR-0045: by Drive too, since the Sheets API is one more to turn on."""
    done = await setup.export.create_spreadsheet(setup.token, "Chiffres", WORKBOOK)

    (created,) = setup.drive.created
    assert done.outcome == "created"
    assert done.url == f"https://docs.google.com/spreadsheets/d/{created.file_id}/edit"
    assert (created.kind, created.title) == ("spreadsheet", "Chiffres")
    assert created.sheets == sheets_of(WORKBOOK)
    (request,) = setup.sent
    assert str(request.url).startswith("https://www.googleapis.com/upload/drive/v3/files?")
    assert json.dumps({"name": "Chiffres", "mimeType": SPREADSHEET}).encode() in request.content
    assert f"Content-Type: {XLSX}".encode() in request.content


@pytest.mark.parametrize(
    ("fault", "outcome"),
    [
        pytest.param({"kind": "refused", "reason": "storageQuotaExceeded"}, "refused", id="4xx"),
        pytest.param({"kind": "server_error", "status": 503}, "uncertain", id="5xx"),
        pytest.param({"kind": "server_error", "status": 500}, "uncertain", id="500"),
        pytest.param({"kind": "network"}, "unreachable", id="connexion"),
        pytest.param({"kind": "timeout", "seconds": 21}, "uncertain", id="coupure"),
        pytest.param({"kind": "unexpected"}, "uncertain", id="reponse_inattendue"),
        pytest.param({"kind": "undecodable"}, "uncertain", id="reponse_illisible"),
    ],
)
async def test_outcomes_without_retry(setup: Setup, fault: dict[str, object], outcome: str) -> None:
    """FR-23, FR-24: refused (4xx), unreachable (nothing sent), uncertain (the request reached
    Google and no usable answer came back: a 5xx, which may follow a creation, a cut, an answer
    that does not say what was created or that cannot be read); one request, never two."""
    for create in (
        lambda: setup.export.create_document(setup.token, "Bilan", HTML),
        lambda: setup.export.create_spreadsheet(setup.token, "T", WORKBOOK),
    ):
        setup.drive.clear_faults()
        setup.drive.fail(operation="files.create", times=1, **fault)  # type: ignore[arg-type]
        setup.sent.clear()
        done = await create()
        assert (done.outcome, done.url, done.token_refused) == (outcome, None, False)
        assert len(setup.sent) == 1
    assert setup.drive.created == []


async def test_token_refused_is_a_refusal_to_renew(setup: Setup) -> None:
    """401: the authorization is to be given again (FR-22)."""
    setup.google.revoke_grants_of(CAROLE)
    done = await setup.export.create_document(setup.token, "Bilan", HTML)
    assert (done.outcome, done.url, done.token_refused) == ("refused", None, True)


async def test_host_outside_the_list_is_never_reached(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "sheets.googleapis.com" not in GOOGLE_HOSTS
    monkeypatch.setattr(export, "UPLOAD_URL", "https://www.evil.example/upload/drive/v3/files")
    done = await setup.export.create_spreadsheet(setup.token, "Chiffres", WORKBOOK)
    assert (done.outcome, done.url) == ("unreachable", None)
    assert setup.sent == []


@pytest.mark.parametrize("answer", [{}, {"id": "../../evil"}, {"id": "https://evil.example/x"}])
async def test_link_is_checked(answer: dict[str, str]) -> None:
    """The link given back opens Google, nothing else: https, host `docs.google.com`. An answer
    that does not give one says the file may exist (`uncertain`)."""
    found = await _setup(lambda _: httpx.Response(200, json=answer))
    try:
        doc = await found.export.create_document(found.token, "Bilan", HTML)
        sheet = await found.export.create_spreadsheet(found.token, "Chiffres", WORKBOOK)
    finally:
        await found.export.aclose()
    for done in (doc, sheet):
        assert (done.outcome, done.url) == ("uncertain", None)
