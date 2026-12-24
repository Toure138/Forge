"""The workflows of a person (spec 018, T005; plan « Contrat API », « Droits et confidentialité »;
FR-1 to FR-6, FR-27, FR-35).

A workflow is private: every query names the organization and its owner explicitly, with RLS
underneath. For anyone else, administrators included, it is `not_found`, like one that does not
exist. It gives no right on its bases: only a base being added must be readable, and one that is
out of reach since then is shown without its name.

No name, instruction nor question goes to a log: the audit entries hold the names of the fields
and two numbers. Every change starts with the lock of the person (`person_runs.lock`), which also
serializes their launches.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final
from uuid import UUID, uuid4

from sqlalchemy import Row, delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from app.core.authz import OrgContext, knowledge_base_not_found
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import Catalog
from app.db import tables
from app.db.context import RequestDb
from app.schemas.audit import AuditAction, AuditDetailValue
from app.schemas.workflows import (
    WorkflowDetail,
    WorkflowInput,
    WorkflowKnowledgeBase,
    WorkflowStep,
    WorkflowSummary,
    broken_rule,
)
from app.services import audit, knowledge_bases, model_gateway, person_runs, workflow_runs

MAX_WORKFLOWS: Final = 50  # per person and organization

_workflows = tables.workflows
_plugged = tables.workflow_knowledge_bases


def too_many_workflows() -> ApiError:
    return ApiError(409, "too_many_workflows", "You have reached the maximum number of workflows.")


def _require_possible(body: WorkflowInput) -> None:
    """FR-5: 422 `invalid_workflow`, with the rule broken and the step to change."""
    refusal = broken_rule(body.steps)
    if refusal is not None:
        raise ApiError(422, "invalid_workflow", "These steps cannot follow.", workflow=refusal)


# --- reading ---


async def list_mine(db: RequestDb) -> list[WorkflowSummary]:
    """The workflows of the current person, by name, each with its runs that wait for them."""
    organization_id, user_id = person_runs.owner(db)
    statement = (
        select(_workflows.c.id, _workflows.c.name, _workflows.c.description)
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.owner_user_id == user_id)
        .order_by(_workflows.c.name, _workflows.c.id)
    )
    rows = (await db.connection.execute(statement)).all()
    waiting = await workflow_runs.waiting(db)
    return [
        WorkflowSummary(
            id=row.id,
            name=row.name,
            description=row.description,
            waiting_runs=waiting.get(row.id, []),
        )
        for row in rows
    ]


async def _row(db: RequestDb, workflow_id: UUID) -> Row[Any]:
    """The current person's workflow; 404 `not_found` for any other."""
    organization_id, user_id = person_runs.owner(db)
    statement = (
        select(_workflows)
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.owner_user_id == user_id)
        .where(_workflows.c.id == workflow_id)
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise workflow_runs.not_found()
    return row


async def _plugged_ids(db: RequestDb, workflow_id: UUID) -> list[UUID]:
    """The bases plugged into a workflow of the current person, readable or not."""
    organization_id, user_id = person_runs.owner(db)
    statement = (
        select(_plugged.c.knowledge_base_id)
        .where(_plugged.c.organization_id == organization_id)
        .where(_plugged.c.owner_user_id == user_id)
        .where(_plugged.c.workflow_id == workflow_id)
        .order_by(_plugged.c.knowledge_base_id)
    )
    return list((await db.connection.execute(statement)).scalars())


async def get(db: RequestDb, ctx: OrgContext, workflow_id: UUID) -> WorkflowDetail:
    """The whole workflow, for its owner. A base they can no longer read has no name, whatever the
    reason (FR-27); it comes after the others."""
    row = await _row(db, workflow_id)
    plugged = await _plugged_ids(db, workflow_id)
    readable = {
        base.knowledge_base_id: base.name
        for base in await knowledge_bases.readable_now(db, ctx, plugged)
    }
    plugged.sort(key=lambda base: (base not in readable, readable.get(base, "")))
    return WorkflowDetail(
        id=row.id,
        name=row.name,
        description=row.description,
        waiting_runs=(await workflow_runs.waiting(db)).get(row.id, []),
        default_model_id=row.default_model_id,
        knowledge_bases=[
            WorkflowKnowledgeBase(id=base, name=readable.get(base)) for base in plugged
        ],
        steps=list(workflow_runs.STEPS.validate_python(row.steps)),
    )


@dataclass(frozen=True)
class Launchable:
    """What a launch takes from a workflow; `knowledge_base_ids`: all of those plugged into it."""

    id: UUID
    name: str
    default_model_id: str | None
    steps: tuple[WorkflowStep, ...]
    knowledge_base_ids: list[UUID]


async def to_launch(db: RequestDb, workflow_id: UUID) -> Launchable:
    row = await _row(db, workflow_id)
    return Launchable(
        id=row.id,
        name=row.name,
        default_model_id=row.default_model_id,
        steps=workflow_runs.STEPS.validate_python(row.steps),
        knowledge_base_ids=await _plugged_ids(db, workflow_id),
    )


# --- writing ---


async def _record(
    db: RequestDb,
    action: AuditAction,
    workflow_id: UUID,
    *,
    step_count: int,
    knowledge_base_count: int,
    now: datetime,
    fields: Sequence[str] = (),
    run_id: UUID | None = None,
) -> None:
    """FR-35: the names of the fields that changed, and the size of the workflow; `run_id`: the run
    at work when it was deleted, if any."""
    details: dict[str, AuditDetailValue] = {"fields": ",".join(sorted(fields))} if fields else {}
    details |= {"step_count": step_count, "knowledge_base_count": knowledge_base_count}
    if run_id is not None:
        details["run_id"] = str(run_id)
    await audit.record(
        db,
        action=action,
        outcome="success",
        now=now,
        target_type="workflow",
        target_id=str(workflow_id),
        details=details,
    )


async def _plug(db: RequestDb, workflow_id: UUID, bases: Sequence[UUID], now: datetime) -> None:
    """Plug `bases`, just checked as readable. One deleted meanwhile (foreign key) answers as a
    base that does not exist: the workflow itself cannot go, its owner's lock is held."""
    organization_id, user_id = person_runs.owner(db)
    rows = [
        {
            "organization_id": organization_id,
            "owner_user_id": user_id,
            "workflow_id": workflow_id,
            "knowledge_base_id": knowledge_base_id,
            "created_at": now,
        }
        for knowledge_base_id in bases
    ]
    try:
        await db.connection.execute(insert(_plugged), rows)
    except IntegrityError:
        raise knowledge_base_not_found() from None


def _steps(body: WorkflowInput) -> list[dict[str, Any]]:
    return [step.model_dump(mode="json") for step in body.steps]


async def create(
    db: RequestDb,
    ctx: OrgContext,
    body: WorkflowInput,
    *,
    catalog: Catalog,
    settings: Settings,
    now: datetime,
) -> WorkflowDetail:
    """FR-1 to FR-5: a private workflow of the current person, on bases they can read now
    (otherwise the answer of the first one that is not, `knowledge_bases.require_readable`)."""
    _require_possible(body)
    await person_runs.lock(db)
    organization_id, user_id = person_runs.owner(db)
    owned = (
        select(func.count())
        .select_from(_workflows)
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.owner_user_id == user_id)
    )
    if (await db.connection.execute(owned)).scalar_one() >= MAX_WORKFLOWS:
        raise too_many_workflows()
    await knowledge_bases.require_readable(db, ctx, body.knowledge_base_ids, now=now)
    if body.default_model_id is not None:
        await _check_model(
            db,
            body.default_model_id,
            None,
            catalog=catalog,
            settings=settings,
            action="workflow.created",
            now=now,
        )
    workflow_id = uuid4()
    await db.connection.execute(
        insert(_workflows).values(
            id=workflow_id,
            organization_id=organization_id,
            owner_user_id=user_id,
            name=body.name,
            description=body.description,
            default_model_id=body.default_model_id,
            steps=_steps(body),
            created_at=now,
            updated_at=now,
        )
    )
    await _plug(db, workflow_id, body.knowledge_base_ids, now)
    await _record(
        db,
        "workflow.created",
        workflow_id,
        step_count=len(body.steps),
        knowledge_base_count=len(body.knowledge_base_ids),
        now=now,
    )
    return await get(db, ctx, workflow_id)


async def _check_model(
    db: RequestDb,
    model_id: str,
    workflow_id: UUID | None,
    *,
    catalog: Catalog,
    settings: Settings,
    action: AuditAction,
    now: datetime,
) -> None:
    """FR-13: allowed, available, and paid at a known price, since the maximum cost of a run is
    announced. Whether it is permitted for confidential bases is checked at each launch."""
    await model_gateway.check_default_model(
        db,
        model_id,
        catalog=catalog,
        settings=settings,
        requires_known_price=True,
        action=action,
        target_type="workflow",
        target_id=workflow_id,
        now=now,
    )


async def change(
    db: RequestDb,
    ctx: OrgContext,
    workflow_id: UUID,
    body: WorkflowInput,
    *,
    catalog: Catalog,
    settings: Settings,
    now: datetime,
) -> WorkflowDetail:
    """Replace the workflow by `body`. Only a base ADDED must be readable now: one already plugged
    may stay or go, even out of reach (FR-27). Only a new default model is checked. Without a
    difference, nothing is written. A run at work or waiting keeps the steps it was launched
    with."""
    await person_runs.lock(db)
    current = await _row(db, workflow_id)
    _require_possible(body)
    plugged = await _plugged_ids(db, workflow_id)
    added = [base for base in body.knowledge_base_ids if base not in plugged]
    removed = [base for base in plugged if base not in body.knowledge_base_ids]
    wanted = {
        "name": body.name,
        "description": body.description,
        "default_model_id": body.default_model_id,
        "steps": _steps(body),
    }
    values = {field: new for field, new in wanted.items() if new != getattr(current, field)}
    if not values and not added and not removed:
        return await get(db, ctx, workflow_id)

    await knowledge_bases.require_readable(db, ctx, added, now=now)
    if body.default_model_id is not None and "default_model_id" in values:
        await _check_model(
            db,
            body.default_model_id,
            workflow_id,
            catalog=catalog,
            settings=settings,
            action="workflow.updated",
            now=now,
        )
    organization_id, user_id = person_runs.owner(db)
    await db.connection.execute(
        update(_workflows)
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.owner_user_id == user_id)
        .where(_workflows.c.id == workflow_id)
        .values(**values, updated_at=now)
    )
    if removed:
        await db.connection.execute(
            delete(_plugged)
            .where(_plugged.c.organization_id == organization_id)
            .where(_plugged.c.owner_user_id == user_id)
            .where(_plugged.c.workflow_id == workflow_id)
            .where(_plugged.c.knowledge_base_id.in_(removed))
        )
    if added:
        await _plug(db, workflow_id, added, now)
    await _record(
        db,
        "workflow.updated",
        workflow_id,
        fields=[*values, *(["knowledge_base_ids"] if added or removed else [])],
        step_count=len(body.steps),
        knowledge_base_count=len(body.knowledge_base_ids),
        now=now,
    )
    return await get(db, ctx, workflow_id)


async def delete_workflow(
    db: RequestDb, workflow_id: UUID, *, catalog: Catalog, now: datetime
) -> None:
    """Delete the workflow, its links to the bases and its runs (`ON DELETE CASCADE`). What was set
    aside for its runs that wait is given back, and their end logged, before they go (FR-19). The
    entry names the run at work, whose stream logs the end later."""
    await person_runs.lock(db)
    row = await _row(db, workflow_id)
    plugged = await _plugged_ids(db, workflow_id)
    unlogged = await workflow_runs.before_delete(db, workflow_id, catalog=catalog, now=now)
    organization_id, user_id = person_runs.owner(db)
    await db.connection.execute(
        delete(_workflows)
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.owner_user_id == user_id)
        .where(_workflows.c.id == workflow_id)
    )
    await _record(
        db,
        "workflow.deleted",
        workflow_id,
        step_count=len(row.steps),
        knowledge_base_count=len(plugged),
        now=now,
        run_id=unlogged,
    )
