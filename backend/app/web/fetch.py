"""One page of the web, read by Forge itself (spec 037, plan P1; FR-3, FR-4).

Like a tool server (spec 024): the name is resolved once, ALL its addresses must be public, then the
connection goes to one of them, whatever the DNS says next. Nothing tells who asks: no cookie, no
page of origin, no identity, only « Forge ». A redirection is followed in the same site alone, and
checked again from the start. `robots.txt` is asked once per site: absent, everything is allowed;
unreachable, nothing is. A site that refuses is not insisted upon.
"""

import asyncio
import ssl
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from http.cookiejar import CookieJar
from typing import Final
from urllib.robotparser import RobotFileParser

import anyio
import httpx

from app.tool_servers.network import RejectCookies, Resolver, is_public, resolve_host
from app.web.addresses import clean, site_of
from app.web.errors import WebError
from app.web.page import PageText, decoded, of_html, of_text

USER_AGENT: Final = "Forge"
MAX_BYTES: Final = 2_000_000
MAX_ROBOTS_BYTES: Final = 500_000
MAX_REDIRECTS: Final = 3
PAGE_SECONDS: Final = 15.0  # its redirections included
ROBOTS_SECONDS: Final = 5.0
_REDIRECTIONS: Final = frozenset({301, 302, 303, 307, 308})
_KINDS: Final = frozenset({"text/html", "application/xhtml+xml", "text/plain"})

TransportFactory = Callable[[], httpx.AsyncBaseTransport]


def _real_transport() -> httpx.AsyncBaseTransport:
    return httpx.AsyncHTTPTransport(verify=ssl.create_default_context(), trust_env=False, retries=0)


@dataclass(frozen=True)
class FetchedPage:
    """`address`: the one that answered, after its redirections."""

    address: str
    text: PageText


class Fetcher:
    """One per run: what `robots.txt` says is asked once per site."""

    def __init__(
        self, *, resolver: Resolver = resolve_host, transport: TransportFactory = _real_transport
    ) -> None:
        self._resolver, self._transport = resolver, transport
        self._robots: dict[str, RobotFileParser | None] = {}
        self._asking: dict[str, asyncio.Lock] = {}

    async def page(self, address: str) -> FetchedPage:
        """`WebError` for anything that is not a page of text that everyone may read."""
        current = clean(address)
        if current is None:
            raise WebError("unknown_address")
        site = site_of(current)
        try:
            async with asyncio.timeout(PAGE_SECONDS):
                for _ in range(MAX_REDIRECTS + 1):
                    await self._require_allowed(current)
                    status, headers, data = await self._get(current, MAX_BYTES)
                    if status not in _REDIRECTIONS:
                        return FetchedPage(current, await _text_of(status, headers, data))
                    current = _next(current, headers.get("location"))
                    if current is None or site_of(current) != site:
                        raise WebError("refused")
        except TimeoutError:
            raise WebError("timeout") from None
        raise WebError("refused")

    async def _require_allowed(self, address: str) -> None:
        url = httpx.URL(address)
        root = f"https://{url.raw_host.decode('ascii')}/"
        async with self._asking.setdefault(root, asyncio.Lock()):
            if root not in self._robots:
                self._robots[root] = await self._rules(f"{root}robots.txt")
        rules = self._robots[root]
        if rules is None or not rules.can_fetch(USER_AGENT, address):
            raise WebError("refused")

    async def _rules(self, address: str) -> RobotFileParser | None:
        """None: they cannot be read, so nothing is allowed (RFC 9309). A redirection of this file
        out of its host is « no file »."""
        rules, host = RobotFileParser(), httpx.URL(address).host
        try:
            async with asyncio.timeout(ROBOTS_SECONDS):
                for _ in range(MAX_REDIRECTS + 1):
                    status, headers, data = await self._get(address, MAX_ROBOTS_BYTES, cut=True)
                    following = _next(address, headers.get("location"))
                    if status not in _REDIRECTIONS:
                        break
                    if following is None or httpx.URL(following).host != host:
                        status = 404
                        break
                    address = following
        except TimeoutError:
            return None
        except WebError as error:
            if error.kind == "not_public":
                raise
            return None
        if status >= 500 or status == 429:
            return None
        rules.parse(decoded(data, "utf-8").splitlines() if status == 200 else [])
        return rules

    async def _get(
        self, address: str, most: int, *, cut: bool = False
    ) -> tuple[int, httpx.Headers, bytes]:
        async with self._open(httpx.URL(address)) as response:
            headers = response.headers
            if response.status_code != 200:
                return response.status_code, headers, b""
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data += chunk
                if len(data) > most:
                    if cut:
                        break
                    raise WebError("too_large")
            return 200, headers, bytes(data[:most])

    @asynccontextmanager
    async def _open(self, url: httpx.URL) -> AsyncIterator[httpx.Response]:
        host = url.raw_host.decode("ascii")
        pinned = url.copy_with(host=await self._public_address(host))
        async with httpx.AsyncClient(
            transport=self._transport(),
            follow_redirects=False,
            trust_env=False,
            cookies=CookieJar(policy=RejectCookies()),
            timeout=PAGE_SECONDS,
        ) as client:
            request = httpx.Request(  # not `client.build_request`: it adds headers of its own
                "GET",
                pinned,
                headers={
                    "Host": host,
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html, text/plain",
                    "Accept-Encoding": "identity",
                },
                extensions={"sni_hostname": host, "timeout": httpx.Timeout(PAGE_SECONDS).as_dict()},
            )
            try:
                response = await client.send(request, stream=True)
                try:
                    yield response
                finally:
                    await response.aclose()
            except httpx.TimeoutException:
                raise WebError("timeout") from None
            except (httpx.HTTPError, OSError):
                raise WebError("unreachable") from None

    async def _public_address(self, host: str) -> str:
        try:
            addresses: Sequence[str] = await self._resolver(host)
        except (OSError, ValueError):
            raise WebError("unreachable") from None
        if not addresses:
            raise WebError("unreachable")
        if not all(is_public(one) for one in addresses):
            raise WebError("not_public")
        return addresses[0]


def _next(address: str, location: str | None) -> str | None:
    if not location:
        return None
    try:
        return clean(str(httpx.URL(address).join(location)))
    except (httpx.InvalidURL, ValueError):
        return None


async def _text_of(status: int, headers: httpx.Headers, data: bytes) -> PageText:
    if status != 200:
        raise WebError("unreachable" if status >= 500 else "refused")
    kind, _, rest = headers.get("content-type", "").partition(";")
    kind = kind.strip().lower()
    if kind not in _KINDS or "attachment" in headers.get("content-disposition", "").lower():
        raise WebError("unreadable")
    charset = rest.partition("charset=")[2].partition(";")[0].strip(" \"'") or None
    try:
        # A page may take a while to read: never on the loop.
        if kind == "text/plain":
            text = await anyio.to_thread.run_sync(lambda: of_text(decoded(data, charset)))
        else:
            text = await anyio.to_thread.run_sync(of_html, data, charset)
    except ValueError:
        raise WebError("unreadable") from None
    if not text.passages:
        raise WebError("unreadable")
    return text
