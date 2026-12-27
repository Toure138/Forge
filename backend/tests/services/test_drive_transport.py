"""`httpx` transport limited to Google's hosts (spec 006, T013; plan P1; FR-23, AC-28, AC-71).

Everything Drive sends goes through `GoogleOnlyTransport`: a request to a host outside the closed
list (`oauth2.googleapis.com`, `www.googleapis.com`, `accounts.google.com`), over anything but
https on the default port, is refused before it leaves, and so is every hop of a redirect: a
redirect outside the list is never followed. `*.googleusercontent.com` stays outside until the
live test (AC-74) shows a download redirected there. A refusal is the closed event `host_refused`
of `forge.drive`, without the host nor the URL.

The inner transport is an `httpx.MockTransport` that records what reaches it: no network.
"""

import logging

import httpx
import pytest

from app.drive.transport import GOOGLE_HOSTS, GoogleOnlyTransport, HostNotAllowed


class Recorder:
    """The inner transport: answers 200, or the redirect it is given, and records the URLs."""

    def __init__(self, redirects: dict[str, str] | None = None) -> None:
        self.seen: list[str] = []
        self.redirects = redirects or {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(str(request.url))
        location = self.redirects.get(str(request.url))
        if location is not None:
            return httpx.Response(302, headers={"Location": location})
        return httpx.Response(200, json={"ok": True})

    def client(self) -> httpx.AsyncClient:
        transport = GoogleOnlyTransport(httpx.MockTransport(self.handler))
        return httpx.AsyncClient(transport=transport, follow_redirects=True)


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        pytest.param("https://oauth2.googleapis.com/token", True, id="oauth2"),
        pytest.param("https://www.googleapis.com/drive/v3/files?fields=files(id)", True, id="www"),
        pytest.param("https://accounts.google.com/o/oauth2/v2/auth", True, id="accounts"),
        pytest.param("https://gmail.googleapis.com/gmail/v1/users/me/messages", True, id="gmail"),
        pytest.param("https://gmail.googleapis.com.evil.example/messages", False, id="false-gmail"),
        pytest.param("https://evil.example/drive/v3/files", False, id="autre_hote"),
    ],
)
async def test_only_google_hosts_are_reached(
    url: str, allowed: bool, caplog: pytest.LogCaptureFixture
) -> None:
    recorder = Recorder()
    caplog.set_level(logging.INFO, logger="forge.drive")
    async with recorder.client() as client:
        if allowed:
            response = await client.get(url)
            assert response.status_code == 200
            assert recorder.seen == [url]
            assert not [r for r in caplog.records if r.name == "forge.drive"]
        else:
            with pytest.raises(HostNotAllowed):
                await client.get(url)
            assert recorder.seen == []
            refusals = [r for r in caplog.records if r.name == "forge.drive"]
            assert [r.getMessage() for r in refusals] == ["host_refused"]
            assert refusals[0].levelno == logging.WARNING


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("http://www.googleapis.com/drive/v3/files", id="http"),
        pytest.param("https://www.googleapis.com:8443/drive/v3/files", id="autre_port"),
        pytest.param("https://www.googleapis.com.evil.example/drive/v3", id="suffixe"),
        pytest.param("https://evilwww.googleapis.com/drive/v3", id="prefixe"),
        pytest.param("https://googleapis.com/drive/v3", id="domaine_nu"),
        pytest.param("https://www.googleapis.com@evil.example/drive/v3", id="identifiants"),
        pytest.param("https://evil.example/www.googleapis.com/drive/v3", id="chemin"),
        pytest.param("https://127.0.0.1/drive/v3", id="adresse"),
    ],
)
async def test_lookalike_urls_are_refused(url: str) -> None:
    recorder = Recorder()
    async with recorder.client() as client:
        with pytest.raises(HostNotAllowed):
            await client.get(url)
    assert recorder.seen == []


async def test_redirect_outside_the_list_is_not_followed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    start = "https://www.googleapis.com/drive/v3/files/abc?alt=media"
    inside = "https://www.googleapis.com/download/drive/v3/files/abc?alt=media"
    recorder = Recorder({start: inside, inside: "https://evil.example/steal?token=x"})
    caplog.set_level(logging.INFO, logger="forge.drive")
    async with recorder.client() as client:
        with pytest.raises(HostNotAllowed):
            await client.get(start, headers={"Authorization": "Bearer ya29.access"})
    # A redirect inside the list is followed; the one outside never leaves.
    assert recorder.seen == [start, inside]
    messages = [r.getMessage() for r in caplog.records if r.name == "forge.drive"]
    assert messages == ["host_refused"]
    assert "evil" not in caplog.text
    assert "token" not in caplog.text


async def test_googleusercontent_is_refused_until_proven_needed() -> None:
    assert not any(host.endswith("googleusercontent.com") for host in GOOGLE_HOSTS)
    content = "https://doc-0s-8c-docs.googleusercontent.com/docs/securesc/abc"
    start = "https://www.googleapis.com/drive/v3/files/abc?alt=media"
    recorder = Recorder({start: content})
    async with recorder.client() as client:
        with pytest.raises(HostNotAllowed):
            await client.get(content)
        with pytest.raises(HostNotAllowed):
            await client.get(start)
    assert recorder.seen == [start]


def test_refusal_is_an_httpx_transport_error() -> None:
    # The Drive client classifies `httpx.HTTPError` as « Google unreachable »: a refused host
    # is never an internal error, and it carries no URL.
    error = HostNotAllowed()
    assert isinstance(error, httpx.TransportError)
    assert "evil" not in str(error)
    assert (
        frozenset(
            {
                "oauth2.googleapis.com",
                "www.googleapis.com",
                "accounts.google.com",
                "sheets.googleapis.com",  # spec 022: the creation of a Sheet
                "gmail.googleapis.com",  # spec 023: reading mail
            }
        )
        == GOOGLE_HOSTS
    )
