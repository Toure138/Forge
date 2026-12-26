"""What Google receives when a result is sent (spec 022, T016; plan P2, P5; FR-4, FR-17; AC-3).

Carole gives her authorization to send through the API, as a browser does it, then sends results
in every way the tests know: a Doc citing a Drive document (checked live with her Drive
connection), a Sheet, a refusal before Google, Google refusing, unreachable or silent, a token
Google no longer takes, then the authorization given again and a last Doc. Of all that reaches
the fake Google, the authorization to send has been used for creations only, with `drive.file`
only: no reading, change, deletion, sharing nor folder; the only reading is the live check of the
cited document, with the Drive connection of 006.
"""

import json
from email import message_from_bytes, policy
from typing import Any
from urllib.parse import parse_qs

import pytest

from tests.api.result_exports import (
    RUNS,
    cited,
    code_of,
    created,
    creation_requests,
    drive_document,
    final,
    finished_run,
    sending,
)
from tests.api.test_drive_export_connection import authorize
from tests.factories import World
from tests.fakes.drive import DriveRequest, FakeDrive
from tests.fakes.google import (
    DRIVE_FILE,
    DRIVE_GRANT_SCOPES,
    TOKEN_ENDPOINT,
    FakeGoogle,
    expand_scopes,
)

EXPORT_SCOPES = set(expand_scopes(("openid", "email", DRIVE_FILE)))
READ_SCOPES = set(expand_scopes(DRIVE_GRANT_SCOPES))
TABLE = "| Pays | Ventes |\n|---|---|\n| France | 1 200 |"
UPLOAD = "/upload/drive/v3/files"
SHEETS = "/v4/spreadsheets"


def scopes_of(google: FakeGoogle, request: DriveRequest) -> set[str]:
    assert request.token is not None
    info = google.issued_info(request.token)
    assert info is not None, "a request with a token this fake never issued"
    return set(info.scopes)


def metadata_of(request: DriveRequest, content_type: str) -> dict[str, Any]:
    raw = b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + request.body
    first = next(message_from_bytes(raw, policy=policy.default).iter_parts())
    payload = first.get_payload(decode=True)
    assert isinstance(payload, bytes)
    loaded: dict[str, Any] = json.loads(payload)
    return loaded


def test_only_creations_with_drive_file(
    drive_world: World, fake_drive: FakeDrive, fake_google: FakeGoogle
) -> None:
    """AC-3 (FR-4, FR-17): every sending of the story; the authorization asked and used is
    `drive.file`; each request made with it is the creation of a new file, in no folder, with a
    title and a type only; nothing else is written, read, shared nor deleted."""
    world = drive_world
    carole = world.client_as(world.carole, world.acme)
    assert authorize(carole, fake_google, world.google_account(world.carole)) == "connected"
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    world.connect_drive(world.carole)
    document, file = drive_document(world, mount, "Avenant.pdf", "Indemnité de deux mois")
    run = finished_run(world, world.carole, [world.contrats])
    fake_drive.clear_requests()
    fake_google.requests.clear()

    def send(kind: str, text: str = f"# Bilan\n\n{TABLE}", *sources: Any) -> Any:
        body = sending(final(run, text, sources), kind)
        return carole.post(f"{RUNS}/{run.id}/exports", json=body)

    assert send("document", "# Bilan\n\nIndemnité [1].", cited(1, document)).status_code == 201
    assert send("spreadsheet").status_code == 201
    assert code_of(send("spreadsheet", "# Bilan")) == (422, "result_has_no_table")
    faults: list[tuple[str, dict[str, Any], str]] = [
        ("files.create", {"kind": "refused", "reason": "storageQuotaExceeded"}, "export_refused"),
        ("spreadsheets.create", {"kind": "network"}, "export_unreachable"),
        ("files.create", {"kind": "timeout", "seconds": 21}, "export_uncertain"),
    ]
    for operation, fault, code in faults:
        fake_drive.fail(operation=operation, times=1, **fault)
        kind = "spreadsheet" if operation == "spreadsheets.create" else "document"
        assert code_of(send(kind)) == (503, code)
    fake_google.forget_access_tokens()
    assert code_of(send("document")) == (409, "export_reconnect_required")
    assert authorize(carole, fake_google, world.google_account(world.carole)) == "connected"
    assert send("document").status_code == 201

    # The authorization asked: identity and `drive.file`, twice, nothing more.
    asked = [set(expand_scopes(scope.split())) for scope in fake_google.received_scopes]
    assert asked == [EXPORT_SCOPES, EXPORT_SCOPES]

    creations = creation_requests(world)
    assert len(creations) == 7 and len(created(world)) == 3
    others = [r for r in fake_drive.requests if r not in creations]
    assert len(fake_drive.requests) == len(creations) + len(others)

    # Every write is a creation, sent with the authorization to send.
    assert fake_drive.writes == creations
    for request in creations:
        assert scopes_of(fake_google, request) == EXPORT_SCOPES
        assert (request.method, request.file_id) == ("POST", None)
        if request.operation == "files.create":
            assert request.path == UPLOAD
            assert request.params == {"uploadType": "multipart", "fields": "id"}
        else:
            assert (request.operation, request.path, request.params) == (
                "spreadsheets.create",
                SHEETS,
                {},
            )
    # A title and a type: no folder (`parents`), no sharing, no other file named.
    for done in created(world):
        assert done.account == world.carole.email
    for request in creations:
        if request.operation == "spreadsheets.create":
            body = json.loads(request.body)
            assert set(body) == {"properties", "sheets"}
            assert set(body["properties"]) == {"title"}
    documents = [r for r in creations if r.operation == "files.create"]
    boundaries = [r.body.split(b"\r\n", 1)[0].decode()[2:] for r in documents]
    for request, boundary in zip(documents, boundaries, strict=True):
        content_type = f"multipart/related; boundary={boundary}"
        assert set(metadata_of(request, content_type)) == {"name", "mimeType"}

    # The only reading: the live check of the cited file, with the Drive connection (read-only).
    assert others != []
    for request in others:
        assert (request.method, request.operation, request.file_id) == ("GET", "files.get", file.id)
        assert scopes_of(fake_google, request) == READ_SCOPES
        assert DRIVE_FILE not in scopes_of(fake_google, request)

    # Google's accounts service: access tokens renewed, never a revocation.
    for request in fake_google.requests:
        url = str(request.url.copy_with(query=None))
        form = parse_qs(request.content.decode())
        assert (request.method, url) == ("POST", TOKEN_ENDPOINT)
        assert form["grant_type"] in (["refresh_token"], ["authorization_code"])
    assert fake_google.revocation_requests == []


@pytest.mark.parametrize("kind", ["document", "spreadsheet"])
def test_a_refusal_asks_nothing_of_google(
    drive_world: World, fake_drive: FakeDrive, fake_google: FakeGoogle, kind: str
) -> None:
    """AC-3: a sending refused by Forge (here, the base became confidential) sends nothing to
    Google, not even a renewal of the token."""
    world = drive_world
    carole = world.client_as(world.carole, world.acme)
    assert authorize(carole, fake_google, world.google_account(world.carole)) == "connected"
    run = finished_run(world, world.carole, [world.contrats])
    world.execute(
        world.acme,
        "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s",
        world.contrats.id,
    )
    fake_drive.clear_requests()
    fake_google.requests.clear()

    body = sending(final(run, f"# Bilan\n\n{TABLE}"), kind)
    response = carole.post(f"{RUNS}/{run.id}/exports", json=body)

    assert code_of(response) == (409, "result_confidential")
    assert fake_drive.requests == [] and fake_google.requests == []
