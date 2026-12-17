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

from app.db import tables
from app.ingestion.drive_schedule import next_sync_at, retry_delay, spread_offset
from tests.factories import World
from tests.fakes.drive import FakeDrive
from tests.ingestion.test_drive_sync import carole_mounts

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


@pytest.mark.parametrize(
    "start", [datetime(2026, 1, 12, 11, tzinfo=UTC), datetime(2026, 7, 13, 11, tzinfo=UTC)]
)
def test_every_active_mount_syncs_once_in_the_window(
    drive_world: World, fake_drive: FakeDrive, start: datetime
) -> None:
    """AC-23, FR-18: in winter and in summer, each mount is synchronized once a day between 02:00
    and 03:00 in Paris, and not at any other time."""
    world = drive_world
    fake_drive.share(world.drive.shared_folder.id, user=world.eve.email)
    mounts = [carole_mounts(world, world.drive.private_folder)]
    mounts += [
        world.mount(kb, world.drive.shared_folder, world.carole)
        for kb in (world.contrats, world.kb("Projets", world.acme, members={world.carole: "owner"}))
    ]
    world.clock.advance(seconds=(start - world.now).total_seconds())
    assert world.sync() == 3  # the first synchronizations, at once
    window = datetime(start.year, start.month, start.day, 2, tzinfo=PARIS) + timedelta(days=1)
    for day in range(2):
        opens = (window + timedelta(days=day)).astimezone(UTC)
        assert _successes(world, opens - timedelta(seconds=1)) == []
        assert _successes(world, opens + timedelta(hours=1)) == sorted(m.id for m in mounts)
        assert _successes(world, opens + timedelta(hours=12)) == []


def _successes(world: World, at: datetime) -> list[uuid.UUID]:
    """The mounts that a worker, running at `at`, synchronizes."""
    world.clock.advance(seconds=(at - world.now).total_seconds())
    world.sync()
    rows = world.mounts(world.acme)
    return sorted(mount for mount, row in rows.items() if row["last_success_at"] == at)


def test_missed_days_sync_once(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-23: the worker was stopped for three days: one synchronization, at once, then the next
    one in the next window."""
    world = drive_world
    mount = carole_mounts(world, world.drive.private_folder)
    world.sync()
    world.clock.advance(days=3)

    assert world.sync() == 1

    row = world.mounts(world.acme)[mount.id]
    assert row["last_success_at"] == world.now
    assert world.now < row["next_sync_at"] <= world.now + timedelta(days=1)
    done = [e for e in world.audit(world.acme) if e["action"] == "drive_mount.sync_completed"]
    assert len(done) == 2


def test_operator_hour_applies_and_no_org_setting_exists(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-18: the hour is the operator's (here 05:00 in Lisbon); no route nor column of an
    organization, a base or a mount sets it."""
    world = drive_world
    mount = carole_mounts(world, world.drive.private_folder)
    world.sync(drive_sync_hour=5, drive_sync_timezone="Europe/Lisbon", drive_sync_spread_minutes=1)
    due = world.mounts(world.acme)[mount.id]["next_sync_at"].astimezone(ZoneInfo("Europe/Lisbon"))
    assert (due.hour, due.minute) == (5, 0)

    for table in ("organizations", "knowledge_bases", "drive_mounts"):
        columns = set(tables.metadata.tables[table].columns.keys())
        assert not [c for c in columns if "hour" in c or "timezone" in c or "schedule" in c], table
    schema = world.client_as(world.alice, world.acme).app.openapi()  # type: ignore[attr-defined]
    written = {
        name: {*definition.get("properties", {})}
        for name, definition in schema["components"]["schemas"].items()
        if "Drive" in name or "Organization" in name or "KnowledgeBase" in name
    }
    assert written
    assert not {p for names in written.values() for p in names if "hour" in p or "timezone" in p}


def test_retry_delay_grows_up_to_six_hours() -> None:
    """FR-28, AC-26: min(2^n x 5 min, 6 h), after n failures in a row."""
    minutes = [retry_delay(n).total_seconds() / 60 for n in (0, 1, 2, 6, 7, 5_000)]
    assert minutes == [5, 10, 20, 320, 360, 360]


def test_naive_now_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        schedule(datetime(2027, 1, 15, 12, 0), MOUNTS[0])
