"""A fake publisher (spec 056): an MCP server that wants the account of each person, and the
connection that gives it, over an injected HTTPX transport. No network."""

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from app.auth.provider import code_challenge_s256
from tests.fakes.mcp_server import HOST, FakeMcpServer

URL = f"https://{HOST}/mcp"
LOGIN_HOST = "login.example.com"
ISSUER = f"https://{LOGIN_HOST}"


@dataclass
class FakePublisher:
    mcp: FakeMcpServer = field(default_factory=FakeMcpServer)
    url: str = URL
    login_host: str = LOGIN_HOST
    registers: bool = True
    says_issuer: bool = True
    code_challenges: list[str] = field(default_factory=lambda: ["S256"])
    auth_methods: list[str] = field(default_factory=lambda: ["none", "client_secret_post"])
    scopes: list[str] = field(default_factory=lambda: ["read", "write"])
    gives_refresh: bool = True
    expires_in: int | None = 3600
    # Tools that a token sees; by default those of `mcp`.
    pages_of: dict[str, list[list[dict[str, Any]]]] = field(default_factory=dict)
    # What replaces a document or an answer, by path.
    answers: dict[str, httpx.Response] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    resource: dict[str, Any] = field(default_factory=dict)
    valid: set[str] = field(default_factory=set)
    refreshers: set[str] = field(default_factory=set)
    codes: dict[str, dict[str, str]] = field(default_factory=dict)
    seen: list[tuple[str, str]] = field(default_factory=list)
    forms: list[tuple[str, dict[str, str], str | None]] = field(default_factory=list)
    registered: list[dict[str, Any]] = field(default_factory=list)
    issued: int = 0

    @property
    def host(self) -> str:
        return urlsplit(self.url).netloc

    @property
    def path(self) -> str:
        return urlsplit(self.url).path

    @property
    def issuer(self) -> str:
        return f"https://{self.login_host}"

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def agree(self, url: str) -> dict[str, str]:
        """The person gives their agreement on the page `url`; what the browser brings back."""
        asked = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        code = f"code-{len(self.codes) + 1}"
        self.codes[code] = asked
        back = {"code": code, "state": asked["state"]}
        return back | ({"iss": self.issuer} if self.says_issuer else {})

    async def handle(self, request: httpx.Request) -> httpx.Response:
        host, path = request.headers["Host"], request.url.path
        self.seen.append((host, path))
        if path in self.answers:
            return self.answers[path]
        if host == self.host and path == self.path:
            return await self._tools(request)
        if host == self.host and path == f"/.well-known/oauth-protected-resource{self.path}":
            described = {
                "resource": self.url,
                "authorization_servers": [self.issuer],
                "scopes_supported": self.scopes,
            }
            return httpx.Response(200, json=described | self.resource)
        if host == self.login_host and path == "/.well-known/oauth-authorization-server":
            return httpx.Response(200, json=self._metadata() | self.metadata)
        if host == self.login_host and path == "/register":
            asked = json.loads(request.content)
            self.registered.append(asked)
            if not self.registers:
                return httpx.Response(403, json={"error": "access_denied"})
            return httpx.Response(201, json={"client_id": "registered-client", **asked})
        if host == self.login_host and path in ("/token", "/revoke"):
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            self.forms.append((path, form, request.headers.get("Authorization")))
            return self._token(form) if path == "/token" else self._revoke(form)
        return httpx.Response(404)

    def _metadata(self) -> dict[str, Any]:
        found = {
            "issuer": self.issuer,
            "authorization_endpoint": f"{self.issuer}/authorize",
            "token_endpoint": f"{self.issuer}/token",
            "revocation_endpoint": f"{self.issuer}/revoke",
            "code_challenge_methods_supported": self.code_challenges,
            "token_endpoint_auth_methods_supported": self.auth_methods,
            "authorization_response_iss_parameter_supported": self.says_issuer,
        }
        return found | (
            {"registration_endpoint": f"{self.issuer}/register"} if self.registers else {}
        )

    async def _tools(self, request: httpx.Request) -> httpx.Response:
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if token not in self.valid:
            announced = f"https://{self.host}/.well-known/oauth-protected-resource{self.path}"
            return httpx.Response(
                401, headers={"WWW-Authenticate": f'Bearer resource_metadata="{announced}"'}
            )
        usual = self.mcp.pages
        self.mcp.pages = self.pages_of.get(token, usual)
        try:
            return await self.mcp.handle(request)
        finally:
            self.mcp.pages = usual

    def _token(self, form: dict[str, str]) -> httpx.Response:
        refused = httpx.Response(400, json={"error": "invalid_grant"})
        if form["grant_type"] == "authorization_code":
            asked = self.codes.pop(form["code"], None)
            if (
                asked is None
                or asked["code_challenge"] != code_challenge_s256(form["code_verifier"])
                or asked["redirect_uri"] != form["redirect_uri"]
                or asked["resource"] != form["resource"]
            ):
                return refused
        elif form["refresh_token"] in self.refreshers:
            self.refreshers.remove(form["refresh_token"])  # it serves once
        else:
            return refused
        self.issued += 1
        access, refresh = f"access-{self.issued}", f"refresh-{self.issued}"
        self.valid.add(access)
        given: dict[str, Any] = {"access_token": access, "token_type": "Bearer"}
        if self.gives_refresh:
            self.refreshers.add(refresh)
            given["refresh_token"] = refresh
        if self.expires_in is not None:
            given["expires_in"] = self.expires_in
        return httpx.Response(200, json=given)

    def _revoke(self, form: dict[str, str]) -> httpx.Response:
        self.refreshers.discard(form["token"])
        self.valid.discard(form["token"])
        return httpx.Response(200)
