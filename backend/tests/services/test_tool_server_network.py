"""MCP SSRF boundaries, using only fake DNS and transports (spec 024 P2)."""

import ssl
from collections.abc import Sequence
from typing import Any

import httpx
import pytest

from app.core.errors import ApiError

HOST = "tools.example.com"
URL = f"https://{HOST}/mcp?opaque=1"


@pytest.mark.parametrize(
    "url",
    [
        "http://tools.example.com/mcp",
        "https://user@tools.example.com",
        "https://tools.example.com:8443",
        "https://8.8.8.8",
        "https://tools.example.com.",
        "https://tools.example.com/#fragment",
        "https://tools.example.com\\@evil.example.com",
        "https://tools.example.com/\npath",
    ],
)
def test_invalid_urls(url: str) -> None:
    from app.tool_servers.network import check_url

    with pytest.raises(ApiError) as error:
        check_url(url, [HOST])
    assert error.value.code == "tool_server_url_invalid"
    assert url not in str(error.value)


def test_url_exact_allowlist() -> None:
    from app.tool_servers.network import check_url

    assert check_url(URL, [HOST]).host == HOST
    assert check_url(f"https://{HOST}:443/mcp", [HOST]).host == HOST
    with pytest.raises(ApiError) as error:
        check_url("https://other.example.com/mcp", [HOST])
    assert error.value.code == "tool_server_host_not_allowed"


PRIVATE = [
    "127.0.0.1",
    "10.0.0.1",
    "172.16.0.1",
    "192.168.0.1",
    "169.254.169.254",
    "100.64.0.1",
    "0.0.0.0",
    "::",
    "::1",
    "fe80::1",
    "fc00::1",
    "::ffff:127.0.0.1",
    "2002:a00:1::1",
    "64:ff9b::a00:1",
    "64:ff9b:1:a00:0:100::",
    "2001:0:4136:e378:8000:63bf:3fff:fdd2",
    "224.0.0.1",
    "ff02::1",
]


@pytest.mark.parametrize("address", PRIVATE)
async def test_nonpublic_resolution_never_reaches_transport(address: str) -> None:
    from app.tool_servers.network import ToolServerError, open_pinned_client

    async def resolve(host: str) -> Sequence[str]:
        assert host == HOST
        return [address]

    def impossible(request: httpx.Request) -> httpx.Response:
        pytest.fail("a forbidden address reached the transport")

    with pytest.raises(ToolServerError, match="not_public"):
        async with open_pinned_client(
            URL, [HOST], resolver=resolve, inner=httpx.MockTransport(impossible)
        ):
            pytest.fail("a forbidden address opened a client")


async def test_mixed_resolution_refused() -> None:
    from app.tool_servers.network import ToolServerError, open_pinned_client

    async def resolve(host: str) -> Sequence[str]:
        return ["8.8.8.8", "10.0.0.1"]

    with pytest.raises(ToolServerError, match="not_public"):
        async with open_pinned_client(
            URL,
            [HOST],
            resolver=resolve,
            inner=httpx.MockTransport(lambda r: pytest.fail("request sent")),
        ):
            pytest.fail("mixed resolution opened a client")


@pytest.mark.parametrize("address", ["8.8.8.8", "2606:4700:4700::1111"])
async def test_pin_host_and_tls_no_cookies_no_reresolution(
    address: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.tool_servers.network import open_pinned_client

    resolutions = 0
    requests: list[httpx.Request] = []

    async def resolve(host: str) -> Sequence[str]:
        nonlocal resolutions
        resolutions += 1
        return [address] if resolutions == 1 else ["10.0.0.1"]

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.url.host == address
        assert request.url.raw_path == b"/mcp?opaque=1"
        assert request.headers["Host"] == HOST
        assert request.extensions["sni_hostname"] == HOST
        assert "cookie" not in request.headers
        return httpx.Response(
            200, headers={"Set-Cookie": "session=secret; Secure; Path=/"}, json={}
        )

    def transport(**kwargs: Any) -> httpx.AsyncBaseTransport:
        context = kwargs["verify"]
        assert isinstance(context, ssl.SSLContext)
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
        assert kwargs["trust_env"] is False
        assert kwargs["retries"] == 0
        return httpx.MockTransport(handle)

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", transport)
    monkeypatch.setenv("HTTPS_PROXY", "http://localhost:9999")
    async with open_pinned_client(URL, [HOST], resolver=resolve) as client:
        assert not client.trust_env
        assert not client.follow_redirects
        await client.post(URL)
        await client.post(URL)
        assert len(client.cookies) == 0
    assert resolutions == 1
    assert len(requests) == 2


async def test_redirect_refused_without_following() -> None:
    from app.tool_servers.network import ToolServerError, open_pinned_client

    calls = 0

    async def resolve(host: str) -> Sequence[str]:
        return ["8.8.8.8"]

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(302, headers={"Location": "https://evil.example.com/mcp"})

    async with open_pinned_client(
        URL, [HOST], resolver=resolve, inner=httpx.MockTransport(handle)
    ) as client:
        with pytest.raises(ToolServerError, match="refused"):
            await client.post(URL)
    assert calls == 1
