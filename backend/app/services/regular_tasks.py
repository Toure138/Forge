"""The regular tasks (spec 063, plan « Serveur »; ADR-0048): a plan that its person approved, done
again at fixed dates.

A task belongs to one person, in one organization: every query names both, with RLS underneath, and
that of anyone else is `regular_task_not_found`, like one that does not exist. What was agreed to
never changes: the plan, the model, a maximum cost for each time, and `terms`, a digest of the bases
with their levels and of the models with their providers. Anything else than that pauses the task
(`api/regular_runs.py`). The journal holds identifiers and closed words, never the request.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final
from uuid import UUID, uuid4

from sqlalchemy import and_, delete, func, insert, or_, select, update

from app.agents.mission.crew import Crew
from app.core.authz import KbContext, OrgContext
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb
from app.regular.schedule import next_after
from app.schemas.missions import MissionOffer, MissionPlan
from app.schemas.regular_tasks import (
    PauseReason,
    RegularTaskChange,
    RegularTaskStatus,
    RegularTaskView,
    Schedule,
)
from app.services import audit, missions, person_runs
from app.services.conversations import visible
from app.services.missions import Mission

MOST: Final = 10  # of one person, paused ones included
MOST_UNREAD: Final = 5  # results that nobody opened: Forge stops spending

_tasks = tables.regular_tasks


def not_found() -> ApiError:
    return ApiError(404, "regular_task_not_found", "No such regular task.")


def mission_not_regular() -> ApiError:
    return ApiError(
        409, "mission_not_regular", "This mission cannot be done again without its person."
    )


def already_regular() -> ApiError:
    return ApiError(409, "already_regular", "This mission is already done again regularly.")


def too_many() -> ApiError:
    return ApiError(409, "too_many_regular_tasks", "There are too many regular tasks.")


@dataclass(frozen=True)
class RegularTask:
    id: UUID
    conversation_id: UUID | None
    request: str
    plan: MissionPlan
    model_id: str
    automatic: bool
    terms: str
    max_cost_micros: int
    schedule: Schedule
    status: RegularTaskStatus
    reason: PauseReason | None
    next_at: datetime
    last_at: datetime | None


def terms_of(readable: Sequence[KbContext], crew: Crew) -> str:
    """What an agreement is about, beside the plan and its cost: who receives which bases."""
    agreed = {
        "bases": sorted([str(base.knowledge_base_id), base.level] for base in readable),
        "models": sorted([entry.id, entry.provider] for entry in crew.entries),
    }
    return hashlib.sha256(json.dumps(agreed, sort_keys=True).encode()).hexdigest()


def agreement(terms: str, offer: MissionOffer) -> str:
    """`terms` with the cost: what the page of a Mission that is over shows, and sends back."""
    return hashlib.sha256(f"{terms} {micros_of(offer)}".encode()).hexdigest()


def micros_of(offer: MissionOffer) -> int:
    return round(offer.max_cost_usd * 1_000_000)


# --- reading ---


def _mine(db: RequestDb) -> Any:
    organization_id, user_id = person_runs.owner(db)
    return and_(_tasks.c.organization_id == organization_id, _tasks.c.user_id == user_id)


def _from_row(row: Any) -> RegularTask:
    return RegularTask(
        id=row.id,
        conversation_id=row.conversation_id,
        request=row.request,
        plan=MissionPlan.model_validate(row.plan),
        model_id=row.model_id,
        automatic=row.automatic,
        terms=row.terms,
        max_cost_micros=row.max_cost_micros,
        schedule=Schedule(
            cadence=row.cadence,
            weekday=row.weekday,
            month_day=row.month_day,
            at_minute=row.at_minute,
            timezone=row.timezone,
        ),
        status=row.status,
        reason=row.reason,
        next_at=row.next_at,
        last_at=row.last_at,
    )


async def find(db: RequestDb, task_id: UUID, *, lock: bool = False) -> RegularTask | None:
    statement = select(_tasks).where(_mine(db), _tasks.c.id == task_id)
    if lock:
        statement = statement.with_for_update()
    row = (await db.connection.execute(statement)).one_or_none()
    return None if row is None else _from_row(row)


async def mine(
    db: RequestDb, ctx: OrgContext, *, now: datetime, retention_days: int
) -> list[RegularTaskView]:
    """Those of the current person: the next one first, the paused ones last."""
    c = tables.conversations
    alive = select(c.c.id).where(visible(ctx, now, retention_days)).scalar_subquery()
    statement = (
        select(_tasks, _tasks.c.conversation_id.in_(alive).label("is_there"))
        .where(_mine(db))
        .order_by(_tasks.c.status, _tasks.c.next_at, _tasks.c.id)
    )
    return [
        _view(_from_row(row), is_there=bool(row.is_there))
        for row in (await db.connection.execute(statement)).all()
    ]


def _view(task: RegularTask, *, is_there: bool) -> RegularTaskView:
    return RegularTaskView(
        id=task.id,
        request=task.request,
        schedule=task.schedule,
        status=task.status,
        reason=task.reason,
        next_at=task.next_at if task.status == "active" else None,
        last_at=task.last_at,
        conversation_id=task.conversation_id if is_there else None,
        max_cost_usd=task.max_cost_micros / 1_000_000,
    )


async def comes_from(db: RequestDb, mission_id: UUID) -> bool:
    """Whether a regular task of the current person was made from this Mission."""
    return mission_id in await origins(db, [mission_id])


async def origins(db: RequestDb, mission_ids: Sequence[UUID]) -> frozenset[UUID]:
    """Those of these Missions that a regular task of the current person was made from."""
    statement = select(_tasks.c.first_mission_id).where(
        _mine(db), _tasks.c.first_mission_id.in_(mission_ids)
    )
    return frozenset((await db.connection.execute(statement)).scalars())


async def unread(db: RequestDb, task_id: UUID) -> int:
    """How many of its results nobody opened."""
    m = tables.missions
    organization_id, user_id = person_runs.owner(db)
    statement = (
        select(func.count())
        .select_from(m)
        .where(m.c.organization_id == organization_id, m.c.user_id == user_id)
        .where(m.c.regular_task_id == task_id, m.c.unseen)
    )
    return (await db.connection.execute(statement)).scalar_one()


# --- writing ---


async def _record(
    db: RequestDb,
    action: audit.AuditAction,
    task_id: UUID,
    *,
    now: datetime,
    **details: str,
) -> None:
    await audit.record(
        db,
        action=action,
        outcome="success",
        now=now,
        target_type="agent",
        target_id=missions.AGENT_NAME,
        details={"regular_task_id": str(task_id), **details},
    )


async def create(
    db: RequestDb,
    mission: Mission,
    schedule: Schedule,
    *,
    terms: str,
    max_cost_micros: int,
    now: datetime,
) -> UUID:
    """From a Mission of the current person that they approve now, or approved before; its results
    go to the same conversation. The route checked the bases, the model and the cost."""
    await person_runs.lock(db)
    if not missions.can_be_regular(mission):
        raise mission_not_regular()
    if mission.regular_task_id is not None or await comes_from(db, mission.id):
        raise already_regular()
    count = select(func.count()).select_from(_tasks).where(_mine(db))
    if (await db.connection.execute(count)).scalar_one() >= MOST:
        raise too_many()
    organization_id, user_id = person_runs.owner(db)
    task_id = uuid4()
    await db.connection.execute(
        insert(_tasks).values(
            id=task_id,
            organization_id=organization_id,
            user_id=user_id,
            first_mission_id=mission.id,
            conversation_id=mission.conversation_id,
            request=mission.full_request,
            plan=mission.plan.model_dump(mode="json"),
            model_id=mission.model_id,
            automatic=mission.automatic,
            terms=terms,
            max_cost_micros=max_cost_micros,
            status="active",
            next_at=next_after(schedule, now),
            created_at=now,
            **schedule.model_dump(),
        )
    )
    await _record(db, "agent.regular_created", task_id, now=now, cadence=schedule.cadence)
    return task_id


async def _set(db: RequestDb, task_id: UUID, **values: Any) -> None:
    await db.connection.execute(
        update(_tasks).where(_mine(db), _tasks.c.id == task_id).values(claimed_until=None, **values)
    )


async def change(db: RequestDb, task_id: UUID, body: RegularTaskChange, *, now: datetime) -> None:
    """Another rhythm, a pause, or its end. The next date is always counted from now: what was
    missed during a pause is not caught up."""
    task = await find(db, task_id, lock=True)
    if task is None:
        raise not_found()
    schedule, status = body.schedule or task.schedule, body.status or task.status
    await _set(
        db,
        task_id,
        status=status,
        reason=None if status == "active" else task.reason or "person",
        next_at=next_after(schedule, now),
        **schedule.model_dump(),
    )
    if status == "active" and task.reason == "unread":  # they are back: counted again from here
        m = tables.missions
        organization_id, user_id = person_runs.owner(db)
        await db.connection.execute(
            update(m)
            .where(m.c.organization_id == organization_id, m.c.user_id == user_id)
            .where(m.c.regular_task_id == task_id, m.c.unseen)
            .values(unseen=False)
        )
    if status == "paused" and task.status == "active":
        await _record(db, "agent.regular_paused", task_id, now=now, reason="person")


async def delete_one(db: RequestDb, task_id: UUID, *, now: datetime) -> None:
    """Its results stay, and so does a Mission at work."""
    gone = await db.connection.execute(delete(_tasks).where(_mine(db), _tasks.c.id == task_id))
    if gone.rowcount != 1:
        raise not_found()
    await _record(db, "agent.regular_ended", task_id, now=now)


async def pause(db: RequestDb, task_id: UUID, reason: PauseReason, *, now: datetime) -> None:
    """Forge stops it before a run, without anything read nor spent."""
    await _set(db, task_id, status="paused", reason=reason)
    await _record(db, "agent.regular_paused", task_id, now=now, reason=reason)


async def skip(db: RequestDb, task: RegularTask, *, now: datetime) -> None:
    """This date is passed over; the next one stays."""
    await _set(db, task.id, next_at=next_after(task.schedule, now))


async def started(
    db: RequestDb, task: RegularTask, conversation_id: UUID, *, now: datetime
) -> None:
    await _set(
        db,
        task.id,
        next_at=next_after(task.schedule, now),
        last_at=now,
        conversation_id=conversation_id,
    )


async def conversation_of(
    db: RequestDb, ctx: OrgContext, task: RegularTask, *, now: datetime, retention_days: int
) -> UUID | None:
    """Where its results go, if it is still in the history of its person."""
    if task.conversation_id is None:
        return None
    c = tables.conversations
    statement = select(c.c.id).where(
        c.c.id == task.conversation_id, visible(ctx, now, retention_days)
    )
    found: UUID | None = (await db.connection.execute(statement)).scalar_one_or_none()
    return found


async def something_waits(db: RequestDb, conversation_id: UUID, *, now: datetime) -> bool:
    """Whether a plan or questions wait there for the person: another Mission would abandon it."""
    m = tables.missions
    organization_id, user_id = person_runs.owner(db)
    statement = (
        select(m.c.id)
        .where(m.c.organization_id == organization_id, m.c.user_id == user_id)
        .where(m.c.conversation_id == conversation_id, m.c.expires_at > now)
        .where(or_(m.c.status == "pending", m.c.status == "asking"))
    )
    return (await db.connection.execute(statement.limit(1))).first() is not None
