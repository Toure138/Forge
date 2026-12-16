"""The folder picker, `GET /drive/folders` (spec 006, T026; FR-5 to FR-8, FR-11, FR-60; plan
precision 11): the person's own folders, read with their own token, and nothing else.

« Computers » are not browsed: a folder of a computer is opened by its identifier (`folder`).
"""

import logging
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.api.test_drive_connection import connection_rows, logged_by_the_platform, security_events
from tests.factories import World
from tests.fakes.drive import FakeDrive
from tests.fakes.google import FakeGoogle

NOT_FOUND = {"code": "drive_folder_not_found", "message": "Folder not found or not accessible."}
UNREACHABLE = {"code": "drive_unreachable", "message": "Drive cannot be reached."}


@pytest.fixture
def carole(drive_world: World) -> Iterator[TestClient]:
    drive_world.connect_drive(drive_world.carole)
    yield drive_world.client_as(drive_world.carole, drive_world.acme)


def folders(client: TestClient, location: str, **params: str) -> Any:
    response = client.get("/api/drive/folders", params={"location": location, **params})
    assert response.status_code == 200, response.text
    return response.json()["folders"]


def entry(item: Any, kind: str = "folder") -> dict[str, str]:
    return {"id": item.id, "name": item.name, "kind": kind}


@pytest.mark.parametrize(
    "location", ["mon_drive", "partages_avec_moi", "drives_partages", "dossier"]
)
def test_folders_are_read_with_my_own_token(
    drive_world: World, fake_drive: FakeDrive, carole: TestClient, location: str
) -> None:
    """FR-60, FR-7: each place lists folders only (no file, nothing from the trash), sorted by
    name, and every request to Drive carries Carole's own token."""
    world, drive, me = drive_world, fake_drive, drive_world.carole.email
    items = world.drive
    lower = drive.add_folder("archives 2025", owner=me)
    trashed = drive.add_folder("À la corbeille", owner=me)
    drive.trash(trashed.id)
    shared_by_eve = drive.add_folder("Dossier d'Eve", owner=world.eve.email)
    drive.share(shared_by_eve.id, user=me)
    file_of_eve = drive.add_file("Note.txt", parent=items.eve_notes.id, content=b"x")
    drive.share(file_of_eve.id, user=me)
    team = drive.add_shared_drive("Équipe juridique", members={me: "reader"})
    drive.add_shared_drive("Direction", members={world.alice.email: "writer"})
    in_team = drive.add_folder("Modèles", parent=team.id)
    drive.clear_requests()

    if location == "mon_drive":
        expected = [lower, items.shared_folder, items.private_folder]
        assert folders(carole, "my_drive") == [entry(f) for f in expected]
    elif location == "partages_avec_moi":
        assert folders(carole, "shared_with_me") == [entry(shared_by_eve)]
    elif location == "drives_partages":
        assert folders(carole, "shared_drives") == [entry(team, "shared_drive")]
    else:
        assert folders(carole, "folder", id=items.shared_folder.id) == [entry(items.archives)]
        assert folders(carole, "folder", id=items.archives.id) == []
        assert folders(carole, "folder", id=team.id) == [entry(in_team)]
        computer = drive.add_computer(me, "Portable")
        inside = drive.add_folder("Contrats", parent=computer.id)
        assert folders(carole, "folder", id=computer.id) == [entry(inside)]

    assert drive.requests and {r.account for r in drive.requests} == {me}
    assert drive.writes == []


@pytest.mark.parametrize(
    ("status", "code"),
    [
        pytest.param(None, "drive_not_connected", id="non_connecte"),
        pytest.param("reconnect_required", "drive_reconnect_required", id="a_renouveler"),
    ],
)
def test_folders_need_a_usable_connection(
    drive_world: World, fake_google: FakeGoogle, status: str | None, code: str
) -> None:
    world = drive_world
    if status is not None:
        world.connect_drive(world.eve, status=status)
    eve = world.client_as(world.eve, world.acme)

    refused = eve.get("/api/drive/folders", params={"location": "my_drive"})

    assert (refused.status_code, refused.json()["code"]) == (409, code)
    assert fake_google.requests == []


@pytest.mark.parametrize("case", ["inexistant", "inaccessible", "corbeille", "fichier"])
def test_unknown_folder_is_not_found(
    drive_world: World, fake_drive: FakeDrive, carole: TestClient, case: str
) -> None:
    """FR-11: one and the same answer, whatever the reason."""
    items = drive_world.drive
    trashed = fake_drive.add_folder("Vieux", owner=drive_world.carole.email)
    fake_drive.trash(trashed.id)
    folder_id = {
        "inexistant": "1unknownFolder000",
        "inaccessible": items.eve_notes.id,
        "corbeille": trashed.id,
        "fichier": items.framework_contract.id,
    }[case]

    refused = carole.get("/api/drive/folders", params={"location": "folder", "id": folder_id})

    assert refused.status_code == 404
    assert refused.json() == NOT_FOUND


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"location": "computers"},
        {"location": "folder"},
        {"location": "folder", "id": "x' or '1'='1"},
        {"location": "folder", "id": "root"},
    ],
    ids=["sans_lieu", "lieu_inconnu", "sans_identifiant", "identifiant_invalide", "alias_root"],
)
def test_invalid_request_is_refused_before_google(
    fake_drive: FakeDrive, carole: TestClient, params: dict[str, str]
) -> None:
    assert carole.get("/api/drive/folders", params=params).status_code == 422
    assert fake_drive.requests == []


def test_guest_and_unconfigured_drive(drive_world: World, fake_google: FakeGoogle) -> None:
    """AC-5, AC-8: the picker follows `drive:connect` and the configuration."""
    world, request = drive_world, {"location": "my_drive"}
    world.connect_drive(world.dave)
    guest = world.client_as(world.dave, world.acme).get("/api/drive/folders", params=request)
    assert (guest.status_code, guest.json()["code"]) == (403, "permission_denied")

    world.connect_drive(world.carole)
    carole = world.client_as(world.carole, settings={"drive_token_encryption_key": None})
    unavailable = carole.get("/api/drive/folders", params=request)
    assert (unavailable.status_code, unavailable.json()["code"]) == (503, "drive_unavailable")
    assert fake_google.requests == []


@pytest.mark.parametrize(
    "fault", ["quota_429", "server_error", "network", "timeout", "unexpected", "incomplete"]
)
def test_failure_of_drive_is_unreachable(
    drive_world: World,
    fake_drive: FakeDrive,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
    fault: Any,
) -> None:
    """A failure of Google is 503 `drive_unreachable`; the connection stays « connected »."""
    caplog.set_level(logging.DEBUG)
    fake_drive.fail(fault)
    for params in (
        {"location": "my_drive"},
        {"location": "shared_with_me"},
        {"location": "shared_drives"},
        {"location": "folder", "id": drive_world.drive.shared_folder.id},
    ):
        refused = carole.get("/api/drive/folders", params=params)
        assert refused.status_code == 503, (params, refused.text)
        assert refused.json() == UNREACHABLE
    assert connection_rows(drive_world, drive_world.carole)[0]["status"] == "connected"
    assert security_events(caplog) == []


def test_failure_of_the_token_renewal_is_unreachable(
    drive_world: World, fake_google: FakeGoogle, carole: TestClient
) -> None:
    fake_google.refresh_failure = "network"
    refused = carole.get("/api/drive/folders", params={"location": "my_drive"})
    assert (refused.status_code, refused.json()) == (503, UNREACHABLE)
    assert connection_rows(drive_world, drive_world.carole)[0]["status"] == "connected"


def test_no_connection_is_held_while_drive_answers(
    drive_world: World, fake_drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    clients: list[TestClient] = []
    held: list[int] = []
    answer = fake_drive.handler

    def probe(request: httpx.Request) -> httpx.Response:
        held.append(clients[0].app.state.engine.pool.checkedout())  # type: ignore[attr-defined]
        return answer(request)

    monkeypatch.setattr(fake_drive, "handler", probe)
    drive_world.connect_drive(drive_world.carole)
    clients.append(drive_world.client_as(drive_world.carole, drive_world.acme))
    folders(clients[0], "my_drive")
    assert len(held) >= 4 and {*held} == {0}  # configuration, token, root, list


def test_folder_names_and_tokens_are_not_logged(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """FR-58: neither a name, an address nor a token in the platform's own logs."""
    caplog.set_level(logging.DEBUG)
    assert len(folders(carole, "my_drive")) == 2
    logs = logged_by_the_platform(caplog)
    private = [drive_world.drive.shared_folder.name, drive_world.carole.email]
    assert [s for s in [*fake_google.issued_secrets(), *private] if s in logs] == []
