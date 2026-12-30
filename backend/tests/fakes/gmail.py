"""A per-account Gmail mailbox, served only through the fake Google's transport.

Every request is recorded. Only listing, reading message metadata or full content, and sending
(spec 041) are supported.
"""

import base64
import json
import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import format_datetime
from typing import TYPE_CHECKING, Any, Literal

import httpx

if TYPE_CHECKING:
    from tests.fakes.google import FakeGoogle, GoogleAccount

GMAIL_HOST = "gmail.googleapis.com"
GMAIL_READONLY = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_SEND = "https://www.googleapis.com/auth/gmail.send"
MESSAGES_PATH = "/gmail/v1/users/me/messages"
MESSAGES_URL = f"https://{GMAIL_HOST}{MESSAGES_PATH}"
SEND_PATH = f"{MESSAGES_PATH}/send"
EXCLUDED_LABELS = {"DRAFT", "SPAM", "TRASH"}
# `cut`: the email is delivered, and the answer never comes back.
Failure = int | Literal["network", "timeout", "cut"]


@dataclass(frozen=True)
class GmailMessage:
    id: str
    date: datetime
    sender: str
    subject: str
    text: str
    labels: tuple[str, ...] = ("INBOX",)
    extra_headers: dict[str, str] = field(default_factory=dict)
    payload: dict[str, Any] | None = None

    @property
    def headers(self) -> dict[str, str]:
        return {
            "From": self.sender,
            "Subject": self.subject,
            "Date": format_datetime(self.date),
            **self.extra_headers,
        }

    def response(self, *, full: bool, metadata_headers: list[str]) -> dict[str, Any]:
        headers = [
            {"name": name, "value": value}
            for name, value in self.headers.items()
            if full or not metadata_headers or name.lower() in {h.lower() for h in metadata_headers}
        ]
        payload: dict[str, Any] = {"headers": headers}
        if full:
            if self.payload is not None:
                payload.update(self.payload)
            else:
                raw = self.text.encode("utf-8")
                payload.update(
                    {
                        "mimeType": "text/plain",
                        "body": {
                            "size": len(raw),
                            "data": base64.urlsafe_b64encode(raw).decode().rstrip("="),
                        },
                    }
                )
        return {
            "id": self.id,
            "threadId": self.id,
            "internalDate": str(int(self.date.timestamp() * 1000)),
            "labelIds": list(self.labels),
            "payload": payload,
        }


@dataclass(frozen=True)
class SentMessage:
    """What the fake Gmail delivered, as its recipient gets it."""

    sender: str
    message: EmailMessage

    @property
    def to(self) -> str:
        return str(self.message["To"])

    @property
    def subject(self) -> str:
        return str(self.message["Subject"])

    @property
    def text(self) -> str:
        return self.message.get_content().replace("\r\n", "\n").rstrip("\n")


class FakeGmail:
    def __init__(self, google: "FakeGoogle") -> None:
        self.google = google
        self.mailboxes: dict[str, dict[str, GmailMessage]] = defaultdict(dict)
        self.requests: list[httpx.Request] = []
        self.delivered: list[SentMessage] = []
        self._faults: dict[str, deque[Failure]] = defaultdict(deque)

    def add(self, account: "GoogleAccount", message: GmailMessage) -> None:
        self.mailboxes[account.sub][message.id] = message

    def remove(self, account: "GoogleAccount", message_id: str) -> None:
        self.mailboxes[account.sub].pop(message_id, None)

    def fail(self, operation: str, failure: Failure, *, times: int = 1) -> None:
        """Fail the next `times` calls of list, metadata, full or send."""
        self._faults[operation].extend([failure] * times)

    def _fault(self, operation: str, request: httpx.Request) -> httpx.Response | None:
        faults = self._faults[operation]
        if not faults:
            return None
        failure = faults.popleft()
        if failure == "network":
            raise httpx.ConnectError("fake Gmail unreachable", request=request)
        if failure == "timeout":
            raise httpx.ReadTimeout("fake Gmail timeout", request=request)
        return httpx.Response(failure, json={"error": "fake_failure"})

    def _list(self, mailbox: dict[str, GmailMessage], request: httpx.Request) -> httpx.Response:
        params = request.url.params
        q = params.get("q", "")
        match = re.fullmatch(r'after:(\d+) -in:draft(?: "\w+")*', q)
        limit = params.get("maxResults", "20")
        if (
            match is None
            or not limit.isascii()
            or not limit.isdecimal()
            or not 1 <= int(limit) <= 20
            or params.get("includeSpamTrash", "false") != "false"
        ):
            return httpx.Response(400, json={"error": "invalid_query"})
        after = int(match.group(1))
        words = re.findall(r'"(\w+)"', q)
        matches = []
        for message in mailbox.values():
            if message.date.timestamp() <= after or EXCLUDED_LABELS.intersection(message.labels):
                continue
            searchable = f"{message.sender} {message.subject} {message.text}".casefold()
            if all(word.casefold() in searchable for word in words):
                matches.append(message)
        matches.sort(key=lambda message: message.date, reverse=True)
        result: dict[str, Any] = {"resultSizeEstimate": len(matches)}
        if matches:
            result["messages"] = [
                {"id": message.id, "threadId": message.id} for message in matches[: int(limit)]
            ]
        return httpx.Response(200, json=result)

    def _send(self, request: httpx.Request) -> httpx.Response:
        info = self.google.access_token_info(request.headers.get("authorization", "")[7:])
        if info is None:
            return httpx.Response(401, json={"error": "invalid_token"})
        if GMAIL_SEND not in info.scopes:
            return httpx.Response(403, json={"error": "insufficient_scope"})
        cut = bool(self._faults["send"]) and self._faults["send"][0] == "cut"
        if not cut and (fault := self._fault("send", request)) is not None:
            return fault
        raw = base64.urlsafe_b64decode(json.loads(request.content)["raw"])
        message = message_from_bytes(raw, policy=policy.default)
        assert isinstance(message, EmailMessage)
        self.delivered.append(SentMessage(info.account.email, message))
        if cut:
            self._faults["send"].popleft()
            raise httpx.ReadError("fake Gmail cut", request=request)
        number = len(self.delivered)
        return httpx.Response(200, json={"id": f"sent{number}", "threadId": f"sent{number}"})

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.method == "POST" and path == SEND_PATH:
            return self._send(request)
        message_id = path.removeprefix(f"{MESSAGES_PATH}/")
        mode = request.url.params.get("format")
        if request.method != "GET":
            return httpx.Response(403, json={"error": "read_only"})
        if path == MESSAGES_PATH:
            operation = "list"
        elif (
            path.startswith(f"{MESSAGES_PATH}/")
            and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", message_id)
            and mode in ("metadata", "full")
        ):
            operation = mode
        else:
            return httpx.Response(403, json={"error": "read_only"})
        authorization = request.headers.get("authorization", "")
        info = (
            self.google.access_token_info(authorization[7:])
            if authorization.lower().startswith("bearer ")
            else None
        )
        if info is None:
            return httpx.Response(401, json={"error": "invalid_token"})
        if GMAIL_READONLY not in info.scopes:
            return httpx.Response(403, json={"error": "insufficient_scope"})
        fault = self._fault(operation, request)
        if fault is not None:
            return fault
        mailbox = self.mailboxes[info.account.sub]
        if operation == "list":
            return self._list(mailbox, request)
        message = mailbox.get(message_id)
        if message is None:
            return httpx.Response(404, json={"error": "not_found"})
        return httpx.Response(
            200,
            json=message.response(
                full=operation == "full",
                metadata_headers=request.url.params.get_list("metadataHeaders"),
            ),
        )
