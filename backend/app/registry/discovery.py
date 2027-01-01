"""Asks Hugging Face for the tools that do what an administrator describes (spec 062; ADR-0047).

It follows the open standard « Agentic Resource Discovery ». One address, written here, joined as
the official registry is (`client`). Only the typed words are sent. Anyone may publish there:
nothing of an answer is trusted, and an entry that Forge cannot join is left out.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from http.cookiejar import CookieJar
from typing import Any, Final
from urllib.parse import urlsplit

import httpx

from app.core.errors import ApiError
from app.registry.client import TransportFactory, real_transport
from app.registry.reading import MAX_DESCRIPTION, MAX_TITLE, RegistryError, text
from app.tool_servers.network import RejectCookies, Resolver, check_url, is_public, resolve_host

HOST: Final = "huggingface-hf-discover.hf.space"
SEARCH: Final = f"https://{HOST}/search"
MCP: Final = "application/mcp-server-card+json"
MOST: Final = 20
MAX_BYTES: Final = 1024 * 1024
TIMEOUT: Final = httpx.Timeout(20.0, connect=10.0)
_SPACE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
_SPACES: Final = ".hf.space"
_SAID: Final = " MCP Server"  # ends every title, and tells nothing to a beginner


@dataclass(frozen=True)
class Found:
    """A running tool, at a fixed HTTPS address of Hugging Face. `name`: publisher and tool."""

    name: str
    title: str
    description: str
    url: str
    host: str


class Discovery:
    def __init__(
        self,
        *,
        resolver: Resolver = resolve_host,
        transport: TransportFactory | Callable[[], httpx.AsyncBaseTransport] = real_transport,
    ) -> None:
        self._resolver = resolver
        self._transport = transport

    async def search(self, words: str) -> list[Found]:
        """The tools found, the closest first; `RegistryError` without what was answered."""
        try:
            addresses = await self._resolver(HOST)
        except (OSError, ValueError):
            raise RegistryError("unreachable") from None
        if not addresses or not all(is_public(one) for one in addresses):
            raise RegistryError("unreachable")
        asked = {
            "query": {"text": words, "filter": {"type": [MCP]}},
            "federation": "none",
            "pageSize": MOST,
        }
        request = httpx.Request(  # not `client.build_request`: it adds headers of its own
            "POST",
            httpx.URL(SEARCH).copy_with(host=addresses[0]),
            headers={"Host": HOST, "User-Agent": "Forge", "Content-Type": "application/json"},
            content=json.dumps(asked).encode(),
            extensions={"sni_hostname": HOST, "timeout": TIMEOUT.as_dict()},
        )
        content = bytearray()
        try:
            async with httpx.AsyncClient(
                transport=self._transport(),
                follow_redirects=False,
                trust_env=False,
                cookies=CookieJar(policy=RejectCookies()),
                timeout=TIMEOUT,
            ) as client:
                response = await client.send(request, stream=True)
                try:
                    if response.status_code != 200:
                        raise RegistryError("unreachable")
                    async for chunk in response.aiter_bytes():
                        content += chunk
                        if len(content) > MAX_BYTES:
                            raise RegistryError("too_large")
                finally:
                    await response.aclose()
        except (httpx.HTTPError, OSError):
            raise RegistryError("unreachable") from None
        return read_found(bytes(content))


def read_found(content: bytes) -> list[Found]:
    try:
        results = json.loads(content)["results"]
    except (ValueError, KeyError, TypeError, RecursionError):
        raise RegistryError("unreadable") from None
    if not isinstance(results, list):
        raise RegistryError("unreadable")
    found = [one for one in map(_found, results[:MOST]) if one is not None]
    return list({one.url: one for one in reversed(found)}.values())[::-1]


def _found(entry: Any) -> Found | None:
    if not isinstance(entry, dict) or entry.get("type") != MCP:
        return None
    of = entry.get("metadata")
    if not isinstance(of, dict) or of.get("runtimeStage") != "RUNNING":
        return None
    name, url = of.get("spaceId"), of.get("mcpUrl")
    if not isinstance(name, str) or not isinstance(url, str) or not _SPACE.fullmatch(name):
        return None
    try:
        host = urlsplit(url).hostname or ""
        if not host.endswith(_SPACES) or "?" in url:
            return None
        address = str(check_url(url, [host]))
    except (ValueError, UnicodeError, ApiError):
        return None
    title, description = entry.get("displayName"), entry.get("description")
    return Found(
        name=name,
        title=(text(title, MAX_TITLE).removesuffix(_SAID) if isinstance(title, str) else "")
        or name,
        description=text(description, MAX_DESCRIPTION) if isinstance(description, str) else "",
        url=address,
        host=host,
    )
