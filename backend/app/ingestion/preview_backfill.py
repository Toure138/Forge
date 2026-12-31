"""The previews of the documents indexed before they existed (spec 028, plan P7; FR-10, AC-6).

The operator's side, for ONE explicit organization, as forge_worker (`DATABASE_WORKER_URL`):

- `status`: how many illustrated documents (base documents and attached files; never those of
  Drive, of which no copy is kept) had their previews made, wait for them, or are in the queue;
- `enqueue`: put at most `limit` of them in the queue, as `previews` jobs, that the worker takes
  after every other work. A document that already has a job keeps it, and one whose previews were
  made, or could not be, is not taken again: replaying the command duplicates nothing.

`python -m app.ingestion.preview_backfill status|enqueue --organization <id> [--limit N]`, on the
selector loop. Numbers only: never a name.
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import ColumnElement, ScalarSelect, and_, exists, func, literal, not_, select
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.aio import ensure_selector_event_loop, selector_loop_factory
from app.core.clock import Clock, SystemClock
from app.core.config import Settings, get_settings
from app.db import tables
from app.db.context import worker_transaction
from app.db.engine import create_engine
from app.schemas.previews import ILLUSTRATED

ENQUEUE_DEFAULT: Final = 100
ENQUEUE_MAX: Final = 10_000

_documents = tables.documents
_jobs = tables.ingestion_jobs


@dataclass(frozen=True)
class BackfillState:
    """The counters of one organization."""

    organization_id: UUID
    illustrated: int  # indexed, whose pages can be shown
    made: int  # tried once, whatever it gave
    to_make: int  # without any job
    queued: int
    running: int


def _illustrated(organization_id: UUID) -> ColumnElement[bool]:
    return and_(
        _documents.c.organization_id == organization_id,
        _documents.c.status == "indexed",
        _documents.c.drive_item_id.is_(None),
        _documents.c.reading == "indexed",  # never a file read at once (spec 047)
        _documents.c.media_type.in_(sorted(ILLUSTRATED)),
    )


def _to_make(organization_id: UUID) -> ColumnElement[bool]:
    return and_(
        _illustrated(organization_id),
        _documents.c.previews_made_at.is_(None),
        not_(
            exists().where(
                _jobs.c.organization_id == organization_id, _jobs.c.document_id == _documents.c.id
            )
        ),
    )


async def status(engine: AsyncEngine, organization_id: UUID, *, now: datetime) -> BackfillState:
    illustrated = _illustrated(organization_id)
    waiting = and_(_jobs.c.organization_id == organization_id, _jobs.c.kind == "previews")
    leased = and_(_jobs.c.lease_expires_at.is_not(None), _jobs.c.lease_expires_at >= now)

    def count_documents(condition: ColumnElement[bool]) -> ScalarSelect[int]:
        return select(func.count()).select_from(_documents).where(condition).scalar_subquery()

    def count_jobs(condition: ColumnElement[bool]) -> ScalarSelect[int]:
        return select(func.count()).select_from(_jobs).where(condition).scalar_subquery()

    async with worker_transaction(engine, organization_id) as db:
        row = (
            await db.connection.execute(
                select(
                    count_documents(illustrated),
                    count_documents(and_(illustrated, _documents.c.previews_made_at.is_not(None))),
                    count_documents(_to_make(organization_id)),
                    count_jobs(and_(waiting, not_(leased))),
                    count_jobs(and_(waiting, leased)),
                )
            )
        ).one()
    return BackfillState(organization_id, *(int(value) for value in row))


async def enqueue(engine: AsyncEngine, organization_id: UUID, *, limit: int, now: datetime) -> int:
    """Queue at most `limit` documents, the oldest index first. How many were queued."""
    if not 1 <= limit <= ENQUEUE_MAX:
        raise ValueError(f"limit must be between 1 and {ENQUEUE_MAX}")
    chosen = (
        select(
            func.gen_random_uuid(),
            _documents.c.organization_id,
            _documents.c.id,
            literal(0),
            literal(now),
            literal("previews"),
        )
        .where(_to_make(organization_id))
        .order_by(_documents.c.indexed_at, _documents.c.id)
        .limit(limit)
    )
    statement = (
        upsert(_jobs)
        .from_select(
            ["id", "organization_id", "document_id", "attempts", "created_at", "kind"], chosen
        )
        .on_conflict_do_nothing(index_elements=[_jobs.c.document_id])
        .returning(_jobs.c.id)
    )
    async with worker_transaction(engine, organization_id) as db:
        return len((await db.connection.execute(statement)).all())


def format_status(state: BackfillState) -> list[str]:
    return [
        f"Organisation {state.organization_id}",
        f"Documents illustrés indexés : {state.illustrated}",
        f"Aperçus faits : {state.made}",
        f"Aperçus à faire : {state.to_make}",
        f"Aperçus en file : {state.queued}",
        f"Aperçus en cours : {state.running}",
    ]


async def _run(
    settings: Settings, url: str, command: str, organization_id: UUID, limit: int, clock: Clock
) -> list[str]:
    ensure_selector_event_loop()
    engine = create_engine(settings.model_copy(update={"database_url": url}))
    try:
        lines = []
        if command == "enqueue":
            queued = await enqueue(engine, organization_id, limit=limit, now=clock.now())
            lines.append(f"Documents mis en file : {queued}")
        return lines + format_status(await status(engine, organization_id, now=clock.now()))
    finally:
        await engine.dispose()


def main(
    argv: Sequence[str] | None = None,
    settings: Settings | None = None,
    clock: Clock | None = None,
) -> int:
    """Exit code 0; 1 without `DATABASE_WORKER_URL`; 2 for wrong arguments (argparse)."""
    parser = argparse.ArgumentParser(
        prog="python -m app.ingestion.preview_backfill",
        description="Aperçus des documents indexés avant eux (spec 028).",
    )
    parser.add_argument("command", choices=["status", "enqueue"])
    parser.add_argument("--organization", type=UUID, required=True)
    parser.add_argument("--limit", type=int, default=ENQUEUE_DEFAULT)
    args = parser.parse_args(argv)
    if not 1 <= args.limit <= ENQUEUE_MAX:
        parser.error(f"--limit doit être compris entre 1 et {ENQUEUE_MAX}")
    settings = settings if settings is not None else get_settings()
    url = settings.database_worker_url
    if not url:
        print(
            "DATABASE_WORKER_URL n'est pas défini : ajoutez-le au .env de la racine "
            "(voir .env.example).",
            file=sys.stderr,
        )
        return 1
    lines = asyncio.run(
        _run(
            settings,
            url,
            args.command,
            args.organization,
            args.limit,
            clock if clock is not None else SystemClock(),
        ),
        loop_factory=selector_loop_factory,
    )
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
