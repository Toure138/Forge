"""Read-only Google Calendar API, on the primary calendar only (spec 029, plan P4 to P6, ADR-0032).

Two calls: `events.list` and `events.get`. Every answer is untrusted; no title, date, ID, URL or
token is logged or included in an error. The words that are searched never leave Forge: Google
does not say how it combines them (ADR-0032, G5).
"""

import asyncio
import hashlib
import re
import unicodedata
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from app.drive.plain_text import html_text
from app.drive.reading import ReadResult, read_json
from app.schemas.calendar import CalendarPeriod, EventTime

EVENTS_URL: Final = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
CALENDAR_TIMEOUT_SECONDS: Final = 7.0
SEARCH_TIMEOUT_SECONDS: Final = 20.0
MAX_ANSWER_BYTES: Final = 5 * 1024 * 1024
MAX_EVENTS: Final = 20
PAGE_SIZE: Final = 100
MAX_PAGES: Final = 20
MAX_FIELD: Final = 500
_EVENT_ID: Final = re.compile(r"[A-Za-z0-9_-]{1,1024}")
_EVENT_REF: Final = re.compile(r"[A-Za-z0-9_-]{1,1024}\.[0-9a-f]{16}")
_NOT_APPOINTMENTS: Final = frozenset({"birthday", "workingLocation"})
_DAYS: Final[dict[CalendarPeriod, int]] = {
    "next_7": 7,
    "next_30": 30,
    "last_7": 7,
    "last_30": 30,
    "last_90": 90,
}


def is_event_ref(value: object) -> bool:
    """An event ID of Google and the mark of its times, as `CalendarEvent.ref` writes them."""
    return isinstance(value, str) and _EVENT_REF.fullmatch(value) is not None


@dataclass(frozen=True, repr=False)
class Attendee:
    name: str
    email: str
    response: str
    optional: bool
    resource: bool  # a room, some equipment


@dataclass(frozen=True, repr=False)
class CalendarEvent:
    google_id: str
    title: str
    start: datetime | date  # as the calendar shows it
    end: datetime | date  # the same type; excluded
    private: bool
    place: str
    organizer: str
    attendees: tuple[Attendee, ...]
    attendees_omitted: bool
    description: str

    @property
    def ref(self) -> str:
        """An event that moved is no longer the one that was approved (FR-10)."""
        moments = "|".join(
            (m.astimezone(UTC) if isinstance(m, datetime) else m).isoformat()
            for m in (self.start, self.end)
        )
        return f"{self.google_id}.{hashlib.sha256(moments.encode()).hexdigest()[:16]}"

    @property
    def when(self) -> EventTime:
        if isinstance(self.start, datetime) and isinstance(self.end, datetime):
            return EventTime(
                start_date=self.start.date(),
                start_time=self.start.strftime("%H:%M"),
                end_date=self.end.date(),
                end_time=self.end.strftime("%H:%M"),
            )
        last = max(self.start, self.end - timedelta(days=1))
        return EventTime(start_date=self.start, start_time=None, end_date=last, end_time=None)


def _text(value: object) -> str:
    return value[:MAX_FIELD] if isinstance(value, str) else ""


def _person(value: object) -> str:
    if not isinstance(value, dict):
        return ""
    name, email = _text(value.get("displayName")), _text(value.get("email"))
    return f"{name} <{email}>" if name and email else name or email


def _moment(value: object) -> datetime | date | None:
    if not isinstance(value, dict):
        return None
    try:
        if isinstance(day := value.get("date"), str):
            return date.fromisoformat(day)
        if isinstance(moment := value.get("dateTime"), str):
            read = datetime.fromisoformat(moment)
            if read.tzinfo is None:
                read = read.replace(tzinfo=ZoneInfo(str(value.get("timeZone"))))
            read.astimezone(UTC)  # out of the calendar of the machine: refused here
            return read
    except (ValueError, OverflowError, OSError):
        # `ZoneInfoNotFoundError` is a `KeyError`: caught by the caller of an unknown time zone.
        return None
    return None


def _attendees(raw: dict[str, Any]) -> list[dict[str, Any]]:
    listed = raw.get("attendees")
    return [a for a in listed if isinstance(a, dict)] if isinstance(listed, list) else []


def _is_ignored(raw: dict[str, Any]) -> bool:
    """Cancelled, refused by the person, or not an appointment (FR-4)."""
    mine = [a.get("responseStatus") for a in _attendees(raw) if a.get("self") is True]
    return (
        raw.get("status") == "cancelled"
        or raw.get("eventType") in _NOT_APPOINTMENTS
        or "declined" in mine
    )


def event_of(raw: object) -> CalendarEvent | None:
    """The event of one answer; None when it is ignored, or not one that Forge understands."""
    if not isinstance(raw, dict) or _is_ignored(raw):
        return None
    google_id = raw.get("id")
    if not isinstance(google_id, str) or _EVENT_ID.fullmatch(google_id) is None:
        return None
    try:
        start, end = _moment(raw.get("start")), _moment(raw.get("end"))
    except KeyError:
        return None
    if start is None or end is None or isinstance(start, datetime) != isinstance(end, datetime):
        return None
    description = raw.get("description")
    return CalendarEvent(
        google_id=google_id,
        title=_text(raw.get("summary")),
        start=start,
        end=end,
        private=raw.get("visibility") in ("private", "confidential"),
        place=_text(raw.get("location")),
        organizer=_person(raw.get("organizer")),
        attendees=tuple(
            Attendee(
                name=_text(a.get("displayName")),
                email=_text(a.get("email")),
                response=_text(a.get("responseStatus")),
                optional=a.get("optional") is True,
                resource=a.get("resource") is True,
            )
            for a in _attendees(raw)
        ),
        attendees_omitted=raw.get("attendeesOmitted") is True,
        description=html_text(description) if isinstance(description, str) else "",
    )


def bounds(period: CalendarPeriod, now: datetime, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """From when to when, in days of the person's calendar: right when the clocks change."""
    today = now.astimezone(zone).date()

    def midnight(days: int) -> datetime:
        return datetime.combine(today + timedelta(days=days), time(), zone)

    if period == "today_tomorrow":
        return midnight(0), midnight(2)
    if period in ("next_7", "next_30"):
        return now, midnight(_DAYS[period] + 1)
    return midnight(-_DAYS[period]), now


def _tokens(text: str) -> list[str]:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.findall(r"\w+", plain.casefold())


def matches(event: CalendarEvent, words: Sequence[str]) -> bool:
    """Every word is in the event, whole or as the beginning of one, whatever the accents."""
    if not words:
        return True
    people = [event.organizer, *(f"{a.name} {a.email}" for a in event.attendees)]
    held = _tokens(" ".join([event.title, event.place, event.description, *people]))
    return all(any(token.startswith(word) for token in held) for word in words)


class CalendarClient:
    """The caller supplies the access token of its own grant and a Google-only HTTP client."""

    def __init__(
        self, http: httpx.AsyncClient, *, timeout_seconds: float = CALENDAR_TIMEOUT_SECONDS
    ):
        self._http = http
        self._timeout = timeout_seconds

    async def _get(
        self, token: str, url: str, params: dict[str, str | int]
    ) -> ReadResult[dict[str, Any]]:
        return await read_json(
            self._http,
            token,
            url,
            httpx.QueryParams(params),
            seconds=self._timeout,
            max_bytes=MAX_ANSWER_BYTES,
        )

    async def search(
        self, token: str, words: str, period: CalendarPeriod, now: datetime, limit: int
    ) -> ReadResult[tuple[CalendarEvent, ...]]:
        """In the order of the dates: the first ones to come, or the last ones that passed."""
        if type(limit) is not int or not 1 <= limit <= MAX_EVENTS:
            return ReadResult("unreachable")
        try:
            async with asyncio.timeout(SEARCH_TIMEOUT_SECONDS):
                return await self._search(token, _tokens(words)[:20], period, now, limit)
        except TimeoutError:
            return ReadResult("unreachable")

    async def _search(
        self, token: str, words: list[str], period: CalendarPeriod, now: datetime, limit: int
    ) -> ReadResult[tuple[CalendarEvent, ...]]:
        listed: dict[str, str | int] = {
            "singleEvents": "true",
            "orderBy": "startTime",
            "timeMin": now.isoformat(),
            "maxResults": 1,
        }
        first = await self._get(token, EVENTS_URL, listed)  # only for the time zone
        if first.value is None:
            return ReadResult(first.outcome, token_refused=first.token_refused)
        try:
            zone = ZoneInfo(str(first.value.get("timeZone")))
        except (KeyError, ValueError, OSError):
            return ReadResult("unreachable")
        since, until = bounds(period, now, zone)
        listed |= {
            "timeMin": since.isoformat(),
            "timeMax": until.isoformat(),
            "maxResults": PAGE_SIZE,
        }
        past = until == now
        found: deque[CalendarEvent] = deque(maxlen=limit)
        for _ in range(MAX_PAGES):
            page = await self._get(token, EVENTS_URL, listed)
            if page.value is None:
                return ReadResult(page.outcome, token_refused=page.token_refused)
            items = page.value.get("items", [])
            if not isinstance(items, list):
                return ReadResult("unreachable")
            for event in map(event_of, items):
                if event is None or not matches(event, words):
                    continue
                found.append(event)
                if not past and len(found) == limit:
                    return ReadResult("found", tuple(found))
            following = page.value.get("nextPageToken")
            if not isinstance(following, str) or not following:
                break
            listed["pageToken"] = following
        return ReadResult("found", tuple(found))

    async def event(self, token: str, ref: str) -> ReadResult[CalendarEvent]:
        """The event of `ref`; « gone » once deleted, refused by the person or moved."""
        if not is_event_ref(ref):
            return ReadResult("gone")
        google_id = ref.rpartition(".")[0]
        reply = await self._get(token, f"{EVENTS_URL}/{quote(google_id, safe='')}", {})
        if reply.value is None:
            return ReadResult(reply.outcome, token_refused=reply.token_refused)
        event = event_of(reply.value)
        if event is None or event.ref != ref:
            return ReadResult("gone")
        return ReadResult("found", event)
