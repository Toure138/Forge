"""The web during one run (spec 037, plan P1; FR-2, FR-8, FR-9, FR-14; ADR-0029).

The only caller of the engine and of the fetcher. Before each of them, whatever its caller believes:

- the setting of the organization, the permission of the person and the lists of sites, now;
- an address is one that the engine gave during this very run, or that the person wrote in their
  request, character for character. Any other is refused before the network hears of it;
- ten searches and fifteen pages at most; a search is paid before it leaves.

The pages live here, in memory, and nowhere else. Neither a search nor a page is asked for twice.
"""

import asyncio
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from app.web.addresses import site_of
from app.web.engine import MAX_WORDS, SEARCH_MICROS, Engine, EngineRefused, Link
from app.web.errors import WebError
from app.web.fetch import FetchedPage, Fetcher
from app.web.page import PageText

MAX_SEARCHES: Final = 10
MAX_PAGES: Final = 15


@dataclass(frozen=True)
class WebRules:
    """What the organization allows, now. `sites`: refused, or with `only_listed` the only ones. A
    site stands for its sub-domains."""

    allowed: bool
    only_listed: bool = False
    sites: frozenset[str] = frozenset()

    def accepts(self, address: str) -> bool:
        labels = site_of(address).split(".")
        listed = any(".".join(labels[at:]) in self.sites for at in range(len(labels)))
        return self.allowed and listed == self.only_listed


class Pays(Protocol):
    """What pays for a search: `LimitReached` when it cannot."""

    async def __call__(self, micros: int, work: Callable[[], Awaitable[bool]]) -> None: ...


@dataclass(frozen=True)
class WebPage:
    """A page that was read. `id`: made from its address, so that the same page is one source."""

    id: UUID
    address: str
    site: str
    title: str
    read_at: datetime
    text: PageText = field(repr=False)


@dataclass
class Sent:
    """What left Forge: the words, the sites of the pages, and what was not sent."""

    searches: list[str] = field(default_factory=list)
    sites: list[str] = field(default_factory=list)
    pages: int = 0
    asked: int = 0  # agreements asked for
    refused: int = 0  # by the person, by their silence or by a confidential source


class WebSession:
    """`engine` None: no search, only the addresses of the person. `rules`: read again each time.
    `pay`: makes the search once its price is set aside."""

    def __init__(
        self,
        *,
        engine: Engine | None,
        fetcher: Fetcher,
        rules: Callable[[], Awaitable[WebRules]],
        pay: Pays,
        now: Callable[[], datetime],
        written: Collection[str] = (),
    ) -> None:
        self._engine, self._fetcher = engine, fetcher
        self._rules, self._pay, self._now = rules, pay, now
        self._known = set(written)
        self._links: dict[str, tuple[Link, ...] | WebError] = {}
        self._opened: dict[str, WebPage | WebError] = {}
        self._one_search = asyncio.Lock()
        self._opening: dict[str, asyncio.Lock] = {}
        self.pages: dict[UUID, WebPage] = {}
        self.sent = Sent()

    def searched(self, words: str) -> bool:
        """Whether these exact words already left."""
        return words in self._links

    def opened(self, address: str) -> bool:
        """Whether this page was already asked for."""
        return address in self._opened

    async def search(self, words: str) -> tuple[Link, ...]:
        """What the engine finds for these exact words, without the sites that are refused. They
        leave once in the whole run, even if that failed."""
        if not words.strip() or len(words) > MAX_WORDS:
            raise ValueError("these are not the words of a search")
        async with self._one_search:
            rules = await self._open_now()
            if words not in self._links:
                if len(self.sent.searches) >= MAX_SEARCHES:
                    raise WebError("too_many")
                try:
                    self._links[words] = await self._searched(words)
                except WebError as error:
                    self._links[words] = error
            links = self._links[words]
        if isinstance(links, WebError):
            raise WebError(links.kind)
        return tuple(link for link in links if rules.accepts(link.address))

    async def _searched(self, words: str) -> tuple[Link, ...]:
        engine = self._engine
        if engine is None:
            raise WebError("not_available")
        found: Sequence[Link] = ()
        refused: EngineRefused | None = None

        async def work() -> bool:
            """Whether it is to be paid: in doubt, it is."""
            nonlocal found, refused
            self.sent.searches.append(words)
            try:
                found = await engine.search(words)
            except EngineRefused as error:
                refused = error
                return False
            return True

        await self._pay(SEARCH_MICROS, work)
        if refused is not None:
            raise refused
        self._known.update(link.address for link in found)
        return tuple(found)

    async def open(self, address: str) -> WebPage:
        """One page, asked for once in the whole run: a page that could not be read is not asked for
        again."""
        if address not in self._known:
            raise WebError("unknown_address")
        async with self._opening.setdefault(address, asyncio.Lock()):
            rules = await self._open_now()
            if not rules.accepts(address):
                raise WebError("site_refused")
            if address not in self._opened:
                if self.sent.pages >= MAX_PAGES:
                    raise WebError("too_many")
                self._opened[address] = await self._read(address)
            found = self._opened[address]
        if isinstance(found, WebError):
            raise WebError(found.kind)
        return found

    async def _read(self, address: str) -> WebPage | WebError:
        self.sent.pages += 1
        site = site_of(address)
        if site not in self.sent.sites:
            self.sent.sites.append(site)
        try:
            fetched: FetchedPage = await self._fetcher.page(address)
        except WebError as error:
            return error
        page = WebPage(
            id=uuid5(NAMESPACE_URL, fetched.address),
            address=fetched.address,
            site=site_of(fetched.address),
            title=fetched.text.title or site,
            read_at=self._now(),
            text=fetched.text,
        )
        self.pages.setdefault(page.id, page)
        return self.pages[page.id]

    async def _open_now(self) -> WebRules:
        rules = await self._rules()
        if not rules.allowed:
            raise WebError("closed")
        return rules
