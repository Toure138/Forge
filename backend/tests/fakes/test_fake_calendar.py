"""The fake calendar used by the tests of the calendar workflows (spec 029, T004)."""

from datetime import timedelta

import httpx

from tests.fakes.calendar import CALENDAR_READONLY, EVENTS_PATH, FakeEvent
from tests.fakes.gmail import GMAIL_READONLY
from tests.fakes.google import GMAIL_ACCOUNT, WORKSPACE_ACCOUNT, FakeGoogle

URL = f"https://www.googleapis.com{EVENTS_PATH}"


def headers(google, account=WORKSPACE_ACCOUNT, scopes=(CALENDAR_READONLY,)):
    return {"Authorization": f"Bearer {google.issue_access_token(google.grant(account, scopes))}"}


def test_pages_bounds_and_isolation() -> None:
    google = FakeGoogle()
    now, calendar = google.clock.now(), google.calendar
    calendar.page_size = 1
    hour = timedelta(hours=1)
    calendar.add(
        WORKSPACE_ACCOUNT,
        FakeEvent("after", now + 2 * hour),
        FakeEvent("under0way", now - hour / 2),
        FakeEvent("ended", now - hour),  # its end is excluded
        FakeEvent("starts0last", now + 3 * hour),  # its start is excluded
    )
    calendar.add(GMAIL_ACCOUNT, FakeEvent("other", now))
    params = {
        "singleEvents": "true",
        "orderBy": "startTime",
        "timeMin": now.isoformat(),
        "timeMax": (now + 3 * hour).isoformat(),
        "maxResults": 50,
    }
    with httpx.Client(transport=httpx.MockTransport(google.handler), headers=headers(google)) as c:
        first = c.get(URL, params=params).json()
        assert [e["id"] for e in first["items"]] == ["under0way"]
        assert first["timeZone"] == "Europe/Paris"
        assert first["items"][0]["start"]["dateTime"].endswith("+01:00")
        last = c.get(URL, params=params | {"pageToken": first["nextPageToken"]}).json()
        assert [e["id"] for e in last["items"]] == ["after"] and "nextPageToken" not in last
        assert c.get(f"{URL}/after").json()["summary"] == "Réunion"
        assert c.get(f"{URL}/other").status_code == 404


def test_read_only_and_its_own_permission() -> None:
    google = FakeGoogle()
    with httpx.Client(transport=httpx.MockTransport(google.handler)) as client:
        mine = headers(google)
        assert client.delete(f"{URL}/x", headers=mine).status_code == 403
        assert client.post(URL, headers=mine, json={}).status_code == 403
        assert client.get(URL.replace("primary", "other"), headers=mine).status_code == 403
        assert client.get(URL).status_code == 401
        wrong = headers(google, scopes=(GMAIL_READONLY,))
        assert client.get(f"{URL}/x", headers=wrong).status_code == 403
    assert len(google.calendar.requests) == 5
