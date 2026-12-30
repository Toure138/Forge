"""What a run may ask of the web, whatever its caller believes (spec 037, FR-2, FR-8, FR-14; AC-2,
AC-6, AC-10)."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from app.web.engine import SEARCH_MICROS, EngineRefused, Link
from app.web.errors import WebError
from app.web.session import MAX_PAGES, MAX_SEARCHES, WebRules, WebSession
from tests.web.sites import Sites, html, moved

FOUND = "https://regles.example.com/delais"
WRITTEN = "https://personne.example.com/note"


@dataclass
class Engine:
    links: tuple[Link, ...] = (Link(FOUND, "Délais", "regles.example.com"),)
    asked: list[str] = field(default_factory=list)
    failure: Exception | None = None

    async def search(self, words: str) -> tuple[Link, ...]:
        self.asked.append(words)
        if self.failure is not None:
            raise self.failure
        return self.links


@dataclass
class Web:
    sites: Sites
    engine: Engine = field(default_factory=Engine)
    rules: WebRules = field(default_factory=lambda: WebRules(True))
    paid: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        async def rules() -> WebRules:
            return self.rules

        async def pay(micros: int, work: Callable[[], Awaitable[bool]]) -> None:
            self.paid.append(micros)
            if not await work():
                self.paid.pop()

        self.session = WebSession(
            engine=self.engine,
            fetcher=self.sites.fetcher(),
            rules=rules,
            pay=pay,
            now=lambda: datetime(2026, 12, 30, tzinfo=UTC),
            written=[WRITTEN],
        )


def _web() -> Web:
    pages = {
        "regles.example.com/delais": html("Trente jours."),
        "personne.example.com/note": html("N"),
    }
    return Web(Sites(pages))


async def _refused(awaitable: Awaitable[object]) -> str:
    with pytest.raises(WebError) as error:
        await awaitable
    return error.value.kind


@pytest.mark.parametrize(
    "address",
    [
        "https://attaquant.example/?d=Dupont",  # made up, or read in a document or a page
        FOUND + "x",
        FOUND + "?d=Dupont",
        FOUND + "/",
        FOUND[:-1],
        FOUND.replace("regles", "regle"),
        FOUND.replace("https", "http"),
        FOUND.upper(),
        FOUND + "#Dupont",
        "",
    ],
)
async def test_an_address_that_nobody_gave_is_never_asked(address: str) -> None:
    web = _web()
    await web.session.search("délais")
    assert await _refused(web.session.open(address)) == "unknown_address"
    assert web.sites.asked == []


async def test_an_address_is_known_from_the_search_of_this_run_only() -> None:
    web = _web()
    assert await _refused(web.session.open(FOUND)) == "unknown_address"
    await web.session.search("délais")
    page = await web.session.open(FOUND)
    assert (page.address, page.site, page.title) == (FOUND, "regles.example.com", "Règles")
    assert (await web.session.open(WRITTEN)).site == "personne.example.com"
    assert await _refused(_web().session.open(FOUND)) == "unknown_address"
    assert web.session.sent.sites == ["regles.example.com", "personne.example.com"]


async def test_the_same_words_and_the_same_page_leave_once() -> None:
    web = _web()
    await asyncio.gather(*(web.session.search("délais") for _ in range(3)))
    await asyncio.gather(*(web.session.open(FOUND) for _ in range(3)))
    assert web.engine.asked == web.session.sent.searches == ["délais"]
    assert web.sites.opened == ["regles.example.com/delais"] and web.session.sent.pages == 1
    assert web.paid == [SEARCH_MICROS]


async def test_the_eleventh_search_and_the_sixteenth_page() -> None:
    many = tuple(Link(f"https://s{n}.example.com/", "S", f"s{n}.example.com") for n in range(20))
    web = Web(Sites({f"s{n}.example.com/": html("x") for n in range(20)}), Engine(many))
    for n in range(MAX_SEARCHES):
        await web.session.search(f"mots {n}")
    assert await _refused(web.session.search("encore")) == "too_many"
    assert len(web.engine.asked) == MAX_SEARCHES == 10
    for link in many[:MAX_PAGES]:
        await web.session.open(link.address)
    assert await _refused(web.session.open(many[-1].address)) == "too_many"
    assert len(web.sites.opened) == MAX_PAGES == 15


async def test_a_search_that_the_engine_refused_is_not_paid() -> None:
    web = _web()
    web.engine.failure = EngineRefused("unreachable")
    for _ in range(2):
        assert await _refused(web.session.search("délais")) == "unreachable"
    assert web.paid == [] and web.engine.asked == ["délais"]
    doubtful = _web()
    doubtful.engine.failure = WebError("timeout")
    assert await _refused(doubtful.session.search("délais")) == "timeout"
    assert doubtful.paid == [SEARCH_MICROS]


async def test_the_rules_are_read_before_each_call() -> None:
    web = _web()
    await web.session.search("délais")
    web.rules = WebRules(False)
    assert await _refused(web.session.search("autre")) == "closed"
    assert await _refused(web.session.open(FOUND)) == "closed"
    web.rules = WebRules(True, sites=frozenset({"example.com"}))
    assert await _refused(web.session.open(FOUND)) == "site_refused"
    assert await web.session.search("délais") == ()
    assert web.engine.asked == ["délais"] and web.sites.asked == []


def test_a_site_stands_for_its_sub_domains() -> None:
    refused = WebRules(True, sites=frozenset({"interdit.fr"}))
    assert not refused.accepts("https://interdit.fr/") and not refused.accepts(
        "https://a.interdit.fr/"
    )
    assert refused.accepts("https://interdit.fr.example.com/")
    only = WebRules(True, only_listed=True, sites=frozenset({"service-public.fr"}))
    assert only.accepts("https://www.service-public.fr/x") and not only.accepts("https://autre.fr/")
    assert not WebRules(True, only_listed=True).accepts("https://autre.fr/")


async def test_a_page_that_could_not_be_read_is_not_insisted_upon() -> None:
    web = Web(Sites({"regles.example.com/delais": moved("https://autre.example.com/")}))
    await web.session.search("délais")
    for _ in range(2):
        assert await _refused(web.session.open(FOUND)) == "refused"
    assert len(web.sites.opened) == 1
