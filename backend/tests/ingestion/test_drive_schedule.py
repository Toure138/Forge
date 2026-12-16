"""Daily synchronisation hour of a Drive mount (spec 006, T009; plan « Horaire », précision 2;
FR-18, AC-23).

`next_sync_at(now, mount_id, …)` is the first instant strictly after `now` at
`DRIVE_SYNC_HOUR` local time (`DRIVE_SYNC_TIMEZONE`, `zoneinfo`) plus a fixed offset per mount,
`sha256(mount_id) mod (spread * 60)` seconds: every mount syncs once a day inside the window
`[hour, hour + spread)`, always at the same minute. On the days the clock changes, the local
instant is resolved by `zoneinfo` with `fold = 0`: the last Sunday of March, 02:00 to 02:59 do not
exist in Paris and the window becomes 03:00 to 03:59 (summer time); the last Sunday of October,
02:00 to 02:59 happen twice and the first occurrence is taken.
"""

import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.ingestion.drive_schedule import next_sync_at, spread_offset

PARIS = ZoneInfo("Europe/Paris")
MOUNTS = [uuid.uuid5(uuid.NAMESPACE_URL, f"forge-test-mount-{n}") for n in range(200)]


def schedule(now: datetime, mount_id: uuid.UUID, *, hour: int = 2, spread: int = 60) -> datetime:
    return next_sync_at(now, mount_id, hour=hour, timezone="Europe/Paris", spread_minutes=spread)


@pytest.mark.parametrize(
    ("now", "offset_hours"),
    [
        pytest.param(datetime(2027, 1, 15, 12, 0, tzinfo=UTC), 1, id="hiver"),
        pytest.param(datetime(2027, 7, 15, 12, 0, tzinfo=UTC), 2, id="ete"),
    ],
)
def test_daily_window_in_paris(now: datetime, offset_hours: int) -> None:
    instants = [schedule(now, mount_id) for mount_id in MOUNTS]
    for instant in instants:
        assert instant.tzinfo is UTC
        local = instant.astimezone(PARIS)
        assert local.date() == now.date() + timedelta(days=1)
        assert local.utcoffset() == timedelta(hours=offset_hours)
        # Between 02:00 and 03:00 local, never before 02:00.
        assert local.hour == 2
    # The offsets spread the mounts over the whole hour, not on one minute.
    minutes = {instant.astimezone(PARIS).minute for instant in instants}
    assert min(minutes) < 10
    assert max(minutes) >= 50
    assert len(minutes) > 30


@pytest.mark.parametrize(
    ("now", "local_hour", "offset_hours", "utc_hour"),
    [
        # Sunday 28 March 2027: 02:00 CET becomes 03:00 CEST; 02:00 to 02:59 do not exist.
        pytest.param(datetime(2027, 3, 27, 12, 0, tzinfo=UTC), 3, 2, 1, id="mars"),
        # Sunday 31 October 2027: 03:00 CEST becomes 02:00 CET; 02:00 to 02:59 happen twice, the
        # first occurrence (still summer time, UTC+2) is taken.
        pytest.param(datetime(2027, 10, 30, 12, 0, tzinfo=UTC), 2, 2, 0, id="octobre"),
    ],
)
def test_change_of_hour_days(
    now: datetime, local_hour: int, offset_hours: int, utc_hour: int
) -> None:
    day = now.date() + timedelta(days=1)
    for mount_id in MOUNTS:
        instant = schedule(now, mount_id)
        local = instant.astimezone(PARIS)
        assert local.date() == day
        assert local.hour == local_hour
        assert local.utcoffset() == timedelta(hours=offset_hours)
        assert instant.hour == utc_hour
        assert instant.minute * 60 + instant.second == spread_offset(mount_id, 60).seconds
    # The day after, the window is 02:00 to 02:59 again.
    after = schedule(
        datetime.combine(day, datetime.min.time(), UTC) + timedelta(hours=12), MOUNTS[0]
    )
    assert after.astimezone(PARIS).hour == 2


def test_spread_offset_is_stable_per_mount() -> None:
    mount_id = MOUNTS[0]
    offset = spread_offset(mount_id, 60)
    assert timedelta(0) <= offset < timedelta(minutes=60)
    # Same mount, any day, any season: the same minute and second after the hour.
    for now in (
        datetime(2027, 1, 15, 12, 0, tzinfo=UTC),
        datetime(2027, 4, 2, 23, 59, tzinfo=UTC),
        datetime(2027, 7, 15, 0, 1, tzinfo=UTC),
        datetime(2028, 2, 29, 6, 0, tzinfo=UTC),
    ):
        local = schedule(now, mount_id).astimezone(PARIS)
        assert local - local.replace(minute=0, second=0, microsecond=0) == offset
    # The offset depends only on the identifier and the spread, never on the process.
    assert spread_offset(uuid.UUID(str(mount_id)), 60) == offset
    assert len({spread_offset(other, 60) for other in MOUNTS}) > 150
    # A smaller spread keeps every offset inside it.
    assert all(spread_offset(other, 5) < timedelta(minutes=5) for other in MOUNTS)
    # The operator's hour applies.
    local = schedule(datetime(2027, 1, 15, 12, 0, tzinfo=UTC), mount_id, hour=23).astimezone(PARIS)
    assert local.hour == 23
    assert local.date() == datetime(2027, 1, 15).date()


def test_next_sync_is_strictly_in_the_future() -> None:
    mount_id = MOUNTS[0]
    first = schedule(datetime(2027, 1, 15, 12, 0, tzinfo=UTC), mount_id)
    # Exactly at the instant: the next one is the day after.
    assert schedule(first, mount_id) == first + timedelta(days=1)
    # One second before: this very instant.
    assert schedule(first - timedelta(seconds=1), mount_id) == first
    # Several missed days: one instant only, the next one.
    late = first + timedelta(days=5, hours=3)
    assert schedule(late, mount_id) == first + timedelta(days=6)
    # A `now` in another timezone means the same instant.
    assert schedule(first.astimezone(PARIS), mount_id) == first + timedelta(days=1)


def test_naive_now_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        schedule(datetime(2027, 1, 15, 12, 0), MOUNTS[0])
