"""The read-only client of the calendar, with the fake Google (spec 029, T005, AC-2)."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.drive.calendar import CalendarClient, bounds, event_of, is_event_ref
from app.drive.transport import GoogleOnlyTransport
from tests.fakes.calendar import CALENDAR_READONLY, EVENTS_PATH, FakeEvent
from tests.fakes.google import WORKSPACE_ACCOUNT, FakeGoogle

PARIS = ZoneInfo("Europe/Paris")
# A Monday, 10:00 in Paris; the clocks went back the day before.
NOW = datetime(2026, 10, 26, 10, 0, tzinfo=PARIS).astimezone(UTC)
ME = {"email": "me@example.test", "self": True}


def paris(day: int, hour: int = 9, month: int = 10) -> datetime:
    return datetime(2026, month, day, hour, 0, tzinfo=PARIS)


async def search(google: FakeGoogle, period, words="", limit=20):
    token = google.issue_access_token(google.grant(WORKSPACE_ACCOUNT, (CALENDAR_READONLY,)))
    transport = GoogleOnlyTransport(httpx.MockTransport(google.handler))
    async with httpx.AsyncClient(transport=transport) as http:
        return await CalendarClient(http).search(token, words, period, NOW, limit)


async def ids(google: FakeGoogle, period, **options) -> list[str]:
    result = await search(google, period, **options)
    assert result.outcome == "found" and result.value is not None
    return [event.google_id for event in result.value]


@pytest.mark.parametrize(
    ("period", "expected"),
    [
        ("today_tomorrow", ["today0off", "this0morning", "now0on", "tomorrow"]),
        ("next_7", ["today0off", "now0on", "tomorrow", "rep_20261101", "in07"]),
        ("next_30", ["today0off", "now0on", "tomorrow", "rep_20261101", "in07", "in08"]),
        ("last_7", ["ago07", "rep_20261025", "today0off", "this0morning", "now0on"]),
        (
            "last_30",
            ["ago30", "ago08", "ago07", "rep_20261025", "today0off", "this0morning", "now0on"],
        ),
    ],
)
async def test_each_period(period, expected) -> None:
    """In the days of the calendar, even when the clocks change; a repeated event counts once for
    each date; one that lasts whole days belongs to its days."""
    google = FakeGoogle()
    google.calendar.page_size = 2  # several pages
    google.calendar.add(
        WORKSPACE_ACCOUNT,
        FakeEvent("ago31", paris(25, 23, month=9)),
        FakeEvent("ago30", paris(26, 0, month=9)),
        FakeEvent("ago08", paris(18, 12)),
        FakeEvent("ago07", paris(19, 0)),
        FakeEvent("today0off", date(2026, 10, 26)),
        FakeEvent("this0morning", paris(26, 8)),
        FakeEvent("now0on", NOW - timedelta(minutes=30)),
        FakeEvent("tomorrow", paris(27, 23)),
        FakeEvent("in07", paris(2, 23, month=11)),
        FakeEvent("in08", paris(3, 0, month=11)),
    )
    google.calendar.add_repeated(WORKSPACE_ACCOUNT, FakeEvent("rep", paris(25, 12)), 0, 7)
    assert await ids(google, period) == expected
    assert all(request.method == "GET" for request in google.calendar.requests)


async def test_ninety_days_and_another_time_zone() -> None:
    google = FakeGoogle()
    google.calendar.zones[WORKSPACE_ACCOUNT.sub] = "Pacific/Auckland"  # 22:00 on the 26th there
    google.calendar.add(
        WORKSPACE_ACCOUNT,
        FakeEvent("in", datetime(2026, 7, 28, 0, 0, tzinfo=ZoneInfo("Pacific/Auckland"))),
        FakeEvent("out", datetime(2026, 7, 27, 12, 0, tzinfo=ZoneInfo("Pacific/Auckland"))),
        FakeEvent(
            "tomorrow0there", datetime(2026, 10, 27, 23, 0, tzinfo=ZoneInfo("Pacific/Auckland"))
        ),
        FakeEvent("after0there", paris(27, 13)),
    )
    result = await search(google, "last_90")
    assert [event.google_id for event in result.value] == ["in"]
    when = result.value[0].when
    assert (when.start_date, when.start_time) == (date(2026, 7, 28), "00:00")
    assert await ids(google, "today_tomorrow") == ["tomorrow0there"]


def test_bounds_when_the_clocks_change() -> None:
    before = datetime(2026, 10, 24, 12, 0, tzinfo=PARIS)
    since, until = bounds("today_tomorrow", before, PARIS)
    assert until.astimezone(UTC) - since.astimezone(UTC) == timedelta(hours=49)


async def test_what_is_ignored() -> None:
    google = FakeGoogle()
    google.calendar.add(
        WORKSPACE_ACCOUNT,
        FakeEvent("cancelled", paris(27), status="cancelled"),
        FakeEvent("declined", paris(27), attendees=(ME | {"responseStatus": "declined"},)),
        FakeEvent("birthday", date(2026, 10, 27), extra={"eventType": "birthday"}),
        FakeEvent("office", date(2026, 10, 27), extra={"eventType": "workingLocation"}),
        FakeEvent("broken", paris(27), extra={"start": {"dateTime": "tomorrow"}}),
        FakeEvent("maybe", paris(27), attendees=(ME | {"responseStatus": "tentative"},)),
        FakeEvent(
            "someone0else",
            paris(27, 12),
            attendees=({"email": "b@example.test", "responseStatus": "declined"},),
        ),
    )
    assert await ids(google, "next_7") == ["maybe", "someone0else"]


async def test_words_are_searched_by_forge() -> None:
    """Every word, whole or as a beginning, whatever the accents; never sent to Google."""
    google = FakeGoogle()
    google.calendar.add(
        WORKSPACE_ACCOUNT,
        FakeEvent("title", paris(27, 9), summary="RÉUNIONS Dupont"),
        FakeEvent("text", paris(27, 10), summary="Point", description="<b>réunion</b> avec dupont"),
        FakeEvent(
            "person", paris(27, 11), summary="Reunion", attendees=({"displayName": "É. Dupont"},)
        ),
        FakeEvent("one0word", paris(27, 12), summary="Réunion"),
        FakeEvent("inside", paris(27, 13), summary="Préréunion Dupont"),
    )
    assert await ids(google, "next_7", words='réunion "DUPONT"') == ["title", "text", "person"]
    assert all("dupont" not in str(r.url).casefold() for r in google.calendar.requests)


async def test_the_nearest_ones_are_kept() -> None:
    google = FakeGoogle()
    google.calendar.page_size = 3
    google.calendar.add_repeated(WORKSPACE_ACCOUNT, FakeEvent("d", paris(20, 12)), *range(12))
    assert await ids(google, "last_30", limit=2) == ["d_20261024", "d_20261025"]
    assert await ids(google, "next_30", limit=2) == ["d_20261026", "d_20261027"]


@pytest.mark.parametrize(
    ("failure", "outcome"), [(403, "refused"), (500, "unreachable"), ("timeout", "unreachable")]
)
async def test_failures(failure, outcome) -> None:
    google = FakeGoogle()
    google.calendar.fail("list", failure)
    result = await search(google, "next_7")
    assert (result.outcome, result.value) == (outcome, None)


async def test_one_event_and_its_mark() -> None:
    """An event that moved is no longer the one of the reference; only `events.get` is asked."""
    google = FakeGoogle()
    google.calendar.add(WORKSPACE_ACCOUNT, FakeEvent("one", paris(27)))
    (found,) = (await search(google, "next_7")).value
    token = google.issue_access_token(google.grant(WORKSPACE_ACCOUNT, (CALENDAR_READONLY,)))
    transport = GoogleOnlyTransport(httpx.MockTransport(google.handler))
    async with httpx.AsyncClient(transport=transport) as http:
        client = CalendarClient(http)
        read = await client.event(token, found.ref)
        assert read.value is not None and read.value.ref == found.ref
        assert google.calendar.requests[-1].url.path == f"{EVENTS_PATH}/one"
        google.calendar.zones[WORKSPACE_ACCOUNT.sub] = "Asia/Tokyo"  # the same moment
        assert (await client.event(token, found.ref)).outcome == "found"
        google.calendar.add(WORKSPACE_ACCOUNT, FakeEvent("one", paris(28)))
        assert (await client.event(token, found.ref)).outcome == "gone"
        google.calendar.remove(WORKSPACE_ACCOUNT, "one")
        assert (await client.event(token, found.ref)).outcome == "gone"
        asked = len(google.calendar.requests)
        assert (await client.event(token, "../acl")).outcome == "gone"
        assert len(google.calendar.requests) == asked


@pytest.mark.parametrize(
    "raw", [None, [], {"id": "../x"}, {"id": "a", "start": {"date": "2026-01-01"}}]
)
def test_strange_events(raw) -> None:
    assert event_of(raw) is None
    assert not is_event_ref(raw)
