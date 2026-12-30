"""The search engine: the exact words, no more, and a key that is told nowhere (spec 037, FR-1,
FR-16; AC-11)."""

import json
import logging

import httpx
import pytest
from pydantic import SecretStr

from app.web.engine import BRAVE_HOST, MAX_LINKS, BraveEngine, EngineRefused
from app.web.errors import WebError
from tests.web.sites import PUBLIC

KEY = "cle-temoin-du-moteur"
WORDS = "pénalités de retard 2026"


async def _public(host: str) -> list[str]:
    assert host == BRAVE_HOST
    return [PUBLIC]


def _engine(answer: httpx.Response | Exception, asked: list[httpx.Request]) -> BraveEngine:
    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return BraveEngine(
        SecretStr(KEY), resolver=_public, transport=lambda: httpx.MockTransport(handle)
    )


async def test_the_words_leave_as_they_are_and_only_links_come_back() -> None:
    results = [
        {
            "url": "https://regles.example.com/a#b",
            "title": "Les\u202e pénalités",
            "description": "EXTRAIT",
            "page_age": "2026-05-04T00:00:00",
        },
        {"url": "https://regles.example.com/a", "title": "Le même"},
        {"url": "http://sans-https.example.com/", "title": "Non"},
        {"url": "https://10.0.0.1/", "title": "Non"},
        {"title": "sans adresse"},
        "autre chose",
        *({"url": f"https://s{n}.example.com/", "title": 3} for n in range(20)),
    ]
    asked: list[httpx.Request] = []
    engine = _engine(httpx.Response(200, json={"web": {"results": results}}), asked)
    links = await engine.search(WORDS)
    assert len(links) == MAX_LINKS
    first = links[0]
    assert (first.address, first.title, first.site, first.date) == (
        "https://regles.example.com/a",
        "Les pénalités",
        "regles.example.com",
        "2026-05-04",
    )
    assert "EXTRAIT" not in repr(links)
    (request,) = asked
    assert request.method == "POST" and json.loads(request.content)["q"] == WORDS
    assert request.url.query == b"" and request.headers["x-subscription-token"] == KEY


@pytest.mark.parametrize(
    ("answer", "refused"),
    [
        (httpx.Response(401, text=KEY), True),
        (httpx.Response(429), True),
        (httpx.Response(500), True),
        (httpx.Response(200, content=b"<html>"), False),
        (httpx.Response(200, content=b"[]"), False),
        (httpx.ConnectError(KEY), False),
        (httpx.ReadTimeout(KEY), False),
    ],
)
async def test_a_failure_tells_neither_the_key_nor_the_words(
    answer: httpx.Response | Exception, refused: bool, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    engine = _engine(answer, [])
    with pytest.raises(WebError) as error:
        await engine.search(WORDS)
    assert isinstance(error.value, EngineRefused) is refused
    told = f"{error.value} {error.value.__cause__} {engine!r} {vars(engine)}" + "".join(
        record.getMessage() for record in caplog.records if record.name.startswith("forge")
    )
    assert KEY not in told and WORDS not in told


async def test_nothing_found() -> None:
    assert list(await _engine(httpx.Response(200, json={"type": "search"}), []).search("x")) == []
