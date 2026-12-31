"""Verify DNS once, then pin every request to a verified public IP (spec 024 P2)."""

import asyncio
import ipaddress
import logging
import socket
import ssl
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from http.cookiejar import Cookie, CookieJar, DefaultCookiePolicy
from typing import Literal
from urllib.parse import urlsplit
from urllib.request import Request

import httpx

from app.core.errors import ApiError

ToolServerErrorKind = Literal[
    "not_public",
    "unreachable",
    "refused",
    "timeout",
    "too_large",
    "unreadable",
    "incompatible",
    "unauthorized",
]
Method = Literal["GET", "POST"]
Resolver = Callable[[str], Awaitable[Sequence[str]]]
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
LOGGER = logging.getLogger("forge.tool_servers")
NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
NAT64_LOCAL = ipaddress.IPv6Network("64:ff9b:1::/48")


class ToolServerError(Exception):
    """Only a closed issue, never the address, payload or secret."""

    def __init__(self, kind: ToolServerErrorKind) -> None:
        super().__init__(kind)
        self.kind = kind
        LOGGER.warning("%s", kind)


def _invalid_url() -> ApiError:
    return ApiError(422, "tool_server_url_invalid", "Invalid HTTPS tool server address.")


def check_url(value: str, allowed_hosts: Sequence[str]) -> httpx.URL:
    if len(value) > 2048 or any(ord(char) <= 32 or ord(char) == 127 for char in value):
        raise _invalid_url()
    if "\\" in value or "#" in value:
        raise _invalid_url()
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or parsed.hostname is None
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (None, 443)
            or parsed.hostname.endswith(".")
        ):
            raise _invalid_url()
        url = httpx.URL(value)
        host = url.raw_host.decode("ascii")
    except (ValueError, UnicodeError, httpx.InvalidURL):
        raise _invalid_url() from None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise _invalid_url()
    if host not in allowed_hosts:
        raise ApiError(422, "tool_server_host_not_allowed", "Tool server host is not allowed.")
    return url


def is_public(address: str | IPAddress) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if not ip.is_global or ip.is_multicast or ip.is_unspecified:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.scope_id is not None or ip.is_site_local:
            return False
        if ip.ipv4_mapped is not None:
            return is_public(ip.ipv4_mapped)
        if ip.sixtofour is not None:
            return is_public(ip.sixtofour)
        if ip.teredo is not None:
            return all(is_public(part) for part in ip.teredo)
        if ip in NAT64_LOCAL:
            # The local-use prefix is not globally routable, whatever the embedded IPv4.
            return False
        if ip in NAT64:
            return is_public(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    return True


async def resolve_host(host: str) -> Sequence[str]:
    records = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return [str(record[4][0]) for record in records]


class RejectCookies(DefaultCookiePolicy):
    def set_ok(self, cookie: Cookie, request: Request) -> bool:
        return False

    def return_ok(self, cookie: Cookie, request: Request) -> bool:
        return False


class PinnedTransport(httpx.AsyncBaseTransport):
    def __init__(
        self, url: httpx.URL, address: str, inner: httpx.AsyncBaseTransport, method: Method = "POST"
    ) -> None:
        self._url = url
        self._method = method
        self._address = address
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url != self._url or request.method != self._method:
            raise ToolServerError("refused")
        host = self._url.raw_host.decode("ascii")
        request.url = request.url.copy_with(host=self._address)
        request.headers["Host"] = host
        request.headers.pop("Cookie", None)
        request.extensions["sni_hostname"] = host
        try:
            response = await self._inner.handle_async_request(request)
        except httpx.TimeoutException:
            raise ToolServerError("timeout") from None
        except (httpx.HTTPError, OSError):
            raise ToolServerError("unreachable") from None
        if 300 <= response.status_code < 400:
            await response.aclose()
            raise ToolServerError("refused")
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


@asynccontextmanager
async def open_pinned_client(
    value: str,
    allowed_hosts: Sequence[str],
    *,
    method: Method = "POST",
    resolver: Resolver = resolve_host,
    inner: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[httpx.AsyncClient]:
    url = check_url(value, allowed_hosts)
    try:
        addresses = await resolver(url.raw_host.decode("ascii"))
    except (OSError, ValueError):
        raise ToolServerError("unreachable") from None
    if not addresses:
        raise ToolServerError("unreachable")
    if not all(is_public(address) for address in addresses):
        raise ToolServerError("not_public")
    if inner is None:
        inner = httpx.AsyncHTTPTransport(
            verify=ssl.create_default_context(), trust_env=False, retries=0
        )
    transport = PinnedTransport(url, str(ipaddress.ip_address(addresses[0])), inner, method)
    async with httpx.AsyncClient(
        transport=transport,
        follow_redirects=False,
        trust_env=False,
        cookies=CookieJar(policy=RejectCookies()),
        timeout=None,
    ) as client:
        yield client
