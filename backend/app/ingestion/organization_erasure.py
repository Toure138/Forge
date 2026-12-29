"""Erasing the organizations whose deletion was asked fourteen days ago (spec 030, FR-10 to FR-15;
plan P5; ADR-0025).

`forge_worker` cannot read nor delete what an organization owns: `app_erase_organization` chooses
one whose date is reached, the oldest first, and erases ONE batch of it in a short transaction,
without reading any content. Once nothing is left, the directory of its originals goes, then
`app_finish_erasure` deletes its row and writes the trace: a foreign key refuses while anything
refers to it, so an erasure is never called finished when it is not.

Whatever stops the worker in the middle, the next pass goes on from there. Nothing is asked of
Google: the files belong to the persons. The worker makes a pass beside its loop
(`worker.Worker`), at its start then every `ERASURE_EVERY`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal
from uuid import UUID

import anyio
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.services.storage import OriginalStore

ERASURE_EVERY: Final = timedelta(minutes=5)
TRACE_KEPT: Final = timedelta(days=365)

_ERASE: Final = text("SELECT * FROM app_erase_organization(:now, CAST(:skip AS uuid[]))")
_FINISH: Final = text("SELECT app_finish_erasure(:organization_id, :now)")
_PURGE: Final = text("SELECT app_purge_erasures(:cutoff)")


@dataclass(frozen=True)
class Step:
    organization_id: UUID
    # `going_on`: a batch is gone, others remain. `locked`: a file is in use. `failed`: `sqlstate`.
    outcome: Literal["going_on", "locked", "failed", "erased"]
    sqlstate: str | None = None


async def next_step(
    engine: AsyncEngine, store: OriginalStore, *, now: datetime, skip: Sequence[UUID]
) -> Step | None:
    """One batch, or the end of an organization; None when no date is reached but those of
    `skip`."""
    async with engine.begin() as connection:
        row = (
            await connection.execute(_ERASE, {"now": now, "skip": [str(i) for i in skip]})
        ).one_or_none()
    if row is None:
        return None
    organization_id: UUID = row.organization_id
    if row.failure is not None:
        return Step(organization_id, "failed", row.failure)
    if not row.done:
        return Step(organization_id, "going_on")
    if await anyio.to_thread.run_sync(store.remove_organization, organization_id) == "locked":
        return Step(organization_id, "locked")
    try:
        async with engine.begin() as connection:
            await connection.execute(_FINISH, {"organization_id": organization_id, "now": now})
    except IntegrityError as error:  # something still refers to it: never called finished
        return Step(organization_id, "failed", getattr(error.orig, "sqlstate", None))
    return Step(organization_id, "erased")


async def purge_traces(engine: AsyncEngine, *, now: datetime) -> int:
    """Forget the erasures of more than a year; how many."""
    async with engine.begin() as connection:
        purged: int = (await connection.execute(_PURGE, {"cutoff": now - TRACE_KEPT})).scalar_one()
    return purged
