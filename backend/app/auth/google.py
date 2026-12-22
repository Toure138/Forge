"""Google sign-in (OIDC authorization code + PKCE), written with `httpx` and `PyJWT` (plan T8).

Google is reached through an injected `httpx.AsyncClient`: tests give it an
`httpx.MockTransport` that simulates Google; production uses httpx's default transport.

Spec 006 (T020): the discovery document, the JWKS and the validation of an ID token live in
`GoogleIdTokens`, shared by the sign-in (`GoogleOIDCProvider`) and the Drive authorization
(`app/drive/oauth.py`): one validation for both flows.
"""

import hmac
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from app.auth.provider import IdentityError, IdentityProviderUnavailable, VerifiedIdentity
from app.core.clock import Clock
from app.core.config import Settings

DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"
SCOPE = "openid email profile"  # basic identity only: no Drive, no offline access (FR-4)
ISSUERS = ("https://accounts.google.com", "accounts.google.com")


class GoogleIdTokens:
    """Google's OpenID configuration and signing keys (each cached), and the validation of an ID
    token: RS256 signature against Google's JWKS, `iss`, `aud`, `azp` (if present), `exp` /
    `iat` (injected clock, with a margin of `oidc_clock_skew_seconds`), `sub`, and `nonce`
    (`hmac.compare_digest`). Shared by the sign-in and the Drive authorization (spec 006)."""

    def __init__(self, settings: Settings, http: httpx.AsyncClient, clock: Clock) -> None:
        self._settings = settings
        self._http = http
        self._clock = clock
        self._discovery: dict[str, Any] | None = None
        self._jwks: jwt.PyJWKSet | None = None

    async def _get_json(self, url: str) -> dict[str, Any]:
        response = await self._http.get(url)
        response.raise_for_status()
        document: dict[str, Any] = response.json()
        return document

    async def discovery_document(self) -> dict[str, Any]:
        """Google's OpenID configuration, fetched once and cached."""
        if self._discovery is None:
            self._discovery = await self._get_json(DISCOVERY_URL)
        return self._discovery

    async def _signing_key(self, kid: str) -> jwt.PyJWK:
        """Key `kid` of Google's JWKS. The JWKS is cached, and reloaded once when `kid` is unknown
        (Google rotates its keys)."""
        reloaded = False
        while True:
            if self._jwks is None or reloaded:
                discovery = await self.discovery_document()
                self._jwks = jwt.PyJWKSet.from_dict(await self._get_json(discovery["jwks_uri"]))
                fresh = True
            else:
                fresh = False
            for key in self._jwks.keys:
                if key.key_id == kid:
                    return key
            if fresh:
                raise IdentityError("invalid_id_token")
            reloaded = True

    async def validated_claims(
        self, id_token: str, *, client_id: str, nonce: str
    ) -> dict[str, Any]:
        """The claims of `id_token` once every check above passed; `IdentityError`
        (`invalid_id_token`) otherwise."""
        try:
            header = jwt.get_unverified_header(id_token)
            kid = header.get("kid")
            if not isinstance(kid, str):
                raise IdentityError("invalid_id_token")
            key = await self._signing_key(kid)
            claims = jwt.decode(
                id_token,
                key,
                algorithms=["RS256"],
                audience=client_id,
                issuer=ISSUERS,
                # `exp` / `iat` are checked below against the injected clock (plan T14): PyJWT
                # would compare them with the system time.
                options={
                    "require": ["exp", "iat", "sub", "aud", "iss"],
                    "verify_exp": False,
                    "verify_iat": False,
                    "verify_nbf": False,
                },
            )
        except (jwt.PyJWTError, httpx.HTTPError, ValueError, KeyError) as exc:
            raise IdentityError("invalid_id_token") from exc

        # Injected clock, with a small margin for the drift between Google's clock and ours.
        now = self._clock.now().timestamp()
        skew = self._settings.oidc_clock_skew_seconds
        exp, iat = claims["exp"], claims["iat"]
        if not (isinstance(exp, int) and isinstance(iat, int)):
            raise IdentityError("invalid_id_token")
        if not (iat <= now + skew and now < exp + skew):
            raise IdentityError("invalid_id_token")
        if not isinstance(claims["sub"], str) or not claims["sub"]:
            raise IdentityError("invalid_id_token")
        azp = claims.get("azp")
        if azp is not None and azp != client_id:
            raise IdentityError("invalid_id_token")
        token_nonce = claims.get("nonce")
        if not isinstance(token_nonce, str) or not hmac.compare_digest(
            token_nonce.encode(), nonce.encode()
        ):
            raise IdentityError("invalid_id_token")
        return claims


class GoogleOIDCProvider:
    """`IdentityProvider` for Google. The ID token is validated by `GoogleIdTokens`, then
    `email_verified is True` is required. The `hd` claim is ignored (FR-1)."""

    def __init__(self, settings: Settings, http: httpx.AsyncClient, clock: Clock) -> None:
        self._settings = settings
        self._http = http
        self._id_tokens = GoogleIdTokens(settings, http, clock)

    def _client_id(self) -> str:
        if not (
            self._settings.google_client_id
            and self._settings.google_client_secret
            and self._settings.google_client_secret.get_secret_value()
            and self._settings.oidc_redirect_uri
        ):
            raise IdentityProviderUnavailable(
                "Google sign-in is not configured: set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and "
                "OIDC_REDIRECT_URI in the repo-root .env (see .env.example)."
            )
        return self._settings.google_client_id

    async def _discovery_document(self) -> dict[str, Any]:
        return await self._id_tokens.discovery_document()

    async def authorization_url(self, *, state: str, nonce: str, code_challenge: str) -> str:
        client_id = self._client_id()
        try:
            endpoint = str((await self._discovery_document())["authorization_endpoint"])
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise IdentityProviderUnavailable("Google discovery document unavailable") from exc
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": self._settings.oidc_redirect_uri,
            "scope": SCOPE,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        return f"{endpoint}?{urlencode(params)}"

    async def exchange(self, *, code: str, code_verifier: str, nonce: str) -> VerifiedIdentity:
        try:
            client_id = self._client_id()
            discovery = await self._discovery_document()
            response = await self._http.post(
                str(discovery["token_endpoint"]),
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "code_verifier": code_verifier,
                    "redirect_uri": self._settings.oidc_redirect_uri,
                    "client_id": client_id,
                    "client_secret": self._client_secret(),
                },
            )
            response.raise_for_status()
            # Only the ID token is read; the access token is dropped here, never stored (FR-5).
            id_token = str(response.json()["id_token"])
        except (IdentityProviderUnavailable, httpx.HTTPError, ValueError, KeyError) as exc:
            raise IdentityError("provider_error") from exc

        claims = await self._id_tokens.validated_claims(id_token, client_id=client_id, nonce=nonce)
        if claims.get("email_verified") is not True:  # FR-2; the `hd` claim is ignored (FR-1)
            raise IdentityError("email_not_verified")
        email = claims.get("email")
        if not isinstance(email, str) or not email:
            raise IdentityError("invalid_id_token")
        name = claims.get("name")
        picture = claims.get("picture")
        return VerifiedIdentity(
            sub=str(claims["sub"]),
            email=email,
            email_verified=True,
            name=name if isinstance(name, str) and name else email,
            picture=picture if isinstance(picture, str) and picture else None,
        )

    def _client_secret(self) -> str:
        secret = self._settings.google_client_secret
        assert secret is not None  # checked by `_client_id`
        return secret.get_secret_value()
