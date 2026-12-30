"""One run at work at a time for a person in an organization: an analysis of the Analyst, a Mission
or a run of a workflow (spec 018, FR-14; spec 033; plan « Une exécution au travail à la fois »).

`services/analyses`, `services/missions` and `services/workflow_runs` all start here: the same lock,
then the same look at the three tables. This module imports none of them. Every query names the
person and the organization explicitly, with RLS underneath.

A run whose lease is over was cut by a crash of the server: whatever starts next ends it, and logs
its end. If nothing does, the worker ends the run of a workflow (`ingestion/workflow_expiry`, spec
020). The journal holds identifiers, closed values and numbers only.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import Table, and_, func, null, or_, select, text, update

from app.core.errors import ApiError
from app.core.llm import Catalog
from app.db import tables
from app.db.context import RequestDb
from app.schemas.audit import AuditDetailValue, AuditOutcome
from app.schemas.workflows import (
    WorkflowBlock,
    WorkflowEndedReason,
    WorkflowLimit,
    WorkflowRunStatus,
    WorkflowSource,
)
from app.services import audit, model_gateway, spending

ANALYST: Final = "analyst"
MISSION: Final = "mission"
# How long a run counts as working without a sign of life: longer than one call to the model (5
# minutes at most), before which it is extended. After a crash of the server, the person may start
# another one once it is over.
LEASE: Final = timedelta(minutes=6)
# The work of an analysis lasts 30 minutes at most (`ANALYST_MAX_MINUTES`), and one lease: this long
# after its last possible start, no stream of it can be open any more.
LAST_STREAM: Final = timedelta(minutes=30) + LEASE
APPROVAL_LIFETIME: Final = timedelta(hours=24)  # FR-18 of the 018
MAX_WAITING_RUNS: Final = 3

Work = Literal["analysis", "mission", "workflow"]

# The outcome of a run in the audit log: done, or ended as its person answered; or not completed.
RUN_OUTCOMES: Final[dict[WorkflowRunStatus, AuditOutcome]] = {
    "completed": "success",
    "empty": "success",
    "refused": "success",
    "stopped": "error",
    "expired": "error",
    "failed": "error",
    "interrupted": "error",
}
_RIGHTS_LOST: Final[tuple[WorkflowEndedReason, ...]] = (
    "access_lost",
    "model_not_allowed",
    "mail_disabled",
    "mail_not_authorized",
    "calendar_disabled",
    "calendar_not_authorized",
)


def run_in_progress() -> ApiError:
    return ApiError(409, "run_in_progress", "Another run or analysis is already at work.")


def too_many_waiting_runs() -> ApiError:
    return ApiError(409, "too_many_waiting_runs", "Too many runs are waiting for your approval.")


def owner(db: RequestDb) -> tuple[UUID, UUID]:
    if db.organization_id is None or db.user_id is None:
        raise RuntimeError("a run needs the active organization and the current user")
    return db.organization_id, db.user_id


async def lock(db: RequestDb, user_id: UUID | None = None) -> None:
    """Serializes every change to the analyses and the runs of a person in the active
    organization, until the transaction ends: the current person, or another one whose departure
    is about to end their runs. Taken before any other lock."""
    organization_id, current = owner(db)
    person = current if user_id is None else user_id
    digest = hashlib.blake2b(
        b"analyses" + organization_id.bytes + person.bytes, digest_size=8
    ).digest()
    key = int.from_bytes(digest, "big", signed=True)
    await db.connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


async def at_work(db: RequestDb, *, catalog: Catalog, now: datetime) -> Work | None:
    """What is at work for the current person, once the runs that a crash cut are ended and logged.
    The caller holds the lock."""
    if await _approved_at_work(db, tables.analyses, ANALYST, "analysis", catalog, now):
        return "analysis"
    if await _approved_at_work(db, tables.missions, MISSION, "mission", catalog, now):
        return "mission"
    if await workflow_at_work(db, catalog=catalog, now=now):
        return "workflow"
    return None


async def require_room_to_wait(db: RequestDb, *, now: datetime) -> None:
    """Three runs at most wait for the approval of the current person; one whose time is over does
    not count. The caller holds the lock: a run about to wait takes it too."""
    organization_id, user_id = owner(db)
    r = tables.workflow_runs
    statement = (
        select(func.count())
        .select_from(r)
        .where(r.c.organization_id == organization_id)
        .where(r.c.user_id == user_id)
        .where(r.c.status == "waiting")
        .where(r.c.deadline > now)
    )
    if (await db.connection.execute(statement)).scalar_one() >= MAX_WAITING_RUNS:
        raise too_many_waiting_runs()


# --- the journal of the runs of a workflow (FR-35) ---


@dataclass(frozen=True)
class EndedRun:
    """What the journal keeps of a run that is over: no name, no text (FR-35)."""

    run_id: UUID
    workflow_id: UUID
    user_id: UUID
    model_id: str
    blocks: Sequence[WorkflowBlock]
    status: WorkflowRunStatus
    limits: Sequence[WorkflowLimit]
    approvals: int
    model_calls: int | None  # these three: None if unknown
    input_tokens: int | None
    output_tokens: int | None
    cost_micros: int
    reason: WorkflowEndedReason | None = None
    failed_step: int | None = None  # its position, from 0
    source: WorkflowSource = "bases"
    emails_found: int | None = None
    emails_kept: int | None = None
    emails_read: int | None = None
    emails_partial: int | None = None
    emails_unread: int | None = None


def run_entry(run: EndedRun, catalog: Catalog) -> tuple[AuditOutcome, dict[str, AuditDetailValue]]:
    """The outcome and the details of the `workflow.run` entry of a run."""
    details: dict[str, AuditDetailValue] = {
        "user_id": str(run.user_id),
        "run_id": str(run.run_id),
        "model_id": run.model_id,
        "provider": catalog.require(run.model_id).provider,
        "blocks": ",".join(run.blocks),
        "result": run.status,
        "source": run.source,
        "limits": ",".join(run.limits),
        "approvals": run.approvals,
        "model_calls": run.model_calls,
        "input_tokens": run.input_tokens,
        "output_tokens": run.output_tokens,
        "cost_micros": run.cost_micros,
    }
    if run.source != "bases":  # of emails, or of events (spec 029, plan P8)
        details.update(
            emails_found=run.emails_found or 0,
            emails_kept=run.emails_kept or 0,
            emails_read=run.emails_read if run.emails_kept is not None else 0,
            emails_partial=run.emails_partial if run.emails_kept is not None else 0,
            emails_unread=run.emails_unread if run.emails_kept is not None else 0,
        )
    if run.reason is not None:
        details["reason"] = run.reason
    if run.failed_step is not None:
        details["failed_step"] = run.failed_step
    return "denied" if run.reason in _RIGHTS_LOST else RUN_OUTCOMES[run.status], details


async def journal_run(db: RequestDb, run: EndedRun, *, catalog: Catalog, now: datetime) -> None:
    """The entry of a run that is over, in the transaction that ends it: one for each run. A run
    stopped because its person lost the workflow has no author, whoever writes this, like one that
    expired (spec 020, FR-12): the entry of what took the workflow away has one."""
    outcome, details = run_entry(run, catalog)
    await audit.record(
        db,
        action="workflow.run",
        outcome=outcome,
        now=now,
        target_type="workflow",
        target_id=str(run.workflow_id),
        details=details,
        without_author=run.status == "stopped" and run.reason == "access_lost",
    )


# --- what is at work ---


async def _approved_at_work(
    db: RequestDb,
    a: Table,
    agent: str,
    stage: Literal["analysis", "mission"],
    catalog: Catalog,
    now: datetime,
) -> bool:
    """Whether a run of `agent`, whose plan was approved, is at work in its table `a` (spec 012,
    FR-13). One whose lease is over ends here. So is logged here the end of one that was stopped
    after its stream had died, but only once no stream can be open: until then, the end is left to
    the stream, which alone knows what was used (`close` of its service)."""
    organization_id, user_id = owner(db)
    c = tables.conversations
    of_the_conversation = and_(
        c.c.organization_id == a.c.organization_id,
        c.c.user_id == a.c.user_id,
        c.c.id == a.c.conversation_id,
    )
    unlogged = and_(
        a.c.status == "interrupted",
        a.c.finished_at.is_(None),
        a.c.expires_at <= now - LAST_STREAM,  # approved at the latest when its plan expired
    )
    mine = and_(a.c.organization_id == organization_id, a.c.user_id == user_id)
    statement = (
        select(a.c.id, a.c.lease_expires_at, c.c.model_id)
        .join(c, of_the_conversation)
        .where(mine)
        .where(or_(a.c.status == "running", unlogged))
    )
    for other in (await db.connection.execute(statement)).all():
        if other.lease_expires_at is not None and other.lease_expires_at > now:
            return True
        await db.connection.execute(
            update(a)
            .where(mine)
            .where(a.c.id == other.id)
            .values(
                status="interrupted",
                lease_expires_at=None,
                finished_at=now,
                **({"sending": null()} if "sending" in a.c else {}),  # of a Mission (spec 037)
            )
        )
        entry = catalog.require(other.model_id)
        details = model_gateway.run_details(entry, "stream", "interrupted") | {"stage": stage}
        # What it set aside stays counted (spec 013, FR-15).
        cost = await spending.counted_micros(db, other.id)
        if cost is not None:
            details["cost_micros"] = cost
        await model_gateway.journal_run(
            db, agent=agent, result="interrupted", details=details, now=now
        )
    return False


async def workflow_at_work(db: RequestDb, *, catalog: Catalog, now: datetime) -> bool:
    """The part of `at_work` about workflows. A run whose lease is over ends here. So does one that
    was stopped at work, which kept its lease (spec 020, FR-21): it is not at work any more, and
    stays « stopped », but until then its end is left to its stream."""
    organization_id, user_id = owner(db)
    r = tables.workflow_runs
    mine = and_(r.c.organization_id == organization_id, r.c.user_id == user_id)
    unlogged = and_(r.c.status == "stopped", r.c.finished_at.is_(None))
    at_work = False
    statement = select(
        r.c.id,
        func.coalesce(r.c.workflow_id, r.c.deleted_workflow_id).label("workflow_id"),
        r.c.model_id,
        r.c.blocks,
        r.c.status,
        r.c.limits,
        r.c.approvals,
        r.c.model_calls,
        r.c.input_tokens,
        r.c.output_tokens,
        r.c.spent_micros,
        r.c.reservation_id,
        r.c.lease_expires_at,
        r.c.ended_reason,
        r.c.source,
        r.c.emails_found,
        r.c.emails_kept,
    ).where(mine, or_(r.c.status == "running", unlogged))
    for other in (await db.connection.execute(statement)).all():
        if other.lease_expires_at is not None and other.lease_expires_at > now:
            at_work = at_work or other.status == "running"
            continue
        status: WorkflowRunStatus = "stopped" if other.status == "stopped" else "interrupted"
        cut = await db.connection.execute(
            update(r)
            .where(mine)
            .where(r.c.id == other.id)
            .where(r.c.status == other.status)
            .where(r.c.finished_at.is_(None))
            .values(status=status, answers=None, lease_expires_at=None, finished_at=now)
        )
        if cut.rowcount != 1:  # the worker, which does not take the lock, ended it meanwhile
            continue
        # What it set aside for the work in progress stays counted too.
        reserved = await spending.counted_micros(db, other.reservation_id)
        ended = EndedRun(
            run_id=other.id,
            workflow_id=other.workflow_id,
            user_id=user_id,
            model_id=other.model_id,
            blocks=other.blocks,
            status=status,
            limits=other.limits,
            approvals=other.approvals,
            model_calls=other.model_calls,
            input_tokens=other.input_tokens,
            output_tokens=other.output_tokens,
            cost_micros=other.spent_micros + (reserved or 0),
            reason=other.ended_reason,
            source=other.source,
            emails_found=other.emails_found,
            emails_kept=other.emails_kept,
        )
        await journal_run(db, ended, catalog=catalog, now=now)
    return at_work
