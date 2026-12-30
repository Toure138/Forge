"""Sites that do not exist, for the tests of the web (spec 037): their DNS, their pages, and what
they were all asked. Nothing here opens a connection."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

import httpx

from app.web.engine import Link
from app.web.fetch import Fetcher

PUBLIC = "93.184.216.34"
HTML = {"content-type": "text/html; charset=utf-8"}

Answer = httpx.Response | Callable[[httpx.Request], httpx.Response]


def html(body: str, title: str = "Règles") -> httpx.Response:
    return httpx.Response(
        200,
        headers=HTML,
        content=f"<html><head><title>{title}</title></head><body>{body}</body></html>".encode(),
    )


def moved(to: str, status: int = 302) -> httpx.Response:
    return httpx.Response(status, headers={"location": to})


@dataclass
class Sites:
    """`pages`: by host and path (`regles.example.com/a?b=1`). Without a `robots.txt`: 404."""

    pages: Mapping[str, Answer]
    dns: Mapping[str, Sequence[str]] = field(default_factory=dict)
    asked: list[httpx.Request] = field(default_factory=list)

    async def resolve(self, host: str) -> Sequence[str]:
        return self.dns.get(host, [PUBLIC])

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        path = request.url.raw_path.decode("ascii")
        found = self.pages.get(f"{request.headers['host']}{path}")
        if found is None:
            return httpx.Response(404)
        given = found(request) if callable(found) else found
        # A response is read once: a new one each time.
        return httpx.Response(given.status_code, headers=given.headers, content=given.content)

    @property
    def opened(self) -> list[str]:
        """The pages asked for, `robots.txt` aside."""
        shown = [f"{r.headers['host']}{r.url.raw_path.decode('ascii')}" for r in self.asked]
        return [one for one in shown if not one.endswith("/robots.txt")]

    def fetcher(self) -> Fetcher:
        return Fetcher(resolver=self.resolve, transport=lambda: httpx.MockTransport(self.answer))


@dataclass
class FakeEngine:
    """`found`: the addresses for these exact words; `default`, for any others. `asked`: the words
    that left, as they were received."""

    found: Mapping[str, Sequence[str]] = field(default_factory=dict)
    default: Sequence[str] = ()
    asked: list[str] = field(default_factory=list)

    async def search(self, words: str) -> tuple[Link, ...]:
        self.asked.append(words)
        addresses = self.found.get(words, self.default)
        return tuple(Link(one, "Titre du moteur", httpx.URL(one).host) for one in addresses)
