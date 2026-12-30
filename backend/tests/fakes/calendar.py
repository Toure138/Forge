"""A per-account primary calendar, served only through the fake Google's transport (spec 029).

Every request is recorded. Only `events.list` and `events.get` are answered, as Google documents
them: `timeMin` bounds the end of an event and `timeMax` its start, both excluded; the times are in
the time zone of the calendar; a page may be incomplete, even empty, before the next one.
"""

import re
from collections import defaultdict, deque
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any, Literal
from zoneinfo import ZoneInfo

import httpx

if TYPE_CHECKING:
    from tests.fakes.google import FakeGoogle, GoogleAccount

CALENDAR_PATH = "/calendar/v3/"
EVENTS_PATH = "/calendar/v3/calendars/primary/events"
CALENDAR_READONLY = "https://www.googleapis.com/auth/calendar.events.owned.readonly"
Failure = int | Literal["network", "timeout"]
PARAMETERS = {"singleEvents", "orderBy", "timeMin", "timeMax", "maxResults", "pageToken"}


@dataclass(frozen=True)
class FakeEvent:
    id: str
    start: datetime | date
    end: datetime | date | None = None  # one hour, or one day, by default
    summary: str | None = "Réunion"
    description: str | None = None
    location: str | None = None
    organizer: dict[str, Any] | None = None
    attendees: tuple[dict[str, Any], ...] = ()
    status: str = "confirmed"
    visibility: str = "default"
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def until(self) -> datetime | date:
        if self.end is not None:
            return self.end
        lasts = timedelta(hours=1) if isinstance(self.start, datetime) else timedelta(days=1)
        return self.start + lasts

    def response(self, zone: ZoneInfo) -> dict[str, Any]:
        def moment(value: datetime | date) -> dict[str, str]:
            if isinstance(value, datetime):
                return {"dateTime": value.astimezone(zone).isoformat(), "timeZone": zone.key}
            return {"date": value.isoformat()}

        shown = {
            "kind": "calendar#event",
            "id": self.id,
            "status": self.status,
            "visibility": self.visibility,
            "eventType": "default",
            "start": moment(self.start),
            "end": moment(self.until),
            "summary": self.summary,
            "description": self.description,
            "location": self.location,
            "organizer": self.organizer,
            "attendees": list(self.attendees) or None,
        }
        return {key: value for key, value in shown.items() if value is not None} | self.extra


class FakeCalendar:
    def __init__(self, google: "FakeGoogle") -> None:
        self.google = google
        self.zones: dict[str, str] = defaultdict(lambda: "Europe/Paris")
        self.calendars: dict[str, dict[str, FakeEvent]] = defaultdict(dict)
        self.requests: list[httpx.Request] = []
        self.page_size = 100  # the most that a page gives, whatever is asked
        self._faults: dict[str, deque[Failure]] = defaultdict(deque)

    def add(self, account: "GoogleAccount", *events: FakeEvent) -> None:
        for event in events:
            self.calendars[account.sub][event.id] = event

    def add_repeated(self, account: "GoogleAccount", event: FakeEvent, *days: int) -> None:
        """One event for each date, as `singleEvents` gives them."""
        for day in days:
            start, end = event.start + timedelta(days=day), event.until + timedelta(days=day)
            self.add(account, replace(event, id=f"{event.id}_{start:%Y%m%d}", start=start, end=end))

    def remove(self, account: "GoogleAccount", event_id: str) -> None:
        self.calendars[account.sub].pop(event_id, None)

    def fail(self, operation: str, failure: Failure, *, times: int = 1) -> None:
        """Fail the next `times` calls of list or get."""
        self._faults[operation].extend([failure] * times)

    def of(self, operation: str) -> list[httpx.Request]:
        return [r for r in self.requests if (r.url.path == EVENTS_PATH) == (operation == "list")]

    def _fault(self, operation: str, request: httpx.Request) -> httpx.Response | None:
        faults = self._faults[operation]
        if not faults:
            return None
        failure = faults.popleft()
        if failure == "network":
            raise httpx.ConnectError("fake Calendar unreachable", request=request)
        if failure == "timeout":
            raise httpx.ReadTimeout("fake Calendar timeout", request=request)
        return httpx.Response(failure, json={"error": "fake_failure"})

    def _list(self, sub: str, request: httpx.Request) -> httpx.Response:
        params, zone = request.url.params, ZoneInfo(self.zones[sub])
        refused = httpx.Response(400, json={"error": "invalid_query"})
        if not set(params) <= PARAMETERS or params.get("singleEvents") != "true":
            return refused
        if params.get("orderBy") != "startTime" or not params.get("maxResults", "").isdecimal():
            return refused
        since = datetime.fromisoformat(params["timeMin"])
        until = datetime.fromisoformat(params["timeMax"]) if "timeMax" in params else None
        if since.tzinfo is None or (until is not None and until <= since):
            return refused

        def at(value: datetime | date) -> datetime:
            if isinstance(value, datetime):
                return value.astimezone(UTC)
            return datetime.combine(value, time(), zone).astimezone(UTC)

        found = sorted(
            (
                event
                for event in self.calendars[sub].values()
                if event.status != "cancelled"
                and at(event.until) > since
                and (until is None or at(event.start) < until)
            ),
            key=lambda event: at(event.start),
        )
        begin = int(params.get("pageToken", "0"))
        size = min(int(params["maxResults"]), self.page_size)
        answer: dict[str, Any] = {
            "kind": "calendar#events",
            "timeZone": zone.key,
            "items": [event.response(zone) for event in found[begin : begin + size]],
        }
        if begin + size < len(found):
            answer["nextPageToken"] = str(begin + size)
        return httpx.Response(200, json=answer)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        event_id = path.removeprefix(f"{EVENTS_PATH}/")
        if request.method != "GET":
            return httpx.Response(403, json={"error": "read_only"})
        if path == EVENTS_PATH:
            operation = "list"
        elif path.startswith(f"{EVENTS_PATH}/") and re.fullmatch(r"[A-Za-z0-9_-]+", event_id):
            operation = "get"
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
        if CALENDAR_READONLY not in info.scopes:
            return httpx.Response(403, json={"error": "insufficient_scope"})
        fault = self._fault(operation, request)
        if fault is not None:
            return fault
        sub = info.account.sub
        if operation == "list":
            return self._list(sub, request)
        event = self.calendars[sub].get(event_id)
        if event is None:
            return httpx.Response(404, json={"error": "not_found"})
        return httpx.Response(200, json=event.response(ZoneInfo(self.zones[sub])))
