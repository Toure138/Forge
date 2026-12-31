"""Reads the official registry, whole then what has changed (spec 054, FR-2; ADR-0043).

One address, written here. As for a tool server (spec 024): the name is resolved, every address
must be public, the connection goes to one of them, no redirection is followed, no cookie is kept.
Nothing of an organization is sent: a page number, a date.
"""

import asyncio
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from http.cookiejar import CookieJar
from typing import Final

import httpx

from app.registry.reading import Listed, RegistryError, read_page
from app.tool_servers.network import RejectCookies, Resolver, is_public, resolve_host

HOST: Final = "registry.modelcontextprotocol.io"
SERVERS: Final = f"https://{HOST}/v0.1/servers"
PAGE_SIZE: Final = 100
# 1,135 pages on 2026-12-31, read in three minutes.
MAX_PAGES: Final = 5000
MAX_PAGE_BYTES: Final = 4 * 1024 * 1024
TIMEOUT: Final = httpx.Timeout(30.0, connect=10.0)
# The registry gives no guarantee, and asks for a retry with a pause.
PAUSES: Final = (2.0, 10.0)

TransportFactory = Callable[[], httpx.AsyncBaseTransport]


def real_transport() -> httpx.AsyncBaseTransport:
    return httpx.AsyncHTTPTransport(verify=ssl.create_default_context(), trust_env=False, retries=0)


@dataclass(frozen=True)
class Changes:
    """By name, the last word of the registry; None: withdrawn, or Forge cannot join it."""

    servers: dict[str, Listed | None]


class Registry:
    def __init__(
        self,
        *,
        resolver: Resolver = resolve_host,
        transport: TransportFactory = real_transport,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        max_pages: int = MAX_PAGES,
    ) -> None:
        self._resolver = resolver
        self._transport = transport
        self._sleep = sleep
        self._max_pages = max_pages

    async def changes(self, since: datetime | None) -> Changes:
        """Every page, or nothing: `RegistryError`."""
        address = await self._resolved()
        params = {"limit": str(PAGE_SIZE), "version": "latest"}
        if since is not None:
            params["updated_since"] = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        servers: dict[str, Listed | None] = {}
        async with httpx.AsyncClient(
            transport=self._transport(),
            follow_redirects=False,
            trust_env=False,
            cookies=CookieJar(policy=RejectCookies()),
            timeout=TIMEOUT,
        ) as client:
            seen: set[str] = set()
            for _ in range(self._max_pages):
                page = read_page(await self._page(client, address, params))
                servers |= page.servers
                if page.next_cursor is None:
                    return Changes(servers)
                if page.next_cursor in seen:
                    raise RegistryError("unreadable")
                seen.add(page.next_cursor)
                params["cursor"] = page.next_cursor
        raise RegistryError("too_large")

    async def _resolved(self) -> str:
        try:
            found = await self._resolver(HOST)
        except (OSError, ValueError):
            raise RegistryError("unreachable") from None
        if not found or not all(is_public(one) for one in found):
            raise RegistryError("unreachable")
        return found[0]

    async def _page(self, client: httpx.AsyncClient, address: str, params: dict[str, str]) -> bytes:
        for pause in (*PAUSES, None):
            try:
                return await self._once(client, address, params)
            except RegistryError as error:
                if error.problem != "unreachable" or pause is None:
                    raise
                await self._sleep(pause)
        raise AssertionError("the last attempt returns or raises")

    async def _once(self, client: httpx.AsyncClient, address: str, params: dict[str, str]) -> bytes:
        request = httpx.Request(  # not `client.build_request`: it adds headers of its own
            "GET",
            httpx.URL(SERVERS, params=params).copy_with(host=address),
            headers={"Host": HOST, "User-Agent": "Forge", "Accept-Encoding": "gzip"},
            extensions={"sni_hostname": HOST, "timeout": TIMEOUT.as_dict()},
        )
        content = bytearray()
        try:
            response = await client.send(request, stream=True)
            try:
                if response.status_code != 200:
                    raise RegistryError("unreachable")
                async for chunk in response.aiter_bytes():
                    content += chunk
                    if len(content) > MAX_PAGE_BYTES:
                        raise RegistryError("too_large")
            finally:
                await response.aclose()
        except (httpx.HTTPError, OSError):
            raise RegistryError("unreachable") from None
        return bytes(content)
