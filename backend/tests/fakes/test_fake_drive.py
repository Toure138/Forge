"""The fake Drive v3 (spec 006, T015 and T016; FR-68; plan « Outils », U4, U5, U10).

It answers like the Drive API v3 is assumed to answer (U4: the facts not verified online), from a
tree built by the test: folders and sub-folders, ordinary and native files, shortcuts, shared
drives, « Computers » folders, shares (users, groups with their members, a domain, anyone with
the link), the trash, the change log with its page tokens, the exports (bytes given by the test),
and faults. It decides access from the ACCESS TOKEN it receives (an account of the fake Google)
and records every request: method, path, parameters, account of the token, body. It accepts no
write.
"""

import io
import json
import socket
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from openpyxl import Workbook

from tests.fakes.clock import FakeClock
from tests.fakes.drive import (
    DOCUMENT,
    DOCX,
    DRIVE_API,
    EXPORT_LIMIT_BYTES,
    FOLDER,
    PPTX,
    PRESENTATION,
    SHORTCUT,
    SPREADSHEET,
    XLSX,
    FakeDrive,
)
from tests.fakes.google import DRIVE_FILE, USERINFO_EMAIL, FakeGoogle, GoogleAccount


def account(key: str, domain: str = "acme.example") -> GoogleAccount:
    return GoogleAccount(sub=f"10000000000000000{key}", email=f"{key}@{domain}", name=key.title())


CAROLE, EVE, BOB, ALICE = (account(k) for k in ("carole", "eve", "bob", "alice"))
PARTNER = account("partner", "example.com")


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def google(clock: FakeClock) -> FakeGoogle:
    return FakeGoogle(clock)


@pytest.fixture
def drive(google: FakeGoogle) -> FakeDrive:
    return FakeDrive(google)


@pytest.fixture
def http(drive: FakeDrive) -> Iterator[httpx.Client]:
    with httpx.Client(transport=httpx.MockTransport(drive.handler)) as client:
        yield client


def token_of(google: FakeGoogle, who: GoogleAccount, **kwargs: Any) -> str:
    return google.issue_access_token(google.grant(who, **kwargs))


def get(http: httpx.Client, path: str, token: str | None, **params: str) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return http.get(f"{DRIVE_API}{path}", params=params, headers=headers)


def reason(response: httpx.Response) -> str:
    reason_: str = response.json()["error"]["errors"][0]["reason"]
    return reason_


# --- T015 ---


def test_access_is_decided_by_the_token_account(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client
) -> None:
    folder = drive.add_folder("Contrats partagés", owner=CAROLE.email)
    contract = drive.add_file("Contrat-cadre.pdf", parent=folder.id, content=b"%PDF-1.4 fictif")
    drive.share(contract.id, user=EVE.email)

    eve, bob = token_of(google, EVE), token_of(google, BOB)
    assert get(http, f"/files/{contract.id}", eve).json()["id"] == contract.id
    assert get(http, f"/files/{contract.id}", bob).status_code == 404  # same as a missing file
    assert get(http, f"/files/{folder.id}", eve).status_code == 404  # the folder is not shared
    assert get(http, f"/files/{contract.id}", None).status_code == 401
    assert get(http, f"/files/{contract.id}", "ya29.unknown").status_code == 401

    # An access token without Drive (the sign-in to Forge) is refused.
    identity_only = token_of(google, EVE, scopes=("openid", USERINFO_EMAIL))
    refused = get(http, f"/files/{contract.id}", identity_only)
    assert (refused.status_code, reason(refused)) == (403, "insufficientPermissions")

    # A revoked grant, or an expired token, no longer opens anything.
    google.revoke_grants_of(EVE)
    assert get(http, f"/files/{contract.id}", eve).status_code == 401
    bob_again = token_of(google, BOB)
    drive.clock.advance(hours=1)
    assert get(http, f"/files/{contract.id}", bob_again).status_code == 401


FILE_FIELDS = "id,name,mimeType,parents,trashed,driveId,size,md5Checksum,modifiedTime,version"


@pytest.mark.parametrize(
    "kind",
    [
        "dossier",
        "sous_dossier",
        "ordinaire",
        "natif",
        "raccourci",
        "drive_partage",
        "ordinateurs",
        "racine_mon_drive",
    ],
)
def test_tree_and_metadata(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client, kind: str
) -> None:
    carole = token_of(google, CAROLE)
    folder = drive.add_folder("Contrats partagés", owner=CAROLE.email)
    archives = drive.add_folder("Archives", parent=folder.id)
    params = {"fields": FILE_FIELDS, "supportsAllDrives": "true"}
    if kind == "dossier":
        body = get(http, f"/files/{folder.id}", carole, **params).json()
        assert body["mimeType"] == FOLDER
        assert body["parents"] == [drive.my_drive(CAROLE.email).id]
        assert "size" not in body and "md5Checksum" not in body
    elif kind == "sous_dossier":
        body = get(http, f"/files/{archives.id}", carole, **params).json()
        assert (body["name"], body["parents"]) == ("Archives", [folder.id])
    elif kind == "ordinaire":
        pdf = drive.add_file("Ancien-contrat.pdf", parent=archives.id, content=b"%PDF fictif")
        body = get(http, f"/files/{pdf.id}", carole, **params).json()
        assert body["mimeType"] == "application/pdf"
        assert body["size"] == str(len(b"%PDF fictif"))
        assert len(body["md5Checksum"]) == 32
        assert body["trashed"] is False
        assert body["modifiedTime"].endswith("Z")
    elif kind == "natif":
        native = drive.add_file("Avenant confidentiel", parent=folder.id, mime_type=DOCUMENT)
        body = get(http, f"/files/{native.id}", carole, **params).json()
        assert body["mimeType"] == DOCUMENT
        assert "md5Checksum" not in body and "size" not in body
    elif kind == "raccourci":
        target = drive.add_file("Ailleurs.pdf", owner=CAROLE.email, content=b"%PDF ailleurs")
        shortcut = drive.add_shortcut("Raccourci", target.id, parent=folder.id)
        body = get(
            http, f"/files/{shortcut.id}", carole, fields="id,mimeType,shortcutDetails"
        ).json()
        assert body["mimeType"] == SHORTCUT
        assert body["shortcutDetails"]["targetId"] == target.id
    elif kind == "drive_partage":
        root = drive.add_shared_drive("Juridique", members={CAROLE.email: "organizer"})
        inside = drive.add_folder("Dossiers 2026", parent=root.id)
        body = get(http, f"/files/{inside.id}", carole, **params).json()
        assert body["driveId"] == root.id
        assert get(http, f"/files/{root.id}", carole, **params).json()["id"] == root.id  # U10
        # Without `supportsAllDrives`, a shared drive item is not found (Drive v3).
        assert get(http, f"/files/{inside.id}", carole).status_code == 404
        assert get(http, f"/files/{inside.id}", token_of(google, EVE), **params).status_code == 404
        drives = get(http, "/drives", carole).json()["drives"]
        assert [(d["id"], d["name"]) for d in drives] == [(root.id, "Juridique")]
    elif kind == "ordinateurs":
        computer = drive.add_computer(CAROLE.email, "Portable de Carole")
        backup = drive.add_folder("Sauvegarde", parent=computer.id)
        body = get(http, f"/files/{backup.id}", carole, **params).json()
        assert body["parents"] == [computer.id]
        assert get(http, f"/files/{computer.id}", carole, **params).json()["parents"] == []
    else:
        root = get(http, "/files/root", carole, fields="id,name,mimeType").json()
        assert root["id"] == drive.my_drive(CAROLE.email).id
        assert root["mimeType"] == FOLDER
        assert get(http, "/files/root", token_of(google, EVE)).json()["id"] != root["id"]


def test_listing_by_parent_with_pages(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client
) -> None:
    folder = drive.add_folder("Contrats partagés", owner=CAROLE.email)
    for name in ("e.pdf", "a.pdf", "d.pdf", "b.pdf", "c.pdf"):
        drive.add_file(name, parent=folder.id, content=name.encode())
    trashed = drive.add_file("z.pdf", parent=folder.id, content=b"z")
    drive.trash(trashed.id)
    elsewhere = drive.add_file("ailleurs.pdf", owner=CAROLE.email, content=b"x")

    carole = token_of(google, CAROLE)
    query = f"'{folder.id}' in parents and trashed = false"
    names, page_token, pages = [], None, 0
    while True:
        params = {"q": query, "pageSize": "2", "fields": "nextPageToken,files(id,name)"}
        if page_token:
            params["pageToken"] = page_token
        body = get(http, "/files", carole, **params).json()
        names += [f["name"] for f in body["files"]]
        assert set(body["files"][0]) == {"id", "name"}
        pages += 1
        page_token = body.get("nextPageToken")
        if not page_token:
            break
    assert (names, pages) == (["a.pdf", "b.pdf", "c.pdf", "d.pdf", "e.pdf"], 3)
    assert elsewhere.name not in names

    # The trash is listed only when asked; a reader sees only what is shared with them.
    with_trash = get(http, "/files", carole, q=f"'{folder.id}' in parents").json()["files"]
    assert "z.pdf" in [f["name"] for f in with_trash]
    eve_sees = get(http, "/files", token_of(google, EVE), q=query).json()["files"]
    assert eve_sees == []

    folders = get(http, "/files", carole, q=f"mimeType = '{FOLDER}' and trashed = false").json()
    assert [f["name"] for f in folders["files"]] == ["Contrats partagés"]
    assert get(http, "/files", carole, q="name contains 'x' or 1=1").status_code == 400
    assert get(http, "/files", carole, q=query, pageToken="not-a-token").status_code == 400


def test_permissions_hidden_when_caller_cannot_see_them(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client
) -> None:
    """U4: `permissions` is absent from a file when the caller cannot share it, and
    `permissions.list` is refused; the owner sees users, groups, domain and link shares."""
    drive.add_group("juridique@acme.example", members={EVE.email})
    folder = drive.add_folder("Contrats partagés", owner=CAROLE.email)
    badges = drive.add_file("Procédure badges", parent=folder.id, mime_type=DOCUMENT)
    drive.share(badges.id, group="juridique@acme.example")
    drive.share(badges.id, user=ALICE.email, role="writer")
    domain_file = drive.add_file("Note domaine.pdf", parent=folder.id, content=b"d")
    drive.share(domain_file.id, domain="acme.example")
    link_file = drive.add_file("Lien.pdf", parent=folder.id, content=b"l")
    drive.share(link_file.id, anyone=True)

    carole, eve, bob = (token_of(google, a) for a in (CAROLE, EVE, BOB))
    partner = token_of(google, PARTNER)
    fields = "id,permissions(type,emailAddress,domain,role)"
    owner_view = get(http, f"/files/{badges.id}", carole, fields=fields).json()
    kinds = {(p["type"], p.get("emailAddress"), p["role"]) for p in owner_view["permissions"]}
    assert ("group", "juridique@acme.example", "reader") in kinds
    assert ("user", ALICE.email, "writer") in kinds
    assert ("user", CAROLE.email, "owner") in kinds

    # Eve reads it through the group, Bob does not; neither sees the shares.
    eve_view = get(http, f"/files/{badges.id}", eve, fields=fields).json()
    assert eve_view["id"] == badges.id and "permissions" not in eve_view
    assert get(http, f"/files/{badges.id}", bob, fields=fields).status_code == 404
    refused = get(http, f"/files/{badges.id}/permissions", eve)
    assert (refused.status_code, reason(refused)) == (403, "insufficientFilePermissions")
    # Alice (writer) can share: she sees them.
    alice_view = get(http, f"/files/{badges.id}", token_of(google, ALICE), fields=fields).json()
    assert "permissions" in alice_view

    listed = get(http, f"/files/{badges.id}/permissions", carole, pageSize="1").json()
    assert len(listed["permissions"]) == 1 and listed["nextPageToken"]

    # A domain share opens to Bob (same domain), not to the partner; a link share to anyone.
    assert get(http, f"/files/{domain_file.id}", bob).status_code == 200
    assert get(http, f"/files/{domain_file.id}", partner).status_code == 404
    assert get(http, f"/files/{link_file.id}", partner).status_code == 200
    domain_view = get(http, f"/files/{domain_file.id}", carole, fields=fields).json()
    assert {"type": "domain", "domain": "acme.example", "role": "reader"} in domain_view[
        "permissions"
    ]


@pytest.mark.parametrize("case", ["docx", "pptx", "xlsx", "refuse", "plus_de_10_mo"])
def test_media_and_export(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client, case: str
) -> None:
    folder = drive.add_folder("Contrats partagés", owner=CAROLE.email)
    carole = token_of(google, CAROLE)
    pdf = drive.add_file("Contrat-cadre.pdf", parent=folder.id, content=b"%PDF-1.4 cadre")
    assert get(http, f"/files/{pdf.id}", carole, alt="media").content == b"%PDF-1.4 cadre"
    not_exportable = get(http, f"/files/{pdf.id}/export", carole, mimeType=DOCX)
    assert (not_exportable.status_code, reason(not_exportable)) == (403, "fileNotExportable")

    native_type, export_type = {
        "docx": (DOCUMENT, DOCX),
        "pptx": (PRESENTATION, PPTX),
        "xlsx": (SPREADSHEET, XLSX),
        "refuse": (DOCUMENT, DOCX),
        "plus_de_10_mo": (DOCUMENT, DOCX),
    }[case]
    exported = b"PK\x03\x04 export fictif " + case.encode()
    if case == "plus_de_10_mo":
        exported = b"\0" * (EXPORT_LIMIT_BYTES + 1)
    native = drive.add_file(
        "Natif", parent=folder.id, mime_type=native_type, exports={export_type: exported}
    )
    if case == "refuse":
        drive.refuse_export(native.id)
    # A native file is not downloadable as such.
    media = get(http, f"/files/{native.id}", carole, alt="media")
    assert (media.status_code, reason(media)) == (403, "fileNotDownloadable")

    response = get(http, f"/files/{native.id}/export", carole, mimeType=export_type)
    if case in ("refuse", "plus_de_10_mo"):
        assert (response.status_code, reason(response)) == (403, "exportSizeLimitExceeded")
    else:
        assert response.status_code == 200
        assert response.content == exported
        assert response.headers["content-type"] == export_type
    # A format the test did not provide is refused, never invented.
    if case != "refuse":
        assert (
            get(http, f"/files/{native.id}/export", carole, mimeType="text/csv").status_code == 400
        )


def test_every_request_is_recorded(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client
) -> None:
    contract = drive.add_file("Contrat-cadre.pdf", owner=CAROLE.email, content=b"%PDF")
    drive.share(contract.id, user=EVE.email)
    eve = token_of(google, EVE)
    get(http, f"/files/{contract.id}", eve, fields="id,trashed", supportsAllDrives="true")
    get(http, f"/files/{contract.id}", None)
    get(http, f"/files/{contract.id}", eve, alt="media")

    first, anonymous, media = drive.requests
    assert first.method == "GET"
    assert first.path == f"/drive/v3/files/{contract.id}"
    assert first.operation == "files.get"
    assert first.file_id == contract.id
    assert first.params == {"fields": "id,trashed", "supportsAllDrives": "true"}
    assert (first.account, first.token) == (EVE.email, eve)
    assert first.body == b"" and first.write is False
    assert (anonymous.account, anonymous.token) == (None, None)
    assert media.operation == "files.media"
    assert drive.requests_by(EVE.email) == [first, media]
    assert drive.requests_for(contract.id) == [first, anonymous, media]
    drive.clear_requests()
    assert drive.requests == []


def test_any_write_is_recorded_as_a_write(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client
) -> None:
    contract = drive.add_file("Contrat-cadre.pdf", owner=CAROLE.email, content=b"%PDF")
    carole = {"Authorization": f"Bearer {token_of(google, CAROLE)}"}
    attempts = [
        http.patch(f"{DRIVE_API}/files/{contract.id}", json={"name": "x"}, headers=carole),
        http.delete(f"{DRIVE_API}/files/{contract.id}", headers=carole),
        http.post(f"{DRIVE_API}/files", json={"name": "nouveau"}, headers=carole),
        http.post(
            f"{DRIVE_API}/files/{contract.id}/permissions",
            json={"type": "anyone", "role": "reader"},
            headers=carole,
        ),
    ]
    assert [r.status_code for r in attempts] == [403, 403, 403, 403]
    assert len(drive.writes) == 4
    assert all(r.write for r in drive.writes)
    assert drive.writes[0].body == b'{"name":"x"}'
    assert drive.item(contract.id).name == "Contrat-cadre.pdf"
    assert drive.item(contract.id).permissions == []  # the « anyone » share was not added
    assert get(http, f"/files/{contract.id}", token_of(google, BOB)).status_code == 404
    http.get(f"{DRIVE_API}/files/{contract.id}", headers=carole)
    assert len(drive.writes) == 4  # a read is not a write


def test_other_google_requests_go_to_the_fake_google(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client
) -> None:
    """One transport for both: hosts and paths decide who answers."""
    assert http.get("https://accounts.google.com/.well-known/openid-configuration").is_success
    assert google.requests and drive.requests == []


# --- T016 ---


@pytest.fixture
def no_socket(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every connection attempted outside the loopback is recorded and refused (the event loop
    of Windows connects a socket pair on the loopback: allowed)."""
    attempts: list[Any] = []
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def outside(address: Any) -> bool:
        return isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1")

    def connect(self: socket.socket, address: Any) -> None:
        if outside(address):
            attempts.append(address)
            raise AssertionError(f"socket connection attempted: {address!r}")
        real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        if outside(address):
            attempts.append(address)
            raise AssertionError(f"socket connection attempted: {address!r}")
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    return attempts


def changes_since(
    http: httpx.Client, token: str, page_token: str, **params: str
) -> tuple[list[dict[str, Any]], str]:
    """Every change since `page_token`, following the pages; and the new start token."""
    found: list[dict[str, Any]] = []
    while True:
        body = get(http, "/changes", token, pageToken=page_token, **params).json()
        found += body["changes"]
        if "newStartPageToken" in body:
            return found, body["newStartPageToken"]
        page_token = body["nextPageToken"]


def start_token(http: httpx.Client, token: str) -> str:
    value: str = get(http, "/changes/startPageToken", token).json()["startPageToken"]
    return value


@pytest.mark.parametrize(
    "mutation",
    [
        "ajout",
        "contenu",
        "renommage",
        "deplacement",
        "partage",
        "retrait_partage",
        "corbeille",
        "suppression",
        "acces_perdu",
    ],
)
def test_changes_follow_mutations(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client, mutation: str
) -> None:
    """U4: each mutation gives one change for the file; `removed=true` for a file deleted or
    that became unreadable for the token's account; the file's state is the current one."""
    folder = drive.add_folder("Contrats partagés", owner=CAROLE.email)
    archives = drive.add_folder("Archives", parent=folder.id)
    contract = drive.add_file("Contrat-cadre.pdf", parent=folder.id, content=b"v1")
    drive.share(contract.id, user=EVE.email)
    unrelated = drive.add_file("Bob.pdf", owner=BOB.email, content=b"bob")
    carole, eve = token_of(google, CAROLE), token_of(google, EVE)
    viewer = eve if mutation == "retrait_partage" else carole
    since = start_token(http, viewer)
    before = drive.item(contract.id)
    old_md5, old_version, old_time = before.md5, before.version, before.modified_time
    drive.clock.advance(minutes=1)

    target = contract.id
    if mutation == "ajout":
        target = drive.add_file("Nouveau.pdf", parent=archives.id, content=b"new").id
    elif mutation == "contenu":
        drive.set_content(contract.id, b"v2")
    elif mutation == "renommage":
        drive.rename(contract.id, "Contrat-cadre 2026.pdf")
    elif mutation == "deplacement":
        drive.move(contract.id, archives.id)
    elif mutation == "partage":
        drive.share(contract.id, user=ALICE.email)
    elif mutation == "retrait_partage":
        drive.unshare(contract.id, EVE.email)
    elif mutation == "corbeille":
        drive.trash(contract.id)
    elif mutation == "suppression":
        drive.delete(contract.id)
    else:
        drive.revoke_access(contract.id, CAROLE.email)
    drive.set_content(unrelated.id, b"bob v2")  # never seen by Carole nor Eve

    fields = "nextPageToken,newStartPageToken,changes(fileId,removed,time,file(*))"
    changes, new_start = changes_since(http, viewer, since, fields=fields)
    assert [c["fileId"] for c in changes] == [target]
    (change,) = changes
    removed = mutation in ("retrait_partage", "suppression", "acces_perdu")
    assert change["removed"] is removed
    assert ("file" in change) is not removed
    if not removed:
        file = change["file"]
        if mutation == "ajout":
            assert (file["name"], file["parents"]) == ("Nouveau.pdf", [archives.id])
        elif mutation == "contenu":
            assert file["md5Checksum"] != old_md5
            assert file["modifiedTime"] != iso_of(old_time)
        elif mutation == "renommage":
            assert file["name"] == "Contrat-cadre 2026.pdf"
            assert file["md5Checksum"] == old_md5  # a rename keeps the content's checksum
        elif mutation == "deplacement":
            assert file["parents"] == [archives.id]
        elif mutation == "partage":
            emails = {p.get("emailAddress") for p in file["permissions"]}
            assert ALICE.email in emails
            assert file["md5Checksum"] == old_md5
        else:
            assert file["trashed"] is True
        if mutation != "ajout":
            assert int(file["version"]) > old_version
    # Nothing new since the new start token.
    assert changes_since(http, viewer, new_start)[0] == []


def iso_of(moment: Any) -> str:
    from tests.fakes.drive import iso

    return iso(moment)


def test_shared_drive_changes_need_their_drive_id(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client
) -> None:
    root = drive.add_shared_drive("Juridique", members={CAROLE.email: "organizer"})
    carole = token_of(google, CAROLE)
    since = start_token(http, carole)
    added = drive.add_file("Statuts.pdf", parent=root.id, content=b"s")
    assert changes_since(http, carole, since)[0] == []
    scoped, _ = changes_since(
        http,
        carole,
        since,
        driveId=root.id,
        supportsAllDrives="true",
        includeItemsFromAllDrives="true",
    )
    assert [c["fileId"] for c in scoped] == [added.id]
    assert scoped[0]["file"]["driveId"] == root.id


def test_page_tokens_and_refused_token(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client
) -> None:
    folder = drive.add_folder("Contrats partagés", owner=CAROLE.email)
    carole = token_of(google, CAROLE)
    since = start_token(http, carole)
    added = [drive.add_file(f"f{n}.pdf", parent=folder.id, content=b"%d" % n) for n in range(5)]
    first = get(http, "/changes", carole, pageToken=since, pageSize="2").json()
    assert len(first["changes"]) == 2 and "newStartPageToken" not in first
    all_changes, _ = changes_since(http, carole, since, pageSize="2")
    assert [c["fileId"] for c in all_changes] == [f.id for f in added]
    # Several changes of one file on a page: listed once, in its latest state.
    since = start_token(http, carole)
    drive.rename(added[0].id, "a.pdf")
    drive.rename(added[0].id, "b.pdf")
    (latest,) = changes_since(http, carole, since)[0]
    assert latest["file"]["name"] == "b.pdf"

    for bad in ("not-a-token", "0", "999999"):
        assert get(http, "/changes", carole, pageToken=bad).status_code == 400
    drive.expire_page_tokens()
    refused = get(http, "/changes", carole, pageToken=since)
    assert refused.status_code == 410
    assert get(http, "/changes", carole, pageToken=start_token(http, carole)).status_code == 200


@pytest.mark.parametrize(
    "fault", ["quota_429", "rate_limit_403", "5xx", "delai", "inattendue", "incomplete"]
)
def test_faults(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client, clock: FakeClock, fault: str
) -> None:
    """Faults by file (or operation, or account), for a number of requests or for good; a delay
    ADVANCES THE TEST CLOCK (the budget of 3 s is measured on it)."""
    contract = drive.add_file("Contrat-cadre.pdf", owner=CAROLE.email, content=b"%PDF")
    other = drive.add_file("Autre.pdf", owner=CAROLE.email, content=b"%PDF autre")
    carole = token_of(google, CAROLE)
    kind = {"5xx": "server_error", "delai": "delay", "inattendue": "unexpected"}.get(fault, fault)
    drive.fail(kind, file_id=contract.id, times=1, seconds=2.5)
    start = clock.now()
    response = get(http, f"/files/{contract.id}", carole, fields="id,trashed")
    if fault == "quota_429":
        assert (response.status_code, reason(response)) == (429, "rateLimitExceeded")
    elif fault == "rate_limit_403":
        assert (response.status_code, reason(response)) == (403, "userRateLimitExceeded")
    elif fault == "5xx":
        assert response.status_code == 503
    elif fault == "delai":
        assert response.status_code == 200
        assert (clock.now() - start).total_seconds() == 2.5
    elif fault == "inattendue":
        assert response.status_code == 200
        with pytest.raises(ValueError):
            response.json()
    else:
        assert response.status_code == 200
        assert "id" not in response.json() and "trashed" not in response.json()
    # Another file is not affected; the fault was for one request only.
    assert get(http, f"/files/{other.id}", carole).status_code == 200
    assert get(http, f"/files/{contract.id}", carole, fields="id,trashed").json() == {
        "id": contract.id,
        "trashed": False,
    }


def test_network_faults_raise(drive: FakeDrive, google: FakeGoogle, clock: FakeClock) -> None:
    contract = drive.add_file("Contrat-cadre.pdf", owner=CAROLE.email, content=b"%PDF")
    carole = token_of(google, CAROLE)
    drive.fail("timeout", operation="files.get", seconds=20)
    drive.fail("network", operation="changes.getStartPageToken")
    start = clock.now()
    with httpx.Client(transport=httpx.MockTransport(drive.handler)) as http:
        with pytest.raises(httpx.ReadTimeout):
            get(http, f"/files/{contract.id}", carole)
        assert (clock.now() - start).total_seconds() == 20
        with pytest.raises(httpx.ConnectError):
            get(http, "/changes/startPageToken", carole)
        drive.clear_faults()
        assert get(http, f"/files/{contract.id}", carole).status_code == 200


async def test_no_real_google_host_is_contacted(
    drive: FakeDrive, google: FakeGoogle, no_socket: list[Any]
) -> None:
    """AC-71: the fake Google and the fake Drive answer through `httpx.MockTransport`: a whole
    exchange (token refresh, metadata, a streamed download, the change log, a revocation)
    opens no socket; and behind the platform's transport, a host outside Google is refused
    before reaching the fakes."""
    from app.drive.transport import GOOGLE_HOSTS, GoogleOnlyTransport, HostNotAllowed
    from tests.fakes.google import CLIENT_ID, CLIENT_SECRET, REVOKE_ENDPOINT, TOKEN_ENDPOINT

    big = drive.add_file("Gros.pdf", owner=CAROLE.email, size=300_000)
    grant = google.grant(CAROLE)
    transport = GoogleOnlyTransport(httpx.MockTransport(drive.handler))
    async with httpx.AsyncClient(transport=transport) as http:
        refreshed = await http.post(
            TOKEN_ENDPOINT,
            data={
                "grant_type": "refresh_token",
                "refresh_token": grant.refresh_token,
                "client_id": CLIENT_ID,
                "client_secret": CLIENT_SECRET,
            },
        )
        headers = {"Authorization": f"Bearer {refreshed.json()['access_token']}"}
        assert (await http.get(f"{DRIVE_API}/files/{big.id}", headers=headers)).is_success
        received = 0
        async with http.stream(
            "GET", f"{DRIVE_API}/files/{big.id}", params={"alt": "media"}, headers=headers
        ) as media:
            async for chunk in media.aiter_bytes():
                received += len(chunk)
        assert received == 300_000
        start = await http.get(f"{DRIVE_API}/changes/startPageToken", headers=headers)
        page = await http.get(
            f"{DRIVE_API}/changes",
            params={"pageToken": start.json()["startPageToken"]},
            headers=headers,
        )
        assert page.is_success
        assert (await http.post(REVOKE_ENDPOINT, data={"token": grant.refresh_token})).is_success
        with pytest.raises(HostNotAllowed):
            await http.get("https://drive.google.com/open", params={"id": big.id})
    assert no_socket == []
    hosts = {r.url.host for r in google.requests} | {"www.googleapis.com" for _ in drive.requests}
    assert hosts <= GOOGLE_HOSTS


# --- spec 022 (T011): the creations of the sending of a result ---


def test_creations_are_recorded_and_need_drive_file(
    drive: FakeDrive, google: FakeGoogle, http: httpx.Client
) -> None:
    """A Doc uploaded as HTML and a Sheet uploaded as an Excel file are created for the token's
    account, recorded in `created` and in `requests` as writes; a token without `drive.file` (Drive
    read-only) creates nothing; any other write is still refused."""
    upload = "https://www.googleapis.com/upload/drive/v3/files"
    send = {"Authorization": f"Bearer {token_of(google, CAROLE, scopes=('openid', DRIVE_FILE))}"}
    boundary = "fake-boundary"
    headers = send | {"Content-Type": f"multipart/related; boundary={boundary}"}

    def body(name: str, converted_to: str, sent_as: str, content: bytes) -> bytes:
        metadata = json.dumps({"name": name, "mimeType": converted_to})
        return (
            (
                f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                f"{metadata}\r\n"
                f"--{boundary}\r\nContent-Type: {sent_as}\r\n\r\n"
            ).encode()
            + content
            + f"\r\n--{boundary}--\r\n".encode()
        )

    def post(content: bytes, sent_with: dict[str, str] = headers) -> httpx.Response:
        params = {"uploadType": "multipart"}
        return http.post(upload, params=params, content=content, headers=sent_with)

    book, file = Workbook(), io.BytesIO()
    book.worksheets[0].title = "Tableau 1"
    book.worksheets[0].append(["Pays", 12])
    book.save(file)
    chart = body("Chiffres", SPREADSHEET, XLSX, file.getvalue())
    doc = post(body("Bilan", DOCUMENT, "text/html; charset=UTF-8", b"<p>Texte</p>"))
    sheet = post(chart)

    assert doc.status_code == 200 and sheet.status_code == 200
    first, second = drive.created
    assert (first.kind, first.account, first.title, first.html) == (
        "document",
        CAROLE.email,
        "Bilan",
        "<p>Texte</p>",
    )
    assert doc.json()["id"] == first.file_id
    assert (second.kind, second.title, second.mime_type) == ("spreadsheet", "Chiffres", SPREADSHEET)
    assert second.sheets == [
        {
            "properties": {"title": "Tableau 1"},
            "data": [
                {
                    "rowData": [
                        {
                            "values": [
                                {"userEnteredValue": {"stringValue": "Pays"}},
                                {"userEnteredValue": {"numberValue": 12}},
                            ]
                        }
                    ]
                }
            ],
        }
    ]
    assert [r.operation for r in drive.writes] == ["files.create", "files.create"]

    content_type = {"Content-Type": headers["Content-Type"]}
    read_only = {"Authorization": f"Bearer {token_of(google, EVE)}"} | content_type
    refused = post(chart, read_only)
    assert (refused.status_code, reason(refused)) == (403, "insufficientPermissions")
    assert post(chart, content_type).status_code == 401
    off = http.post("https://sheets.googleapis.com/v4/spreadsheets", json={}, headers=send)
    assert (off.status_code, reason(off)) == (403, "accessNotConfigured")
    assert http.post(f"{DRIVE_API}/files", json={"name": "x"}, headers=send).status_code == 403
    assert len(drive.created) == 2
