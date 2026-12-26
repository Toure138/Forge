"""The authorization to send a result to Google, through the API (spec 022, T010; plan P2,
ADR-0018; FR-17 to FR-22, FR-25, AC-11, AC-12).

The browser is a `TestClient` of `drive_world`; Google is the fake Google. The authorization
starts like the Drive connection of 006 (POST with CSRF, then navigation to a fixed address of
Forge) and comes back to the same callback, which follows the purpose of the request: the
interface receives `?drive_export=<result>` (the closed list of `?drive=`).
"""

import logging
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.api.result_exports import code_of, final, finished_run, sending
from tests.api.test_drive_connection import (
    come_back,
    connection_rows,
    logged_by_the_platform,
    personal_rows,
    result_of,
    start,
)
from tests.conftest import TEST_BASE_URL
from tests.factories import Person, World
from tests.fakes.google import (
    AUTHORIZATION_ENDPOINT,
    DRIVE_READONLY,
    USERINFO_EMAIL,
    FakeGoogle,
    GoogleAccount,
)

DRIVE_FILE = "https://www.googleapis.com/auth/drive.file"
AUTH_COOKIE = "forge_drive_auth"
NONE = {"status": "none", "google_email": None}


def start_export(client: TestClient) -> str:
    """« Authorize the sending »: the POST (CSRF), then the navigation to the fixed address of
    Forge; returns the address of Google's consent page."""
    asked = client.post("/api/drive/export-authorizations")
    assert asked.status_code == 204, asked.text
    sent = client.get("/api/drive/export-authorize", follow_redirects=False)
    assert sent.status_code == 302, sent.text
    return sent.headers["location"]


def export_result_of(response: httpx.Response) -> str:
    """The `?drive_export=` result of the redirect to the interface, and nothing else in it."""
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    assert location.startswith(f"{TEST_BASE_URL}/?drive_export="), location
    return location.removeprefix(f"{TEST_BASE_URL}/?drive_export=")


def authorize(
    client: TestClient, google: FakeGoogle, account: GoogleAccount, **consent: Any
) -> str:
    """The whole authorization to send, as a browser does it; the `?drive_export=` result."""
    return export_result_of(
        come_back(client, google.consent(start_export(client), account, **consent))
    )


def export_rows(world: World, person: Person) -> list[dict[str, Any]]:
    return personal_rows(world, person, "drive_export_connections")


def audit_actions(world: World) -> list[str]:
    rows = world.query(
        world.acme, "SELECT action FROM audit_events WHERE organization_id = %s", world.acme
    )
    return [row["action"] for row in rows]


@pytest.fixture
def carole(drive_world: World) -> TestClient:
    return drive_world.client_as(drive_world.carole, drive_world.acme)


def test_full_path_asks_drive_file_and_comes_back_to_drive_export(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC-11 (FR-17, FR-18): Google is asked for the identity and `drive.file` only; the answer
    comes back to `?drive_export=connected`; the authorization is active with Carole's address,
    in its own table; the Drive connection is not created. Nothing of it reaches the
    organization's log (FR-25), and no token, code, address nor `sub` is logged (FR-26)."""
    world = drive_world
    caplog.set_level(logging.DEBUG)
    before = audit_actions(world)
    assert carole.get("/api/drive/export-connection").json() == NONE

    address = start_export(carole)
    parts = urlsplit(address)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == AUTHORIZATION_ENDPOINT
    asked = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert set(asked["scope"].split()) == {"openid", "email", DRIVE_FILE}
    assert asked["redirect_uri"] == f"{TEST_BASE_URL}/api/drive/callback"
    assert (asked["access_type"], asked["prompt"]) == ("offline", "consent")
    assert asked["login_hint"] == world.carole.email

    back = come_back(carole, fake_google.consent(address, world.google_account(world.carole)))

    assert export_result_of(back) == "connected"
    cleared = back.headers["set-cookie"].lower()
    assert cleared.startswith(f'{AUTH_COOKIE}=""') and "path=/api/drive" in cleared
    assert carole.get("/api/drive/export-connection").json() == {
        "status": "active",
        "google_email": world.carole.email,
    }
    (row,) = export_rows(world, world.carole)
    assert (row["google_sub"], row["status"]) == (world.carole.google_sub, "connected")
    refresh_token = fake_google.issued_refresh_tokens[-1]
    assert refresh_token.encode() not in bytes(row["refresh_token_ciphertext"])
    assert connection_rows(world, world.carole) == []
    assert carole.get("/api/drive/connection").json()["state"] == "not_connected"
    assert personal_rows(world, world.carole, "drive_authorization_requests") == []
    assert fake_google.revocation_requests == []

    assert audit_actions(world) == before
    logged = logged_by_the_platform(caplog)
    for secret in [*fake_google.issued_secrets(), world.carole.google_sub, world.carole.email]:
        assert secret not in logged
    assert DRIVE_READONLY not in " ".join(fake_google.received_scopes)


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("other_account", "wrong_account"),
        ("without_drive_file", "partial"),
        ("refused", "denied"),
    ],
)
def test_refusals_come_back_to_drive_export(
    drive_world: World, fake_google: FakeGoogle, carole: TestClient, case: str, expected: str
) -> None:
    """AC-11 (FR-18): another Google account, or a grant without `drive.file`, is refused and
    revoked at Google; a refusal of the person too; each comes back to `?drive_export=`, and no
    authorization is kept."""
    world = drive_world
    account = world.google_account(world.carole)
    consent: dict[str, Any] = {}
    if case == "other_account":
        account = world.google_account(world.eve)
    elif case == "without_drive_file":
        consent["granted_scopes"] = ("openid", USERINFO_EMAIL, DRIVE_READONLY)
    else:
        consent["deny"] = True

    assert authorize(carole, fake_google, account, **consent) == expected

    assert export_rows(world, world.carole) == []
    if case != "refused":
        assert fake_google.revocation_requests == [fake_google.issued_refresh_tokens[-1]]
    assert carole.get("/api/drive/export-connection").json() == NONE


def test_requests_of_one_purpose_never_serve_the_other(
    drive_world: World, fake_google: FakeGoogle, carole: TestClient
) -> None:
    """FR-19: a request started for the Drive connection does not open the consent page of the
    sending, nor the reverse; an expired answer goes back to the screen that asked."""
    carole.post("/api/drive/authorizations")
    sent: httpx.Response = carole.get("/api/drive/export-authorize", follow_redirects=False)
    assert export_result_of(sent) == "expired"

    carole.post("/api/drive/export-authorizations")
    sent = carole.get("/api/drive/authorize", follow_redirects=False)
    assert result_of(sent) == "expired"
    # The answer of Google to an export request, forged: back to the sending's screen.
    assert export_result_of(come_back(carole, {"code": "x", "state": "forged"})) == "expired"
    assert fake_google.requests == []


def test_removing_one_leaves_the_other(
    drive_world: World, fake_google: FakeGoogle, carole: TestClient
) -> None:
    """AC-12 (FR-19, FR-20): with a Drive connection and an authorization to send, removing the
    authorization to send revokes it at Google and leaves the Drive connection; removing the
    Drive connection leaves the authorization to send."""
    world = drive_world
    account = world.google_account(world.carole)
    assert result_of(come_back(carole, fake_google.consent(start(carole), account))) == "connected"
    drive_token = fake_google.issued_refresh_tokens[-1]
    assert authorize(carole, fake_google, account) == "connected"
    export_token = fake_google.issued_refresh_tokens[-1]

    removed = carole.delete("/api/drive/export-connection")

    assert removed.status_code == 204, removed.text
    assert fake_google.revoked_tokens == [export_token]
    assert carole.get("/api/drive/export-connection").json() == NONE
    assert carole.get("/api/drive/connection").json()["state"] == "connected"

    assert authorize(carole, fake_google, account) == "connected"
    export_token = fake_google.issued_refresh_tokens[-1]
    assert carole.delete("/api/drive/connection").status_code == 204
    assert (
        drive_token in fake_google.revoked_tokens and export_token not in fake_google.revoked_tokens
    )
    assert carole.get("/api/drive/connection").json()["state"] == "not_connected"
    assert carole.get("/api/drive/export-connection").json()["status"] == "active"
    assert len(export_rows(world, world.carole)) == 1


def test_a_global_revocation_asks_for_the_other_again(
    drive_world: World, fake_google: FakeGoogle, carole: TestClient
) -> None:
    """Review I1 (FR-19, FR-22; to be checked with the real Google): both share one OAuth client.
    Should Google withdraw every grant of the client when one is revoked, the other one is not
    broken silently: its next use finds out, makes it « to be renewed » and asks for it again,
    then works once it is given again. Both ways."""
    world = drive_world
    fake_google.revocation_is_global = True
    account = world.google_account(world.carole)
    folders = {"location": "my_drive"}
    assert result_of(come_back(carole, fake_google.consent(start(carole), account))) == "connected"
    assert authorize(carole, fake_google, account) == "connected"

    assert carole.delete("/api/drive/export-connection").status_code == 204
    refused = carole.get("/api/drive/folders", params=folders)
    assert (refused.status_code, refused.json()["code"]) == (409, "drive_reconnect_required")
    assert carole.get("/api/drive/connection").json()["state"] == "reconnect_required"
    assert result_of(come_back(carole, fake_google.consent(start(carole), account))) == "connected"
    assert carole.get("/api/drive/folders", params=folders).status_code == 200

    run = finished_run(world, world.carole, [world.contrats])
    path = f"/api/workflow-runs/{run.id}/exports"
    assert authorize(carole, fake_google, account) == "connected"
    assert carole.delete("/api/drive/connection").status_code == 204
    refused = carole.post(path, json=sending(final(run)))
    assert code_of(refused) == (409, "export_reconnect_required")
    assert carole.get("/api/drive/export-connection").json()["status"] == "reconnect_required"
    assert authorize(carole, fake_google, account) == "connected"
    assert carole.post(path, json=sending(final(run))).status_code == 201


def test_removal_when_google_cannot_be_reached(
    drive_world: World, fake_google: FakeGoogle, carole: TestClient
) -> None:
    """Plan « Contrat API »: Google unreachable at the removal: 503 `drive_unreachable`, but the
    authorization is removed here all the same. Without one, the removal is a no-op."""
    world = drive_world
    assert authorize(carole, fake_google, world.google_account(world.carole)) == "connected"
    fake_google.revoke_failure = "network"

    removed = carole.delete("/api/drive/export-connection")

    assert removed.status_code == 503
    assert removed.json() == {"code": "drive_unreachable", "message": "Drive cannot be reached."}
    assert export_rows(world, world.carole) == []
    fake_google.revoke_failure = None
    assert carole.delete("/api/drive/export-connection").status_code == 204


def test_unavailable_drive_answers_unavailable(drive_world: World, fake_google: FakeGoogle) -> None:
    """FR-6 of 006: without the key, nothing is asked of Google."""
    world = drive_world
    carole = world.client_as(
        world.carole, world.acme, settings={"drive_token_encryption_key": None}
    )
    refused = carole.post("/api/drive/export-authorizations")
    assert refused.status_code == 503
    assert refused.json()["code"] == "drive_unavailable"
    assert "set-cookie" not in refused.headers
    assert carole.get("/api/drive/export-connection").json() == NONE
    assert fake_google.requests == []
