"""Drive OAuth authorization (spec 006, T020; plan P2, U1 to U3; FR-2 to FR-4, AC-1, AC-3, AC-4
unit side).

A flow separate from the sign-in to Forge, with the same OAuth client: identity and Drive
read-only, offline access, consent forced, PKCE S256, `state` and `nonce`. At the exchange, the
ID token is validated by the SAME function as the sign-in (`app/auth/google.py`), then: the
`sub` must be the person's (FR-3), the granted scope must contain Drive read-only (FR-4), and a
refresh token must be there. Otherwise nothing is kept, and the token received is revoked.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import httpx
import pytest

from app.auth import google as google_sign_in
from app.auth.provider import code_challenge_s256, new_code_verifier
from app.core.config import Settings
from app.drive.client import DriveError
from app.drive.oauth import (
    DRIVE_EXPORT_SCOPE,
    DRIVE_FILE_SCOPE,
    DRIVE_READONLY_SCOPE,
    DRIVE_SCOPE,
    DriveAuthorizationRefused,
    DriveOAuth,
    DrivePurpose,
    InvalidGrant,
)
from app.drive.transport import GoogleOnlyTransport
from tests.fakes.clock import FakeClock
from tests.fakes.google import (
    ACCESS_TOKEN_LIFETIME,
    AUTHORIZATION_ENDPOINT,
    CLIENT_ID,
    CLIENT_SECRET,
    GMAIL_ACCOUNT,
    USERINFO_EMAIL,
    FakeGoogle,
    GoogleAccount,
)

DRIVE_REDIRECT_URI = "https://testserver/api/drive/callback"
EVE = GoogleAccount(sub="200000000000000000005", email="eve@acme.example", name="Eve Lambert")


def drive_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        google_client_id=CLIENT_ID,
        google_client_secret=CLIENT_SECRET,  # type: ignore[arg-type]
        oidc_redirect_uri="https://testserver/api/auth/callback",
        drive_oauth_redirect_uri=DRIVE_REDIRECT_URI,
    )


@dataclass
class Flow:
    google: FakeGoogle
    clock: FakeClock
    oauth: DriveOAuth

    async def start(self, login_hint: str = EVE.email) -> tuple[str, str, str]:
        """(authorization URL, code verifier, nonce) of a new authorization."""
        verifier = new_code_verifier()
        nonce = "nonce-of-the-drive-request"
        url = await self.oauth.consent_url(
            state="state-of-the-drive-request",
            nonce=nonce,
            code_challenge=code_challenge_s256(verifier),
            login_hint=login_hint,
        )
        return url, verifier, nonce


@pytest.fixture
async def flow() -> AsyncIterator[Flow]:
    clock = FakeClock()
    google = FakeGoogle(clock)
    transport = GoogleOnlyTransport(httpx.MockTransport(google.handler))
    async with httpx.AsyncClient(transport=transport) as http:
        yield Flow(google, clock, DriveOAuth(drive_settings(), http, clock))


def query(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query, keep_blank_values=True)


def without_param(url: str, name: str) -> str:
    parts = urlsplit(url)
    params = {k: v[0] for k, v in parse_qs(parts.query).items() if k != name}
    return urlunsplit(parts._replace(query=urlencode(params)))


async def test_authorization_url_asks_identity_and_drive_readonly(flow: Flow) -> None:
    """P2: the exact scope « openid email drive.readonly », offline access, consent forced (a
    refresh token each time), the person's address as hint, PKCE S256, `state` and `nonce`; no
    incremental authorization. The sign-in to Forge keeps its basic scope."""
    verifier = new_code_verifier()
    url = await flow.oauth.consent_url(
        state="state-1",
        nonce="nonce-1",
        code_challenge=code_challenge_s256(verifier),
        login_hint=EVE.email,
    )
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == AUTHORIZATION_ENDPOINT
    assert query(url) == {
        "response_type": ["code"],
        "client_id": [CLIENT_ID],
        "redirect_uri": [DRIVE_REDIRECT_URI],
        "scope": ["openid email https://www.googleapis.com/auth/drive.readonly"],
        "access_type": ["offline"],
        "prompt": ["consent"],
        "login_hint": [EVE.email],
        "state": ["state-1"],
        "nonce": ["nonce-1"],
        "code_challenge": [code_challenge_s256(verifier)],
        "code_challenge_method": ["S256"],
    }
    assert DRIVE_SCOPE == "openid email https://www.googleapis.com/auth/drive.readonly"
    assert DRIVE_READONLY_SCOPE == "https://www.googleapis.com/auth/drive.readonly"
    assert google_sign_in.SCOPE == "openid email profile"


async def test_exchange_gives_the_grant(flow: Flow) -> None:
    """Consent given by the right account: the person's `sub` and address, the granted scopes
    and the refresh token (to encrypt); nothing revoked. Tokens never appear in a `repr`."""
    url, verifier, nonce = await flow.start()
    code = flow.google.authorize(url, EVE)
    grant = await flow.oauth.exchange_code(
        code=code, code_verifier=verifier, nonce=nonce, expected_sub=EVE.sub
    )
    assert (grant.google_sub, grant.google_email) == (EVE.sub, EVE.email)
    assert DRIVE_READONLY_SCOPE in grant.scopes
    assert grant.refresh_token == flow.google.issued_refresh_tokens[-1]
    assert grant.access_token == flow.google.issued_access_tokens[-1]
    assert grant.access_expires_at == flow.clock.now() + ACCESS_TOKEN_LIFETIME
    for secret in (grant.refresh_token, grant.access_token):
        assert secret not in repr(grant)
    assert flow.google.revocation_requests == []


@pytest.mark.parametrize(
    "case",
    [
        pytest.param("autre_compte", id="autre_compte"),
        pytest.param("scope_manquant", id="scope_manquant"),
        pytest.param("sans_refresh_token", id="sans_refresh_token"),
    ],
)
async def test_exchange_validates_sub_scope_and_refresh_token(flow: Flow, case: str) -> None:
    """FR-3 (another Google account than the person's), FR-4 (Drive unticked) and U2 (no
    refresh token): refused with a closed reason; the token received is revoked at Google,
    nothing of it is returned."""
    url, verifier, nonce = await flow.start()
    account, granted, expected = EVE, None, ""
    if case == "autre_compte":
        account, expected = GMAIL_ACCOUNT, "wrong_account"
    elif case == "scope_manquant":
        granted, expected = ("openid", USERINFO_EMAIL), "partial"
    else:
        url, expected = without_param(url, "access_type"), "no_refresh_token"
    code = flow.google.authorize(url, account, granted_scopes=granted)

    with pytest.raises(DriveAuthorizationRefused) as raised:
        await flow.oauth.exchange_code(
            code=code, code_verifier=verifier, nonce=nonce, expected_sub=EVE.sub
        )
    assert raised.value.reason == expected
    assert raised.value.revoked is True
    issued = flow.google.issued_refresh_tokens or flow.google.issued_access_tokens
    assert flow.google.revocation_requests == [issued[-1]]
    for secret in flow.google.issued_secrets():
        assert secret not in f"{raised.value!s} {raised.value!r}"


async def test_exchange_refuses_an_invalid_id_token(flow: Flow) -> None:
    """The ID token is checked by the sign-in's validation (signature, audience, nonce, clock):
    a forged one is refused, and the tokens received are revoked."""
    url, verifier, _ = await flow.start()
    code = flow.google.authorize(url, EVE)
    with pytest.raises(DriveAuthorizationRefused) as raised:
        await flow.oauth.exchange_code(
            code=code, code_verifier=verifier, nonce="another-nonce", expected_sub=EVE.sub
        )
    assert raised.value.reason == "invalid_id_token"
    assert flow.google.revocation_requests == [flow.google.issued_refresh_tokens[-1]]

    url, verifier, nonce = await flow.start()
    code = flow.google.authorize(url, EVE)
    flow.google.unavailable = True
    with pytest.raises(DriveAuthorizationRefused) as unavailable:
        await flow.oauth.exchange_code(
            code=code, code_verifier=verifier, nonce=nonce, expected_sub=EVE.sub
        )
    assert (unavailable.value.reason, unavailable.value.revoked) == ("provider_error", False)


async def test_revoke_posts_the_token(flow: Flow) -> None:
    """U3: `POST https://oauth2.googleapis.com/revoke` with `token=`; a token Google no longer
    knows is revoked already; an outage is a `DriveError` (logged by the caller as
    `drive_revocation_failed`)."""
    grant = flow.google.grant(EVE)
    await flow.oauth.revoke(grant.refresh_token)
    assert flow.google.revocation_requests == [grant.refresh_token]
    assert flow.google.revoked_tokens == [grant.refresh_token]
    request = flow.google.requests[-1]
    assert (request.method, str(request.url)) == ("POST", "https://oauth2.googleapis.com/revoke")
    assert parse_qs(request.content.decode()) == {"token": [grant.refresh_token]}

    await flow.oauth.revoke(grant.refresh_token)  # already revoked: 400 invalid_token, done

    other = flow.google.grant(EVE)
    for failure, category in (("server_error", "unavailable"), ("network", "network")):
        flow.google.revoke_failure = failure  # type: ignore[assignment]
        with pytest.raises(DriveError) as raised:
            await flow.oauth.revoke(other.refresh_token)
        assert (raised.value.operation, raised.value.category) == ("oauth.revoke", category)
        assert other.refresh_token not in str(raised.value)


async def test_refresh_gives_an_access_token_or_invalid_grant(flow: Flow) -> None:
    """`grant_type=refresh_token`: a new access token and its expiry (injected clock);
    `invalid_grant` (revoked, unknown) is `InvalidGrant` (« to be renewed », FR-8); an outage
    is a `DriveError`."""
    grant = flow.google.grant(EVE)
    access = await flow.oauth.refresh(grant.refresh_token)
    info = flow.google.access_token_info(access.token)
    assert info is not None and info.account == EVE
    assert access.expires_at == flow.clock.now() + ACCESS_TOKEN_LIFETIME
    assert access.token not in repr(access)

    flow.google.refresh_failure = "timeout"
    with pytest.raises(DriveError) as raised:
        await flow.oauth.refresh(grant.refresh_token)
    assert (raised.value.operation, raised.value.category) == ("oauth.token", "timeout")
    flow.google.refresh_failure = None

    flow.google.revoke_grants_of(EVE)
    with pytest.raises(InvalidGrant):
        await flow.oauth.refresh(grant.refresh_token)
    with pytest.raises(InvalidGrant):
        await flow.oauth.refresh("1//unknown-refresh-token")


async def test_refresh_without_drive_scope_is_invalid_grant(flow: Flow) -> None:
    """A grant that no longer covers Drive read-only cannot read: « to be renewed »."""
    grant = flow.google.grant(EVE, scopes=("openid", USERINFO_EMAIL))
    with pytest.raises(InvalidGrant):
        await flow.oauth.refresh(grant.refresh_token)


@pytest.mark.parametrize("purpose", ["read", "export", "mail"])
async def test_no_incremental_authorization(flow: Flow, purpose: DrivePurpose) -> None:
    """Review I1 (FR-19): each purpose asks for its own grant. `include_granted_scopes` would merge
    Drive read-only and `drive.file` into one grant, which one revocation would withdraw whole."""
    url = await flow.oauth.consent_url(
        state="state-i1",
        nonce="nonce-i1",
        code_challenge=code_challenge_s256(new_code_verifier()),
        login_hint=EVE.email,
        purpose=purpose,
    )
    assert "include_granted_scopes" not in query(url)
    assert set(query(url)) == {
        "response_type",
        "client_id",
        "redirect_uri",
        "scope",
        "access_type",
        "prompt",
        "login_hint",
        "state",
        "nonce",
        "code_challenge",
        "code_challenge_method",
    }


async def test_export_scope(flow: Flow) -> None:
    """Spec 022 (FR-17, FR-18, AC-11): the authorization to send asks for the identity and
    `drive.file` only, never Drive read-only; at the exchange, the granted scope must contain
    `drive.file` and the account must be the person's, otherwise it is refused and revoked. A
    refresh of an export grant must still cover `drive.file`."""
    assert DRIVE_FILE_SCOPE == "https://www.googleapis.com/auth/drive.file"
    assert f"openid email {DRIVE_FILE_SCOPE}" == DRIVE_EXPORT_SCOPE
    verifier = new_code_verifier()
    url = await flow.oauth.consent_url(
        state="state-2",
        nonce="nonce-2",
        code_challenge=code_challenge_s256(verifier),
        login_hint=EVE.email,
        purpose="export",
    )
    asked = query(url)
    assert asked["scope"] == ["openid email https://www.googleapis.com/auth/drive.file"]
    assert (asked["access_type"], asked["prompt"]) == (["offline"], ["consent"])
    assert asked["code_challenge_method"] == ["S256"]

    code = flow.google.authorize(url, EVE)
    grant = await flow.oauth.exchange_code(
        code=code, code_verifier=verifier, nonce="nonce-2", expected_sub=EVE.sub, purpose="export"
    )
    assert DRIVE_FILE_SCOPE in grant.scopes and DRIVE_READONLY_SCOPE not in grant.scopes
    assert flow.google.revocation_requests == []
    access = await flow.oauth.refresh(grant.refresh_token, purpose="export")
    assert access.token in flow.google.issued_access_tokens
    with pytest.raises(InvalidGrant):  # an export grant never reads
        await flow.oauth.refresh(grant.refresh_token)

    refusals = [
        (EVE, ("openid", USERINFO_EMAIL, DRIVE_READONLY_SCOPE), "partial"),
        (GMAIL_ACCOUNT, None, "wrong_account"),
    ]
    for account, granted, reason in refusals:
        url = await flow.oauth.consent_url(
            state="state-3",
            nonce="nonce-3",
            code_challenge=code_challenge_s256(verifier),
            login_hint=EVE.email,
            purpose="export",
        )
        code = flow.google.authorize(url, account, granted_scopes=granted)
        with pytest.raises(DriveAuthorizationRefused) as raised:
            await flow.oauth.exchange_code(
                code=code,
                code_verifier=verifier,
                nonce="nonce-3",
                expected_sub=EVE.sub,
                purpose="export",
            )
        assert (raised.value.reason, raised.value.revoked) == (reason, True)
        assert flow.google.revocation_requests[-1] == flow.google.issued_refresh_tokens[-1]

    # A read grant does not serve to send.
    read_grant = flow.google.grant(EVE)
    with pytest.raises(InvalidGrant):
        await flow.oauth.refresh(read_grant.refresh_token, purpose="export")


async def test_mail_scope(flow: Flow) -> None:
    scope = "https://www.googleapis.com/auth/gmail.readonly"
    verifier = new_code_verifier()
    url = await flow.oauth.consent_url(
        state="mail-state",
        nonce="mail-nonce",
        code_challenge=code_challenge_s256(verifier),
        login_hint=EVE.email,
        purpose="mail",
    )
    assert query(url)["scope"] == [f"openid email {scope}"]
    code = flow.google.authorize(url, EVE)
    grant = await flow.oauth.exchange_code(
        code=code,
        code_verifier=verifier,
        nonce="mail-nonce",
        expected_sub=EVE.sub,
        purpose="mail",
    )
    assert scope in grant.scopes
    assert DRIVE_READONLY_SCOPE not in grant.scopes and DRIVE_FILE_SCOPE not in grant.scopes
    assert flow.google.revocation_requests == []
    access = await flow.oauth.refresh(grant.refresh_token, purpose="mail")
    assert access.token in flow.google.issued_access_tokens
    for other in ("read", "export"):
        with pytest.raises(InvalidGrant):
            await flow.oauth.refresh(grant.refresh_token, purpose=other)  # type: ignore[arg-type]
    for other_scope in (DRIVE_READONLY_SCOPE, DRIVE_FILE_SCOPE):
        wrong_grant = flow.google.grant(EVE, ("openid", USERINFO_EMAIL, other_scope))
        with pytest.raises(InvalidGrant):
            await flow.oauth.refresh(wrong_grant.refresh_token, purpose="mail")
    for account, scopes, reason in (
        (EVE, ("openid", USERINFO_EMAIL, DRIVE_READONLY_SCOPE), "partial"),
        (GMAIL_ACCOUNT, None, "wrong_account"),
    ):
        code = flow.google.authorize(url, account, granted_scopes=scopes)
        with pytest.raises(DriveAuthorizationRefused) as refused:
            await flow.oauth.exchange_code(
                code=code,
                code_verifier=verifier,
                nonce="mail-nonce",
                expected_sub=EVE.sub,
                purpose="mail",
            )
        assert (refused.value.reason, refused.value.revoked) == (reason, True)
        assert flow.google.revocation_requests[-1] == flow.google.issued_refresh_tokens[-1]
