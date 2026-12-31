"""The only module that speaks OAuth to the publishers of MCP servers (spec 056, ADR-0044).

Every address given by a server or a publisher is checked like that of a server: HTTPS, a host
among those that are permitted, public IP addresses, one of them pinned, no redirection. Answers
are bounded. An error is one word of a closed list: never an address, a code, a token or a secret.
"""

import asyncio
import base64
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final, Literal
from urllib.parse import quote, urlencode, urlsplit

import httpx
from pydantic import SecretStr

from app.auth.provider import code_challenge_s256
from app.core.errors import ApiError
from app.tool_servers.client import PROTOCOL_VERSION
from app.tool_servers.network import Resolver, ToolServerError, check_url, open_pinned_client

# `app_needed`: the publisher does not let Forge declare itself.
LoginProblem = Literal["unsupported", "host", "app_needed", "refused", "unreachable"]
AuthMethod = Literal["none", "client_secret_post", "client_secret_basic"]

MAX_BYTES: Final = 256 * 1024
TIMEOUT: Final = 15.0
MAX_SCOPES: Final = 100
NAME: Final = "Forge"
_SCOPE = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]{1,200}")
_VISIBLE = re.compile(r"[\x21-\x7e]{1,16384}")
_PRINTED = re.compile(r"[\x20-\x7e]{1,2048}")


class LoginError(Exception):
    def __init__(self, problem: LoginProblem) -> None:
        super().__init__(problem)
        self.problem = problem


@dataclass(frozen=True)
class Terms:
    """What a publisher says of its connection, read once."""

    issuer: str
    resource: str
    authorization_url: str
    token_url: str
    revocation_url: str | None
    registration_url: str | None
    scopes: tuple[str, ...]
    auth_methods: tuple[str, ...]
    says_issuer: bool


@dataclass(frozen=True)
class ClientApp:
    """Forge, as the publisher knows it."""

    client_id: str
    secret: SecretStr | None
    auth_method: AuthMethod


@dataclass(frozen=True)
class Tokens:
    access: SecretStr
    refresh: SecretStr | None
    expires_at: datetime | None  # None: the publisher does not say


@dataclass(frozen=True)
class _Answer:
    status: int
    headers: httpx.Headers = field(repr=False)
    content: dict[str, Any] | None = field(repr=False)  # None: not a JSON object


def app_of(terms: Terms, client_id: str, secret: SecretStr | None) -> ClientApp:
    """An application that an administrator declared at the publisher."""
    if secret is None:
        return ClientApp(client_id, None, "none")
    method: AuthMethod = "client_secret_basic"  # what RFC 8414 says of a publisher that is silent
    if "client_secret_post" in terms.auth_methods:
        method = "client_secret_post"
    return ClientApp(client_id, secret, method)


def consent_url(
    terms: Terms, client: ClientApp, *, redirect_uri: str, state: str, code_verifier: str
) -> str:
    asked = {
        "response_type": "code",
        "client_id": client.client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": code_challenge_s256(code_verifier),
        "code_challenge_method": "S256",
        "resource": terms.resource,
    }
    if terms.scopes:
        asked["scope"] = " ".join(terms.scopes)
    joint = "&" if urlsplit(terms.authorization_url).query else "?"
    return f"{terms.authorization_url}{joint}{urlencode(asked)}"


class LoginClient:
    def __init__(
        self,
        resolver: Resolver,
        transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
    ) -> None:
        self._resolver = resolver
        self._transport_factory = transport_factory

    # --- once, when an administrator adds the server ---

    async def discover(
        self, server_url: str, hosts: Sequence[str], scopes: Sequence[str] = ()
    ) -> Terms:
        """`scopes`: those of Forge for a known server, in the place of what the server asks."""
        server = urlsplit(server_url)
        origin = f"https://{server.hostname}"
        challenge = await self._challenge(server_url, hosts)
        described = await self._resource(server_url, origin, challenge.get("resource_metadata"))
        issuer, resource = origin, server_url
        offered: tuple[str, ...] = ()
        if described is not None:
            issuers = described.get("authorization_servers")
            if not isinstance(issuers, list) or not issuers or not isinstance(issuers[0], str):
                raise LoginError("unsupported")
            issuer, resource = issuers[0], str(described.get("resource") or server_url)
            offered = _scopes(described.get("scopes_supported"))
        named = urlsplit(resource)
        if (named.scheme, named.hostname, named.fragment) != ("https", server.hostname, ""):
            raise LoginError("unsupported")
        said = await self._publisher(issuer, hosts)
        methods = said.get("code_challenge_methods_supported")
        if not isinstance(methods, list) or "S256" not in methods:
            raise LoginError("unsupported")
        chosen = tuple(scopes) or _scopes(challenge.get("scope", "").split()) or offered
        # Without it, some publishers give nothing to renew the connection with.
        if chosen and "offline_access" in _scopes(said.get("scopes_supported")):
            chosen = tuple(dict.fromkeys((*chosen, "offline_access")))
        given = said.get("token_endpoint_auth_methods_supported")
        return Terms(
            issuer=issuer,
            resource=resource,
            authorization_url=self._address(said.get("authorization_endpoint"), hosts),
            token_url=self._address(said.get("token_endpoint"), hosts),
            revocation_url=self._optional(said.get("revocation_endpoint"), hosts),
            registration_url=self._optional(said.get("registration_endpoint"), hosts),
            scopes=chosen,
            auth_methods=tuple(str(one) for one in given) if isinstance(given, list) else (),
            says_issuer=said.get("authorization_response_iss_parameter_supported") is True,
        )

    async def _challenge(self, server_url: str, hosts: Sequence[str]) -> dict[str, str]:
        """What the server says to who comes without a token."""
        hello = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": NAME, "version": "1"},
            },
        }
        answer = await self._ask(
            "POST",
            server_url,
            hosts,
            json_body=hello,
            accept="application/json, text/event-stream",
        )
        if answer.status == 404 or answer.status >= 500:
            raise LoginError("unreachable")
        said = answer.headers.get("WWW-Authenticate", "")[:8192]
        return {
            name.lower(): quoted or bare
            for name, quoted, bare in re.findall(r'([A-Za-z_]+)=(?:"([^"]*)"|([^\s,"]+))', said)
        }

    async def _resource(
        self, server_url: str, origin: str, announced: str | None
    ) -> dict[str, Any] | None:
        """RFC 9728, at the server's own host only; None: an older server, its own publisher."""
        path, host = urlsplit(server_url).path.rstrip("/"), str(urlsplit(server_url).hostname)
        well_known = f"{origin}/.well-known/oauth-protected-resource"
        for url in dict.fromkeys(
            one for one in (announced, well_known + path, well_known) if one is not None
        ):
            answer = await self._ask("GET", url, [host])
            if answer.status == 200 and answer.content is not None:
                return answer.content
        return None

    async def _publisher(self, issuer: str, hosts: Sequence[str]) -> dict[str, Any]:
        """RFC 8414, then OpenID Connect; the document must be that of `issuer`."""
        parts = urlsplit(issuer)
        origin, path = f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")
        for url in dict.fromkeys(
            (
                f"{origin}/.well-known/oauth-authorization-server{path}",
                f"{origin}/.well-known/openid-configuration{path}",
                f"{origin}{path}/.well-known/openid-configuration",
            )
        ):
            answer = await self._ask("GET", url, hosts)
            if answer.status == 200 and answer.content is not None:
                if str(answer.content.get("issuer")).rstrip("/") != issuer.rstrip("/"):
                    raise LoginError("unsupported")
                return answer.content
        raise LoginError("unsupported")

    async def register(self, terms: Terms, hosts: Sequence[str], redirect_uri: str) -> ClientApp:
        """RFC 7591: Forge declares itself, when the publisher lets it."""
        if terms.registration_url is None:
            raise LoginError("app_needed")
        ranked: tuple[AuthMethod, ...] = ("none", "client_secret_post", "client_secret_basic")
        wanted = next((one for one in ranked if one in terms.auth_methods), "client_secret_basic")
        body: dict[str, Any] = {
            "client_name": NAME,
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": wanted,
        }
        if terms.scopes:
            body["scope"] = " ".join(terms.scopes)
        answer = await self._ask("POST", terms.registration_url, hosts, json_body=body)
        if answer.status >= 500 or answer.status == 429:
            raise LoginError("unreachable")
        given = answer.content if answer.status in (200, 201) else None
        if given is None:
            raise LoginError("app_needed")
        client_id, secret = given.get("client_id"), given.get("client_secret")
        method = given.get("token_endpoint_auth_method") or wanted
        if not isinstance(client_id, str) or not _PRINTED.fullmatch(client_id):
            raise LoginError("app_needed")
        if method == "none":
            return ClientApp(client_id, None, "none")
        if method not in ranked or not isinstance(secret, str) or not _VISIBLE.fullmatch(secret):
            raise LoginError("app_needed")
        return ClientApp(client_id, SecretStr(secret), method)

    # --- for a person ---

    async def exchange(
        self,
        terms: Terms,
        client: ClientApp,
        hosts: Sequence[str],
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
        now: datetime,
    ) -> Tokens:
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": code_verifier,
            "redirect_uri": redirect_uri,
        }
        return await self._tokens(terms, client, hosts, form, now)

    async def refresh(
        self,
        terms: Terms,
        client: ClientApp,
        hosts: Sequence[str],
        refresh_token: SecretStr,
        now: datetime,
    ) -> Tokens:
        """A publisher that gives no new refresh token leaves the old one valid."""
        form = {"grant_type": "refresh_token", "refresh_token": refresh_token.get_secret_value()}
        renewed = await self._tokens(terms, client, hosts, form, now)
        if renewed.refresh is not None:
            return renewed
        return Tokens(renewed.access, refresh_token, renewed.expires_at)

    async def revoke(
        self, terms: Terms, client: ClientApp, hosts: Sequence[str], tokens: Tokens
    ) -> bool:
        """False: the publisher did not take it back."""
        if terms.revocation_url is None:
            return False
        token = tokens.refresh or tokens.access
        form = {
            "token": token.get_secret_value(),
            "token_type_hint": "refresh_token" if tokens.refresh else "access_token",
        }
        try:
            answer = await self._ask(
                "POST", terms.revocation_url, hosts, **_authenticated(client, form)
            )
        except LoginError:
            return False
        return answer.status == 200

    async def _tokens(
        self,
        terms: Terms,
        client: ClientApp,
        hosts: Sequence[str],
        form: Mapping[str, str],
        now: datetime,
    ) -> Tokens:
        answer = await self._ask(
            "POST",
            terms.token_url,
            hosts,
            **_authenticated(client, {**form, "resource": terms.resource}),
        )
        if answer.status >= 500 or answer.status in (408, 429):
            raise LoginError("unreachable")
        given = answer.content if answer.status == 200 else None
        access = _token(given, "access_token")
        if given is None or access is None:
            raise LoginError("refused")
        return Tokens(access, _token(given, "refresh_token"), _end(given.get("expires_in"), now))

    # --- the network ---

    def _address(self, url: Any, hosts: Sequence[str]) -> str:
        if not isinstance(url, str):
            raise LoginError("unsupported")
        try:
            return str(check_url(url, hosts))
        except ApiError as error:
            raise LoginError(
                "host" if error.code == "tool_server_host_not_allowed" else "unsupported"
            ) from None

    def _optional(self, url: Any, hosts: Sequence[str]) -> str | None:
        return None if url is None else self._address(url, hosts)

    async def _ask(
        self,
        method: Literal["GET", "POST"],
        url: str,
        hosts: Sequence[str],
        *,
        json_body: Mapping[str, Any] | None = None,
        form: Mapping[str, str] | None = None,
        authorization: str | None = None,
        accept: str = "application/json",
    ) -> _Answer:
        checked = self._address(url, hosts)
        headers = {"Accept": accept, "User-Agent": NAME}
        if authorization is not None:
            headers["Authorization"] = authorization
        try:
            async with (
                asyncio.timeout(TIMEOUT),
                open_pinned_client(
                    checked,
                    hosts,
                    method=method,
                    resolver=self._resolver,
                    inner=self._transport_factory() if self._transport_factory else None,
                ) as client,
            ):
                request = httpx.Request(method, checked, headers=headers, json=json_body, data=form)
                response = await client.send(request, stream=True)
                try:
                    return _Answer(
                        response.status_code, response.headers, await _object_of(response)
                    )
                finally:
                    await response.aclose()
        except (TimeoutError, ToolServerError, httpx.HTTPError, OSError):
            raise LoginError("unreachable") from None


async def _object_of(response: httpx.Response) -> dict[str, Any] | None:
    media_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json" and not media_type.endswith("+json"):
        return None
    content = bytearray()
    async for chunk in response.aiter_bytes():
        content += chunk
        if len(content) > MAX_BYTES:
            raise LoginError("unsupported")
    try:
        found = json.loads(content)
    except (ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) else None


def _authenticated(client: ClientApp, form: Mapping[str, str]) -> dict[str, Any]:
    if client.auth_method == "client_secret_basic" and client.secret is not None:
        pair = f"{quote(client.client_id, safe='')}:{quote(client.secret.get_secret_value(), '')}"
        encoded = base64.b64encode(pair.encode("ascii")).decode("ascii")
        return {"form": dict(form), "authorization": f"Basic {encoded}"}
    named = {**form, "client_id": client.client_id}
    if client.secret is not None:
        named["client_secret"] = client.secret.get_secret_value()
    return {"form": named}


def _scopes(given: Any) -> tuple[str, ...]:
    if not isinstance(given, list):
        return ()
    kept = [one for one in given if isinstance(one, str) and _SCOPE.fullmatch(one)]
    return tuple(dict.fromkeys(kept))[:MAX_SCOPES]


def _token(given: Mapping[str, Any] | None, name: str) -> SecretStr | None:
    value = None if given is None else given.get(name)
    if not isinstance(value, str) or not _VISIBLE.fullmatch(value):
        return None
    return SecretStr(value)


def _end(seconds: Any, now: datetime) -> datetime | None:
    try:
        lasting = int(seconds)
    except (TypeError, ValueError, OverflowError):
        return None
    return now + timedelta(seconds=min(max(lasting, 0), 10 * 365 * 86_400))
