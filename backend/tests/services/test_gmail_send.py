"""The client that sends one email (spec 041, T004; FR-4, FR-7, FR-14, client side of AC-6): one
call, never two, and one closed outcome."""

import logging
from collections.abc import Callable
from email import message_from_bytes, policy
from typing import Any

import httpx
import pytest

from app.drive.gmail_send import SEND_URL, GmailSend, message_of
from app.drive.transport import GoogleOnlyTransport
from tests.fakes.clock import FakeClock
from tests.fakes.gmail import GMAIL_READONLY, GMAIL_SEND
from tests.fakes.google import USERINFO_EMAIL, FakeGoogle, GoogleAccount

CAROLE = GoogleAccount(sub="100000000000000000003", email="carole@acme.example", name="Carole")
WITNESS = "Témoin-7431"
EMAIL = {
    "to": "jean@client.example",
    "subject": f"Rappel {WITNESS}",
    "text": f"Bonjour,\n{WITNESS} €",
}


async def send(
    handler: Callable[[httpx.Request], httpx.Response], token: str = "synthetic", **options: Any
) -> tuple[Any, list[httpx.Request]]:
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    transport = GoogleOnlyTransport(httpx.MockTransport(record))
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as http:
        message = message_of(**EMAIL, copy_to=None)
        return await GmailSend(http, **options).send(token, message), calls


def test_the_message_is_plain_text_to_one_person() -> None:
    raw = message_of(**EMAIL, copy_to="carole@acme.example")
    message = message_from_bytes(raw, policy=policy.default)
    assert (message["To"], message["Cc"]) == ("jean@client.example", "carole@acme.example")
    assert message["Subject"] == EMAIL["subject"]
    assert message.get_content_type() == "text/plain" and not message.is_multipart()
    assert message.get_content().splitlines() == EMAIL["text"].splitlines()
    assert message["From"] is None and message["Bcc"] is None
    for name in ("to", "subject"):  # no header can be added through a value
        with pytest.raises(ValueError):
            message_of(**(EMAIL | {name: "x\r\nBcc: eve@evil.example"}), copy_to=None)


async def test_sent_with_the_grant_to_send_only() -> None:
    google = FakeGoogle(FakeClock())
    for scope, outcome in ((GMAIL_SEND, "sent"), (GMAIL_READONLY, "not_sent")):
        token = google.issue_access_token(google.grant(CAROLE, ("openid", USERINFO_EMAIL, scope)))
        done, calls = await send(google.gmail.handler, token)
        assert (done.outcome, len(calls), str(calls[0].url)) == (outcome, 1, SEND_URL)
    (received,) = google.gmail.delivered
    assert (received.sender, received.to) == (CAROLE.email, EMAIL["to"])
    assert (received.subject, received.text) == (EMAIL["subject"], EMAIL["text"])


def _raise(error: type[httpx.TransportError]) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error(WITNESS, request=request)

    return handler


def _answer(status: int, payload: Any = None, **options: Any) -> Any:
    return lambda _: httpx.Response(status, json=payload or {}, **options)


RATE = {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}


@pytest.mark.parametrize(
    ("handler", "outcome", "stop"),
    [
        (_raise(httpx.ConnectError), "not_sent", "unreachable"),
        (_raise(httpx.ConnectTimeout), "not_sent", "unreachable"),
        (_raise(httpx.ReadTimeout), "uncertain", "uncertain"),
        (_raise(httpx.WriteTimeout), "uncertain", "uncertain"),
        (_raise(httpx.ReadError), "uncertain", "uncertain"),
        (_raise(httpx.RemoteProtocolError), "uncertain", "uncertain"),
        (_answer(500), "uncertain", "uncertain"),
        (_answer(503), "uncertain", "uncertain"),
        (_answer(200), "uncertain", "uncertain"),  # sent, says who?
        (_answer(302, headers={"location": SEND_URL}), "uncertain", "uncertain"),
        (_answer(400), "refused", None),
        (_answer(401), "not_sent", "not_authorized"),
        (_answer(403), "not_sent", "not_authorized"),
        (_answer(403, RATE), "not_sent", "google_limit"),
        (_answer(429), "not_sent", "google_limit"),
    ],
)
async def test_every_failure_ends_after_one_call(
    handler: Any, outcome: str, stop: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    done, calls = await send(handler)
    assert (done.outcome, done.stop, len(calls)) == (outcome, stop, 1)
    logged = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert WITNESS not in logged and "jean@client" not in logged and "synthetic" not in logged
