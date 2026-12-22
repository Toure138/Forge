"""The Drive connection of a person, through the API (spec 006, phase 6; plan « Connexion Drive »;
FR-1 to FR-9, AC-1 to AC-8, AC-73).

The browser is a `TestClient` of `drive_world`; Google is the fake Google: the test plays the
consent page (`fake_google.consent`) with the address the browser is sent to, then brings the
browser back to the callback with the parameters Google puts on the redirect.
"""

import logging
import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any, get_args
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from sqlalchemy.exc import OperationalError

from app.drive.oauth import RefusalReason
from app.schemas.drive import DriveCallbackResult
from app.services import drive_suspensions, organizations
from app.services.drive_connections import REFUSAL_RESULTS
from tests.conftest import TEST_BASE_URL
from tests.db.conftest import insert, set_context
from tests.factories import Mount, Person, World
from tests.fakes.google import AUTHORIZATION_ENDPOINT, DRIVE_READONLY, FakeGoogle, GoogleAccount

AUTH_COOKIE = "forge_drive_auth"
NOT_CONNECTED = {
    "state": "not_connected",
    "email": None,
    "can_connect": True,
    "drive_available": True,
}


def start(client: TestClient) -> str:
    """« Connect my Drive »: the POST (CSRF), then the navigation to the fixed address of Forge;
    returns the address of Google's consent page."""
    asked = client.post("/api/drive/authorizations")
    assert asked.status_code == 204, asked.text
    sent = client.get("/api/drive/authorize", follow_redirects=False)
    assert sent.status_code == 302, sent.text
    return sent.headers["location"]


def come_back(client: TestClient, params: dict[str, str]) -> httpx.Response:
    """Google sends the browser back to the callback (redirect not followed)."""
    response: httpx.Response = client.get(
        "/api/drive/callback", params=params, follow_redirects=False
    )
    return response


def result_of(response: httpx.Response) -> str:
    """The `?drive=` result of the redirect to the interface, and nothing else in it."""
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    assert location.startswith(f"{TEST_BASE_URL}/?drive="), location
    return location.removeprefix(f"{TEST_BASE_URL}/?drive=")


def connect(client: TestClient, google: FakeGoogle, account: GoogleAccount, **consent: Any) -> str:
    """The whole authorization, as a browser does it; returns the `?drive=` result."""
    return result_of(come_back(client, google.consent(start(client), account, **consent)))


def connection_rows(world: World, person: Person) -> list[dict[str, Any]]:
    """The Drive connection of `person`, read under their own context (personal RLS)."""
    return personal_rows(world, person, "drive_connections")


def personal_rows(world: World, person: Person, table: str) -> list[dict[str, Any]]:
    set_context(world.conn, user=person.id)
    with world.conn.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(f"SELECT * FROM {table}").fetchall()  # type: ignore[call-overload]
    world.conn.commit()
    return list(rows)


def security_events(caplog: pytest.LogCaptureFixture) -> list[tuple[str, str | None, str | None]]:
    """(name, user id, reason) of the records of `forge.security`, oldest first."""
    events = (
        r.security_event  # type: ignore[attr-defined]
        for r in caplog.records
        if r.name == "forge.security"
    )
    return [(e["name"], e["user_id"], e["reason"]) for e in events]


def logged_by_the_platform(caplog: pytest.LogCaptureFixture) -> str:
    """Everything logged, but the requests `TestClient` logs itself (the browser's side)."""
    return "\n".join(
        f"{r.getMessage()} {r.__dict__!r}"
        for r in caplog.records
        if not (r.name.startswith("httpx") and f"{TEST_BASE_URL}/" in r.getMessage())
    )


@pytest.fixture
def carole(drive_world: World) -> Iterator[TestClient]:
    yield drive_world.client_as(drive_world.carole, drive_world.acme)


# --- T023: departure, redirection, return, status ---


def test_connect_asks_identity_and_drive_readonly_only(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC-1: the request Google receives asks for the identity and Drive read-only, nothing else;
    Carole is then « connected » with her address, and the connection is logged by her id."""
    world = drive_world
    caplog.set_level(logging.INFO, logger="forge.security")
    assert carole.get("/api/drive/connection").json() == NOT_CONNECTED

    address = start(carole)
    parts = urlsplit(address)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == AUTHORIZATION_ENDPOINT
    asked = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert set(asked["scope"].split()) == {"openid", "email", DRIVE_READONLY}
    assert asked["redirect_uri"] == f"{TEST_BASE_URL}/api/drive/callback"
    assert (asked["access_type"], asked["prompt"]) == ("offline", "consent")
    assert asked["login_hint"] == world.carole.email
    assert asked["code_challenge_method"] == "S256"
    assert "include_granted_scopes" not in asked

    back = come_back(carole, fake_google.consent(address, world.google_account(world.carole)))

    assert result_of(back) == "connected"
    assert fake_google.received_scopes == [asked["scope"]]
    assert carole.get("/api/drive/connection").json() == {
        "state": "connected",
        "email": world.carole.email,
        "can_connect": True,
        "drive_available": True,
    }
    (row,) = connection_rows(world, world.carole)
    assert (row["google_sub"], row["status"]) == (world.carole.google_sub, "connected")
    assert row["granted_at"] == world.now
    assert fake_google.revocation_requests == []
    assert security_events(caplog) == [("drive_connected", str(world.carole.id), None)]
    # Nothing is left of the authorization in progress.
    assert personal_rows(world, world.carole, "drive_authorization_requests") == []


def test_authorization_cookie_is_protected(carole: TestClient) -> None:
    """Plan « Contrat API »: `HttpOnly`, `Secure`, `SameSite=Lax`, 10 minutes, `Path=/api/drive`;
    cleared when Google answers."""
    cookie = carole.post("/api/drive/authorizations").headers["set-cookie"]
    name, *attributes = (part.strip().lower() for part in cookie.split(";"))
    assert name.startswith(f"{AUTH_COOKIE}=")
    assert {"httponly", "secure", "samesite=lax", "max-age=600", "path=/api/drive"} <= {*attributes}

    cleared = come_back(carole, {"error": "access_denied"}).headers["set-cookie"].lower()
    assert cleared.startswith(f'{AUTH_COOKIE}=""') and "max-age=0" in cleared
    assert "path=/api/drive" in cleared


def test_browser_never_receives_a_google_token(
    drive_world: World, fake_google: FakeGoogle, carole: TestClient
) -> None:
    """FR-4, AC-1: no answer of Forge, body, header, cookie or redirect, carries a token, an
    authorization code or the PKCE verifier."""
    answers = [carole.post("/api/drive/authorizations")]
    answers.append(carole.get("/api/drive/authorize", follow_redirects=False))
    consent = fake_google.consent(
        answers[-1].headers["location"], drive_world.google_account(drive_world.carole)
    )
    answers.append(come_back(carole, consent))
    answers.append(carole.get("/api/drive/connection"))
    assert answers[-1].json()["state"] == "connected"

    secrets = fake_google.issued_secrets()
    # code, ID token, access token, refresh token, verifier
    assert len(secrets) == 5 and all(len(s) >= 16 for s in secrets)
    for answer in answers:
        received = f"{answer.text} {answer.headers!r} {list(answer.headers.raw)!r}"
        assert [s for s in secrets if s in received] == [], answer.request.url.path
    assert [s for s in secrets if s in repr(list(carole.cookies.jar))] == []


def test_guest_only_user_cannot_connect(
    drive_world: World, fake_google: FakeGoogle, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-5 (FR-1): Dave, Guest of Acme and of nowhere else, is refused and logged; Google receives
    nothing, and no authorization is created."""
    world = drive_world
    caplog.set_level(logging.INFO, logger="forge.security")
    dave = world.client_as(world.dave, world.acme)

    refused = dave.post("/api/drive/authorizations")

    assert refused.status_code == 403
    assert refused.json() == {"code": "permission_denied", "message": "Permission denied."}
    assert "set-cookie" not in refused.headers
    assert security_events(caplog) == [("drive_connect_denied", str(world.dave.id), None)]
    assert personal_rows(world, world.dave, "drive_authorization_requests") == []
    # His status says so; and the two navigation routes lead him nowhere near Google.
    assert dave.get("/api/drive/connection").json() == NOT_CONNECTED | {"can_connect": False}
    assert result_of(dave.get("/api/drive/authorize", follow_redirects=False)) == "expired"
    assert result_of(come_back(dave, {"code": "x", "state": "y"})) == "expired"
    assert fake_google.requests == []


def test_permission_is_checked_again_when_google_answers(
    drive_world: World, fake_google: FakeGoogle, carole: TestClient
) -> None:
    """Constitution XI: Carole becomes a Guest between the departure and the return: the code is
    not exchanged and no connection is created."""
    world = drive_world
    consent = fake_google.consent(start(carole), world.google_account(world.carole))
    world.execute(
        world.acme,
        "UPDATE memberships SET role = 'guest' WHERE organization_id = %s AND user_id = %s",
        world.acme,
        world.carole.id,
    )

    assert result_of(come_back(carole, consent)) == "error"
    assert fake_google.issued_refresh_tokens == []
    assert connection_rows(world, world.carole) == []


@pytest.mark.parametrize(
    "missing",
    ["drive_token_encryption_key", "drive_oauth_redirect_uri", "google_client_id"],
)
def test_drive_routes_answer_unavailable(
    drive_world: World, fake_google: FakeGoogle, missing: str
) -> None:
    """AC-8 (FR-6): without the key or the Google configuration, the application runs and Drive is
    « not available »; nothing is asked of Google."""
    world = drive_world
    carole = world.client_as(world.carole, world.acme, settings={missing: None})

    refused = carole.post("/api/drive/authorizations")

    assert refused.status_code == 503
    assert refused.json() == {"code": "drive_unavailable", "message": "Drive is not available."}
    assert "set-cookie" not in refused.headers
    assert carole.get("/api/drive/connection").json() == NOT_CONNECTED | {"drive_available": False}
    assert carole.get("/api/knowledge-bases").status_code == 200  # the rest works
    assert fake_google.requests == []


def test_configured_drive_offers_connection(drive_world: World, carole: TestClient) -> None:
    """AC-73 (API side): with the documented configuration, the connection is offered, whatever
    the active organization (here none)."""
    for client in (carole, drive_world.client_as(drive_world.bob)):
        status = client.get("/api/drive/connection").json()
        assert (status["can_connect"], status["drive_available"]) == (True, True)


def test_connection_status_is_personal(
    drive_world: World, fake_google: FakeGoogle, carole: TestClient
) -> None:
    """FR-7, FR-54: each one sees their own connection: Carole « connected » with her address, Eve
    « to be renewed », Bob (Admin) and Alice (Owner) « not connected »."""
    world = drive_world
    assert connect(carole, fake_google, world.google_account(world.carole)) == "connected"
    world.connect_drive(world.eve, status="reconnect_required")

    assert carole.get("/api/drive/connection").json()["email"] == world.carole.email
    eve = world.client_as(world.eve, world.acme).get("/api/drive/connection").json()
    assert (eve["state"], eve["email"]) == ("reconnect_required", world.eve.email)
    for person in (world.bob, world.alice):
        seen = world.client_as(person, world.acme).get("/api/drive/connection")
        assert seen.json() == NOT_CONNECTED
        assert world.carole.email not in seen.text


def test_renewing_replaces_the_connection(
    drive_world: World, fake_google: FakeGoogle, carole: TestClient
) -> None:
    """FR-8: connecting again replaces the only row of the person by a new generation
    (`connection_id`); the grant just given is not revoked."""
    world = drive_world
    old = world.connect_drive(world.carole, status="reconnect_required")

    assert connect(carole, fake_google, world.google_account(world.carole)) == "connected"

    (row,) = connection_rows(world, world.carole)
    assert row["status"] == "connected"
    assert row["connection_id"] != old.connection_id
    assert fake_google.revocation_requests == []


def test_no_connection_is_held_while_google_answers(
    drive_world: World, fake_google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No pooled connection, hence no transaction nor lock, during any call to Google."""
    world = drive_world
    clients: list[TestClient] = []
    held: list[tuple[str, int]] = []
    answer = fake_google.handler

    def probe(request: httpx.Request) -> httpx.Response:
        checked_out = clients[0].app.state.engine.pool.checkedout()  # type: ignore[attr-defined]
        held.append((request.url.path, checked_out))
        return answer(request)

    monkeypatch.setattr(fake_google, "handler", probe)  # read by the fake Drive at each request
    clients.append(world.client_as(world.carole, world.acme))

    assert connect(clients[0], fake_google, world.google_account(world.carole)) == "connected"
    assert {path for path, _ in held} >= {"/.well-known/openid-configuration", "/token"}
    assert [entry for entry in held if entry[1] != 0] == []


def test_google_unreachable_at_the_departure(
    drive_world: World, fake_google: FakeGoogle, carole: TestClient
) -> None:
    """Google's configuration cannot be read: a closed result, no internal error."""
    fake_google.unavailable = True
    assert carole.post("/api/drive/authorizations").status_code == 204
    sent = carole.get("/api/drive/authorize", follow_redirects=False)
    assert result_of(sent) == "error"


# --- T024: refused answers ---


def test_other_google_account_is_refused_and_revoked(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC-3 (FR-3): Carole consents with another Google account: an explicit result, nothing kept,
    the authorization received is revoked at Google, and the refusal is logged without any
    token nor address."""
    world = drive_world
    caplog.set_level(logging.DEBUG)

    result = connect(carole, fake_google, world.google_account(world.eve))

    assert result == "wrong_account"
    assert connection_rows(world, world.carole) == []
    assert carole.get("/api/drive/connection").json() == NOT_CONNECTED
    assert fake_google.revocation_requests == fake_google.issued_refresh_tokens
    assert len(fake_google.revoked_tokens) == 1
    assert security_events(caplog) == [("drive_wrong_account", str(world.carole.id), None)]
    logs = logged_by_the_platform(caplog)
    assert [s for s in fake_google.issued_secrets() if s in logs] == []
    assert world.eve.email not in logs


def test_failed_revocation_of_a_refused_authorization_is_logged(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """FR-56: Google does not answer the revocation: still nothing is kept, and it is logged."""
    world = drive_world
    caplog.set_level(logging.INFO, logger="forge.security")
    fake_google.revoke_failure = "network"

    assert connect(carole, fake_google, world.google_account(world.eve)) == "wrong_account"

    assert connection_rows(world, world.carole) == []
    assert security_events(caplog) == [
        ("drive_wrong_account", str(world.carole.id), None),
        ("drive_revocation_failed", str(world.carole.id), None),
    ]


@pytest.mark.parametrize("case", ["forge", "rejeu", "autre_session", "perimee"])
def test_bad_callback_is_refused_without_trace(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
    case: str,
) -> None:
    """AC-4 (FR-4): a forged answer (another `state`), a replayed one, one started by another
    session and one that comes too late are refused: no code is exchanged, nothing is kept."""
    world = drive_world
    account = world.google_account(world.carole)
    address = start(carole)
    consent = fake_google.consent(address, account)
    cookie = carole.cookies.get(AUTH_COOKIE, path="/api/drive")
    assert cookie is not None
    browser = carole
    if case == "forge":
        consent["state"] = "a-state-that-forge-never-gave"
    elif case == "rejeu":
        assert result_of(come_back(carole, consent)) == "connected"
        # Same cookie, same `state`, and even a code Google has not seen yet.
        carole.cookies.set(AUTH_COOKIE, cookie, path="/api/drive")
        consent = fake_google.consent(address, account)
    elif case == "autre_session":
        # Carole in another browser: same person, same cookie value, another session.
        world.renew_sessions()
        browser = world.client_as(world.carole, world.acme)
        browser.cookies.set(AUTH_COOKIE, cookie, path="/api/drive")
    else:
        world.clock.advance(minutes=10)
    caplog.set_level(logging.INFO, logger="forge.security")
    caplog.clear()
    exchanged = len(fake_google.issued_id_tokens)
    before = connection_rows(world, world.carole)
    assert len(before) == (1 if case == "rejeu" else 0)

    assert result_of(come_back(browser, consent)) == "expired"

    assert len(fake_google.issued_id_tokens) == exchanged  # no code exchanged
    assert connection_rows(world, world.carole) == before
    assert personal_rows(world, world.carole, "drive_authorization_requests") == []
    assert security_events(caplog) == [("drive_callback_rejected", str(world.carole.id), "expired")]
    if case == "autre_session":
        # The request is dead for the session that started it too.
        assert result_of(come_back(carole, consent)) == "expired"
        assert connection_rows(world, world.carole) == []


def test_answer_for_another_person_is_refused(
    drive_world: World, fake_google: FakeGoogle, carole: TestClient
) -> None:
    """Eve's browser brings back Carole's answer, Carole's cookie included: refused, and
    Carole's authorization, invisible to Eve (personal RLS), still serves Carole once."""
    world = drive_world
    consent = fake_google.consent(start(carole), world.google_account(world.carole))
    cookie = carole.cookies.get(AUTH_COOKIE, path="/api/drive")
    assert cookie is not None
    eve = world.client_as(world.eve, world.acme)
    eve.cookies.set(AUTH_COOKIE, cookie, path="/api/drive")

    assert result_of(eve.get("/api/drive/authorize", follow_redirects=False)) == "expired"
    assert result_of(come_back(eve, consent)) == "expired"
    assert connection_rows(world, world.eve) == []
    assert result_of(come_back(carole, consent)) == "connected"


@pytest.mark.parametrize(
    ("consent", "result", "revoked"),
    [
        pytest.param({"deny": True}, "denied", False, id="refus"),
        pytest.param({"granted_scopes": ["openid", "email"]}, "partial", True, id="partiel"),
    ],
)
def test_refused_or_partial_consent_creates_nothing(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
    consent: dict[str, Any],
    result: str,
    revoked: bool,
) -> None:
    """AC-4 (FR-4): a refusal, and a consent with Drive unticked, each with its own result; no
    connection is created and the partial authorization is revoked."""
    world = drive_world
    caplog.set_level(logging.INFO, logger="forge.security")

    account = world.google_account(world.carole)
    assert connect(carole, fake_google, account, **consent) == result

    assert connection_rows(world, world.carole) == []
    assert carole.get("/api/drive/connection").json() == NOT_CONNECTED
    assert bool(fake_google.revoked_tokens) is revoked
    assert security_events(caplog) == [("drive_callback_rejected", str(world.carole.id), result)]


def test_admin_policy_gives_blocked(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The administrator of the Google domain does not allow Forge: its own result."""
    world = drive_world
    caplog.set_level(logging.INFO, logger="forge.security")
    account = world.google_account(world.carole)
    result = connect(carole, fake_google, account, error="admin_policy_enforced")
    assert result == "blocked"
    assert connection_rows(world, world.carole) == []
    assert security_events(caplog) == [("drive_callback_rejected", str(world.carole.id), "blocked")]


def test_callback_results_are_a_closed_list(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Every refusal of the OAuth client has a result of the closed list; what Google says in
    `error` never reaches the interface nor the logs."""
    reasons = get_args(RefusalReason)
    assert {r: REFUSAL_RESULTS[r] for r in reasons} == {
        "wrong_account": "wrong_account",
        "partial": "partial",
        "no_refresh_token": "partial",
        "invalid_id_token": "error",
        "provider_error": "error",
    }
    assert {*REFUSAL_RESULTS.values()} <= {*get_args(DriveCallbackResult)}

    caplog.set_level(logging.DEBUG)
    account = drive_world.google_account(drive_world.carole)
    unknown = 'unknown_error"><script>'
    assert connect(carole, fake_google, account, error=unknown) == "error"
    assert "unknown_error" not in logged_by_the_platform(caplog)
    # An answer with neither a code nor an error, and an exchange Google refuses.
    state = fake_google.consent(start(carole), account)["state"]
    assert result_of(come_back(carole, {"state": state})) == "error"
    state = fake_google.consent(start(carole), account)["state"]
    assert result_of(come_back(carole, {"state": state, "code": "not-a-code"})) == "error"
    assert connection_rows(drive_world, drive_world.carole) == []
    assert {event[2] for event in security_events(caplog)} == {"error"}


# --- T025: disconnection ---


def test_disconnect_destroys_token_and_revokes(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC-6 (FR-9): the row and the access token in memory are gone, Google is asked to revoke the
    refresh token, the disconnection is logged without any token; someone else's connection
    does not move."""
    world = drive_world
    eve = world.connect_drive(world.eve)
    assert connect(carole, fake_google, world.google_account(world.carole)) == "connected"
    drive = carole.app.state.drive  # type: ignore[attr-defined]
    assert world.carole.id in drive.tokens
    refresh_token = fake_google.issued_refresh_tokens[-1]
    caplog.set_level(logging.DEBUG)
    caplog.clear()

    assert carole.delete("/api/drive/connection").status_code == 204

    assert connection_rows(world, world.carole) == []
    assert world.carole.id not in drive.tokens
    assert carole.get("/api/drive/connection").json() == NOT_CONNECTED
    assert fake_google.revocation_requests == [refresh_token]
    assert fake_google.revoked_tokens == [refresh_token]
    assert security_events(caplog) == [("drive_disconnected", str(world.carole.id), None)]
    logs = logged_by_the_platform(caplog)
    assert [s for s in fake_google.issued_secrets() if s in logs] == []
    (kept,) = connection_rows(world, world.eve)
    assert kept["connection_id"] == eve.connection_id


@pytest.mark.parametrize("failure", ["network", "server_error", "timeout"])
def test_disconnect_survives_revocation_failure(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
    failure: Any,
) -> None:
    """AC-6 (FR-9): Google does not answer the revocation: the token is destroyed all the same,
    and the failure is logged without the token."""
    world = drive_world
    world.connect_drive(world.carole)
    fake_google.revoke_failure = failure
    caplog.set_level(logging.DEBUG)

    assert carole.delete("/api/drive/connection").status_code == 204

    assert connection_rows(world, world.carole) == []
    assert len(fake_google.revocation_requests) == 1
    assert security_events(caplog) == [
        ("drive_disconnected", str(world.carole.id), None),
        ("drive_revocation_failed", str(world.carole.id), None),
    ]
    logs = logged_by_the_platform(caplog)
    assert [s for s in fake_google.issued_secrets() if s in logs] == []


def test_disconnect_is_possible_when_the_token_cannot_be_read(
    drive_world: World, fake_google: FakeGoogle, caplog: pytest.LogCaptureFixture
) -> None:
    """Drive no longer configured: the connection is destroyed; the refresh token, unreadable,
    cannot be revoked at Google, which is logged as a failed revocation."""
    world = drive_world
    world.connect_drive(world.carole)
    caplog.set_level(logging.INFO, logger="forge.security")
    carole = world.client_as(world.carole, settings={"drive_token_encryption_key": None})

    assert carole.delete("/api/drive/connection").status_code == 204

    assert connection_rows(world, world.carole) == []
    assert fake_google.requests == []
    assert [name for name, _, _ in security_events(caplog)] == [
        "drive_disconnected",
        "drive_revocation_failed",
    ]


def test_disconnect_is_allowed_to_a_guest(drive_world: World, fake_google: FakeGoogle) -> None:
    """P15: Dave, only a Guest now, may no longer connect a Drive, but always disconnects his."""
    world = drive_world
    world.connect_drive(world.dave)
    dave = world.client_as(world.dave, world.acme)
    status = dave.get("/api/drive/connection").json()
    assert (status["state"], status["can_connect"]) == ("connected", False)

    assert dave.delete("/api/drive/connection").status_code == 204
    assert connection_rows(world, world.dave) == []
    assert len(fake_google.revoked_tokens) == 1


def test_disconnect_is_idempotent(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = drive_world
    world.connect_drive(world.carole)
    caplog.set_level(logging.INFO, logger="forge.security")
    for _ in range(2):
        assert carole.delete("/api/drive/connection").status_code == 204
    assert len(fake_google.revocation_requests) == 1
    assert [name for name, _, _ in security_events(caplog)] == ["drive_disconnected"]


def test_no_connection_is_held_during_the_revocation(
    drive_world: World, fake_google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The row is already gone for everyone, and no pooled connection is held, when Google is
    asked to revoke."""
    world = drive_world
    world.connect_drive(world.carole)
    clients: list[TestClient] = []
    seen: list[tuple[int, int]] = []
    answer = fake_google.handler

    def probe(request: httpx.Request) -> httpx.Response:
        pool = clients[0].app.state.engine.pool  # type: ignore[attr-defined]
        seen.append((pool.checkedout(), len(connection_rows(world, world.carole))))
        return answer(request)

    monkeypatch.setattr(fake_google, "handler", probe)
    clients.append(world.client_as(world.carole, world.acme))
    assert clients[0].delete("/api/drive/connection").status_code == 204
    assert seen == [(0, 0)]


# --- T031: the mounts and the checks of the person who disconnects ---


def add_check(world: World, org: uuid.UUID, person: Person, connection_id: uuid.UUID) -> None:
    """A decision of a live access check kept for `person` (the cache of FR-39)."""
    row = {
        "organization_id": org,
        "user_id": person.id,
        "connection_id": connection_id,
        "file_id": world.drive.framework_contract.id,
        "allowed": True,
        "checked_at": world.now,
    }
    with world.conn.transaction():
        set_context(world.conn, org=org, user=person.id)
        insert(world.conn, "drive_access_checks", row)


def checks_of(world: World, org: uuid.UUID, person: Person) -> int:
    with world.conn.transaction():
        set_context(world.conn, org=org, user=person.id)
        rows = world.conn.execute("SELECT 1 FROM drive_access_checks").fetchall()
    return len(rows)


def carole_in_both_organizations(world: World) -> tuple[Mount, Mount]:
    """Carole, connected, also an Editor of « Ventes » (Globex): a mount of hers in each."""
    world.add_member(world.globex, world.carole, "member")
    world.add_kb_member(world.ventes, world.carole, "editor")
    connection = world.connect_drive(world.carole)
    for org in (world.acme, world.globex):
        add_check(world, org, world.carole, connection.connection_id)
    folder = world.drive.shared_folder
    return (
        world.mount(world.contrats, folder, world.carole),
        world.mount(world.ventes, folder, world.carole),
    )


def suspensions(world: World, org: uuid.UUID) -> list[tuple[uuid.UUID, str]]:
    return [
        (e["actor_user_id"], e["target_id"])
        for e in world.audit(org)
        if e["action"] == "drive_mount.suspended"
    ]


def test_disconnect_suspends_my_mounts_and_clears_my_checks(drive_world: World) -> None:
    """AC-6 (FR-9, FR-17): in each of Carole's organizations, her mounts are suspended and her
    access checks deleted; in an organization she already left, nothing is hers to change;
    nobody else's mount nor check moves."""
    world = drive_world
    acme, globex = carole_in_both_organizations(world)
    left_org = world.add_organization("Initech")
    world.add_member(left_org, world.alice, "owner")
    left_base = world.kb("Anciens", left_org, members={world.alice: "owner"})
    left = world.mount(
        left_base,
        world.drive.shared_folder,
        world.carole,
        state="suspended",
        suspension_reason="holder_left_organization",
        suspended_at=world.now - timedelta(days=3),
        purge_at=world.now + timedelta(days=27),
    )
    eve = world.connect_drive(world.eve)
    add_check(world, world.acme, world.eve, eve.connection_id)
    eve_s = world.mount(world.contrats, world.drive.eve_notes, world.eve)
    before = world.mounts(left_org)
    world.clock.advance(minutes=1)

    # No active organization: the disconnection is personal.
    assert world.client_as(world.carole).delete("/api/drive/connection").status_code == 204

    for org, mounted in ((world.acme, acme), (world.globex, globex)):
        row = world.mounts(org)[mounted.id]
        assert (row["state"], row["suspension_reason"], row["suspended_at"], row["purge_at"]) == (
            "suspended",
            "holder_connection_unusable",
            world.now,
            world.now + timedelta(days=30),
        )
        assert checks_of(world, org, world.carole) == 0
        assert suspensions(world, org) == [(world.carole.id, str(mounted.id))]
    assert world.mounts(left_org) == before
    assert before[left.id]["suspension_reason"] == "holder_left_organization"
    assert suspensions(world, left_org) == []
    assert world.mounts(world.acme)[eve_s.id]["state"] == "active"
    assert checks_of(world, world.acme, world.eve) == 1


def test_disconnect_survives_a_suspension_that_fails(
    drive_world: World,
    fake_google: FakeGoogle,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FR-9: the database fails while the mounts of one organization are being suspended: the
    token is destroyed and revoked all the same, the other organization is done, the failure is
    logged without content; disconnecting again finishes the work."""
    world = drive_world
    acme, globex = carole_in_both_organizations(world)
    suspend = drive_suspensions.suspend

    async def failing(db: Any, **arguments: Any) -> None:
        if db.organization_id == world.acme:
            raise OperationalError("UPDATE drive_mounts", {}, Exception("ZEBULON-7731"))
        await suspend(db, **arguments)

    monkeypatch.setattr(drive_suspensions, "suspend", failing)
    caplog.set_level(logging.DEBUG)
    carole = world.client_as(world.carole, world.acme)

    assert carole.delete("/api/drive/connection").status_code == 204

    assert connection_rows(world, world.carole) == []
    assert len(fake_google.revoked_tokens) == 1
    assert world.mounts(world.acme)[acme.id]["state"] == "active"
    assert checks_of(world, world.acme, world.carole) == 1
    assert world.mounts(world.globex)[globex.id]["state"] == "suspended"
    assert [r.getMessage() for r in caplog.records if r.name == "forge.drive"] == [
        f"mounts_not_updated organization_id={world.acme} user_id={world.carole.id}"
    ]
    assert "ZEBULON" not in logged_by_the_platform(caplog)

    monkeypatch.setattr(drive_suspensions, "suspend", suspend)
    assert carole.delete("/api/drive/connection").status_code == 204
    assert world.mounts(world.acme)[acme.id]["state"] == "suspended"
    assert checks_of(world, world.acme, world.carole) == 0
    assert len(suspensions(world, world.globex)) == 1
    assert len(fake_google.revocation_requests) == 1


def test_mounts_are_suspended_before_google_is_asked_to_revoke(
    drive_world: World, fake_google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-9, FR-17: Google may take its whole time limit to answer the revocation: the token is
    already destroyed, the mounts suspended and the access checks deleted, all committed, and no
    pooled connection is held meanwhile."""
    world = drive_world
    acme, globex = carole_in_both_organizations(world)
    clients: list[TestClient] = []
    seen: list[dict[str, Any]] = []
    answer = fake_google.handler

    def probe(request: httpx.Request) -> httpx.Response:
        seen.append(
            {
                "path": request.url.path,
                "held": clients[0].app.state.engine.pool.checkedout(),  # type: ignore[attr-defined]
                "connections": len(connection_rows(world, world.carole)),
                "mounts": [
                    world.mounts(world.acme)[acme.id]["state"],
                    world.mounts(world.globex)[globex.id]["state"],
                ],
                "checks": [
                    checks_of(world, org, world.carole) for org in (world.acme, world.globex)
                ],
            }
        )
        return answer(request)

    monkeypatch.setattr(fake_google, "handler", probe)
    clients.append(world.client_as(world.carole, world.acme))
    assert clients[0].delete("/api/drive/connection").status_code == 204
    assert seen == [
        {
            "path": "/revoke",
            "held": 0,
            "connections": 0,
            "mounts": ["suspended", "suspended"],
            "checks": [0, 0],
        }
    ]


def test_reconnecting_meanwhile_keeps_the_mounts(
    drive_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Carole has connected again in another window before her mounts are suspended: they have a
    usable holder, nothing is suspended."""
    world = drive_world
    acme, globex = carole_in_both_organizations(world)
    list_mine = organizations.list_mine

    async def reconnect_then_list(db: Any) -> Any:
        world.connect_drive(world.carole)
        return await list_mine(db)

    monkeypatch.setattr(organizations, "list_mine", reconnect_then_list)
    carole = world.client_as(world.carole, world.acme)
    assert carole.delete("/api/drive/connection").status_code == 204
    assert world.mounts(world.acme)[acme.id]["state"] == "active"
    assert world.mounts(world.globex)[globex.id]["state"] == "active"


def test_connection_survives_a_sync_request_that_fails(
    drive_world: World, fake_google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The connection is written: what fails afterwards does not undo it."""
    world = drive_world
    world.connect_drive(world.carole, status="reconnect_required")

    async def failing(db: Any, **arguments: Any) -> None:
        raise OperationalError("UPDATE drive_mounts", {}, Exception("down"))

    monkeypatch.setattr(drive_suspensions, "request_sync_of_suspended", failing)
    carole = world.client_as(world.carole, world.acme)
    assert connect(carole, fake_google, world.google_account(world.carole)) == "connected"
    assert carole.get("/api/drive/connection").json()["state"] == "connected"


# --- T026: « to be renewed » ---


def test_undecryptable_token_marks_reconnect_required(
    drive_world: World, fake_google: FakeGoogle, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-8 (FR-6): the key changed: at the first use the connection is « to be renewed », without
    an internal error and without anything asked of Google; renewing it works."""
    world = drive_world
    world.connect_drive(world.carole)
    caplog.set_level(logging.DEBUG)
    new_key = {"drive_token_encryption_key": Fernet.generate_key().decode()}
    carole = world.client_as(world.carole, world.acme, settings=new_key)

    for _ in range(2):  # the second use finds the status already changed
        refused = carole.get("/api/drive/folders", params={"location": "my_drive"})
        assert refused.status_code == 409
        assert refused.json()["code"] == "drive_reconnect_required"

    assert fake_google.requests == []
    status = carole.get("/api/drive/connection").json()
    assert (status["state"], status["email"]) == ("reconnect_required", world.carole.email)
    assert security_events(caplog) == [("drive_reconnect_required", str(world.carole.id), None)]
    logs = logged_by_the_platform(caplog)
    assert [s for s in fake_google.issued_secrets() if s in logs] == []

    assert connect(carole, fake_google, world.google_account(world.carole)) == "connected"
    folders = carole.get("/api/drive/folders", params={"location": "my_drive"})
    assert folders.status_code == 200


@pytest.mark.parametrize("access_token_in_memory", [False, True], ids=["premier", "en_memoire"])
def test_refused_refresh_token_marks_reconnect_required(
    drive_world: World,
    fake_google: FakeGoogle,
    carole: TestClient,
    caplog: pytest.LogCaptureFixture,
    access_token_in_memory: bool,
) -> None:
    """AC-7 (FR-8): the person withdrew the access in their Google account: the first use finds
    out, even with an access token still in memory (Drive answers 401), and the connection is
    « to be renewed »; its row is kept."""
    world = drive_world
    if access_token_in_memory:
        assert connect(carole, fake_google, world.google_account(world.carole)) == "connected"
    else:
        world.connect_drive(world.carole)
    (before,) = connection_rows(world, world.carole)
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    fake_google.revoke_grants_of(world.google_account(world.carole))

    refused = carole.get("/api/drive/folders", params={"location": "my_drive"})

    assert (refused.status_code, refused.json()["code"]) == (409, "drive_reconnect_required")
    assert carole.get("/api/drive/connection").json()["state"] == "reconnect_required"
    (after,) = connection_rows(world, world.carole)
    assert after == before | {"status": "reconnect_required", "updated_at": world.now}
    assert security_events(caplog) == [("drive_reconnect_required", str(world.carole.id), None)]
    logs = logged_by_the_platform(caplog)
    assert [s for s in fake_google.issued_secrets() if s in logs] == []


def test_disconnection_during_a_call_to_google(
    drive_world: World, fake_google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-9: Carole disconnects in another window while her folders are being read: the answer is
    « not connected », and no token is put back in memory."""
    world = drive_world
    world.connect_drive(world.carole)
    clients: list[TestClient] = []
    answer = fake_google.handler

    def disconnect_then_answer(request: httpx.Request) -> httpx.Response:
        response = answer(request)
        if request.url.path == "/token":
            (row,) = connection_rows(world, world.carole)
            with world.conn.transaction():
                set_context(world.conn, user=world.carole.id)
                world.conn.execute("DELETE FROM drive_connections")
            tokens = clients[0].app.state.drive.tokens  # type: ignore[attr-defined]
            tokens.disconnect(world.carole.id, row["connection_id"])
        return response

    monkeypatch.setattr(fake_google, "handler", disconnect_then_answer)
    clients.append(world.client_as(world.carole, world.acme))

    refused = clients[0].get("/api/drive/folders", params={"location": "my_drive"})

    assert (refused.status_code, refused.json()["code"]) == (409, "drive_not_connected")
    assert world.carole.id not in clients[0].app.state.drive.tokens  # type: ignore[attr-defined]


def test_renewal_restores_drive_passages_and_keeps_mounts(
    drive_world: World, fake_google: FakeGoogle
) -> None:
    """AC-7 (FR-8): Carole withdrew the access at Google: her questions get no Drive passage and
    tell her to renew; her mount is suspended, its documents kept. Once she renews, her mount
    resumes on its own, and her questions have the Drive passages again."""
    from tests.api.test_drive_intersection import ask, given, spec_files

    world = drive_world
    world.connect_drive(world.carole)
    indexed = spec_files(world)
    amendment = world.drive.amendment  # Carole's only
    _, models = ask(world, world.carole)
    assert given(models, indexed, amendment)
    documents = set(indexed.documents.values())

    fake_google.revoke_grants_of(world.google_account(world.carole))
    response, models = ask(world, world.carole)
    assert not given(models, indexed, amendment)
    assert response.json()["rag"]["drive_notice"] == "drive_reconnect_required"
    world.execute(world.acme, "UPDATE drive_mounts SET sync_requested_at = %s", world.now)
    world.sync()
    (mount,) = world.mounts(world.acme).values()
    assert (mount["state"], mount["suspension_reason"]) == (
        "suspended",
        "holder_connection_unusable",
    )

    world.clock.advance(minutes=10)
    carole = world.client_as(world.carole, world.acme)
    assert connect(carole, fake_google, world.google_account(world.carole)) == "connected"
    world.sync()

    (mount,) = world.mounts(world.acme).values()
    assert mount["state"] == "active"
    rows = world.query(world.acme, "SELECT id FROM documents WHERE drive_item_id IS NOT NULL")
    assert documents <= {row["id"] for row in rows}
    response, models = ask(world, world.carole)
    assert given(models, indexed, amendment)
    assert response.json()["rag"]["drive_notice"] is None
