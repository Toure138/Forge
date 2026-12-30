"""The search engine (spec 037, FR-1, FR-16): the exact words out, addresses in.

Brave Search, by POST so that the words are in no address, with the key of the operator. Of what it
answers, only what leads to a page is read: address, title, site, date. Its extracts are left aside:
its terms do not let them be kept, and a source must have been read by Forge.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Final, Protocol

import httpx
from pydantic import SecretStr

from app.core.errors import ApiError
from app.tool_servers.network import (
    Resolver,
    ToolServerError,
    open_pinned_client,
    resolve_host,
)
from app.web.addresses import clean, site_of
from app.web.errors import WebError
from app.web.page import MAX_TITLE, visible

MAX_WORDS: Final = 300
MAX_LINKS: Final = 10
SEARCH_MICROS: Final = 5_000  # 5 $ for 1,000 searches (page of prices read on 2026-12-30)
ENGINE_SECONDS: Final = 10.0
MAX_BYTES: Final = 1_000_000
BRAVE_HOST: Final = "api.search.brave.com"
BRAVE_URL: Final = f"https://{BRAVE_HOST}/res/v1/web/search"


@dataclass(frozen=True)
class Link:
    """A page that the engine found. `date`: as the engine writes it, if it knows it."""

    address: str
    title: str
    site: str
    date: str | None = None


class Engine(Protocol):
    async def search(self, words: str) -> Sequence[Link]:
        """`MAX_LINKS` at most, the best first. `EngineRefused`: nothing to pay."""


class EngineRefused(WebError):
    """The engine told that it did not search: the search is not paid."""


class BraveEngine:
    def __init__(
        self,
        key: SecretStr,
        *,
        resolver: Resolver = resolve_host,
        transport: Callable[[], httpx.AsyncBaseTransport] | None = None,
    ) -> None:
        self._key, self._resolver, self._transport = key, resolver, transport

    async def search(self, words: str) -> Sequence[Link]:
        body = {
            "q": words,
            "count": MAX_LINKS,
            "text_decorations": False,
            "extra_snippets": False,
            "result_filter": "web",
        }
        inner = None if self._transport is None else self._transport()
        try:
            async with (
                open_pinned_client(
                    BRAVE_URL, [BRAVE_HOST], resolver=self._resolver, inner=inner
                ) as client,
                client.stream(
                    "POST",
                    BRAVE_URL,
                    json=body,
                    headers={
                        "Accept": "application/json",
                        "X-Subscription-Token": self._key.get_secret_value(),
                    },
                    timeout=ENGINE_SECONDS,
                ) as response,
            ):
                if response.status_code != 200:
                    raise EngineRefused("unreachable")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data += chunk
                    if len(data) > MAX_BYTES:
                        raise WebError("too_large")
        except ToolServerError as error:
            raise WebError("timeout" if error.kind == "timeout" else "unreachable") from None
        except (httpx.HTTPError, OSError, ApiError):
            raise WebError("unreachable") from None
        return _links(bytes(data))


def _links(data: bytes) -> list[Link]:
    try:
        answer = json.loads(data)
        found = answer.get("web", {}).get("results", [])
    except (ValueError, RecursionError, AttributeError):
        raise WebError("unreadable") from None
    links: dict[str, Link] = {}
    for one in found if isinstance(found, list) else []:
        link = _link(one)
        if link is not None:
            links.setdefault(link.address, link)
    return list(links.values())[:MAX_LINKS]


def _link(one: Any) -> Link | None:
    if not isinstance(one, dict) or not isinstance(one.get("url"), str):
        return None
    address = clean(one["url"])
    if address is None:
        return None
    title, date = one.get("title"), one.get("page_age")
    return Link(
        address=address,
        title=visible(title)[:MAX_TITLE] if isinstance(title, str) else "",
        site=site_of(address),
        date=visible(date)[:10] or None if isinstance(date, str) else None,
    )
