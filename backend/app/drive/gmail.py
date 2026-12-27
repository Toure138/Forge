"""Read-only Gmail API (spec 023, plan P4, ADR-0019).

Search uses list and metadata only. Full messages are retrieved explicitly by an approved ID.
All responses are untrusted; no text, ID, URL or token is logged or included in an error.
"""

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal

import httpx

MESSAGES_URL: Final = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
GMAIL_TIMEOUT_SECONDS: Final = 7.0
MAX_MESSAGE_BYTES: Final = 5 * 1024 * 1024
MAX_EMAILS: Final = 20
_METADATA_CONCURRENCY: Final = 5
_GMAIL_ID: Final = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_EXCLUDED_LABELS: Final = frozenset({"DRAFT", "SPAM", "TRASH"})

GmailOutcome = Literal["found", "gone", "refused", "unreachable"]


@dataclass(frozen=True)
class GmailResult[T]:
    outcome: GmailOutcome
    value: T | None = field(default=None, repr=False)
    token_refused: bool = False


@dataclass(frozen=True, repr=False)
class GmailMetadata:
    gmail_id: str
    sender: str
    subject: str
    date: datetime


def is_gmail_id(value: object) -> bool:
    return isinstance(value, str) and _GMAIL_ID.fullmatch(value) is not None


def search_query(words: str, since: datetime) -> str:
    """The only query Forge sends: epoch seconds, no drafts, and at most twenty literal words."""
    terms = re.findall(r"\w+", words.lower())[:20]
    return " ".join(
        [f"after:{int(since.timestamp())} -in:draft", *(f'"{word[:50]}"' for word in terms)]
    )


def internal_date(message: dict[str, Any]) -> datetime | None:
    """Google's internal date, never the sender's Date header."""
    raw = message.get("internalDate")
    if not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal():
        return None
    try:
        return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=int(raw))
    except (ValueError, OverflowError):
        return None


def message_headers(message: dict[str, Any]) -> dict[str, str]:
    payload = message.get("payload")
    headers = payload.get("headers") if isinstance(payload, dict) else None
    if not isinstance(headers, list):
        return {}
    values: dict[str, str] = {}
    for header in headers:
        if isinstance(header, dict):
            name, value = header.get("name"), header.get("value")
            if isinstance(name, str) and isinstance(value, str):
                values.setdefault(name.lower(), value[:500])
    return values


def _status(code: int) -> GmailOutcome:
    if code == 404:
        return "gone"
    if code in (401, 403):
        return "refused"
    return "unreachable"


def _message_status(message: dict[str, Any], gmail_id: str) -> GmailOutcome:
    labels = message.get("labelIds", [])
    if message.get("id") != gmail_id or not isinstance(message.get("payload"), dict):
        return "unreachable"
    if not isinstance(labels, list) or not all(isinstance(label, str) for label in labels):
        return "unreachable"
    return "gone" if _EXCLUDED_LABELS.intersection(labels) else "found"


class GmailClient:
    """The caller supplies the access token of its own grant and a Google-only HTTP client."""

    def __init__(self, http: httpx.AsyncClient, *, timeout_seconds: float = GMAIL_TIMEOUT_SECONDS):
        self._http = http
        self._timeout = timeout_seconds

    async def _get(
        self, token: str, url: str, params: httpx.QueryParams
    ) -> GmailResult[dict[str, Any]]:
        try:
            async with asyncio.timeout(self._timeout):
                async with self._http.stream(
                    "GET",
                    url,
                    params=params,
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=self._timeout,
                    follow_redirects=False,
                ) as response:
                    if response.status_code != 200:
                        return GmailResult(
                            _status(response.status_code), token_refused=response.status_code == 401
                        )
                    body = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=65_536):
                        if len(body) + len(chunk) > MAX_MESSAGE_BYTES:
                            return GmailResult("unreachable")
                        body.extend(chunk)
                    data = json.loads(body)
        except (httpx.HTTPError, TimeoutError, ValueError, RecursionError):
            return GmailResult("unreachable")
        if not isinstance(data, dict):
            return GmailResult("unreachable")
        return GmailResult("found", data)

    async def metadata(self, token: str, gmail_id: str) -> GmailResult[GmailMetadata]:
        if not is_gmail_id(gmail_id):
            return GmailResult("gone")
        params = httpx.QueryParams(
            {"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]}
        )
        response = await self._get(token, f"{MESSAGES_URL}/{gmail_id}", params)
        if response.value is None:
            return GmailResult(response.outcome, token_refused=response.token_refused)
        message = response.value
        outcome = _message_status(message, gmail_id)
        if outcome != "found":
            return GmailResult(outcome)
        date = internal_date(message)
        if date is None:
            return GmailResult("unreachable")
        headers = message_headers(message)
        return GmailResult(
            "found",
            GmailMetadata(gmail_id, headers.get("from", ""), headers.get("subject", ""), date),
        )

    async def search(
        self, token: str, words: str, since: datetime, limit: int
    ) -> GmailResult[tuple[GmailMetadata, ...]]:
        if type(limit) is not int or not 1 <= limit <= MAX_EMAILS:
            return GmailResult("unreachable")
        try:
            async with asyncio.timeout(self._timeout):
                return await self._search(token, words, since, limit)
        except TimeoutError:
            return GmailResult("unreachable")

    async def _search(
        self, token: str, words: str, since: datetime, limit: int
    ) -> GmailResult[tuple[GmailMetadata, ...]]:
        params = httpx.QueryParams({"q": search_query(words, since), "maxResults": limit})
        reply = await self._get(token, MESSAGES_URL, params)
        if reply.value is None:
            return GmailResult(reply.outcome, token_refused=reply.token_refused)
        found = reply.value.get("messages", [])
        if not isinstance(found, list):
            return GmailResult("unreachable")
        ids = list(
            dict.fromkeys(
                item["id"]
                for item in found[:limit]
                if isinstance(item, dict) and is_gmail_id(item.get("id"))
            )
        )
        slots = asyncio.Semaphore(_METADATA_CONCURRENCY)

        async def read_metadata(gmail_id: str) -> GmailResult[GmailMetadata]:
            async with slots:
                return await self.metadata(token, gmail_id)

        results = await asyncio.gather(*(read_metadata(gmail_id) for gmail_id in ids))
        if any(result.outcome == "refused" for result in results):
            return GmailResult(
                "refused",
                token_refused=all(
                    result.token_refused for result in results if result.outcome == "refused"
                ),
            )
        if any(result.outcome == "unreachable" for result in results):
            return GmailResult("unreachable")
        emails = sorted(
            (
                result.value
                for result in results
                if result.value is not None and result.value.date >= since
            ),
            key=lambda email: email.date,
            reverse=True,
        )
        return GmailResult("found", tuple(emails[:limit]))

    async def message(self, token: str, gmail_id: str) -> GmailResult[dict[str, Any]]:
        if not is_gmail_id(gmail_id):
            return GmailResult("gone")
        params = httpx.QueryParams({"format": "full"})
        reply = await self._get(token, f"{MESSAGES_URL}/{gmail_id}", params)
        if reply.value is None:
            return reply
        outcome = _message_status(reply.value, gmail_id)
        return reply if outcome == "found" else GmailResult(outcome)
