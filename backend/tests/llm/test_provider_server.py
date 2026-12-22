"""The fake provider server (plan P13): real LangChain clients point at it through `*_BASE_URL`.

It listens on the loopback only, records every request and answers with a configured error, so a
test sees the HTTP request an agent really sends, without any network access.
"""

import socket
from collections.abc import Iterator

import httpx
import pytest

from tests.conftest import NetworkBlockedError
from tests.fakes.provider_server import FakeProviderServer


@pytest.fixture
def http() -> Iterator[httpx.Client]:
    # One client per test: building its TLS context costs about 0.3 s on Windows.
    with httpx.Client() as client:
        yield client


def test_records_request_and_answers_configured_error(http: httpx.Client) -> None:
    error = {"type": "error", "error": {"type": "invalid_request_error", "message": "nope"}}
    with FakeProviderServer(status=400, body=error) as server:
        res = http.post(
            f"{server.base_url}/v1/messages?beta=true",
            json={"model": "m", "messages": [{"role": "user", "content": "hi"}]},
            headers={"x-api-key": "canary-key"},
        )

        assert res.status_code == 400
        assert res.json() == error
        assert res.headers["content-type"] == "application/json"
        (recorded,) = server.requests
        assert recorded.method == "POST"
        assert recorded.path == "/v1/messages"
        assert recorded.query == "beta=true"
        assert recorded.json == {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
        assert recorded.headers["x-api-key"] == "canary-key"

        server.respond(status=429, body=b"slow down", content_type="text/plain")
        res = http.get(f"{server.base_url}/api/tags")
        assert res.status_code == 429
        assert res.text == "slow down"
        assert server.requests[-1].method == "GET"
        assert server.requests[-1].json is None


def test_listens_on_loopback_only() -> None:
    with FakeProviderServer() as server:
        assert server.host == "127.0.0.1"
        assert server.port > 0
        assert server.base_url == f"http://127.0.0.1:{server.port}"
        bound_host, _ = server.server_address
        assert bound_host == "127.0.0.1"
    # Closed on exit: the port no longer accepts connections.
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", server.port), timeout=1).close()


def test_counts_requests_and_resets(http: httpx.Client) -> None:
    with FakeProviderServer() as server:
        assert server.request_count == 0
        for _ in range(3):
            http.post(f"{server.base_url}/x", json={})
        assert server.request_count == 3
        server.reset()
        assert server.request_count == 0
        assert server.requests == []
        http.post(f"{server.base_url}/x", content=b"not json")
        assert server.request_count == 1
        assert server.requests[0].body == b"not json"
        assert server.requests[0].json is None


@pytest.mark.parametrize("error", [ConnectionResetError, ConnectionAbortedError])
def test_client_disconnect_is_not_reported(
    error: type[OSError], capsys: pytest.CaptureFixture[str]
) -> None:
    """SDK clients drop keep-alive connections: no traceback on stderr. Other errors still show."""
    with FakeProviderServer() as server:
        try:
            raise error
        except OSError:
            server._server.handle_error(None, ("127.0.0.1", 1))  # type: ignore[arg-type]
        assert capsys.readouterr().err == ""
        try:
            raise ValueError("handler bug")
        except ValueError:
            server._server.handle_error(None, ("127.0.0.1", 1))  # type: ignore[arg-type]
        assert "handler bug" in capsys.readouterr().err


def test_runs_under_network_guard(http: httpx.Client) -> None:
    """The autouse guard stays active: the loopback server is reachable, the outside is not."""
    assert socket.socket.connect.__qualname__ != "socket.connect"
    with FakeProviderServer() as server:
        assert http.post(f"{server.base_url}/x", json={}).status_code == 400
        with pytest.raises(NetworkBlockedError):
            socket.create_connection(("192.0.2.1", 443), timeout=1)
