"""Send one email from the Gmail of a person (spec 041, plan P1, ADR-0034; FR-4, FR-7, FR-14).

`GmailSend.send` makes ONE call, with the access token of the person's authorization to send
(`gmail.send`: it reads nothing). Plain text, one recipient, at most a copy to the sender. No
`From`: Gmail writes that of the account. Never a retry, whatever happens: Gmail knows no key of
idempotency, and a second try after a cut could send twice.

What became of it is closed (`EmailOutcome`): `sent`; `refused`, this email only (Gmail did not want
it); `not_sent` (nothing left, or Gmail stopped before it: the limit of the account, the
authorization); `uncertain` (the request left and no usable answer came back). `stop` says why the
rest of the batch must not leave.

Nothing of the address, the subject, the text nor the token is ever logged or put in an exception.
"""

import asyncio
import base64
import logging
from dataclasses import dataclass
from email.message import EmailMessage
from email.policy import SMTP
from typing import Any, Final, Literal

import httpx

from app.drive.client import categorize
from app.drive.log import DriveErrorCategory, log_event
from app.drive.transport import HostNotAllowed

SEND_URL: Final = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
# The whole call, the answer included: below the time after which an email that is leaving is
# `uncertain` (`services.email_sending`).
SEND_TIMEOUT_SECONDS: Final = 30.0

EmailOutcome = Literal["sent", "refused", "not_sent", "uncertain"]
SendingStop = Literal["uncertain", "google_limit", "not_authorized", "unreachable"]

# The failures raised before anything of the request could reach Google.
_NOT_SENT: Final = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, HostNotAllowed)


@dataclass(frozen=True)
class SentEmail:
    outcome: EmailOutcome
    stop: SendingStop | None = None
    token_refused: bool = False  # 401: the authorization must be given again


def message_of(*, to: str, subject: str, text: str, copy_to: str | None) -> bytes:
    """The email as Gmail receives it. A line break in a header raises: none can add another."""
    message = EmailMessage(policy=SMTP)
    message["To"] = to
    if copy_to is not None:
        message["Cc"] = copy_to
    message["Subject"] = subject
    message.set_content(text, subtype="plain", charset="utf-8")
    return message.as_bytes()


class GmailSend:
    """`http` is an `httpx.AsyncClient` on `GoogleOnlyTransport` (the Drive connector's)."""

    def __init__(
        self, http: httpx.AsyncClient, *, timeout_seconds: float = SEND_TIMEOUT_SECONDS
    ) -> None:
        self._http = http
        self._timeout = timeout_seconds

    async def send(self, token: str, message: bytes) -> SentEmail:
        try:
            async with asyncio.timeout(self._timeout):
                response = await self._http.post(
                    SEND_URL,
                    json={"raw": base64.urlsafe_b64encode(message).decode("ascii")},
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=self._timeout,
                    follow_redirects=False,
                )
        except _NOT_SENT:
            return _failed("not_sent", "unreachable", "network")
        except (httpx.TimeoutException, TimeoutError):  # it left: it may have been delivered
            return _failed("uncertain", "uncertain", "timeout")
        except httpx.TransportError:  # cut while it was sent or answered
            return _failed("uncertain", "uncertain", "network")
        except httpx.HTTPError:  # an answer that cannot be read
            return _failed("uncertain", "uncertain", "unexpected")
        status = response.status_code
        try:
            payload: Any = response.json()
        except ValueError:
            payload = None
        if 200 <= status <= 299:
            if isinstance(payload, dict) and isinstance(payload.get("id"), str) and payload["id"]:
                return SentEmail("sent")
            return _failed("uncertain", "uncertain", "unexpected", status)
        if not 400 <= status <= 499:  # a 5xx may follow a delivery
            return _failed("uncertain", "uncertain", "unavailable", status)
        category = categorize(status, payload)
        if status == 429 or category == "quota":
            return _failed("not_sent", "google_limit", "quota", status)
        if status in (401, 403):
            _failed("not_sent", "not_authorized", category, status)
            return SentEmail("not_sent", "not_authorized", token_refused=status == 401)
        return _failed("refused", None, category, status)


def _failed(
    outcome: EmailOutcome,
    stop: SendingStop | None,
    category: DriveErrorCategory,
    http_status: int | None = None,
) -> SentEmail:
    log_event(
        "google_error",
        level=logging.WARNING,
        operation="messages.send",
        category=category,
        http_status=http_status,
    )
    return SentEmail(outcome, stop)
