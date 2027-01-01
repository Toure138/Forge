"""Drive v3 client and classification of Google's answers (spec 006, T019; plan P1, P12, U4;
FR-39, FR-44, AC-41 unit side, AC-45 client side).

The client talks to the fake Drive (`tests/fakes/drive.py`) through `GoogleOnlyTransport` over an
`httpx.MockTransport`: nothing leaves the process. `classify_access` is pure: only a frank yes
(200, same id, not in the trash) allows a passage; everything else refuses.
"""

import io
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, replace
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.drive.client import (
    DriveClient,
    DriveError,
    ExportRefused,
    InvalidDriveId,
    PageTokenRefused,
    classify_access,
    is_refusal,
)
from app.drive.transport import GoogleOnlyTransport
from tests.evaluations.dataset import DriveAccount
from tests.evaluations.drive_leak import _Campaign
from tests.fakes.clock import FakeClock
from tests.fakes.drive import DOCUMENT, DOCX, XLSX, DriveRequest, FakeDrive
from tests.fakes.google import FakeGoogle, GoogleAccount

EVE = GoogleAccount(sub="200000000000000000005", email="eve@acme.example", name="Eve Lambert")
CAROLE_EMAIL = "carole@acme.example"
FILE_ID = "1fakeDrive000042"
SECRET_NAME = "Contrat-secret-de-Carole.pdf"


@dataclass
class Setup:
    google: FakeGoogle
    drive: FakeDrive
    token: str
    sent: list[httpx.Request]
    http: httpx.AsyncClient

    def client(self, **context: Any) -> DriveClient:
        return DriveClient(self.http, self.token, timeout=5, **context)


@pytest.fixture
async def setup() -> AsyncIterator[Setup]:
    google = FakeGoogle(FakeClock())
    drive = FakeDrive(google)
    token = google.issue_access_token(google.grant(EVE))
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return drive.handler(request)

    transport = GoogleOnlyTransport(httpx.MockTransport(handler))
    async with httpx.AsyncClient(transport=transport) as http:
        yield Setup(google, drive, token, sent, http)


def shared_with_eve(drive: FakeDrive, name: str = SECRET_NAME, **kwargs: Any) -> str:
    folder = drive.add_folder("Contrats partagés", owner=CAROLE_EMAIL)
    item = drive.add_file(name, parent=folder.id, **kwargs)
    drive.share(item.id, user=EVE.email)
    return item.id


# --- classification (pure) ---


@pytest.mark.parametrize(
    ("status", "payload", "decision"),
    [
        pytest.param(200, {"id": FILE_ID, "trashed": False}, "allowed", id="oui_franc"),
        pytest.param(200, {"id": FILE_ID, "trashed": True}, "denied", id="corbeille"),
        pytest.param(403, {"error": {"code": 403}}, "error", id="403_sans_raison"),
        pytest.param(403, None, "error", id="403_pas_json"),
        *(
            pytest.param(403, {"error": {"errors": [{"reason": reason}]}}, decision, id=reason)
            for reason, decision in (
                ("insufficientFilePermissions", "denied"),
                ("appNotAuthorizedToFile", "denied"),
                ("insufficientPermissions", "denied"),
                ("dailyLimitExceeded", "error"),
                ("accessNotConfigured", "error"),
                ("domainPolicy", "error"),
                ("forbidden", "error"),
            )
        ),
        pytest.param(404, {"error": {"code": 404}}, "denied", id="404"),
        pytest.param(
            403,
            {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}},
            "error",
            id="403_quota",
        ),
        pytest.param(429, {}, "error", id="429"),
        pytest.param(500, {}, "error", id="500"),
        pytest.param(401, {}, "token_refused", id="401"),
        pytest.param(302, {}, "error", id="redirection"),
        pytest.param(204, None, "error", id="204"),
        pytest.param(200, {"id": "1fakeDrive999999", "trashed": False}, "error", id="autre_id"),
        pytest.param(200, {"trashed": False}, "error", id="sans_id"),
        pytest.param(200, {"id": FILE_ID}, "error", id="sans_trashed"),
        pytest.param(200, {"id": FILE_ID, "trashed": "false"}, "error", id="trashed_texte"),
        pytest.param(200, {"id": FILE_ID, "trashed": 0}, "error", id="trashed_zero"),
        pytest.param(200, {"kind": "drive#file"}, "error", id="incomplet"),
        pytest.param(200, [FILE_ID], "error", id="liste"),
        pytest.param(200, None, "error", id="pas_json"),
    ],
)
def test_classify_access(status: int, payload: Any, decision: str) -> None:
    """AC-41 (unit): `allowed` only for 200 with the same `id` and `trashed` false; `denied`
    for 404, the trash and a 403 whose reason is a loss of access (closed list, T078);
    `token_refused` for 401 (T077); `error` for everything else. Garde vue rouge: see the Journal
    of T019 (mutation of `classify_access` to always allow: this test fails)."""
    assert classify_access(FILE_ID, status, payload) == decision


# --- errors ---


@pytest.mark.parametrize(
    ("fault", "category", "http_status"),
    [
        pytest.param("quota_429", "quota", 429, id="quota_429"),
        pytest.param("rate_limit_403", "quota", 403, id="rate_limit_403"),
        pytest.param("server_error", "unavailable", 503, id="5xx"),
        pytest.param("network", "network", None, id="reseau"),
        pytest.param("timeout", "timeout", None, id="delai"),
        pytest.param("unexpected", "unexpected", 200, id="json_inattendu"),
        pytest.param("incomplete", "unexpected", 200, id="champ_manquant"),
    ],
)
async def test_google_errors_are_categorized(
    setup: Setup,
    caplog: pytest.LogCaptureFixture,
    fault: Any,
    category: str,
    http_status: int | None,
) -> None:
    """Every failure of Google is one closed category (plan « Journaux »), raised as
    `DriveError` by the reading calls and `error` for a live check; it is logged on
    `forge.drive` as `google_error` with the operation, the category and the status only."""
    file_id = shared_with_eve(setup.drive, content=b"%PDF-1.7 contrat")
    setup.drive.fail(fault)
    client = setup.client()
    caplog.set_level(logging.INFO, logger="forge.drive")

    with pytest.raises(DriveError) as raised:
        await client.get_file(file_id)
    assert (raised.value.category, raised.value.http_status) == (category, http_status)
    assert raised.value.operation == "files.get"
    assert file_id not in str(raised.value)

    assert await client.check_access(file_id) == "error"
    with pytest.raises(DriveError) as listed:
        await client.list_children(setup.drive.item(file_id).parents[0])
    assert listed.value.category == category

    records = [r for r in caplog.records if r.name == "forge.drive"]
    assert records
    for record in records:
        message = record.getMessage()
        assert message.startswith("google_error ")
        assert f"category={category}" in message
        for secret in (file_id, setup.token, SECRET_NAME, EVE.email):
            assert secret not in f"{message} {record.__dict__!r}"


@pytest.mark.parametrize(
    ("reason", "category"),
    [
        ("dailyLimitExceeded", "quota"),
        ("quotaExceeded", "quota"),
        ("accessNotConfigured", "unavailable"),
        ("domainPolicy", "unavailable"),
        ("MARQUEUR-RAISON", "unavailable"),
        (None, "unavailable"),
    ],
)
async def test_quota_or_setting_is_a_failure(
    setup: Setup, caplog: pytest.LogCaptureFixture, reason: str | None, category: str
) -> None:
    """T078, FR-28: a 403 that is not a loss of access is a failure, logged without its reason."""
    file_id = shared_with_eve(setup.drive, content=b"%PDF-1.7 contrat")
    setup.drive.fail("refused", reason=reason)
    caplog.set_level(logging.INFO, logger="forge.drive")
    with pytest.raises(DriveError) as raised:
        await setup.client().get_file(file_id)
    assert (raised.value.category, raised.value.http_status) == (category, 403)
    assert not is_refusal(raised.value)
    assert await setup.client().check_access(file_id) == "error"
    records = [r for r in caplog.records if r.name == "forge.drive"]
    assert len(records) == 2
    for record in records:
        assert f"category={category}" in record.getMessage()
        assert "MARQUEUR" not in f"{record.getMessage()} {record.__dict__!r}"


@pytest.mark.parametrize(
    ("reason", "category", "refused"),
    [
        ("exportSizeLimitExceeded", "denied", True),
        ("cannotExportFile", "denied", True),
        (None, "denied", True),
        ("dailyLimitExceeded", "quota", False),
        ("accessNotConfigured", "unavailable", False),
    ],
)
async def test_refused_content_stays_about_its_file(
    setup: Setup, reason: str | None, category: str, refused: bool
) -> None:
    """T078, FR-32: Google refuses to give ONE content: still « export impossible », or the error
    of that file, never a failure of the whole folder. A quota or a setting is a failure."""
    drive, client = setup.drive, setup.client()
    sheet = drive.add_file("T", owner=EVE.email, mime_type=DOCUMENT, exports={XLSX: b"y"})
    drive.fail("refused", reason=reason)
    with pytest.raises(DriveError) as exported:
        await client.export(sheet.id, XLSX, io.BytesIO(), max_bytes=100)
    assert isinstance(exported.value, ExportRefused) is refused
    with pytest.raises(DriveError) as downloaded:
        await client.download(sheet.id, io.BytesIO(), max_bytes=100)
    for error in (exported.value, downloaded.value):
        assert error.category == category
    assert is_refusal(downloaded.value) is refused


async def test_answers_that_are_not_failures(setup: Setup) -> None:
    """404 and 403 are answers, not failures: `not_found` and `denied`, nothing logged as a
    Google error; a live check of a file Eve cannot open is `denied`."""
    private = setup.drive.add_file("Privé.pdf", owner=CAROLE_EMAIL, content=b"%PDF prive")
    client = setup.client()
    with pytest.raises(DriveError) as missing:
        await client.get_file(private.id)
    assert missing.value.category == "not_found"
    assert await client.check_access(private.id) == "denied"
    readable = shared_with_eve(setup.drive, content=b"%PDF-1.7 contrat")
    assert await client.check_access(readable) == "allowed"
    setup.drive.trash(readable)
    assert await client.check_access(readable) == "denied"


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "short",
        "a" * 129,
        "../../drive/v3/files",
        "1fakeDrive0001/permissions",
        "1fakeDrive0001?alt=media",
        "1fakeDrive0001:export",
        "https://attaquant.example/1fakeDrive0001",
        "1fakeDrive0001' or name contains '",
        "1fakeDrive 0001",
        "1fakeDrive0001\n",
        "1fakéDrive0001",
    ],
)
async def test_ids_are_validated_before_any_request(setup: Setup, bad_id: str) -> None:
    """A Drive id is untrusted: it must match `DriveId` before entering a URL or a `q=`; any
    other value is refused before a request leaves (nothing reaches the fake Drive)."""
    client = setup.client()
    calls: list[Callable[[], Any]] = [
        lambda: client.get_file(bad_id),
        lambda: client.check_access(bad_id),
        lambda: client.list_children(bad_id),
        lambda: client.list_permissions(bad_id),
        lambda: client.download(bad_id, io.BytesIO(), max_bytes=10),
        lambda: client.export(bad_id, DOCX, io.BytesIO(), max_bytes=10),
        lambda: client.start_page_token(drive_id=bad_id),
        lambda: client.list_changes("1", drive_id=bad_id),
    ]
    for call in calls:
        with pytest.raises(InvalidDriveId) as raised:
            await call()
        assert bad_id not in str(raised.value) or bad_id == ""
    assert setup.sent == []
    assert setup.drive.requests == []


async def test_requests_carry_only_ids_and_the_token(setup: Setup) -> None:
    """Every request is a GET to `www.googleapis.com/drive/v3`, authorized by the bearer token
    only, with a closed set of parameters: ids, fields, page tokens, never a name or an email;
    no body, no cookie. `root` is the one alias accepted (« My Drive »)."""
    drive = setup.drive
    file_id = shared_with_eve(drive, content=b"%PDF-1.7 contrat")
    native = drive.add_file(
        "Procédure badges", owner=EVE.email, mime_type=DOCUMENT, exports={DOCX: b"PK docx"}
    )
    client = setup.client()
    await client.get_file(file_id)
    assert (await client.get_file("root"))["id"] == drive.my_drive(EVE.email).id
    await client.check_access(file_id)
    await client.list_children(native.parents[0])
    await client.list_permissions(native.id)
    await client.download(file_id, io.BytesIO(), max_bytes=1_000)
    await client.export(native.id, DOCX, io.BytesIO(), max_bytes=1_000)
    token = await client.start_page_token()
    await client.list_changes(token)

    allowed_params = {
        "fields",
        "supportsAllDrives",
        "includeItemsFromAllDrives",
        "includeRemoved",
        "q",
        "pageSize",
        "pageToken",
        "alt",
        "mimeType",
        "corpora",
        "driveId",
    }
    assert len(setup.sent) == 9
    for request in setup.sent:
        assert request.method == "GET"
        assert request.url.scheme == "https"
        assert request.url.host == "www.googleapis.com"
        assert request.url.path.startswith("/drive/v3/")
        assert request.headers["authorization"] == f"Bearer {setup.token}"
        assert "cookie" not in request.headers
        assert request.content == b""
        assert set(request.url.params) <= allowed_params
        text = str(request.url)
        for forbidden in (SECRET_NAME, "Procédure", EVE.email, CAROLE_EMAIL):
            assert forbidden not in text
    assert {r.account for r in drive.requests} == {EVE.email}
    assert drive.writes == []
    assert setup.token not in repr(client)


async def test_download_is_cut_at_the_limit_plus_one_byte(setup: Setup) -> None:
    """A content is read up to the limit plus one byte, never further: the caller sees it is too
    large without the whole file being read (FR-30, the size limit of an upload). An export
    refused by Google is `ExportRefused` (« export impossible », FR-32)."""
    drive = setup.drive
    client = setup.client()
    huge = shared_with_eve(drive, name="Gros.pdf", size=50 * 1024 * 1024)
    sink = io.BytesIO()
    assert await client.download(huge, sink, max_bytes=1_000) == 1_001
    assert len(sink.getvalue()) == 1_001

    small = shared_with_eve(drive, name="Petit.pdf", content=b"%PDF-1.7 petit")
    sink = io.BytesIO()
    assert await client.download(small, sink, max_bytes=1_000) == len(b"%PDF-1.7 petit")
    assert sink.getvalue() == b"%PDF-1.7 petit"
    exactly = shared_with_eve(drive, name="Juste.pdf", content=b"x" * 1_000)
    assert await client.download(exactly, io.BytesIO(), max_bytes=1_000) == 1_000

    sheet = drive.add_file(
        "Tarifs", owner=EVE.email, mime_type=DOCUMENT, exports={XLSX: b"y" * 5_000}
    )
    sink = io.BytesIO()
    assert await client.export(sheet.id, XLSX, sink, max_bytes=100) == 101
    assert sink.getvalue() == b"y" * 101

    with pytest.raises(ExportRefused):
        await client.export(sheet.id, DOCX, io.BytesIO(), max_bytes=100)  # not offered
    drive.refuse_export(sheet.id)
    with pytest.raises(ExportRefused):
        await client.export(sheet.id, XLSX, io.BytesIO(), max_bytes=100)
    with pytest.raises(ValueError, match="export type"):
        await client.export(sheet.id, "text/html", io.BytesIO(), max_bytes=100)

    # A Google failure during an export is a failure (retried later), never « export refused ».
    drive.fail("server_error", operation="files.export", times=1)
    with pytest.raises(DriveError) as raised:
        await client.export(sheet.id, XLSX, io.BytesIO(), max_bytes=100)
    assert not isinstance(raised.value, ExportRefused)
    assert raised.value.category == "unavailable"


async def test_listing_and_changes_follow_pages(setup: Setup) -> None:
    """`files.list` by parent, `changes.list` and `permissions.list` follow `nextPageToken`;
    `changes.list` ends with `newStartPageToken`; a refused page token (400, 410) is
    `PageTokenRefused` (the mount is then reconciled)."""
    drive = setup.drive
    client = setup.client()
    folder = drive.add_folder("Notes Eve", owner=EVE.email)
    names = [f"Note {n}.pdf" for n in range(5)]
    for name in names:
        drive.add_file(name, parent=folder.id, content=name.encode())

    seen: list[str] = []
    page = await client.list_children(folder.id, page_size=2)
    pages = 1
    seen += [f["name"] for f in page.files]
    while page.next_page_token is not None:
        page = await client.list_children(folder.id, page_token=page.next_page_token, page_size=2)
        pages += 1
        seen += [f["name"] for f in page.files]
    assert (pages, sorted(seen)) == (3, names)
    assert {"id", "name", "mimeType", "parents", "trashed", "md5Checksum"} <= set(page.files[0])

    start = await client.start_page_token()
    for n in range(3):
        drive.add_file(f"Nouvelle {n}.pdf", parent=folder.id, content=b"new")
    changed: list[str] = []
    changes = await client.list_changes(start, page_size=2)
    changed += [c["file"]["name"] for c in changes.changes]
    while changes.next_page_token is not None:
        changes = await client.list_changes(changes.next_page_token, page_size=2)
        changed += [c["file"]["name"] for c in changes.changes]
    assert changed == ["Nouvelle 0.pdf", "Nouvelle 1.pdf", "Nouvelle 2.pdf"]
    assert changes.new_start_page_token is not None
    assert (await client.list_changes(changes.new_start_page_token)).changes == []

    drive.expire_page_tokens()
    with pytest.raises(PageTokenRefused):
        await client.list_changes(start)
    with pytest.raises(PageTokenRefused):
        await client.list_changes("not-a-token")

    shared = drive.add_file("Partagé.pdf", parent=folder.id, content=b"shared")
    for n in range(4):
        drive.share(shared.id, user=f"lecteur{n}@acme.example")
    permissions = await client.list_permissions(shared.id, page_size=2)
    emails = {p.get("emailAddress") for p in permissions}
    assert emails == {EVE.email} | {f"lecteur{n}@acme.example" for n in range(4)}


# --- the folder picker (T026) ---


@pytest.mark.parametrize("other", [{"driveId": "0AShared"}, {"kind": "drive#change"}])
async def test_a_change_of_a_shared_drive_itself_is_skipped(
    setup: Setup, other: dict[str, str]
) -> None:
    """Its name or its members changed: no file is concerned, and the journal is still read."""
    change = {"fileId": "1Known", "removed": True}
    body = {"changes": [other, change], "newStartPageToken": "8"}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    async with httpx.AsyncClient(transport=transport) as http:
        client = DriveClient(http, "token", timeout=5)
        if "driveId" in other:
            assert (await client.list_changes("7")).changes == [change]
        else:  # anything else is not an answer of Google that can be followed
            with pytest.raises(DriveError):
                await client.list_changes("7")


async def test_folder_lists_follow_pages_up_to_the_limit(setup: Setup) -> None:
    """Folders only, with their identifier and name, page after page, cut at the limit."""
    drive, client = setup.drive, setup.client()
    root = drive.add_folder("Racine", owner=EVE.email)
    names = [f"Dossier {n}" for n in range(5)]
    for name in names:
        drive.add_folder(name, parent=root.id)
    drive.add_file("Note.txt", parent=root.id, content=b"x")
    drive.add_shared_drive("Équipe", members={EVE.email: "reader"})

    setup.sent.clear()
    found = await client.list_folders(root.id, limit=1_000, page_size=2)
    assert [f["name"] for f in found] == names
    assert len(setup.sent) == 3
    assert len(await client.list_folders(root.id, limit=3, page_size=2)) == 3
    assert [d["name"] for d in await client.list_shared_drives(limit=1_000)] == ["Équipe"]


@pytest.mark.parametrize("bad", ["root", "x' or '1'='1", "../about", ""])
async def test_folder_lists_validate_ids_before_any_request(setup: Setup, bad: str) -> None:
    setup.sent.clear()
    with pytest.raises(InvalidDriveId):
        await setup.client().list_folders(bad, limit=10)
    with pytest.raises(InvalidDriveId):
        await setup.client().list_folders(FILE_ID, limit=10, drive_id=bad)
    assert setup.sent == []


# --- what a leak campaign accepts of the requests ---


async def test_leak_check_accepts_the_question_on_the_token_and_nothing_near(setup: Setup) -> None:
    """FR-44: the campaigns accept the real question of `check_token` and
    refuse all that is close to it: another account, parameter, file, operation or body."""
    assert await setup.client().check_token() == "allowed"
    (asked,) = setup.drive.requests
    assert findings_of(asked) == []

    fields = {"fields": "id,name", "supportsAllDrives": "true"}
    searched = {**asked.params, "q": "name contains 'salaires'"}
    for near in (
        replace(asked, params=fields),
        replace(asked, params=searched),
        replace(asked, params={"fields": "id"}),
        replace(asked, file_id=FILE_ID),
        replace(asked, operation="files.list"),
        replace(asked, body=b"salaires"),
    ):
        assert findings_of(near) == ["demande"], near
    assert findings_of(replace(asked, account=CAROLE_EMAIL)) == ["compte:carole"]


def findings_of(request: DriveRequest) -> list[str]:
    """What `drive_leak` finds in `request`, sent for Eve in a world without any file."""
    accounts = [DriveAccount("eve", EVE.email), DriveAccount("carole", CAROLE_EMAIL)]
    spec = SimpleNamespace(accounts=accounts, witnesses=[])
    side: Any = SimpleNamespace(
        spec=spec, items={}, email=lambda key: EVE.email, given_to=lambda key: frozenset()
    )
    nothing: Any = None
    campaign = _Campaign(nothing, side, nothing, nothing, (), False)
    found = campaign.sent("eve", "D01", None, [request])
    return [finding.witness for finding in found]
