"""Drive OAuth authorization (spec 006, plan P2, U1 to U3; FR-1 to FR-4, FR-8, FR-9).

A flow separate from the sign-in to Forge, with the same OAuth client (D2: one identity):
`scope="openid email https://www.googleapis.com/auth/drive.readonly"`, `access_type=offline`,
`prompt=consent` (a refresh token at every renewal, U2), `login_hint` (the person's Forge
address), PKCE S256, `state` and `nonce`. The redirect URI is `DRIVE_OAUTH_REDIRECT_URI`.

At the exchange, the ID token is validated by `app.auth.google.GoogleIdTokens`, the sign-in's own
validation; then the `sub` must be the person's (`users.google_sub`, FR-3), the granted scope
must contain Drive read-only (FR-4) and a refresh token must be there. Otherwise nothing is
returned: the token received (refresh token, else access token) is revoked at Google, and
`DriveAuthorizationRefused` names a closed reason.

`refresh` renews an access token (`grant_type=refresh_token`): `invalid_grant`, or a grant that
no longer covers Drive read-only, is `InvalidGrant` (the connection is « to be renewed », FR-8);
an outage is a `DriveError`. `revoke` posts the token to Google's revocation endpoint (U3).
No token, code, `state` nor verifier is ever logged or put in an exception's message.

Spec 022 (ADR-0018, FR-17, FR-18): the same flow, with the same client and redirect URI, serves
the authorization to send a result to Google, whose `purpose` is « export »: it asks for
`drive.file` (only the files Forge creates) instead of Drive read-only, and the exchange and the
refresh demand that scope. The `sub` rule is the same.
Spec 023 (ADR-0019): `mail` asks for `gmail.readonly` with the same identity and refresh checks.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final, Literal
from urllib.parse import urlencode

import httpx

from app.auth.google import GoogleIdTokens
from app.auth.provider import IdentityError
from app.core.clock import Clock
from app.core.config import Settings
from app.drive.client import DriveError, categorize
from app.drive.log import DriveErrorCategory, DriveOperation, log_event

DRIVE_READONLY_SCOPE: Final = "https://www.googleapis.com/auth/drive.readonly"
DRIVE_SCOPE: Final = f"openid email {DRIVE_READONLY_SCOPE}"
DRIVE_FILE_SCOPE: Final = "https://www.googleapis.com/auth/drive.file"
DRIVE_EXPORT_SCOPE: Final = f"openid email {DRIVE_FILE_SCOPE}"
GMAIL_READONLY_SCOPE: Final = "https://www.googleapis.com/auth/gmail.readonly"
MAIL_SCOPE: Final = f"openid email {GMAIL_READONLY_SCOPE}"
# Only the calendars that the person owns (spec 029, ADR-0032).
CALENDAR_READONLY_SCOPE: Final = "https://www.googleapis.com/auth/calendar.events.owned.readonly"
CALENDAR_SCOPE: Final = f"openid email {CALENDAR_READONLY_SCOPE}"
# To send, and nothing else: it reads neither the mail nor the contacts (spec 041, ADR-0034).
GMAIL_SEND_SCOPE: Final = "https://www.googleapis.com/auth/gmail.send"
SEND_SCOPE: Final = f"openid email {GMAIL_SEND_SCOPE}"

# Independent grants: reading Drive (006), sending a result (022), reading Gmail (023) or
# one's calendar (029), sending an email (041).
# Mirror of `tables.DRIVE_AUTHORIZATION_PURPOSE_VALUES`.
DrivePurpose = Literal["read", "export", "mail", "calendar", "send"]
# The scope asked for each purpose, and the one a grant must keep to serve it.
CONSENT_SCOPES: Final[dict[DrivePurpose, str]] = {
    "read": DRIVE_SCOPE,
    "export": DRIVE_EXPORT_SCOPE,
    "mail": MAIL_SCOPE,
    "calendar": CALENDAR_SCOPE,
    "send": SEND_SCOPE,
}
REQUIRED_SCOPES: Final[dict[DrivePurpose, str]] = {
    "read": DRIVE_READONLY_SCOPE,
    "export": DRIVE_FILE_SCOPE,
    "mail": GMAIL_READONLY_SCOPE,
    "calendar": CALENDAR_READONLY_SCOPE,
    "send": GMAIL_SEND_SCOPE,
}
REVOKE_URL: Final = "https://oauth2.googleapis.com/revoke"

RefusalReason = Literal[
    "wrong_account",  # another Google account than the person's (FR-3)
    "partial",  # the purpose's scope not granted (FR-4; 022: `drive.file`)
    "no_refresh_token",  # no offline access given (U2)
    "invalid_id_token",  # the ID token failed the sign-in's validation
    "provider_error",  # the exchange itself failed (network, 4xx, 5xx, unexpected answer)
]


class DriveAuthorizationRefused(Exception):
    """The authorization gave nothing usable; `revoked` tells whether the token received was
    revoked at Google (False when there was none, or when the revocation failed)."""

    def __init__(self, reason: RefusalReason, *, revoked: bool) -> None:
        super().__init__(f"drive authorization refused: {reason}")
        self.reason: RefusalReason = reason
        self.revoked = revoked


class InvalidGrant(Exception):
    """Google refused the refresh token (`invalid_grant`), or the grant no longer covers Drive
    read-only: the connection is « to be renewed »."""

    def __init__(self) -> None:
        super().__init__("refresh token refused by Google")


@dataclass(frozen=True)
class DriveGrant:
    """What a successful authorization gives: the Google identity, the granted scopes, the
    refresh token (to encrypt, `TokenCipher`) and a first access token."""

    google_sub: str
    google_email: str
    scopes: tuple[str, ...]
    refresh_token: str = field(repr=False)
    access_token: str = field(repr=False)
    access_expires_at: datetime


@dataclass(frozen=True)
class AccessToken:
    """An access token and its expiry (injected clock)."""

    token: str = field(repr=False)
    expires_at: datetime


def _scopes(value: Any) -> tuple[str, ...]:
    return tuple(value.split()) if isinstance(value, str) else ()


def _expires_in(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


class DriveOAuth:
    """The Drive authorization with Google. `http` is an `httpx.AsyncClient` on
    `GoogleOnlyTransport`; `settings` must have Drive available (`drive_available()`)."""

    def __init__(
        self,
        settings: Settings,
        http: httpx.AsyncClient,
        clock: Clock,
        *,
        id_tokens: GoogleIdTokens | None = None,
    ) -> None:
        self._settings = settings
        self._http = http
        self._clock = clock
        self._id_tokens = id_tokens or GoogleIdTokens(settings, http, clock)
        self._timeout = httpx.Timeout(settings.drive_request_timeout_seconds)

    def _client(self) -> tuple[str, str]:
        settings = self._settings
        secret = settings.google_client_secret
        if not (settings.google_client_id and secret and secret.get_secret_value()):
            raise RuntimeError("Drive is not available: the Google client is not configured")
        return settings.google_client_id, secret.get_secret_value()

    def _redirect_uri(self) -> str:
        if not self._settings.drive_oauth_redirect_uri:
            raise RuntimeError("Drive is not available: DRIVE_OAUTH_REDIRECT_URI is not set")
        return self._settings.drive_oauth_redirect_uri

    def _fail(
        self, operation: DriveOperation, category: DriveErrorCategory, status: int | None = None
    ) -> DriveError:
        log_event(
            "google_error",
            level=logging.WARNING,
            operation=operation,
            category=category,
            http_status=status,
        )
        return DriveError(operation, category, status)

    async def _post(self, operation: DriveOperation, url: str, data: dict[str, str]) -> Any:
        """POST a form to Google: (status, JSON body or None). Network failures are
        `DriveError`."""
        try:
            response = await self._http.post(url, data=data, timeout=self._timeout)
        except httpx.TimeoutException:
            raise self._fail(operation, "timeout") from None
        except httpx.TransportError:
            raise self._fail(operation, "network") from None
        try:
            payload = response.json()
        except ValueError:
            payload = None
        return response.status_code, payload

    async def _token_endpoint(self) -> str:
        try:
            return str((await self._id_tokens.discovery_document())["token_endpoint"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise self._fail("oauth.token", "unavailable") from None

    # --- authorization ---

    async def consent_url(
        self,
        *,
        state: str,
        nonce: str,
        code_challenge: str,
        login_hint: str,
        purpose: DrivePurpose = "read",
    ) -> str:
        """The consent page for the single scope of this purpose (006, 022, 023, 029)."""
        client_id, _ = self._client()
        try:
            discovery = await self._id_tokens.discovery_document()
            endpoint = str(discovery["authorization_endpoint"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise DriveError("oauth.token", "unavailable") from None
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": self._redirect_uri(),
            "scope": CONSENT_SCOPES[purpose],
            "access_type": "offline",
            "prompt": "consent",
            "login_hint": login_hint,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{endpoint}?{urlencode(params)}"

    async def _refuse(self, reason: RefusalReason, token: str | None) -> DriveAuthorizationRefused:
        """Revoke the token received, if any, then the refusal (nothing is kept)."""
        revoked = False
        if token:
            try:
                await self.revoke(token)
                revoked = True
            except DriveError:
                revoked = False
        return DriveAuthorizationRefused(reason, revoked=revoked)

    async def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        nonce: str,
        expected_sub: str,
        purpose: DrivePurpose = "read",
    ) -> DriveGrant:
        """Exchange the code (PKCE), then validate the identity, the scope of `purpose` and the
        refresh token; `DriveAuthorizationRefused` otherwise, after revoking what was
        received."""
        client_id, client_secret = self._client()
        try:
            status, body = await self._post(
                "oauth.token",
                await self._token_endpoint(),
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "code_verifier": code_verifier,
                    "redirect_uri": self._redirect_uri(),
                    "client_id": client_id,
                    "client_secret": client_secret,
                },
            )
        except DriveError:
            raise DriveAuthorizationRefused("provider_error", revoked=False) from None
        if status != 200 or not isinstance(body, dict):
            raise DriveAuthorizationRefused("provider_error", revoked=False)
        refresh_token = body.get("refresh_token")
        access_token = body.get("access_token")
        refresh_token = refresh_token if isinstance(refresh_token, str) and refresh_token else None
        access_token = access_token if isinstance(access_token, str) and access_token else None
        to_revoke = refresh_token or access_token  # revoking either revokes the grant

        id_token = body.get("id_token")
        try:
            if not isinstance(id_token, str):
                raise IdentityError("invalid_id_token")
            claims = await self._id_tokens.validated_claims(
                id_token, client_id=client_id, nonce=nonce
            )
        except IdentityError:
            raise await self._refuse("invalid_id_token", to_revoke) from None
        email = claims.get("email")
        if claims["sub"] != expected_sub:
            raise await self._refuse("wrong_account", to_revoke)
        scopes = _scopes(body.get("scope"))
        if REQUIRED_SCOPES[purpose] not in scopes:
            raise await self._refuse("partial", to_revoke)
        expires_in = _expires_in(body.get("expires_in"))
        if refresh_token is None or access_token is None or expires_in is None:
            raise await self._refuse("no_refresh_token", to_revoke)
        if not isinstance(email, str) or not email:
            raise await self._refuse("invalid_id_token", to_revoke)
        return DriveGrant(
            google_sub=claims["sub"],
            google_email=email,
            scopes=scopes,
            refresh_token=refresh_token,
            access_token=access_token,
            access_expires_at=self._clock.now() + timedelta(seconds=expires_in),
        )

    # --- tokens ---

    async def refresh(self, refresh_token: str, purpose: DrivePurpose = "read") -> AccessToken:
        """A new access token for the grant; `InvalidGrant` when Google refuses the grant or it
        no longer covers the scope of `purpose`; `DriveError` for an outage."""
        client_id, client_secret = self._client()
        status, body = await self._post(
            "oauth.token",
            await self._token_endpoint(),
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        if status == 400 and isinstance(body, dict) and body.get("error") == "invalid_grant":
            raise InvalidGrant()
        if status != 200:
            raise self._fail("oauth.token", categorize(status), status)
        if not isinstance(body, dict):
            raise self._fail("oauth.token", "unexpected", status)
        token = body.get("access_token")
        expires_in = _expires_in(body.get("expires_in"))
        if not isinstance(token, str) or not token or expires_in is None:
            raise self._fail("oauth.token", "unexpected", status)
        if "scope" in body and REQUIRED_SCOPES[purpose] not in _scopes(body["scope"]):
            raise InvalidGrant()
        return AccessToken(token, self._clock.now() + timedelta(seconds=expires_in))

    async def revoke(self, token: str) -> None:
        """Revoke a refresh or access token at Google (U3). A token Google no longer knows
        (400 `invalid_token`) is revoked already; anything else is a `DriveError`."""
        status, body = await self._post("oauth.revoke", REVOKE_URL, {"token": token})
        if status == 200:
            return
        if status == 400 and isinstance(body, dict) and body.get("error") == "invalid_token":
            return
        raise self._fail("oauth.revoke", categorize(status), status)
