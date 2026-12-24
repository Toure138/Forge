"""The runs of workflows that waited for their person for more than 24 hours (spec 018, FR-18,
FR-19; plan « Qui termine quoi »): the worker ends them, so that no text and no budget is kept for
someone who does not come back.

`forge_worker` reads neither the runs nor the accounts: `app_expire_workflow_run` ends the oldest
one of any organization, erases its texts without reading them, gives its budget back to the month
it was set aside in, and tells only what the journal keeps. SKIP LOCKED: a run being approved is
left to its approval.

One run per transaction, with its entry in the journal of its organization: both, or neither. The
worker makes a pass beside its loop (`worker.Worker`), every `EXPIRY_EVERY`: it calls `expire_one`
until nothing is left. A run that fails (a damaged account, for example) still waits, and `skip`
passes over it for the rest of the pass, so that the more recent ones end all the same; a failure
that `concerns_everyone` ends the pass.
"""

from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import InterfaceError, OperationalError, ProgrammingError
from sqlalchemy.exc import TimeoutError as NoConnection
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.llm import Catalog
from app.db.context import request_transaction
from app.services import audit, spending
from app.services.person_runs import EndedRun, run_entry

EXPIRY_EVERY: Final = timedelta(minutes=5)

# So many runs that cannot be ended in one pass: the rest is left to the next one.
MAX_FAILURES: Final = 20

_EXPIRE: Final = text("SELECT * FROM app_expire_workflow_run(:now, :skip)")


def concerns_everyone(exc: Exception) -> bool:
    """The turn of the platform did not come in time, the database is out of reach, or the function
    is missing: another run would fail too. Anything else is about one run."""
    return isinstance(
        exc, (OperationalError, InterfaceError, ProgrammingError, NoConnection, OSError)
    )


async def expire_one(
    engine: AsyncEngine, *, catalog: Catalog, now: datetime, skip: int = 0
) -> UUID | None:
    """End one run whose time is over, the oldest after the `skip` first ones, which just failed;
    its organization, or None when there is none left. An error undoes everything: the run still
    waits, and cannot be approved for all that."""
    async with request_transaction(engine) as db:
        await spending.limit_waits(db)
        row = (await db.connection.execute(_EXPIRE, {"now": now, "skip": skip})).one_or_none()
        if row is None:
            return None
        ended = EndedRun(
            run_id=row.run_id,
            workflow_id=row.workflow_id,
            user_id=row.user_id,
            model_id=row.model_id,
            blocks=row.blocks,
            status="expired",
            limits=row.limits,
            approvals=row.approvals,
            model_calls=row.model_calls,
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            cost_micros=row.spent_micros,
        )
        outcome, details = run_entry(ended, catalog)
        organization_id: UUID = row.organization_id
        await db.set_organization(organization_id)
        await audit.record_without_id(  # no user: the entry has no actor
            db,
            action="workflow.run",
            outcome=outcome,
            now=now,
            target_type="workflow",
            target_id=str(row.workflow_id),
            details=details,
        )
        return organization_id
