"""One update of the local copy (spec 054, FR-2, FR-5; ADR-0043), by the worker alone.

The first one is asked by an administrator; then one a day. The pages are all read outside a
transaction, then written in one: a failure leaves the previous copy and its date.
"""

from collections.abc import Iterator
from datetime import datetime, timedelta
from itertools import batched
from typing import Any, Final

from sqlalchemy import Text, bindparam, func, select, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import Clock
from app.db import tables
from app.db.context import request_transaction
from app.registry.client import Registry
from app.registry.reading import Listed, RegistryError

SERVERS = tables.registry_servers
STATE = tables.registry_state
AGAIN_AFTER: Final = timedelta(days=1)
# The registry may lose its data (preview): read whole again from time to time.
WHOLE_AFTER: Final = timedelta(days=30)
# The change that was being written while the previous update was read.
OVERLAP: Final = timedelta(hours=1)
# Longer, the worker stopped in the middle.
GIVEN_UP_AFTER: Final = timedelta(minutes=30)
_BATCH: Final = 500


async def run_if_due(engine: AsyncEngine, registry: Registry, clock: Clock) -> int | None:
    """How many servers were read; None: nothing to do. Raises `RegistryError` once written."""
    now = clock.now()
    started = await _start(engine, now)
    if started is None:
        return None
    since, whole = started
    try:
        changes = await registry.changes(since)
    except RegistryError as error:
        await _fail(engine, clock.now(), error.problem)
        raise
    except BaseException:  # the worker stops: the next one starts again
        async with request_transaction(engine) as db:
            await db.connection.execute(update(STATE).values(started_at=None))
        raise
    async with request_transaction(engine) as db:
        listed = [one for one in changes.servers.values() if one is not None]
        for some in batched(listed, _BATCH):
            await db.connection.execute(_written(some))
        gone = (
            SERVERS.c.name.not_in(select(func.unnest(_names(one.name for one in listed))))
            if whole
            else SERVERS.c.name.in_(
                select(func.unnest(_names(n for n, one in changes.servers.items() if one is None)))
            )
        )
        await db.connection.execute(update(SERVERS).where(gone).values(status="deleted"))
        values: dict[str, Any] = {
            "requested_at": None,
            "started_at": None,
            "problem": None,
            "failed_at": None,
            "succeeded_at": now,
        }
        if whole:
            values |= {"whole_at": now, "left_out": len(changes.servers) - len(listed)}
        await db.connection.execute(update(STATE).values(**values))
    return len(changes.servers)


def _names(names: Iterator[str]) -> Any:
    return bindparam(None, list(names), type_=ARRAY(Text))


async def _start(engine: AsyncEngine, now: datetime) -> tuple[datetime | None, bool] | None:
    """From when, and whether all of it is read; None: not now."""
    async with request_transaction(engine) as db:
        row = (
            (await db.connection.execute(select(STATE).with_for_update(skip_locked=True)))
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        if row["started_at"] is not None and now - row["started_at"] < GIVEN_UP_AFTER:
            return None
        tried = [one for one in (row["succeeded_at"], row["failed_at"]) if one is not None]
        if row["requested_at"] is None and not (tried and now - max(tried) >= AGAIN_AFTER):
            return None
        await db.connection.execute(update(STATE).values(started_at=now))
        if row["whole_at"] is None or now - row["whole_at"] >= WHOLE_AFTER:
            return None, True
        return row["succeeded_at"] - OVERLAP, False


async def _fail(engine: AsyncEngine, now: datetime, problem: str) -> None:
    async with request_transaction(engine) as db:
        await db.connection.execute(
            update(STATE).values(requested_at=None, started_at=None, failed_at=now, problem=problem)
        )


def _written(servers: tuple[Listed, ...]) -> Any:
    statement = insert(SERVERS).values(
        [
            {
                "name": one.name,
                "title": one.title,
                "description": one.description,
                "version": one.version,
                "url": one.url,
                "host": one.host,
                "needs_secret": one.needs_secret,
                "status": one.status,
                "published_at": one.published_at,
                "updated_at": one.updated_at,
            }
            for one in servers
        ]
    )
    return statement.on_conflict_do_update(
        index_elements=[SERVERS.c.name],
        set_={c.name: statement.excluded[c.name] for c in SERVERS.columns if c.name != "name"},
    )
