"""Calendar authorization through the API, with fake Google (spec 029, T002, AC-1)."""

import logging
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from app.drive.oauth import CALENDAR_READONLY_SCOPE
from tests.api.test_drive_connection import (
    come_back,
    connect,
    logged_by_the_platform,
    personal_rows,
    security_events,
)
from tests.api.test_drive_export_connection import audit_actions
from tests.api.test_drive_export_connection import authorize as authorize_export
from tests.api.test_mail_connection import CONNECTION as MAIL
from tests.api.test_mail_connection import authorize_mail
from tests.conftest import TEST_BASE_URL
from tests.factories import World
from tests.fakes.google import DRIVE_READONLY, USERINFO_EMAIL, FakeGoogle, GoogleAccount

CONNECTION = "/api/drive/calendar-connection"
START = "/api/drive/calendar-authorizations"
AUTHORIZE = "/api/drive/calendar-authorize"
NONE = {"status": "none", "google_email": None, "can_connect": True, "available": True}


def start_calendar(client: TestClient) -> str:
    asked = client.post(START)
    assert asked.status_code == 204, asked.text
    sent = client.get(AUTHORIZE, follow_redirects=False)
    assert sent.status_code == 302, sent.text
    return sent.headers["location"]


def result_of(response: httpx.Response) -> str:
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    assert location.startswith(f"{TEST_BASE_URL}/?calendar="), location
    return location.removeprefix(f"{TEST_BASE_URL}/?calendar=")


def authorize_calendar(
    client: TestClient, google: FakeGoogle, account: GoogleAccount, **consent: Any
) -> str:
    return result_of(come_back(client, google.consent(start_calendar(client), account, **consent)))


def test_authorization_flow(
    drive_world: World, fake_google: FakeGoogle, caplog: pytest.LogCaptureFixture
) -> None:
    world = drive_world
    carole = world.client_as(world.carole, world.acme)
    account = world.google_account(world.carole)
    caplog.set_level(logging.DEBUG)
    before = audit_actions(world)
    assert carole.get(CONNECTION).json() == NONE
    for other, scopes, expected in (
        (world.google_account(world.eve), None, "wrong_account"),
        (account, ("openid", USERINFO_EMAIL, DRIVE_READONLY), "partial"),
    ):
        assert authorize_calendar(carole, fake_google, other, granted_scopes=scopes) == expected
        assert fake_google.revocation_requests[-1] == fake_google.issued_refresh_tokens[-1]
        assert carole.get(CONNECTION).json() == NONE

    address = start_calendar(carole)
    assert parse_qs(urlsplit(address).query)["scope"] == [f"openid email {CALENDAR_READONLY_SCOPE}"]
    back = come_back(carole, fake_google.consent(address, account))
    assert result_of(back) == "connected"
    assert 'forge_drive_auth=""' in back.headers["set-cookie"]
    assert carole.get(CONNECTION).json() == NONE | {
        "status": "active",
        "google_email": world.carole.email,
    }
    (row,) = personal_rows(world, world.carole, "calendar_connections")
    refresh = fake_google.issued_refresh_tokens[-1]
    assert refresh.encode() not in bytes(row["refresh_token_ciphertext"])
    assert personal_rows(world, world.carole, "drive_authorization_requests") == []
    assert audit_actions(world) == before
    logged = logged_by_the_platform(caplog)
    assert all(secret not in logged for secret in fake_google.issued_secrets())
    eve = world.client_as(world.eve, world.acme)
    assert eve.get(CONNECTION).json() == NONE


def test_four_authorizations_independent(drive_world: World, fake_google: FakeGoogle) -> None:
    world = drive_world
    carole = world.client_as(world.carole, world.acme)
    account = world.google_account(world.carole)
    authorizers = {
        "/api/drive/connection": connect,
        "/api/drive/export-connection": authorize_export,
        MAIL: authorize_mail,
        CONNECTION: authorize_calendar,
    }
    fields = {
        "/api/drive/connection": ("state", "connected", "not_connected"),
        "/api/drive/export-connection": ("status", "active", "none"),
        MAIL: ("status", "active", "none"),
        CONNECTION: ("status", "active", "none"),
    }
    for authorize in authorizers.values():
        assert authorize(carole, fake_google, account) == "connected"
    for path, authorize in authorizers.items():
        assert carole.delete(path).status_code == 204
        for other, (field, active, empty) in fields.items():
            assert carole.get(other).json()[field] == (empty if path == other else active)
        assert authorize(carole, fake_google, account) == "connected"
    assert len(fake_google.revoked_tokens) == 4


def test_unavailable_without_configuration(drive_world: World, fake_google: FakeGoogle) -> None:
    world = drive_world
    carole = world.client_as(
        world.carole, world.acme, settings={"drive_token_encryption_key": None}
    )
    assert carole.get(CONNECTION).json() == NONE | {"available": False}
    refused = carole.post(START)
    assert (refused.status_code, refused.json()["code"]) == (503, "drive_unavailable")
    assert "set-cookie" not in refused.headers
    assert fake_google.requests == []


def test_rights_and_purpose_rechecked(
    drive_world: World, fake_google: FakeGoogle, caplog: pytest.LogCaptureFixture
) -> None:
    world = drive_world
    carole = world.client_as(world.carole, world.acme)
    guest = world.client_as(world.dave, world.acme)
    assert guest.get(CONNECTION).json() == NONE | {"can_connect": False}
    assert guest.post(START).status_code == 403
    assert guest.delete(CONNECTION).status_code == 204
    assert carole.post("/api/drive/authorizations").status_code == 204
    assert result_of(carole.get(AUTHORIZE, follow_redirects=False)) == "expired"
    address = start_calendar(carole)
    consent = fake_google.consent(address, world.google_account(world.carole))
    world.execute(
        world.acme,
        "UPDATE memberships SET role = 'guest' WHERE organization_id = %s AND user_id = %s",
        world.acme,
        world.carole.id,
    )
    assert result_of(come_back(carole, consent)) == "error"
    assert fake_google.issued_refresh_tokens == []
    assert carole.get(CONNECTION).json() == NONE | {"can_connect": False}
    assert ("calendar_connect_denied", str(world.carole.id), None) in security_events(caplog)
