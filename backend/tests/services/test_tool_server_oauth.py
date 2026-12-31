"""The connection to a publisher, without any network (spec 056, AC-1, AC-3, AC-5, AC-9)."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import SecretStr

from app.tool_servers.oauth import (
    ClientApp,
    LoginClient,
    LoginError,
    Terms,
    Tokens,
    app_of,
    consent_url,
)
from tests.fakes.mcp_server import HOST
from tests.fakes.oauth_provider import ISSUER, LOGIN_HOST, URL, FakePublisher
from tests.fakes.resolver import FakeResolver

HOSTS = [HOST, LOGIN_HOST]
BACK = "https://forge.example.com/api/tool-servers/callback"
NOW = datetime(2027, 1, 2, tzinfo=UTC)
VERIFIER = "v" * 64


def client_of(publisher: FakePublisher, **addresses: list[str]) -> LoginClient:
    known = {HOST: ["8.8.8.8"], LOGIN_HOST: ["8.8.4.4"]}
    return LoginClient(FakeResolver({**known, **addresses}), publisher.transport)


async def problem_of(publisher: FakePublisher, hosts: list[str] = HOSTS) -> str:
    with pytest.raises(LoginError) as raised:
        await client_of(publisher).discover(URL, hosts)
    return raised.value.problem


def url_of(terms: Terms, app: ClientApp) -> str:
    return consent_url(terms, app, redirect_uri=BACK, state="s", code_verifier=VERIFIER)


async def test_from_the_address_of_a_server_to_the_tokens_of_a_person() -> None:
    publisher = FakePublisher()
    client = client_of(publisher)
    terms = await client.discover(URL, HOSTS)
    assert (terms.issuer, terms.resource, terms.scopes) == (ISSUER, URL, ("read", "write"))
    app = await client.register(terms, HOSTS, BACK)
    assert app == ClientApp("registered-client", None, "none")
    assert publisher.registered[0]["redirect_uris"] == [BACK]

    url = url_of(terms, app)
    asked = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert url.startswith(f"{ISSUER}/authorize?") and VERIFIER not in url
    assert (asked["code_challenge_method"], asked["resource"]) == ("S256", URL)
    back = publisher.agree(url)
    tokens = await client.exchange(
        terms, app, HOSTS, code=back["code"], code_verifier=VERIFIER, redirect_uri=BACK, now=NOW
    )
    assert tokens.access.get_secret_value() == "access-1"
    assert tokens.expires_at == NOW + timedelta(hours=1)
    assert "access-1" not in repr(tokens)
    assert tokens.refresh is not None
    renewed = await client.refresh(terms, app, HOSTS, tokens.refresh, NOW)
    assert renewed.refresh == SecretStr("refresh-2")
    with pytest.raises(LoginError) as raised:  # it served
        await client.refresh(terms, app, HOSTS, tokens.refresh, NOW)
    assert raised.value.problem == "refused"
    assert await client.revoke(terms, app, HOSTS, renewed)
    assert not publisher.refreshers


async def test_another_verifier_gets_nothing() -> None:
    publisher = FakePublisher()
    client = client_of(publisher)
    terms = await client.discover(URL, HOSTS)
    app = await client.register(terms, HOSTS, BACK)
    code = publisher.agree(url_of(terms, app))["code"]
    with pytest.raises(LoginError) as raised:
        await client.exchange(
            terms, app, HOSTS, code=code, code_verifier="w" * 64, redirect_uri=BACK, now=NOW
        )
    assert raised.value.problem == "refused"


@pytest.mark.parametrize(
    ("methods", "in_form", "in_header"),
    [(["client_secret_post", "client_secret_basic"], True, False), ([], False, True)],
)
async def test_a_declared_application_gives_its_secret_as_the_publisher_wants(
    methods: list[str], in_form: bool, in_header: bool
) -> None:
    publisher = FakePublisher(auth_methods=methods)
    client = client_of(publisher)
    terms = await client.discover(URL, HOSTS)
    app = app_of(terms, "mine", SecretStr("app-secret"))
    code = publisher.agree(url_of(terms, app))["code"]
    await client.exchange(
        terms, app, HOSTS, code=code, code_verifier=VERIFIER, redirect_uri=BACK, now=NOW
    )
    _, form, header = publisher.forms[0]
    assert ("client_secret" in form, header is not None) == (in_form, in_header)


async def test_who_lets_nobody_declare_itself_asks_for_an_application() -> None:
    for publisher in (
        FakePublisher(registers=False),
        FakePublisher(answers={"/register": httpx.Response(400, json={"error": "no"})}),
        FakePublisher(answers={"/register": httpx.Response(201, json={"client_id": 3})}),
    ):
        client = client_of(publisher)
        terms = await client.discover(URL, HOSTS)
        with pytest.raises(LoginError) as raised:
            await client.register(terms, HOSTS, BACK)
        assert raised.value.problem == "app_needed"


async def test_what_is_asked_is_as_little_as_it_can_be() -> None:
    known = await client_of(FakePublisher()).discover(URL, HOSTS, ("read",))
    assert known.scopes == ("read",)
    said = httpx.Response(401, headers={"WWW-Authenticate": 'Bearer scope="mcp"'})
    challenged = await client_of(FakePublisher(answers={"/mcp": said})).discover(URL, HOSTS)
    assert challenged.scopes == ("mcp",)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"code_challenges": []}, "unsupported"),
        ({"code_challenges": ["plain"]}, "unsupported"),
        ({"metadata": {"issuer": "https://other.example.com"}}, "unsupported"),
        ({"metadata": {"token_endpoint": None}}, "unsupported"),
        ({"metadata": {"token_endpoint": f"http://{LOGIN_HOST}/token"}}, "unsupported"),
        ({"metadata": {"token_endpoint": "https://10.0.0.1/token"}}, "unsupported"),
        ({"metadata": {"authorization_endpoint": "javascript:alert(1)"}}, "unsupported"),
        ({"metadata": {"authorization_endpoint": "https://evil.example.com/in"}}, "host"),
        ({"metadata": {"registration_endpoint": "https://evil.example.com/r"}}, "host"),
        ({"resource": {"authorization_servers": ["https://evil.example.com"]}}, "host"),
        ({"resource": {"authorization_servers": []}}, "unsupported"),
        ({"resource": {"resource": "https://other.example.com/mcp"}}, "unsupported"),
    ],
)
async def test_what_a_server_announces_is_never_believed(
    change: dict[str, Any], problem: str
) -> None:
    publisher = FakePublisher(**change)
    assert await problem_of(publisher) == problem
    assert {host for host, _ in publisher.seen} <= {HOST, LOGIN_HOST}


async def test_a_description_elsewhere_is_not_read() -> None:
    header = 'Bearer resource_metadata="https://login.example.com/anything"'
    publisher = FakePublisher(
        answers={"/mcp": httpx.Response(401, headers={"WWW-Authenticate": header})}
    )
    assert await problem_of(publisher) == "host"
    assert (LOGIN_HOST, "/anything") not in publisher.seen


async def test_a_login_host_must_be_permitted() -> None:
    publisher = FakePublisher()
    assert await problem_of(publisher, [HOST]) == "host"
    assert {host for host, _ in publisher.seen} == {HOST}


async def test_neither_a_private_address_nor_a_redirection_nor_a_flood() -> None:
    publisher = FakePublisher()
    for addresses in (["127.0.0.1"], ["8.8.4.4", "10.0.0.1"], []):
        with pytest.raises(LoginError) as raised:
            await client_of(publisher, **{LOGIN_HOST: addresses}).discover(URL, HOSTS)
        assert raised.value.problem == "unreachable"
    path = "/.well-known/oauth-authorization-server"
    moved = httpx.Response(302, headers={"Location": "https://evil.example.com/"})
    assert await problem_of(FakePublisher(answers={path: moved})) == "unreachable"
    flood = httpx.Response(200, json={"issuer": "x" * 300_000})
    assert await problem_of(FakePublisher(answers={path: flood})) == "unsupported"


async def test_a_publisher_that_fails_is_not_one_that_refuses() -> None:
    publisher = FakePublisher()
    client = client_of(publisher)
    terms = await client.discover(URL, HOSTS)
    app = app_of(terms, "mine", None)
    for answer, problem in (
        (httpx.Response(503), "unreachable"),
        (httpx.Response(429), "unreachable"),
        (httpx.Response(200, json={"ok": False}), "refused"),
        (httpx.Response(200, json={"access_token": "a b"}), "refused"),
        (httpx.Response(200, text=json.dumps({"access_token": "a"})), "refused"),
    ):
        publisher.answers["/token"] = answer
        with pytest.raises(LoginError) as raised:
            await client.refresh(terms, app, HOSTS, SecretStr("r"), NOW)
        assert raised.value.problem == problem
    publisher.answers["/revoke"] = httpx.Response(500)
    assert not await client.revoke(terms, app, HOSTS, Tokens(SecretStr("a"), None, None))
