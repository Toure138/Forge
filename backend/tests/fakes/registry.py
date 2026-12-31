"""A made-up MCP registry over an injected HTTPX transport. Its pages have the shape of those of the
real one, read on 2026-12-31. `requests` says what was really asked."""

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

from app.registry.client import Registry
from tests.fakes.resolver import FakeResolver

META = "io.modelcontextprotocol.registry/official"


def entry(
    name: str = "com.example/tickets",
    url: str | None = "https://tools.example.com/mcp",
    *,
    version: str = "1.0.0",
    status: str = "active",
    updated: str = "2026-11-02T10:00:00Z",
    headers: list[dict[str, Any]] | None = None,
    transport: str = "streamable-http",
    **server: Any,
) -> dict[str, Any]:
    remotes = [] if url is None else [{"type": transport, "url": url, "headers": headers}]
    return {
        "server": {
            "name": name,
            "title": name.split("/")[-1].capitalize(),
            "description": "Search and open tickets.",
            "version": version,
            "remotes": remotes,
            "icons": [{"src": "https://tracker.example.com/icon.png"}],
        }
        | server,
        "_meta": {
            META: {
                "status": status,
                "publishedAt": "2026-11-01T10:00:00Z",
                "updatedAt": updated,
                "isLatest": True,
            }
        },
    }


@dataclass
class FakeRegistry:
    entries: list[dict[str, Any]] = field(default_factory=lambda: [entry()])
    page_size: int = 2
    # Answers given before the right one, or for ever: a status, or bytes of a wrong page.
    failures: list[int | bytes] = field(default_factory=list)
    broken_page: int | None = None
    requests: list[httpx.Request] = field(default_factory=list)
    pauses: list[float] = field(default_factory=list)

    def client(self, **options: Any) -> Registry:
        async def sleep(seconds: float) -> None:
            self.pauses.append(seconds)

        return Registry(
            resolver=options.pop("resolver", FakeResolver()),
            transport=lambda: httpx.MockTransport(self.handle),
            sleep=sleep,
            **options,
        )

    def asked(self) -> list[dict[str, str]]:
        return [dict(request.url.params) for request in self.requests]

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, bytes):
                return httpx.Response(200, content=failure)
            return httpx.Response(failure, headers={"Location": "https://elsewhere.example.com"})
        since = request.url.params.get("updated_since")
        entries = [
            one
            for one in self.entries
            if since is None
            or datetime.fromisoformat(one["_meta"][META]["updatedAt"])
            >= datetime.fromisoformat(since)
        ]
        start = int(request.url.params.get("cursor", "0"))
        if self.broken_page is not None and start == self.broken_page * self.page_size:
            return httpx.Response(200, content=b"not a page")
        shown = entries[start : start + self.page_size]
        metadata: dict[str, Any] = {"count": len(shown)}
        if start + self.page_size < len(entries):
            metadata["nextCursor"] = str(start + self.page_size)
        return httpx.Response(200, content=json.dumps({"servers": shown, "metadata": metadata}))
