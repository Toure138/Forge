"""`httpx` transport limited to Google's hosts (spec 006, plan P1; FR-23, AC-28, AC-71).

Every `httpx.AsyncClient` of `app/drive/` is built on `GoogleOnlyTransport`: a request leaves
only for a host of `GOOGLE_HOSTS`, over https on the default port. Since `httpx` sends each hop
of a redirect through the transport, a redirect outside the list is refused in the same way: it
is never followed, whatever the client's `follow_redirects`. A refusal raises `HostNotAllowed`
(an `httpx.TransportError`, classified as « Google unreachable » like any network failure) and
logs the closed event `host_refused`, without the host nor the URL.

`*.googleusercontent.com` is not in the list: it is added only if the live test (AC-74) shows
that a download is redirected there (plan P1, U4).
"""

import logging
from typing import Final

import httpx

from app.drive.log import log_event

GOOGLE_HOSTS: Final = frozenset(
    {
        "oauth2.googleapis.com",
        "www.googleapis.com",
        "accounts.google.com",
        # Spec 022 (plan P5): the creation of a Sheet, for the sending of a result.
        "sheets.googleapis.com",
        # Spec 023 (plan P4): reading Gmail.
        "gmail.googleapis.com",
    }
)


class HostNotAllowed(httpx.TransportError):
    """A request (or a redirect) to a host outside `GOOGLE_HOSTS`: never sent. Its message
    names no host and no URL."""

    def __init__(self, *, request: httpx.Request | None = None) -> None:
        super().__init__("host not allowed for Drive", request=request)


def is_allowed(url: httpx.URL) -> bool:
    """https, a host of the closed list (`httpx` lowercases it), the default port."""
    return url.scheme == "https" and url.host in GOOGLE_HOSTS and url.port is None


class GoogleOnlyTransport(httpx.AsyncBaseTransport):
    """Wraps the transport that really sends (httpx's default one, or an `httpx.MockTransport`
    in tests) and refuses every request outside Google's hosts before it reaches it."""

    def __init__(self, inner: httpx.AsyncBaseTransport | None = None) -> None:
        self._inner = inner if inner is not None else httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if not is_allowed(request.url):
            log_event("host_refused", level=logging.WARNING)
            raise HostNotAllowed(request=request)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()
