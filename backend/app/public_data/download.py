"""One file of data.gouv.fr, whole (spec 051, plan P1; FR-12).

Its address comes from the service, never from the interface, and must be on the one host that
serves the files. As for a tool server (spec 024): the name is resolved once, every address must be
public, the connection goes to one of them, and no redirection is followed.
"""

import ssl
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from http.cookiejar import CookieJar
from typing import Final

import httpx

from app.core.errors import ApiError
from app.public_data.reading import PublicDataError
from app.tool_servers.network import RejectCookies, Resolver, check_url, is_public

FILE_HOSTS: Final = ("static.data.gouv.fr",)
TIMEOUT: Final = httpx.Timeout(20.0, connect=10.0)

TransportFactory = Callable[[], httpx.AsyncBaseTransport]


def real_transport() -> httpx.AsyncBaseTransport:
    return httpx.AsyncHTTPTransport(verify=ssl.create_default_context(), trust_env=False, retries=0)


def checked(address: str | None) -> httpx.URL:
    """`elsewhere`: most datasets have files on other sites, which Forge does not call."""
    if address is None:
        raise PublicDataError("elsewhere")
    try:
        return check_url(address, FILE_HOSTS)
    except ApiError:
        raise PublicDataError("elsewhere") from None


@asynccontextmanager
async def opened(
    address: str | None, *, resolver: Resolver, transport: TransportFactory
) -> AsyncIterator[AsyncIterator[bytes]]:
    """Its bytes. Who reads them counts them."""
    url = checked(address)
    host = url.raw_host.decode("ascii")
    try:
        found = await resolver(host)
    except (OSError, ValueError):
        raise PublicDataError("unreachable") from None
    if not found or not all(is_public(one) for one in found):
        raise PublicDataError("unreachable")
    async with httpx.AsyncClient(
        transport=transport(),
        follow_redirects=False,
        trust_env=False,
        cookies=CookieJar(policy=RejectCookies()),
        timeout=TIMEOUT,
    ) as client:
        request = httpx.Request(  # not `client.build_request`: it adds headers of its own
            "GET",
            url.copy_with(host=found[0]),
            headers={"Host": host, "User-Agent": "Forge", "Accept-Encoding": "identity"},
            extensions={"sni_hostname": host, "timeout": TIMEOUT.as_dict()},
        )
        try:
            response = await client.send(request, stream=True)
        except httpx.HTTPError as error:
            raise _failed(error) from None
        try:
            if response.status_code != 200:
                raise PublicDataError("not_found" if response.status_code == 404 else "unreachable")
            yield _bytes(response)
        finally:
            await response.aclose()


async def _bytes(response: httpx.Response) -> AsyncIterator[bytes]:
    try:
        async for chunk in response.aiter_bytes():
            yield chunk
    except httpx.HTTPError as error:
        raise _failed(error) from None


def _failed(error: httpx.HTTPError) -> PublicDataError:
    return PublicDataError(
        "timeout" if isinstance(error, httpx.TimeoutException) else "unreachable"
    )
