"""When a Drive mount syncs next (spec 006, plan « Horaire », précision 2; FR-18, AC-23), and how
long it waits after a failure of Google (FR-28, AC-26).

Pure: the clock is passed in, nothing is read from the database or the environment. Every mount
syncs once a day at `DRIVE_SYNC_HOUR` local time (`DRIVE_SYNC_TIMEZONE`), plus a fixed offset of
its own inside `DRIVE_SYNC_SPREAD_MINUTES`, so that the mounts of an installation do not all ask
Google at the same second. A mount that missed several days gets one instant, the next one: its
single row (`drive_mounts.next_sync_at`) never accumulates syncs.
"""

import hashlib
from datetime import UTC, datetime, time, timedelta
from functools import cache
from uuid import UUID
from zoneinfo import ZoneInfo

_SECONDS_PER_DAY = 24 * 60 * 60
_FIRST_RETRY = timedelta(minutes=5)
_LONGEST_RETRY = timedelta(hours=6)


@cache
def _zone(name: str) -> ZoneInfo:
    return ZoneInfo(name)


def spread_offset(mount_id: UUID, spread_minutes: int) -> timedelta:
    """The fixed offset of a mount after the sync hour: `sha256(mount_id) mod (spread * 60)`
    seconds. It depends only on the identifier, never on the process (unlike `hash()`)."""
    if spread_minutes <= 0:
        raise ValueError("spread_minutes must be positive")
    digest = hashlib.sha256(mount_id.bytes).digest()
    return timedelta(seconds=int.from_bytes(digest, "big") % (spread_minutes * 60))


def retry_delay(failures: int) -> timedelta:
    """How long to wait before asking Google again, after `failures` earlier failures in a row:
    min(2^n x 5 min, 6 h)."""
    # 2^7 x 5 min is already over 6 h: no need for the huge powers of a long outage.
    return min(_FIRST_RETRY * 2 ** min(failures, 7), _LONGEST_RETRY)


def next_sync_at(
    now: datetime, mount_id: UUID, *, hour: int, timezone: str, spread_minutes: int
) -> datetime:
    """The first instant strictly after `now` at `hour`:00 local time in `timezone`, plus the
    mount's offset, in UTC.

    The local hour is resolved by `zoneinfo` with `fold = 0`: when it does not exist (the clock
    goes forward), it is read with the offset in force before the change, so 02:00 in Paris on
    the last Sunday of March is 03:00 summer time; when it happens twice (the clock goes back),
    the first occurrence is taken. The offset is then added as elapsed time.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if not 0 <= hour <= 23:
        raise ValueError("hour must be between 0 and 23")
    zone = _zone(timezone)
    offset = spread_offset(mount_id, spread_minutes)
    # Start early enough that a large spread (more than a day) cannot skip an instant.
    day = now.astimezone(zone).date() - timedelta(
        days=int(offset.total_seconds()) // _SECONDS_PER_DAY + 1
    )
    while True:
        local_hour = datetime.combine(day, time(hour), tzinfo=zone)  # fold = 0
        instant = local_hour.astimezone(UTC) + offset
        if instant > now:
            return instant
        day += timedelta(days=1)
