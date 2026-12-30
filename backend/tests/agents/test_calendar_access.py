"""`CalendarAccess` reads only the events that the run found, as they were approved
(spec 029, T007, FR-10, FR-11, FR-17)."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.auth.dependencies import Principal
from app.core.clock import SystemClock
from app.core.mail_refs import CalendarRefs, MailRefs
from app.drive.calendar import CalendarClient, event_of
from app.drive.reading import ReadResult
from app.services.calendar_access import CalendarAccess
from app.services.calendar_connections import CalendarConnections
from app.services.google_grants import GrantConnection
from app.services.personal_access import SourceUnavailable

NOW = datetime(2026, 12, 30, 9, tzinfo=UTC)
FOUND = event_of(
    {
        "id": "raw1",
        "summary": "Point Acme",
        "start": {"dateTime": "2027-01-04T10:00:00+01:00"},
        "end": {"dateTime": "2027-01-04T11:00:00+01:00"},
        "description": "Ordre du jour",
    }
)


@pytest.fixture
async def access():
    """An access that found one event, then one that reads it, as after the approval."""
    principal, run = Principal(uuid4(), "a@example.test", "a@example.test", "A", None), uuid4()
    keys = CalendarRefs(b"a" * 32, b"b" * 32)
    grants = MagicMock(spec=CalendarConnections)
    grants.available = True
    grants.current = AsyncMock(
        return_value=GrantConnection(uuid4(), "a@example.test", "connected", b"")
    )
    grants.refresh_token = AsyncMock(return_value="refresh")
    grants.tokens = MagicMock()
    grants.tokens.get = AsyncMock(return_value="access")
    google = MagicMock(spec=CalendarClient)
    google.search.return_value = ReadResult("found", (FOUND,))
    google.event.return_value = ReadResult("found", FOUND)

    def of(items, run_id=run):
        return CalendarAccess(principal, run_id, items, grants, google, keys, SystemClock())

    (item,) = await of([]).search("point", "next_7", NOW, 20)
    return of, item, google, grants, run


async def test_found_then_read_once(access):
    of, item, google, _, run = access
    google.search.assert_awaited_once_with("access", "point", "next_7", NOW, 20)
    assert "raw1" not in str(item.email_id) + item.ref and item.characters == 20_000
    # The key of the mail opens nothing here: the two sources never mix.
    assert not MailRefs(b"a" * 32, b"b" * 32).open_ref(uuid4(), run, item.ref)
    source = of([item])
    assert await source.read(uuid4(), max_characters=60_000) is None
    text = await source.read(item.email_id, max_characters=60_000)
    assert text is not None and text.name == "Point Acme"
    ids = [p.chunk_id for p in text.passages]
    assert await source.still_citable([*ids, uuid4()]) == set(ids)
    google.event.assert_awaited_once_with("access", FOUND.ref)
    # Neither for another run, nor for an event that this one did not find.
    assert await of([item], uuid4()).read(item.email_id, max_characters=60_000) is None
    assert await of([]).read(item.email_id, max_characters=60_000) is None
    assert google.event.await_count == 1


@pytest.mark.parametrize(("outcome", "attempts"), [("unreachable", 2), ("gone", 1)])
async def test_unread(access, outcome, attempts):
    of, item, google, _, _ = access
    google.event.return_value = ReadResult(outcome)
    source = of([item])
    assert await source.read(item.email_id, max_characters=60_000) is None
    assert google.event.await_count == attempts
    assert await source.approval_events([item.email_id]) == []


async def test_refused_requires_a_new_authorization(access):
    of, item, google, grants, _ = access
    google.event.return_value = ReadResult("refused")
    with pytest.raises(SourceUnavailable, match="calendar_not_authorized"):
        await of([item]).read(item.email_id, max_characters=60_000)
    grants.to_be_renewed.assert_awaited_once()
