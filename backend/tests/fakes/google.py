"""Fake Google (OIDC provider) for tests, served through `httpx.MockTransport(fake.handler)`.

It lives in `tests/` only: `app/` never contains a fake identity provider (FR-6, AC-7).

What it does, like Google:
- serves the discovery document and the JWKS (RSA key generated per instance, `rotate_key()`);
- `authorize(authorization_url, account)` plays the user's consent: it reads the parameters the
  browser would carry to Google and returns a single-use authorization code;
- the token endpoint checks the client credentials, the redirect URI, the code (single use) and
  the PKCE verifier (S256), then returns an ID token signed for the account, and an access token.

Knobs: `unavailable` (every request fails as unreachable), `claim_overrides` (claims forced into
the next ID tokens: wrong audience, issuer, nonce, expired...), `sign_with_foreign_key`.
Every request is recorded in `requests`; tokens and verifiers it saw are kept so that tests can
check they never leak (`issued_id_tokens`, `issued_access_tokens`, `received_code_verifiers`).

Spec 006 (T014, the Drive connector; FR-68):
- `consent(url, account, *, granted_scopes=None, deny=False, error=None)` plays the consent page
  and returns the parameters Google puts on the redirect to the callback: `code` and `state`, or
  `error` (`access_denied` when the user refuses, `error` as given, e.g. `admin_policy_enforced`)
  and `state`. `authorize(...)` takes the same arguments and returns the code (or the error).
  `granted_scopes` is a partial consent (Drive unticked): the token answer lists only those;
- the scopes asked are recorded (`received_scopes`, `authorization_requests`);
- `access_type=offline` gives a refresh token at the code exchange (`issued_refresh_tokens`);
- `grant_type=refresh_token`: a new access token for a valid grant, `invalid_grant` (400) for a
  revoked or unknown one, an outage on demand (`refresh_failure`: `network`, `server_error`,
  `timeout`);
- `POST /revoke` (U3): recorded (`revocation_requests`, `revoked_tokens`); revoking a refresh or
  access token revokes the whole grant; `revoke_failure` (`network`, `server_error`);
  `revocation_is_global`: revoking one token revokes every grant of that account to this client,
  as the real Google may do (review I1 of spec 022: Drive read-only and `drive.file` share it);
- every access token is tied to an account and its scopes, valid `ACCESS_TOKEN_LIFETIME` by the
  clock (`access_token_info`): the fake Drive decides access from it (`tests/fakes/drive.py`);
- `grant(account)` / `issue_access_token(grant)`: an offline Drive grant without the consent page
  (the test world, T018); `revoke_grants_of(account)`: the user withdraws the access in their
  Google account;
- `issued_secrets()`: every code, token and verifier seen, for the tests of the logs.
"""

import json
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from app.auth.provider import code_challenge_s256
from tests.fakes.calendar import CALENDAR_PATH, FakeCalendar
from tests.fakes.clock import FakeClock
from tests.fakes.gmail import GMAIL_HOST, FakeGmail

ISSUER = "https://accounts.google.com"
DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"
AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
JWKS_URI = "https://www.googleapis.com/oauth2/v3/certs"
REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"

CLIENT_ID = "test-client-id.apps.googleusercontent.com"
CLIENT_SECRET = "test-client-secret"
ID_TOKEN_LIFETIME = timedelta(hours=1)
ACCESS_TOKEN_LIFETIME = timedelta(seconds=3599)

# Scopes as Google lists them in a token answer (short names expanded, U2).
DRIVE_READONLY = "https://www.googleapis.com/auth/drive.readonly"
DRIVE_FULL = "https://www.googleapis.com/auth/drive"
# Spec 022: only the files the application creates (the authorization to send a result).
DRIVE_FILE = "https://www.googleapis.com/auth/drive.file"
USERINFO_EMAIL = "https://www.googleapis.com/auth/userinfo.email"
USERINFO_PROFILE = "https://www.googleapis.com/auth/userinfo.profile"
SCOPE_ALIASES = {"email": USERINFO_EMAIL, "profile": USERINFO_PROFILE}
DRIVE_GRANT_SCOPES = ("openid", USERINFO_EMAIL, DRIVE_READONLY)

Failure = Literal["network", "server_error", "timeout"]


def expand_scopes(scopes: Sequence[str]) -> tuple[str, ...]:
    """Short scope names (`email`, `profile`) as Google writes them back."""
    return tuple(dict.fromkeys(SCOPE_ALIASES.get(scope, scope) for scope in scopes))


@dataclass(frozen=True)
class GoogleAccount:
    sub: str
    email: str
    name: str
    picture: str | None = None
    email_verified: bool = True
    hd: str | None = None  # Google Workspace domain; absent for Gmail accounts


WORKSPACE_ACCOUNT = GoogleAccount(
    sub="100000000000000000001",
    email="alice@acme.example",
    name="Alice Martin",
    picture="https://lh3.googleusercontent.com/a/alice",
    hd="acme.example",
)
GMAIL_ACCOUNT = GoogleAccount(
    sub="100000000000000000002",
    email="bob.durand@gmail.com",
    name="Bob Durand",
    picture="https://lh3.googleusercontent.com/a/bob",
)


@dataclass
class _Grant:
    account: GoogleAccount
    client_id: str
    redirect_uri: str
    nonce: str
    code_challenge: str
    code_challenge_method: str
    scopes: tuple[str, ...] = ()
    offline: bool = False
    used: bool = False


@dataclass
class OfflineGrant:
    """A grant with a refresh token (`access_type=offline`)."""

    account: GoogleAccount
    scopes: tuple[str, ...]
    refresh_token: str
    revoked: bool = False


@dataclass
class AccessTokenInfo:
    """What Google knows of an access token: its account, scopes, expiry and grant."""

    token: str
    account: GoogleAccount
    scopes: tuple[str, ...]
    expires_at: datetime
    refresh_token: str | None = None
    revoked: bool = False


def _new_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@dataclass
class FakeGoogle:
    clock: FakeClock = field(default_factory=FakeClock)
    client_id: str = CLIENT_ID
    client_secret: str = CLIENT_SECRET
    unavailable: bool = False
    claim_overrides: dict[str, Any] = field(default_factory=dict)
    sign_with_foreign_key: bool = False
    requests: list[httpx.Request] = field(default_factory=list)
    issued_codes: list[str] = field(default_factory=list)
    issued_id_tokens: list[str] = field(default_factory=list)
    issued_access_tokens: list[str] = field(default_factory=list)
    received_code_verifiers: list[str] = field(default_factory=list)
    # Spec 006 (T014).
    refresh_failure: Failure | None = None
    revoke_failure: Failure | None = None
    authorization_requests: list[dict[str, str]] = field(default_factory=list)
    received_scopes: list[str] = field(default_factory=list)
    issued_refresh_tokens: list[str] = field(default_factory=list)
    id_token_subjects: list[str] = field(default_factory=list)
    revocation_requests: list[str] = field(default_factory=list)
    revoked_tokens: list[str] = field(default_factory=list)
    # Spec 022 (review I1): one revocation withdraws every grant of the account to this client.
    revocation_is_global: bool = False

    def __post_init__(self) -> None:
        self._key_number = 1
        self.kid = "fake-key-1"
        self.private_key = _new_key()
        self._grants: dict[str, _Grant] = {}
        self._offline: dict[str, OfflineGrant] = {}  # by refresh token
        self._access: dict[str, AccessTokenInfo] = {}  # by access token
        self.gmail = FakeGmail(self)
        self.calendar = FakeCalendar(self)

    # --- what Google publishes ---

    def discovery_document(self) -> dict[str, Any]:
        return {
            "issuer": ISSUER,
            "authorization_endpoint": AUTHORIZATION_ENDPOINT,
            "token_endpoint": TOKEN_ENDPOINT,
            "jwks_uri": JWKS_URI,
            "response_types_supported": ["code"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "code_challenge_methods_supported": ["plain", "S256"],
        }

    def jwks(self) -> dict[str, Any]:
        jwk: dict[str, Any] = json.loads(RSAAlgorithm.to_jwk(self.private_key.public_key()))
        jwk.update({"kid": self.kid, "alg": "RS256", "use": "sig"})
        return {"keys": [jwk]}

    def rotate_key(self) -> None:
        """Google rotates its signing keys: new key, new `kid`; the old one is withdrawn."""
        self._key_number += 1
        self.kid = f"fake-key-{self._key_number}"
        self.private_key = _new_key()

    def count(self, url: str) -> int:
        """Number of requests received for `url` (scheme, host and path; query ignored)."""
        return sum(1 for r in self.requests if str(r.url.copy_with(query=None)) == url)

    # --- the user at Google's consent page ---

    def consent(
        self,
        authorization_url: str,
        account: GoogleAccount,
        *,
        granted_scopes: Sequence[str] | None = None,
        deny: bool = False,
        error: str | None = None,
    ) -> dict[str, str]:
        """`account` answers the consent page at `authorization_url`; returns the parameters
        Google puts on the redirect to the callback: `code` and `state` when it consents (to
        `granted_scopes` only, if given: a partial consent), `error` and `state` when it refuses
        (`deny`: `access_denied`) or when Google refuses (`error`, e.g. `admin_policy_enforced`)."""
        parts = urlsplit(authorization_url)
        assert f"{parts.scheme}://{parts.netloc}{parts.path}" == AUTHORIZATION_ENDPOINT
        params = {k: v[0] for k, v in parse_qs(parts.query).items()}
        assert params["response_type"] == "code"
        assert params["client_id"] == self.client_id
        self.authorization_requests.append(params)
        self.received_scopes.append(params.get("scope", ""))
        redirect = {"state": params["state"]} if "state" in params else {}
        if deny or error is not None:
            return {"error": error or "access_denied", **redirect}
        requested = params.get("scope", "").split()
        scopes = expand_scopes(granted_scopes if granted_scopes is not None else requested)
        code = secrets.token_urlsafe(24)
        self._grants[code] = _Grant(
            account=account,
            client_id=params["client_id"],
            redirect_uri=params["redirect_uri"],
            nonce=params["nonce"],
            code_challenge=params["code_challenge"],
            code_challenge_method=params["code_challenge_method"],
            scopes=scopes,
            offline=params.get("access_type") == "offline",
        )
        self.issued_codes.append(code)
        return {"code": code, **redirect}

    def authorize(
        self,
        authorization_url: str,
        account: GoogleAccount,
        *,
        granted_scopes: Sequence[str] | None = None,
        deny: bool = False,
        error: str | None = None,
    ) -> str:
        """`consent(...)`, reduced to what tests pass to the callback besides `state`: the code
        when `account` consents, the `error` value otherwise."""
        params = self.consent(
            authorization_url, account, granted_scopes=granted_scopes, deny=deny, error=error
        )
        return params["code"] if "code" in params else params["error"]

    # --- offline grants and access tokens (spec 006) ---

    def grant(
        self, account: GoogleAccount, scopes: Sequence[str] = DRIVE_GRANT_SCOPES
    ) -> OfflineGrant:
        """An offline grant of `account` (refresh token), without the consent page."""
        refresh_token = f"1//fake-refresh-{secrets.token_urlsafe(24)}"
        grant = OfflineGrant(account, expand_scopes(scopes), refresh_token)
        self._offline[refresh_token] = grant
        self.issued_refresh_tokens.append(refresh_token)
        return grant

    def issue_access_token(self, grant: OfflineGrant) -> str:
        """A new access token of `grant`, valid `ACCESS_TOKEN_LIFETIME` from now."""
        return self._new_access_token(grant.account, grant.scopes, grant.refresh_token)

    def _new_access_token(
        self, account: GoogleAccount, scopes: tuple[str, ...], refresh_token: str | None
    ) -> str:
        token = f"ya29.fake-{secrets.token_urlsafe(24)}"
        expires_at = self.clock.now() + ACCESS_TOKEN_LIFETIME
        self._access[token] = AccessTokenInfo(token, account, scopes, expires_at, refresh_token)
        self.issued_access_tokens.append(token)
        return token

    def access_token_info(self, token: str) -> AccessTokenInfo | None:
        """The account and scopes of `token`, or None if it is unknown, revoked or expired."""
        info = self._access.get(token)
        if info is None or info.revoked or self.clock.now() >= info.expires_at:
            return None
        return info

    def issued_info(self, token: str) -> AccessTokenInfo | None:
        """What `token` was issued with (account, scopes), revoked or expired alike; None if this
        fake never issued it (spec 022: what each creation was sent with)."""
        return self._access.get(token)

    def revoke_grants_of(self, account: GoogleAccount) -> None:
        """`account` withdraws Forge's access in its Google account: every grant and access
        token of that account is revoked."""
        for grant in self._offline.values():
            if grant.account == account:
                grant.revoked = True
        for info in self._access.values():
            if info.account == account:
                info.revoked = True

    def forget_access_tokens(self) -> None:
        """Every access token stops working before its time; the grants stay."""
        for info in self._access.values():
            info.revoked = True

    def _revoke(self, token: str) -> bool:
        """Revoke the grant of `token` (refresh or access token); False if unknown. With
        `revocation_is_global`, every grant of its account."""
        if self.revocation_is_global:
            known = self._offline.get(token) or self._access.get(token)
            if known is not None:
                self.revoke_grants_of(known.account)
                return True
        refresh_token = token if token in self._offline else None
        if refresh_token is None and token in self._access:
            refresh_token = self._access[token].refresh_token
            self._access[token].revoked = True
        if refresh_token is None:
            return token in self._access
        self._offline[refresh_token].revoked = True
        for info in self._access.values():
            if info.refresh_token == refresh_token:
                info.revoked = True
        return True

    def known_emails(self) -> set[str]:
        """The emails of the accounts this fake gave a grant or an access token to."""
        grants = {g.account.email for g in self._offline.values()}
        return grants | {i.account.email for i in self._access.values()}

    def issued_secrets(self) -> list[str]:
        """Every code, token and verifier this fake issued or received (no duplicates)."""
        values = (
            self.issued_codes
            + self.issued_id_tokens
            + self.issued_access_tokens
            + self.issued_refresh_tokens
            + self.received_code_verifiers
        )
        return list(dict.fromkeys(v for v in values if v))

    # --- tokens ---

    def id_token_claims(self, grant: _Grant) -> dict[str, Any]:
        now = int(self.clock.now().timestamp())
        account = grant.account
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "azp": grant.client_id,
            "aud": grant.client_id,
            "sub": account.sub,
            "email": account.email,
            "email_verified": account.email_verified,
            "name": account.name,
            "iat": now,
            "exp": now + int(ID_TOKEN_LIFETIME.total_seconds()),
            "nonce": grant.nonce,
        }
        if account.picture is not None:
            claims["picture"] = account.picture
        if account.hd is not None:
            claims["hd"] = account.hd
        return claims | self.claim_overrides

    def sign(self, claims: dict[str, Any]) -> str:
        key = _new_key() if self.sign_with_foreign_key else self.private_key
        return jwt.encode(claims, key, algorithm="RS256", headers={"kid": self.kid})

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if form.get("grant_type") == "refresh_token":
            return self._refresh(request, form)
        self.received_code_verifiers.append(form.get("code_verifier", ""))
        grant = self._grants.get(form.get("code", ""))
        if (
            form.get("grant_type") != "authorization_code"
            or form.get("client_id") != self.client_id
            or form.get("client_secret") != self.client_secret
        ):
            return httpx.Response(401, json={"error": "invalid_client"})
        if (
            grant is None
            or grant.used
            or form.get("redirect_uri") != grant.redirect_uri
            or grant.code_challenge_method != "S256"
            or code_challenge_s256(form.get("code_verifier", "")) != grant.code_challenge
        ):
            return httpx.Response(400, json={"error": "invalid_grant"})
        grant.used = True  # single use, like Google
        id_token = self.sign(self.id_token_claims(grant))
        self.issued_id_tokens.append(id_token)
        self.id_token_subjects.append(grant.account.sub)
        scopes = grant.scopes or ("openid", USERINFO_EMAIL)
        refresh_token = None
        if grant.offline:
            refresh_token = self.grant(grant.account, scopes).refresh_token
        access_token = self._new_access_token(grant.account, scopes, refresh_token)
        body = {
            "access_token": access_token,
            "expires_in": int(ACCESS_TOKEN_LIFETIME.total_seconds()),
            "scope": " ".join(scopes),
            "token_type": "Bearer",
            "id_token": id_token,
        }
        if refresh_token is not None:
            body["refresh_token"] = refresh_token
        return httpx.Response(200, json=body)

    def _fail(self, failure: Failure, request: httpx.Request) -> httpx.Response:
        if failure == "network":
            raise httpx.ConnectError("fake Google is unreachable", request=request)
        if failure == "timeout":
            raise httpx.ReadTimeout("fake Google did not answer in time", request=request)
        return httpx.Response(503, json={"error": "temporarily_unavailable"})

    def _refresh(self, request: httpx.Request, form: dict[str, str]) -> httpx.Response:
        """`grant_type=refresh_token`: a new access token (the refresh token stays the same)."""
        if self.refresh_failure is not None:
            return self._fail(self.refresh_failure, request)
        if form.get("client_id") != self.client_id or (
            form.get("client_secret") != self.client_secret
        ):
            return httpx.Response(401, json={"error": "invalid_client"})
        grant = self._offline.get(form.get("refresh_token", ""))
        if grant is None or grant.revoked:
            body: dict[str, Any] = {
                "error": "invalid_grant",
                "error_description": "Token has been revoked.",
            }
            return httpx.Response(400, json=body)
        access_token = self.issue_access_token(grant)
        body = {
            "access_token": access_token,
            "expires_in": int(ACCESS_TOKEN_LIFETIME.total_seconds()),
            "scope": " ".join(grant.scopes),
            "token_type": "Bearer",
        }
        return httpx.Response(200, json=body)

    def _revocation(self, request: httpx.Request) -> httpx.Response:
        """`POST /revoke` with `token=` in the form (or the query, as Google also accepts)."""
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        token = form.get("token") or request.url.params.get("token", "")
        self.revocation_requests.append(token)
        if self.revoke_failure is not None:
            return self._fail(self.revoke_failure, request)
        if not self._revoke(token):
            return httpx.Response(400, json={"error": "invalid_token"})
        self.revoked_tokens.append(token)
        return httpx.Response(200, json={})

    # --- httpx.MockTransport handler ---

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.unavailable:
            raise httpx.ConnectError("fake Google is unavailable", request=request)
        if request.url.host == GMAIL_HOST:
            return self.gmail.handler(request)
        if request.url.path.startswith(CALENDAR_PATH):
            return self.calendar.handler(request)
        routes: dict[tuple[str, str], Callable[[httpx.Request], httpx.Response]] = {
            ("GET", DISCOVERY_URL): lambda _: httpx.Response(200, json=self.discovery_document()),
            ("GET", JWKS_URI): lambda _: httpx.Response(200, json=self.jwks()),
            ("POST", TOKEN_ENDPOINT): self._token,
            ("POST", REVOKE_ENDPOINT): self._revocation,
        }
        route = routes.get((request.method, str(request.url.copy_with(query=None))))
        if route is None:
            return httpx.Response(404, json={"error": "not_found"})
        return route(request)
