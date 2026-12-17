"""The consent relay of the live Drive test (`tests/live/google_consent_relay.py`; spec 006, T072,
P17), on the loopback, without Google. What it must never do: listen elsewhere, accept an answer
the test did not start, show a query string."""

import http.client
import logging
import socket

import pytest

from tests.live import google_consent_relay
from tests.live.google_consent_relay import CALLBACK_PATH, ConsentRelay, RelayError

TARGET = "https://accounts.google.com/o/oauth2/v2/auth?login_hint=wombat%40example.com&state=s1"
STATE = "etat-zorglub"
CODE = "4/code-quetzal"
VALID = f"{CALLBACK_PATH}?state={STATE}&code={CODE}&scope=openid&authuser=0"


def ask(
    relay: ConsentRelay, path: str, *, method: str = "GET", host: str | None = None
) -> tuple[int, dict[str, str], str]:
    connection = http.client.HTTPConnection("127.0.0.1", relay.port, timeout=5)
    try:
        headers = {"Host": host or f"localhost:{relay.port}"}
        connection.request(method, path, headers=headers)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read().decode()
    finally:
        connection.close()


def relay_on(port: int = 0) -> ConsentRelay:
    return ConsentRelay(TARGET, STATE, port=port)


def test_one_valid_answer_then_closed() -> None:
    """The local page sends the browser to Google; Google's answer is taken once, and the relay no
    longer listens. The same port serves the next consent."""
    with relay_on() as relay:
        status, headers, _ = ask(relay, "/")
        assert (status, headers["Location"]) == (302, TARGET)
        assert ask(relay, VALID)[0] == 200
        assert ask(relay, VALID)[0] == 410  # once
        answer = relay.wait(5)
        assert (answer.params == {"state": STATE, "code": CODE}) and relay.opened(0)
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", relay.port), timeout=5)
    with relay_on(relay.port) as again:
        assert ask(again, f"{CALLBACK_PATH}?state={STATE}&error=access_denied")[0] == 200
        assert again.wait(5).params == {"state": STATE, "error": "access_denied"}


@pytest.mark.parametrize(
    "path",
    [
        f"{CALLBACK_PATH}?state=autre&code={CODE}",
        f"{CALLBACK_PATH}?code={CODE}",
        f"{CALLBACK_PATH}?state={STATE}&state=autre&code={CODE}",
        f"{CALLBACK_PATH}?state=%C3%A9&code={CODE}",
        f"{CALLBACK_PATH}?state={STATE}",
        f"{CALLBACK_PATH}?state={STATE}&code={CODE}&error=x",
        f"/autre?state={STATE}&code={CODE}",
    ],
    ids=["wrong", "missing", "twice", "not-ascii", "no-code", "code-and-error", "other-path"],
)
def test_other_answers_are_refused(path: str) -> None:
    with relay_on() as relay:
        assert ask(relay, path)[0] in (400, 404)
        with pytest.raises(RelayError, match="Personne"):
            relay.wait(0.05)


def test_another_host_or_method_is_refused() -> None:
    """A page of another site that reaches the loopback under its own name gets nothing."""
    with relay_on() as relay:
        for path in ("/", VALID):
            status, headers, _ = ask(relay, path, host=f"attaquant.example:{relay.port}")
            assert status == 400 and "Location" not in headers
            assert ask(relay, path, method="POST")[0] == 501
        with pytest.raises(RelayError):
            relay.wait(0.05)


def test_listens_on_the_loopback_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(google_consent_relay, "BIND_SECONDS", 0.3)
    with relay_on() as relay:
        assert relay.bound_to == ("127.0.0.1", relay.port)
        assert relay.address == f"http://localhost:{relay.port}/"
        with pytest.raises(RelayError, match=str(relay.port)), relay_on(relay.port):
            pass


def test_no_query_string_in_any_output(
    capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """Neither what it prints, logs or answers, nor its representations, shows what the browser
    carries, malformed requests included."""
    caplog.set_level(logging.DEBUG)
    with relay_on() as relay:
        shown = [repr(relay)]
        for path in (f"/autre?{VALID}", f"{CALLBACK_PATH}?state=autre&code={CODE}", VALID, VALID):
            shown.append(ask(relay, path)[2])
        shown.append(ask(relay, VALID, method="PUT")[2])
        for line in (f"GET {VALID}\r\n\r\n", f"GET {VALID} HTTP/9.x y\r\n\r\n", f"{CODE}\r\n\r\n"):
            with socket.create_connection(("127.0.0.1", relay.port), timeout=5) as raw:
                raw.sendall(line.encode())
                shown.append(raw.makefile("rb").read().decode())
        shown.append(repr(relay.wait(5)))
    out, err = capfd.readouterr()
    everything = "\n".join([*shown, out, err, caplog.text])
    for secret in (CODE, STATE, "code=", "state=", "wombat", "accounts.google.com"):
        assert secret not in everything
    assert (out, err) == ("", "")


def test_a_silent_browser_does_not_block_the_others() -> None:
    """A browser opens connections ahead, and says nothing on them."""
    with relay_on() as relay, socket.create_connection(("127.0.0.1", relay.port), timeout=5):
        assert ask(relay, VALID)[0] == 200
        assert relay.wait(5).params["code"] == CODE
