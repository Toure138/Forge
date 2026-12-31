"""The context refresh of the vectors (spec 011, plan « Reprise progressive »; AC-5, AC-6, AC-8).

The documents indexed before a change of the embedding input policy keep their vectors until a
context job recomputes them from their stored passages (`Worker._refresh_context`). This module is
the operator's side, for ONE explicit organization, as forge_worker (`DATABASE_WORKER_URL`):

- `status`: how many indexed documents use each policy, how many are to refresh (another policy
  than the worker's, or marked after a renaming or an exhausted refresh), queued or running, and
  how many need a full ingestion (passages of another embedding model). Counters only;
- `enqueue`: put at most `limit` of the documents to refresh in the queue, as `context` jobs. A
  document that already has a job (content or context) keeps it: replaying the command never
  duplicates nor replaces anything. The target is the worker's policy, `raw-v1` included (going
  back to the historical input is the same operation).

`python -m app.ingestion.context_refresh status|enqueue --organization <id> [--limit N]`, on the
selector loop. Never a name nor a text; no route, no organization view.
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import ColumnElement, ScalarSelect, and_, exists, func, literal, not_, or_, select
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.aio import ensure_selector_event_loop, selector_loop_factory
from app.core.clock import Clock, SystemClock
from app.core.config import EmbeddingInputPolicy, Settings, get_settings
from app.db import tables
from app.db.context import worker_transaction
from app.db.engine import create_engine
from app.ingestion.embedder import expected_model_id

ENQUEUE_DEFAULT: Final = 100
ENQUEUE_MAX: Final = 10_000

_documents = tables.documents
_chunks = tables.chunks
_jobs = tables.ingestion_jobs


@dataclass(frozen=True)
class RefreshState:
    """The counters of one organization (documents, never their names)."""

    organization_id: UUID
    target: EmbeddingInputPolicy
    raw: int  # indexed with the historical input
    contextual: int  # indexed with the document context
    to_refresh: int  # indexed, without job, whose vectors are not those of the target
    queued: int  # context jobs waiting
    running: int  # context jobs under a lease
    to_reingest: int  # indexed with passages of another embedding model


def _other_model(organization_id: UUID, model_id: str) -> ColumnElement[bool]:
    return exists().where(
        _chunks.c.organization_id == organization_id,
        _chunks.c.document_id == _documents.c.id,
        _chunks.c.embedding_model != model_id,
    )


def _has_job(organization_id: UUID) -> ColumnElement[bool]:
    return exists().where(
        _jobs.c.organization_id == organization_id, _jobs.c.document_id == _documents.c.id
    )


def _to_refresh(
    organization_id: UUID, target: EmbeddingInputPolicy, model_id: str
) -> ColumnElement[bool]:
    """Indexed in the organization, without any job, with passages of the active model only,
    whose vectors are not those of `target` or are marked to refresh."""
    return and_(
        _documents.c.organization_id == organization_id,
        _documents.c.status == "indexed",
        _documents.c.reading == "indexed",  # no vector to make again (spec 047)
        or_(
            _documents.c.embedding_input_policy != target,
            _documents.c.embedding_context_stale.is_(True),
        ),
        not_(_has_job(organization_id)),
        not_(_other_model(organization_id, model_id)),
        exists().where(
            _chunks.c.organization_id == organization_id,
            _chunks.c.document_id == _documents.c.id,
        ),
    )


async def status(
    engine: AsyncEngine,
    organization_id: UUID,
    *,
    target: EmbeddingInputPolicy,
    model_id: str,
    now: datetime,
) -> RefreshState:
    """The counters of `organization_id` (explicit filter, plus RLS under its context)."""
    indexed = and_(
        _documents.c.organization_id == organization_id, _documents.c.status == "indexed"
    )
    context_jobs = and_(_jobs.c.organization_id == organization_id, _jobs.c.kind == "context")
    leased = and_(_jobs.c.lease_expires_at.is_not(None), _jobs.c.lease_expires_at >= now)

    def count_documents(condition: ColumnElement[bool]) -> ScalarSelect[int]:
        return select(func.count()).select_from(_documents).where(condition).scalar_subquery()

    def count_jobs(condition: ColumnElement[bool]) -> ScalarSelect[int]:
        return select(func.count()).select_from(_jobs).where(condition).scalar_subquery()

    async with worker_transaction(engine, organization_id) as db:
        row = (
            await db.connection.execute(
                select(
                    count_documents(and_(indexed, _documents.c.embedding_input_policy == "raw-v1")),
                    count_documents(
                        and_(indexed, _documents.c.embedding_input_policy == "context-v1")
                    ),
                    count_documents(_to_refresh(organization_id, target, model_id)),
                    count_jobs(and_(context_jobs, not_(leased))),
                    count_jobs(and_(context_jobs, leased)),
                    count_documents(and_(indexed, _other_model(organization_id, model_id))),
                )
            )
        ).one()
    return RefreshState(organization_id, target, *(int(value) for value in row))


async def enqueue(
    engine: AsyncEngine,
    organization_id: UUID,
    *,
    target: EmbeddingInputPolicy,
    model_id: str,
    limit: int,
    now: datetime,
) -> int:
    """Queue at most `limit` documents to refresh (oldest index first) as `context` jobs; an
    existing job of a document is kept (`ON CONFLICT DO NOTHING`). How many were queued."""
    if not 1 <= limit <= ENQUEUE_MAX:
        raise ValueError(f"limit must be between 1 and {ENQUEUE_MAX}")
    chosen = (
        select(
            func.gen_random_uuid(),
            _documents.c.organization_id,
            _documents.c.id,
            literal(0),
            literal(now),
            literal("context"),
        )
        .where(_to_refresh(organization_id, target, model_id))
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
        queued = (await db.connection.execute(statement)).all()
    return len(queued)


def format_status(state: RefreshState) -> list[str]:
    """The lines of the command: identifiers and counters only."""
    return [
        f"Organisation {state.organization_id}  politique visée : {state.target}",
        f"Documents indexés en raw-v1 : {state.raw}",
        f"Documents indexés en context-v1 : {state.contextual}",
        f"Reprises à faire : {state.to_refresh}",
        f"Reprises en file : {state.queued}",
        f"Reprises en cours : {state.running}",
        f"Documents à réingérer (autre modèle d'embeddings) : {state.to_reingest}",
    ]


async def _run(
    settings: Settings, url: str, command: str, organization_id: UUID, limit: int, clock: Clock
) -> list[str]:
    ensure_selector_event_loop()
    engine = create_engine(settings.model_copy(update={"database_url": url}))
    target = settings.embedding_input_policy
    model_id = expected_model_id(settings)
    try:
        lines = []
        if command == "enqueue":
            queued = await enqueue(
                engine,
                organization_id,
                target=target,
                model_id=model_id,
                limit=limit,
                now=clock.now(),
            )
            lines.append(f"Reprises mises en file : {queued}")
        state = await status(
            engine, organization_id, target=target, model_id=model_id, now=clock.now()
        )
        return lines + format_status(state)
    finally:
        await engine.dispose()


def main(
    argv: Sequence[str] | None = None,
    settings: Settings | None = None,
    clock: Clock | None = None,
) -> int:
    """Exit code 0; 1 without `DATABASE_WORKER_URL`; 2 for wrong arguments (argparse)."""
    parser = argparse.ArgumentParser(
        prog="python -m app.ingestion.context_refresh",
        description="Reprise des vecteurs selon la politique d'entrée (spec 011).",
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
