"""The runs of a workflow (spec 018; plan « Statuts d'une exécution »; FR-14, FR-33, FR-34).

A run belongs to the person who launched it, in one organization. Every query names both
explicitly, with RLS underneath: the run of anyone else, administrators included, is `not_found`,
like one that does not exist. What was launched (its steps, bases, model and maximum) never changes.

Every change starts with the lock of the person (`person_runs.lock`), taken before any other. A run
ends once: whoever ends it, `end` tells how it ended, and the caller logs it in the same
transaction. Its answers and the text that waited are erased with it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal, get_args
from uuid import UUID, uuid4

from pydantic import TypeAdapter
from sqlalchemy import insert, select, update

from app.core.errors import ApiError
from app.core.llm import Catalog
from app.db import tables
from app.db.context import RequestDb
from app.schemas.workflows import (
    WaitingRun,
    WorkflowEndedReason,
    WorkflowRunStatus,
    WorkflowStep,
)
from app.services import person_runs

EndedStatus = Literal[
    "completed", "empty", "refused", "stopped", "expired", "failed", "interrupted"
]
_ACTIVE: Final = tuple(
    status for status in get_args(WorkflowRunStatus) if status not in get_args(EndedStatus)
)
STEPS: Final[TypeAdapter[tuple[WorkflowStep, ...]]] = TypeAdapter(tuple[WorkflowStep, ...])

_runs = tables.workflow_runs


@dataclass(frozen=True)
class NewRun:
    """What a person launches. `knowledge_base_ids`: those they can read now."""

    workflow_id: UUID
    model_id: str
    steps: Sequence[WorkflowStep]
    answers: Sequence[str]
    knowledge_base_ids: Sequence[UUID]
    max_cost_micros: int


@dataclass(frozen=True)
class Run:
    id: UUID
    user_id: UUID
    workflow_id: UUID
    model_id: str
    steps: tuple[WorkflowStep, ...]
    knowledge_base_ids: tuple[UUID, ...]
    max_cost_micros: int
    status: WorkflowRunStatus
    step_index: int
    answers: tuple[str, ...] | None  # None once it is over
    spent_micros: int  # by the segments that are over
    reservation_id: UUID  # of the segment in progress, or of the wait
    approvals: int
    lease_expires_at: datetime | None
    deadline: datetime | None
    created_at: datetime


def not_found() -> ApiError:
    """A workflow or a run of anyone else, or that does not exist: nothing tells them apart."""
    return ApiError(404, "not_found", "Not found.")


async def find(db: RequestDb, run_id: UUID) -> Run:
    """The current person's run; 404 `not_found` for any other."""
    organization_id, user_id = person_runs.owner(db)
    statement = (
        select(_runs)
        .where(_runs.c.organization_id == organization_id)
        .where(_runs.c.user_id == user_id)
        .where(_runs.c.id == run_id)
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise not_found()
    return Run(
        id=row.id,
        user_id=row.user_id,
        workflow_id=row.workflow_id,
        model_id=row.model_id,
        steps=STEPS.validate_python(row.steps),
        knowledge_base_ids=tuple(row.knowledge_base_ids),
        max_cost_micros=row.max_cost_micros,
        status=row.status,
        step_index=row.step_index,
        answers=None if row.answers is None else tuple(row.answers),
        spent_micros=row.spent_micros,
        reservation_id=row.reservation_id,
        approvals=row.approvals,
        lease_expires_at=row.lease_expires_at,
        deadline=row.deadline,
        created_at=row.created_at,
    )


async def waiting(db: RequestDb) -> dict[UUID, list[WaitingRun]]:
    """The runs that wait for the current person, by workflow, the first to expire first."""
    organization_id, user_id = person_runs.owner(db)
    statement = (
        select(_runs.c.id, _runs.c.workflow_id, _runs.c.step_index, _runs.c.deadline)
        .where(_runs.c.organization_id == organization_id)
        .where(_runs.c.user_id == user_id)
        .where(_runs.c.status == "waiting")
        .order_by(_runs.c.deadline, _runs.c.id)
    )
    found: dict[UUID, list[WaitingRun]] = {}
    for row in (await db.connection.execute(statement)).all():
        run = WaitingRun(run_id=row.id, step_index=row.step_index, deadline=row.deadline)
        found.setdefault(row.workflow_id, []).append(run)
    return found


async def create(db: RequestDb, new: NewRun, *, catalog: Catalog, now: datetime) -> Run:
    """A run at work, in the transaction of its launch: 409 `run_in_progress` if anything else is
    at work, 409 `too_many_waiting_runs` if three runs wait, 404 if the workflow is not (or no
    longer) the person's. The caller sets `max_cost_micros` aside under its `reservation_id`, as
    the LAST step of the same transaction (`spending.reserve`): a refusal undoes the run."""
    await person_runs.lock(db)
    await _require_workflow(db, new.workflow_id)
    if await person_runs.at_work(db, catalog=catalog, now=now) is not None:
        raise person_runs.run_in_progress()
    await person_runs.require_room_to_wait(db, now=now)
    organization_id, user_id = person_runs.owner(db)
    run_id = uuid4()
    await db.connection.execute(
        insert(_runs).values(
            id=run_id,
            organization_id=organization_id,
            user_id=user_id,
            workflow_id=new.workflow_id,
            model_id=new.model_id,
            steps=[step.model_dump(mode="json") for step in new.steps],
            blocks=[step.block for step in new.steps],
            knowledge_base_ids=list(new.knowledge_base_ids),
            max_cost_micros=new.max_cost_micros,
            status="running",
            step_index=0,
            answers=list(new.answers),
            citations=[],
            spent_micros=0,
            reservation_id=uuid4(),
            worked_seconds=0,
            approvals=0,
            limits=[],
            lease_expires_at=now + person_runs.LEASE,
            created_at=now,
        )
    )
    return await find(db, run_id)


async def _require_workflow(db: RequestDb, workflow_id: UUID) -> None:
    organization_id, user_id = person_runs.owner(db)
    w = tables.workflows
    statement = (
        select(w.c.id)
        .where(w.c.organization_id == organization_id)
        .where(w.c.owner_user_id == user_id)
        .where(w.c.id == workflow_id)
    )
    if (await db.connection.execute(statement)).one_or_none() is None:
        raise not_found()


async def keep_running(db: RequestDb, run_id: UUID, *, now: datetime) -> bool:
    """Whether the person's run is still at work, its lease then extended: asked before each call
    to the model. False once it was stopped, ended, deleted, or replaced after its lease."""
    await person_runs.lock(db)
    organization_id, user_id = person_runs.owner(db)
    result = await db.connection.execute(
        update(_runs)
        .where(_runs.c.organization_id == organization_id)
        .where(_runs.c.user_id == user_id)
        .where(_runs.c.id == run_id)
        .where(_runs.c.status == "running")
        .values(lease_expires_at=now + person_runs.LEASE)
    )
    return result.rowcount == 1


async def end(
    db: RequestDb,
    run_id: UUID,
    status: EndedStatus,
    *,
    now: datetime,
    reason: WorkflowEndedReason | None = None,
) -> EndedStatus | None:
    """End the person's run, at work or waiting; its answers and the text that waited are erased.
    Returns how it ended, which the caller logs in this same transaction
    (`person_runs.journal_run`): « stopped », whatever `status`, if it was stopped while at work.
    None: there is no such run, or its end is already logged."""
    await person_runs.lock(db)
    organization_id, user_id = person_runs.owner(db)
    mine = (
        update(_runs)
        .where(_runs.c.organization_id == organization_id)
        .where(_runs.c.user_id == user_id)
        .where(_runs.c.id == run_id)
    )
    ended = await db.connection.execute(
        mine.where(_runs.c.status.in_(_ACTIVE)).values(
            status=status,
            ended_reason=reason,
            answers=None,
            pending=None,
            lease_expires_at=None,
            deadline=None,
            finished_at=now,
        )
    )
    if ended.rowcount == 1:
        return status
    stopped = await db.connection.execute(
        mine.where(_runs.c.status == "stopped")
        .where(_runs.c.finished_at.is_(None))
        .values(finished_at=now)
    )
    return "stopped" if stopped.rowcount == 1 else None
