"""Reading one page: only public addresses, only text, and nothing that tells who asks (spec 037,
FR-3, FR-4; AC-3)."""

import httpx
import pytest

from app.web.errors import WebError
from app.web.fetch import MAX_BYTES
from tests.services.test_tool_server_network import PRIVATE
from tests.web.sites import HTML, PUBLIC, Sites, html, moved

PAGE = "https://regles.example.com/delais?annee=2026"
KEY = "regles.example.com/delais?annee=2026"


async def _refused(sites: Sites, address: str = PAGE) -> str:
    with pytest.raises(WebError) as error:
        await sites.fetcher().page(address)
    assert "example" not in str(error.value)
    return error.value.kind


async def test_a_page_is_read_and_nothing_says_who_asks() -> None:
    sites = Sites({KEY: html("<p>Trente jours.</p>")})
    page = await sites.fetcher().page(PAGE)
    assert page.address == PAGE and page.text.title == "Règles"
    assert page.text.passages[0].text == "Trente jours."
    robots, asked = sites.asked
    assert robots.url.path == "/robots.txt"
    assert asked.method == "GET" and asked.url.host == PUBLIC
    assert asked.extensions["sni_hostname"] == "regles.example.com"
    assert {name.lower() for name in asked.headers} == {
        "host",
        "user-agent",
        "accept",
        "accept-encoding",
    }
    assert asked.headers["user-agent"] == "Forge"


@pytest.mark.parametrize("address", PRIVATE)
async def test_an_inner_address_is_never_reached(address: str) -> None:
    for addresses in ([address], [PUBLIC, address]):
        sites = Sites({KEY: html("x")}, dns={"regles.example.com": addresses})
        assert await _refused(sites) == "not_public"
        assert sites.asked == []


async def test_the_name_is_resolved_again_for_each_connection_and_then_pinned() -> None:
    """A name that changes between the check and the connection cannot matter: the connection goes
    to the address that was checked."""
    given = [[PUBLIC], ["127.0.0.1"]]
    sites = Sites({KEY: html("x")})

    async def resolve(host: str) -> list[str]:
        return given.pop(0)

    sites.resolve = resolve  # type: ignore[method-assign]
    assert await _refused(sites) == "not_public"
    assert [request.url.host for request in sites.asked] == [PUBLIC]  # robots.txt alone


@pytest.mark.parametrize(
    "address",
    [
        "http://regles.example.com/",
        "file:///etc/passwd",
        "https://127.0.0.1/",
        "https://regles.example.com:8443/",
    ],
)
async def test_other_addresses_are_not_asked(address: str) -> None:
    sites = Sites({})
    assert await _refused(sites, address) == "unknown_address"
    assert sites.asked == []


@pytest.mark.parametrize(
    "to",
    [
        "https://autre.example.com/",
        "https://regles.example.com.attaquant.example/",
        "https://sous.regles.example.com/",
        "http://regles.example.com/",
        "https://127.0.0.1/",
        "file:///etc/passwd",
        "//autre.example.com/x",
        "",
    ],
)
async def test_a_redirection_out_of_the_site_is_refused(to: str) -> None:
    sites = Sites({KEY: moved(to)})
    assert await _refused(sites) == "refused"
    assert sites.opened == [KEY]


async def test_a_redirection_in_the_site_is_checked_again() -> None:
    sites = Sites(
        {KEY: moved("https://www.regles.example.com/b"), "www.regles.example.com/b": html("Oui")}
    )
    page = await sites.fetcher().page(PAGE)
    assert page.address == "https://www.regles.example.com/b"
    inside = Sites(sites.pages, dns={"www.regles.example.com": ["10.0.0.1"]})
    assert await _refused(inside) == "not_public"
    assert inside.opened == [KEY]
    turning = Sites({KEY: moved(PAGE)})
    assert await _refused(turning) == "refused"
    assert len(turning.opened) == 4


async def test_a_cookie_is_never_kept() -> None:
    def first(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "/b", "set-cookie": "a=1"})

    sites = Sites({KEY: first, "regles.example.com/b": html("x")})
    await sites.fetcher().page(PAGE)
    assert all("cookie" not in request.headers for request in sites.asked)


@pytest.mark.parametrize(
    ("robots", "allowed"),
    [
        (httpx.Response(200, content=b"User-agent: *\nDisallow: /"), False),
        (httpx.Response(200, content=b"User-agent: Forge\nDisallow: /delais"), False),
        (httpx.Response(200, content=b"User-agent: *\nDisallow: /prive"), True),
        (httpx.Response(200, content=b""), True),
        (httpx.Response(404), True),
        (httpx.Response(403), True),
        (httpx.Response(503), False),
        (moved("https://autre.example.com/robots.txt"), True),
    ],
)
async def test_a_site_that_refuses_robots_is_respected(
    robots: httpx.Response, allowed: bool
) -> None:
    sites = Sites({"regles.example.com/robots.txt": robots, KEY: html("Oui")})
    if allowed:
        assert (await sites.fetcher().page(PAGE)).text.passages
    else:
        assert await _refused(sites) == "refused"
        assert sites.opened == []


async def test_its_rules_are_asked_once() -> None:
    sites = Sites({KEY: html("Un"), "regles.example.com/b": html("Deux")})
    fetcher = sites.fetcher()
    await fetcher.page(PAGE)
    await fetcher.page("https://regles.example.com/b")
    assert len(sites.asked) == 3


@pytest.mark.parametrize(
    ("answer", "kind"),
    [
        (httpx.Response(401), "refused"),
        (httpx.Response(402), "refused"),
        (httpx.Response(403), "refused"),
        (httpx.Response(429), "refused"),
        (httpx.Response(500), "unreachable"),
        (
            httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF"),
            "unreadable",
        ),
        (httpx.Response(200, content=b"sans type"), "unreadable"),
        (
            httpx.Response(200, headers=HTML | {"content-disposition": "attachment"}, content=b"x"),
            "unreadable",
        ),
        (html("<script>tout()</script>"), "unreadable"),
        (httpx.Response(200, headers=HTML, content=b"a" * (MAX_BYTES + 1)), "too_large"),
    ],
)
async def test_what_is_not_a_public_text(answer: httpx.Response, kind: str) -> None:
    assert await _refused(Sites({KEY: answer})) == kind


async def test_a_failure_of_the_network_tells_nothing() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    assert await _refused(Sites({KEY: broken})) == "unreachable"

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("late")

    assert await _refused(Sites({KEY: slow})) == "timeout"


async def test_a_text_without_html() -> None:
    plain = httpx.Response(
        200, headers={"content-type": "text/plain; charset=windows-1252"}, content=b"Pay\xe9"
    )
    assert (await Sites({KEY: plain}).fetcher().page(PAGE)).text.passages[0].text == "Payé"
