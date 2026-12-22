"""The fake Google of spec 001, extended for the Drive connector (spec 006, T014; FR-68; plan
« Outils »).

What it plays, besides the sign-in to Forge (unchanged, `tests/auth/test_login.py`): the Drive
consent (scopes asked and granted, refusal, partial consent, another account, an administrator's
policy), the refresh token given for `access_type=offline`, the `refresh_token` grant (valid,
revoked → `invalid_grant`, outage), the revocation endpoint (recorded, can fail), and the list of
every token and code it issued, so that the tests of the logs can look for them everywhere.
"""

import secrets
from collections.abc import Iterator
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

from app.auth.provider import code_challenge_s256
from tests.fakes.clock import FakeClock
from tests.fakes.google import (
    AUTHORIZATION_ENDPOINT,
    CLIENT_ID,
    CLIENT_SECRET,
    DRIVE_READONLY,
    GMAIL_ACCOUNT,
    REVOKE_ENDPOINT,
    TOKEN_ENDPOINT,
    USERINFO_EMAIL,
    WORKSPACE_ACCOUNT,
    FakeGoogle,
)

REDIRECT_URI = "https://testserver/api/drive/callback"
DRIVE_SCOPE = f"openid email {DRIVE_READONLY}"


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def fake(clock: FakeClock) -> FakeGoogle:
    return FakeGoogle(clock)


@pytest.fixture
def http(fake: FakeGoogle) -> Iterator[httpx.Client]:
    with httpx.Client(transport=httpx.MockTransport(fake.handler)) as client:
        yield client


def authorization_url(*, offline: bool = True, scope: str = DRIVE_SCOPE) -> tuple[str, str]:
    """A Drive authorization URL as the application builds it; returns it and its verifier."""
    verifier = secrets.token_urlsafe(48)
    params = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "scope": scope,
        "state": "the-state",
        "nonce": "the-nonce",
        "code_challenge": code_challenge_s256(verifier),
        "code_challenge_method": "S256",
        "prompt": "consent",
        "login_hint": GMAIL_ACCOUNT.email,
    }
    if offline:
        params["access_type"] = "offline"
    return f"{AUTHORIZATION_ENDPOINT}?{urlencode(params)}", verifier


def exchange(http: httpx.Client, code: str, verifier: str) -> httpx.Response:
    return http.post(
        TOKEN_ENDPOINT,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": REDIRECT_URI,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        },
    )


def refresh(http: httpx.Client, refresh_token: str) -> httpx.Response:
    return http.post(
        TOKEN_ENDPOINT,
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        },
    )


def test_consent_records_scopes_and_offline_access(fake: FakeGoogle, http: httpx.Client) -> None:
    """The scopes asked are recorded; `access_type=offline` gives a refresh token, and the token
    answer lists the scopes granted (U2), Drive in read-only included."""
    url, verifier = authorization_url()
    code = fake.authorize(url, GMAIL_ACCOUNT)
    assert fake.received_scopes == [DRIVE_SCOPE]
    assert fake.authorization_requests[-1]["access_type"] == "offline"
    assert fake.authorization_requests[-1]["login_hint"] == GMAIL_ACCOUNT.email

    response = exchange(http, code, verifier)
    assert response.status_code == 200
    body = response.json()
    assert set(body["scope"].split(" ")) == {"openid", USERINFO_EMAIL, DRIVE_READONLY}
    assert body["refresh_token"] in fake.issued_refresh_tokens
    assert body["access_token"] in fake.issued_access_tokens
    token = fake.access_token_info(body["access_token"])
    assert token is not None
    assert token.account == GMAIL_ACCOUNT
    assert DRIVE_READONLY in token.scopes

    # Without `access_type=offline` (the sign-in to Forge): no refresh token.
    url, verifier = authorization_url(offline=False, scope="openid email profile")
    body = exchange(http, fake.authorize(url, GMAIL_ACCOUNT), verifier).json()
    assert "refresh_token" not in body
    assert DRIVE_READONLY not in body["scope"]


@pytest.mark.parametrize("variant", ["refus", "partiel", "autre_compte", "admin_policy"])
def test_consent_variants(fake: FakeGoogle, http: httpx.Client, variant: str) -> None:
    """What the callback receives in each case: `error=access_denied` (refusal), a code whose
    token answer lacks Drive (partial consent), a code for another account, and
    `error=admin_policy_enforced` (Workspace administrator)."""
    url, verifier = authorization_url()
    if variant == "refus":
        params = fake.consent(url, GMAIL_ACCOUNT, deny=True)
        assert params == {"error": "access_denied", "state": "the-state"}
        assert fake.authorize(url, GMAIL_ACCOUNT, deny=True) == "access_denied"
        assert fake.issued_codes == []
    elif variant == "admin_policy":
        params = fake.consent(url, WORKSPACE_ACCOUNT, error="admin_policy_enforced")
        assert params == {"error": "admin_policy_enforced", "state": "the-state"}
        assert fake.issued_codes == []
    elif variant == "partiel":
        params = fake.consent(url, GMAIL_ACCOUNT, granted_scopes=["openid", "email"])
        assert params["state"] == "the-state"
        body = exchange(http, params["code"], verifier).json()
        assert DRIVE_READONLY not in body["scope"].split(" ")
        token = fake.access_token_info(body["access_token"])
        assert token is not None and DRIVE_READONLY not in token.scopes
    else:
        code = fake.authorize(url, WORKSPACE_ACCOUNT)
        body = exchange(http, code, verifier).json()
        assert fake.id_token_subjects == [WORKSPACE_ACCOUNT.sub]
        assert body["refresh_token"] in fake.issued_refresh_tokens
    assert fake.received_scopes[-1] == DRIVE_SCOPE


def connected(fake: FakeGoogle, http: httpx.Client) -> str:
    url, verifier = authorization_url()
    refresh_token: str = exchange(http, fake.authorize(url, GMAIL_ACCOUNT), verifier).json()[
        "refresh_token"
    ]
    return refresh_token


@pytest.mark.parametrize("case", ["valide", "revoque", "panne"])
def test_refresh_grant(fake: FakeGoogle, http: httpx.Client, clock: FakeClock, case: str) -> None:
    refresh_token = connected(fake, http)
    if case == "valide":
        clock.advance(hours=2)
        response = refresh(http, refresh_token)
        assert response.status_code == 200
        body = response.json()
        assert body["expires_in"] == 3599
        assert "refresh_token" not in body  # Google keeps the same refresh token
        token = fake.access_token_info(body["access_token"])
        assert token is not None and token.account == GMAIL_ACCOUNT
        assert DRIVE_READONLY in token.scopes
        assert token.refresh_token == refresh_token
    elif case == "revoque":
        fake.revoke_grants_of(GMAIL_ACCOUNT)  # the user withdrew the access in their account
        response = refresh(http, refresh_token)
        assert response.status_code == 400
        assert response.json()["error"] == "invalid_grant"
        unknown = refresh(http, "1//not-a-token-of-this-fake")
        assert unknown.json()["error"] == "invalid_grant"
    else:
        fake.refresh_failure = "network"
        with pytest.raises(httpx.ConnectError):
            refresh(http, refresh_token)
        fake.refresh_failure = "server_error"
        assert refresh(http, refresh_token).status_code == 503
        fake.refresh_failure = "timeout"
        with pytest.raises(httpx.ReadTimeout):
            refresh(http, refresh_token)
        fake.refresh_failure = None
        assert refresh(http, refresh_token).status_code == 200


def test_access_tokens_expire_with_the_clock(
    fake: FakeGoogle, http: httpx.Client, clock: FakeClock
) -> None:
    refresh_token = connected(fake, http)
    access_token = refresh(http, refresh_token).json()["access_token"]
    clock.advance(seconds=3598)
    assert fake.access_token_info(access_token) is not None
    clock.advance(seconds=2)
    assert fake.access_token_info(access_token) is None


def test_revocation_is_recorded_and_can_fail(fake: FakeGoogle, http: httpx.Client) -> None:
    """`POST /revoke` (U3): recorded; revoking the refresh token revokes the grant and its access
    tokens; an unknown token is `invalid_token`; the endpoint can be down."""
    refresh_token = connected(fake, http)
    access_token = refresh(http, refresh_token).json()["access_token"]

    fake.revoke_failure = "server_error"
    assert http.post(REVOKE_ENDPOINT, data={"token": refresh_token}).status_code == 503
    fake.revoke_failure = "network"
    with pytest.raises(httpx.ConnectError):
        http.post(REVOKE_ENDPOINT, data={"token": refresh_token})
    assert fake.access_token_info(access_token) is not None  # nothing revoked by a failure

    fake.revoke_failure = None
    assert http.post(REVOKE_ENDPOINT, data={"token": refresh_token}).status_code == 200
    assert fake.revoked_tokens == [refresh_token]
    assert fake.access_token_info(access_token) is None
    assert refresh(http, refresh_token).json()["error"] == "invalid_grant"
    assert fake.revocation_requests == [refresh_token, refresh_token, refresh_token]

    unknown = http.post(REVOKE_ENDPOINT, data={"token": "not-a-token"})
    assert unknown.status_code == 400
    assert unknown.json()["error"] == "invalid_token"


def test_issued_tokens_and_codes_are_listed(fake: FakeGoogle, http: httpx.Client) -> None:
    """Every code, token and verifier the fake saw is listed (`issued_secrets`): the tests of
    the logs (T056) look for each of them everywhere."""
    url, verifier = authorization_url()
    code = fake.authorize(url, GMAIL_ACCOUNT)
    body = exchange(http, code, verifier).json()
    refreshed = refresh(http, body["refresh_token"]).json()["access_token"]
    issued = fake.issued_secrets()
    for secret in (
        code,
        verifier,
        body["access_token"],
        body["refresh_token"],
        body["id_token"],
        refreshed,
    ):
        assert secret in issued
    assert len(issued) == len(set(issued))


def test_direct_grant_for_the_world(fake: FakeGoogle) -> None:
    """`grant(account)` gives an offline Drive grant without the consent page (test world,
    T018), and `issue_access_token` an access token of that grant."""
    grant = fake.grant(GMAIL_ACCOUNT)
    assert grant.refresh_token in fake.issued_refresh_tokens
    access_token = fake.issue_access_token(grant)
    info = fake.access_token_info(access_token)
    assert info is not None and info.account == GMAIL_ACCOUNT
    assert DRIVE_READONLY in info.scopes


def test_sign_in_answer_keeps_its_shape(fake: FakeGoogle, http: httpx.Client) -> None:
    """The sign-in to Forge (no `access_type`, basic identity) still gets an ID token and an
    access token, and no refresh token."""
    url, verifier = authorization_url(offline=False, scope="openid email profile")
    params = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert "access_type" not in params
    body = exchange(http, fake.authorize(url, GMAIL_ACCOUNT), verifier).json()
    assert set(body) == {"access_token", "expires_in", "scope", "token_type", "id_token"}
