"""The backfill of the search terms (spec 007, plan P9, « Rattrapage »; FR-18, FR-19, FR-20).

The passages written before migration 0008 have no terms (`chunks.search_vector IS NULL`, allowed
by the constraint `NOT VALID`). The migration counted them per organization in `search_backfill`;
the worker gives them their terms, one batch at a time, when it has nothing else to do
(`Worker.backfill_one`):

- `status`: every organization's state, through `app_search_backfill_status()` (SECURITY DEFINER,
  owned by forge_dispatcher, read only), called without any context: identifiers and counters
  only;
- `run_batch`: under ONE organization (`worker_transaction`, plus an explicit filter on the
  organization), at most `batch_size` passages without terms, locked `FOR UPDATE SKIP LOCKED`
  (two workers take disjoint batches, a passage being replaced is skipped, never waited for),
  get `app_search_vector(their document's name, their headings, their text)`, the only source of
  the terms; then the passages left are counted again (partial index) and the state updated, with
  its end dated by the injected clock once none is left. One transaction: a batch is kept whole
  or not at all, and a stopped worker resumes where the last committed batch ended.

Nothing else is read nor written: no original, no call to the embedding service nor to Google, no
identifier nor vector changed (forge_worker may update the column of the terms only).

`python -m app.ingestion.search_backfill status` (T018): the state for the operator, as
forge_worker (`DATABASE_WORKER_URL`), on the selector loop: one line per organization (identifier,
passages left, end date or « en cours »), then the total. Never a name nor a text; no route, no
organization view (FR-20).
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.aio import ensure_selector_event_loop, selector_loop_factory
from app.core.clock import Clock
from app.core.config import Settings, get_settings
from app.db import tables
from app.db.context import worker_transaction
from app.db.engine import create_engine

_chunks = tables.chunks
_documents = tables.documents
_state = tables.search_backfill

_STATUS = text("SELECT organization_id, remaining, completed_at FROM app_search_backfill_status()")


@dataclass(frozen=True)
class OrganizationState:
    """The backfill of one organization: passages left, and when it ended (None: running)."""

    organization_id: UUID
    remaining: int
    completed_at: datetime | None


@dataclass(frozen=True)
class Batch:
    """One batch: the passages given their terms, and those left in the organization after it."""

    organization_id: UUID
    backfilled: int
    remaining: int


async def status(engine: AsyncEngine) -> list[OrganizationState]:
    """Every organization's state, by identifier (no context: the status function is the only
    cross-organization reading of the backfill)."""
    async with engine.begin() as connection:
        rows = (await connection.execute(_STATUS)).all()
    return [OrganizationState(row.organization_id, row.remaining, row.completed_at) for row in rows]


async def run_batch(
    engine: AsyncEngine, organization_id: UUID, *, batch_size: int, clock: Clock
) -> Batch:
    """Give their terms to at most `batch_size` passages of `organization_id`, then record what
    is left, with the time from the injected clock once nothing is left, in one transaction."""
    async with worker_transaction(engine, organization_id) as db:
        backfilled = await _fill(db.connection, organization_id, batch_size)
        # Serialize the count and update after claiming passages. At READ COMMITTED, the count's
        # new snapshot sees the batches committed by workers that held this lock before us.
        await db.connection.execute(
            select(_state.c.organization_id)
            .where(_state.c.organization_id == organization_id)
            .with_for_update()
        )
        remaining = await _recount(db.connection, organization_id)
        await _record(db.connection, organization_id, remaining, clock.now())
    return Batch(organization_id, backfilled, remaining)


async def _fill(connection: AsyncConnection, organization_id: UUID, batch_size: int) -> int:
    c, d = _chunks, _documents
    # MATERIALIZED: the batch is chosen once. Inside the UPDATE's join, a subquery could be
    # scanned again, and `SKIP LOCKED` would then skip the rows this statement already updated
    # and take others: more than `batch_size` passages.
    pending = (
        select(c.c.id)
        .where(c.c.organization_id == organization_id, c.c.search_vector.is_(None))
        .order_by(c.c.id)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
        .cte("pending")
        .prefix_with("MATERIALIZED")
    )
    # The document is read, never locked (a renaming locks the document, then its passages).
    result = await connection.execute(
        update(c)
        .where(
            c.c.organization_id == organization_id,
            c.c.id == pending.c.id,
            c.c.search_vector.is_(None),
            d.c.organization_id == c.c.organization_id,
            d.c.id == c.c.document_id,
        )
        .values(search_vector=func.app_search_vector(d.c.name, c.c.heading_path, c.c.text))
    )
    return int(result.rowcount)  # type: ignore[attr-defined]


async def _recount(connection: AsyncConnection, organization_id: UUID) -> int:
    c = _chunks
    count = await connection.execute(
        select(func.count())
        .select_from(c)
        .where(c.c.organization_id == organization_id, c.c.search_vector.is_(None))
    )
    return int(count.scalar_one())


async def _record(
    connection: AsyncConnection, organization_id: UUID, remaining: int, now: datetime
) -> None:
    s = _state
    completed_at = func.coalesce(s.c.completed_at, now) if remaining == 0 else None
    await connection.execute(
        update(s)
        .where(s.c.organization_id == organization_id)
        .values(remaining=remaining, completed_at=completed_at)
    )


# --- The operator's status command (T018) ---------------------------------------------------


def format_status(states: Sequence[OrganizationState]) -> list[str]:
    """The lines of the command: identifiers, counters and dates only."""
    lines = []
    for state in states:
        end = (
            "en cours"
            if state.completed_at is None
            else f"terminé le {state.completed_at.astimezone(UTC).isoformat(timespec='seconds')}"
        )
        lines.append(f"{state.organization_id}  restants : {state.remaining}  {end}")
    lines.append(f"Total restant : {sum(state.remaining for state in states)}")
    return lines


async def _print_status(settings: Settings, url: str) -> None:
    ensure_selector_event_loop()
    engine = create_engine(settings.model_copy(update={"database_url": url}))
    try:
        states = await status(engine)
    finally:
        await engine.dispose()
    for line in format_status(states):
        print(line)


def main(argv: Sequence[str] | None = None, settings: Settings | None = None) -> int:
    """`python -m app.ingestion.search_backfill status`: exit code 0; 1 without
    `DATABASE_WORKER_URL` (the state is readable by forge_worker only)."""
    parser = argparse.ArgumentParser(
        prog="python -m app.ingestion.search_backfill",
        description="État du rattrapage des mots des passages (spec 007).",
    )
    parser.add_argument("command", choices=["status"])
    parser.parse_args(argv)
    settings = settings if settings is not None else get_settings()
    url = settings.database_worker_url
    if not url:
        print(
            "DATABASE_WORKER_URL n'est pas défini : ajoutez-le au .env de la racine "
            "(voir .env.example).",
            file=sys.stderr,
        )
        return 1
    asyncio.run(_print_status(settings, url), loop_factory=selector_loop_factory)
    return 0


if __name__ == "__main__":
    sys.exit(main())
