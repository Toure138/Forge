"""The runs of a workflow (spec 018; plan « Statuts d'une exécution »; FR-14, FR-33, FR-34).

A run belongs to the person who launched it, in one organization. Every query names both
explicitly, with RLS underneath: the run of anyone else, administrators included, is `not_found`,
like one that does not exist. What was launched (its steps, bases, model and maximum) never changes.

Every change starts with the lock of the person (`person_runs.lock`), taken before any other. A run
ends once: whoever ends it, `end` tells how it ended, and the caller logs it in the same
transaction. Its answers and the text that waited are erased with it. A run whose workflow is
deleted while it works is stopped and detached from it: it exists for its stream and for the worker
only, until its end is written (spec 020, plan P4). One ended because its person lost the workflow
looks missing to them too, whatever took it away (`Run.taken_back`).

A run that waits (`wait`) keeps identifiers, sizes and at most a verified text (`Held`): neither the
name nor a passage of a document. The rest of its budget is set aside for as long. `approve` puts it
back to work, once, for what was shown. `end_waits` ends it without such an answer, and gives this
rest back.

What the launch announces is an `Offer`, worked out in the same way for the screen and for the
launch itself: its fingerprint says whether the person agreed to the same thing (FR-12).
"""

import hashlib
import json
import logging
import math
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, get_args
from uuid import UUID, uuid4

from pydantic import TypeAdapter
from sqlalchemy import Row, and_, insert, or_, select, text, update

from app.agents.blocks.limits import Limits
from app.agents.blocks.write import AccessLost, WrittenText
from app.agents.workflow.context import DocumentRead, Found, Held
from app.agents.workflow.cost import check_answers, documents_at_most, maximum_micros
from app.agents.workflow.personal import FoundItems
from app.core.authz import (
    KbContext,
    OrganizationPermission,
    permission_denied,
    permissions_now,
)
from app.core.errors import ApiError
from app.core.llm import Catalog, ModelEntry
from app.db import tables
from app.db.context import RequestDb
from app.schemas.calendar import CalendarLaunch
from app.schemas.mail import MailLaunch
from app.schemas.search import Citation
from app.schemas.workflows import (
    MAX_SHORT_ANSWER_LENGTH,
    ApprovalRequest,
    AskStep,
    WaitingRun,
    WorkflowEndedReason,
    WorkflowLimit,
    WorkflowRunStatus,
    WorkflowSource,
    WorkflowStep,
)
from app.services import person_runs, spending, workflow_access
from app.services.conversations import citation_reference
from app.services.person_runs import EndedRun
from app.services.personal_access import ItemCitation, SourceUnavailable
from app.services.spending import Rest, SpendingUnavailable
from app.services.workflow_access import Access

logger = logging.getLogger("forge.agents")

EndedStatus = Literal[
    "completed", "empty", "refused", "stopped", "expired", "failed", "interrupted"
]
_ACTIVE: Final = tuple(
    status for status in get_args(WorkflowRunStatus) if status not in get_args(EndedStatus)
)
STEPS: Final[TypeAdapter[tuple[WorkflowStep, ...]]] = TypeAdapter(tuple[WorkflowStep, ...])

# A wait, and one hour more than its deadline: whoever ends it may be late.
_WAIT_LIFETIME: Final = person_runs.APPROVAL_LIFETIME + timedelta(hours=1)
_HELD: Final = TypeAdapter(Held)
_ITEM_CITATIONS: Final = TypeAdapter(tuple[ItemCitation, ...])

_runs = tables.workflow_runs


@dataclass(frozen=True)
class Offer:
    """What a person agrees to: the steps, the bases they can read now, the model and the most the
    run can cost. `revision`: a number drawn at random, new each time the steps change."""

    revision: UUID
    steps: tuple[WorkflowStep, ...]
    knowledge_bases: Sequence[KbContext]
    entry: ModelEntry
    max_documents: int
    max_cost_micros: int
    personal: MailLaunch | CalendarLaunch | None = None

    @property
    def reads_without_approval(self) -> bool:
        """FR-10: documents are read, and paid for, without the list being shown before."""
        blocks = [step.block for step in self.steps]
        return "read" in blocks and "approve" not in blocks[: blocks.index("read")]

    @property
    def fingerprint(self) -> str:
        """Of all that is agreed to; nothing about the bases out of reach. The `revision` stands
        for the steps: whoever received the workflow could otherwise check a guess about an
        instruction that they are not shown (spec 020, plan P6)."""
        agreed: dict[str, Any] = {
            "revision": str(self.revision),
            "knowledge_bases": sorted(
                [str(base.knowledge_base_id), base.level] for base in self.knowledge_bases
            ),
            "model_id": self.entry.id,
            "max_cost_micros": self.max_cost_micros,
        }
        if self.personal is not None:
            mail = isinstance(self.personal, MailLaunch)
            agreed["mail_level" if mail else "calendar_level"] = self.personal.level
        return hashlib.sha256(json.dumps(agreed, sort_keys=True).encode()).hexdigest()


def offer(
    revision: UUID,
    steps: tuple[WorkflowStep, ...],
    readable: Sequence[KbContext],
    entry: ModelEntry,
    limits: Limits,
    *,
    personal: MailLaunch | CalendarLaunch | None = None,
) -> Offer:
    """`readable`: at least one base. `limits`: those of the operator."""
    return Offer(
        revision,
        steps,
        readable,
        entry,
        documents_at_most(steps, limits),
        maximum_micros(entry, steps, limits),
        personal,
    )


def launch_changed() -> ApiError:
    return ApiError(
        409, "launch_changed", "The workflow, its knowledge bases or its cost have changed."
    )


def require_answers(steps: Sequence[WorkflowStep], answers: Sequence[str]) -> None:
    """422 unless `answers` has one text for each question of `steps`, in order: not empty if the
    question is required, short if it is a short one; then if they are too long together."""
    questions = [q for step in steps if isinstance(step, AskStep) for q in step.questions]
    if len(answers) != len(questions) or any(
        (question.required and not answer)
        or (question.kind == "short" and len(answer) > MAX_SHORT_ANSWER_LENGTH)
        for question, answer in zip(questions, answers, strict=True)
    ):
        raise ApiError(422, "invalid_answers", "An answer is missing or too long.")
    check_answers(steps, answers)


@dataclass(frozen=True)
class NewRun:
    """What a person launches. `knowledge_base_ids`: those they can read now."""

    workflow_id: UUID
    model_id: str
    steps: Sequence[WorkflowStep]
    answers: Sequence[str]
    knowledge_base_ids: Sequence[UUID]
    max_cost_micros: int
    source: WorkflowSource = "bases"


@dataclass(frozen=True)
class Usage:
    """What a run has done so far, all its segments together: numbers and closed values only. The
    counters: None if unknown."""

    step_index: int
    spent_micros: int
    model_calls: int | None
    input_tokens: int | None
    output_tokens: int | None
    limits: tuple[WorkflowLimit, ...]


@dataclass(frozen=True)
class Run:
    id: UUID
    user_id: UUID
    workflow_id: UUID
    detached: bool  # its workflow is deleted
    model_id: str
    steps: tuple[WorkflowStep, ...]
    knowledge_base_ids: tuple[UUID, ...]
    max_cost_micros: int
    status: WorkflowRunStatus
    ended_reason: WorkflowEndedReason | None
    held: Held | None  # while it waits
    citations: tuple[UUID, ...]  # the passages that its result cites, in order, once it is over
    answers: tuple[str, ...] | None  # None once it is over
    usage: Usage  # of the segments that are over
    worked_seconds: int  # by them: a wait does not count
    reservation_id: UUID  # of the segment in progress, or of the wait
    approvals: int
    lease_expires_at: datetime | None
    deadline: datetime | None
    created_at: datetime
    source: WorkflowSource = "bases"
    item_citations: tuple[ItemCitation, ...] = ()
    emails_found: int | None = None
    emails_kept: int | None = None

    @property
    def taken_back(self) -> bool:
        """Ended by `end_for_withdrawal`. A run that had ended before stays its person's (FR-13)."""
        return self.status == "stopped" and self.ended_reason == "access_lost"


def not_found() -> ApiError:
    """A workflow or a run of anyone else, or that does not exist: nothing tells them apart."""
    return ApiError(404, "not_found", "Not found.")


async def find(db: RequestDb, run_id: UUID) -> Run:
    """The current person's run; 404 `not_found` for any other, once its workflow is deleted, or if
    it was ended because they lost it: the cause cannot be told from the answer."""
    run = await look(db, run_id)
    if run is None or run.detached or run.taken_back:
        raise not_found()
    return run


async def look(db: RequestDb, run_id: UUID) -> Run | None:
    """The same for its stream, which also finds the run of a workflow deleted or taken back; None
    for any other, or once the worker erased it."""
    organization_id, user_id = person_runs.owner(db)
    statement = (
        select(_runs)
        .where(_runs.c.organization_id == organization_id)
        .where(_runs.c.user_id == user_id)
        .where(_runs.c.id == run_id)
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        return None
    return Run(
        id=row.id,
        user_id=row.user_id,
        workflow_id=row.workflow_id or row.deleted_workflow_id,
        detached=row.workflow_id is None,
        model_id=row.model_id,
        steps=STEPS.validate_python(row.steps),
        knowledge_base_ids=tuple(row.knowledge_base_ids),
        max_cost_micros=row.max_cost_micros,
        status=row.status,
        ended_reason=row.ended_reason,
        held=None if row.pending is None else _HELD.validate_python(row.pending),
        citations=tuple(UUID(citation["chunk_id"]) for citation in row.citations),
        answers=None if row.answers is None else tuple(row.answers),
        usage=Usage(
            step_index=row.step_index,
            spent_micros=row.spent_micros,
            model_calls=row.model_calls,
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            limits=tuple(row.limits),
        ),
        worked_seconds=row.worked_seconds,
        reservation_id=row.reservation_id,
        approvals=row.approvals,
        lease_expires_at=row.lease_expires_at,
        deadline=row.deadline,
        created_at=row.created_at,
        source=row.source,
        emails_found=row.emails_found,
        emails_kept=row.emails_kept,
        item_citations=_ITEM_CITATIONS.validate_python(row.citations)
        if row.source != "bases"
        else (),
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
    at work, 409 `too_many_waiting_runs` if three runs wait, 404 if the person may not (or no
    longer) launch the workflow, 403 `permission_denied` if they lost `workflows:use` while they
    waited for the lock (R3): both are read under the lock of the workflow, which whoever takes it
    back waits for (spec 020, FR-12). The caller sets `max_cost_micros` aside under its
    `reservation_id`, as the LAST step of the same transaction (`spending.reserve`): a refusal
    undoes the run."""
    await person_runs.lock(db)
    await _require_access(db, new.workflow_id)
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
            source=new.source,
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


async def _require_access(db: RequestDb, workflow_id: UUID) -> None:
    """404 unless the person may launch the workflow now, 403 if they lost `workflows:use`."""
    permissions, access = await _access_now(db, workflow_id)
    if access is None:
        raise not_found()
    if "workflows:use" not in permissions:
        raise permission_denied()
    if "workflow:launch" not in access.actions:
        raise not_found()


async def _access_now(
    db: RequestDb, workflow_id: UUID
) -> tuple[frozenset[OrganizationPermission], Access | None]:
    """The permissions of the person, and what they may do with the workflow. The caller holds
    their lock, which a departure takes first; the workflow is locked here, for a use: a share
    taken back, a new owner or a deletion comes before, and is seen, or waits. The answer stays
    true until the transaction ends."""
    organization_id, user_id = person_runs.owner(db)
    await workflow_access.lock(db, organization_id, workflow_id, "use")
    permissions = await permissions_now(db, organization_id, user_id)
    access = await workflow_access.read(db, organization_id, user_id, permissions, workflow_id)
    return permissions, access


async def keep_running(
    db: RequestDb, run_id: UUID, *, now: datetime, step_index: int | None = None
) -> bool:
    """Whether the person's run is still at work, its lease then extended: asked before each call
    to the model. False once it was stopped, ended, deleted, or replaced after its lease.
    `step_index`: the step at work, to show to whoever comes back."""
    await person_runs.lock(db)
    organization_id, user_id = person_runs.owner(db)
    result = await db.connection.execute(
        update(_runs)
        .where(_runs.c.organization_id == organization_id)
        .where(_runs.c.user_id == user_id)
        .where(_runs.c.id == run_id)
        .where(_runs.c.status == "running")
        .values(
            lease_expires_at=now + person_runs.LEASE,
            **({} if step_index is None else {"step_index": step_index}),
        )
    )
    return result.rowcount == 1


async def end(
    db: RequestDb,
    run_id: UUID,
    status: EndedStatus,
    *,
    now: datetime,
    reason: WorkflowEndedReason | None = None,
    usage: Usage | None = None,
    citations: Sequence[Citation] = (),
    item_citations: Sequence[ItemCitation] = (),
) -> EndedStatus | None:
    """End the person's run, at work or waiting; its answers and the text that waited are erased.
    `usage`: what it did, told by its stream; `citations`: those of the result shown, kept as
    references only, to open its sources.
    Returns how it ended, which the caller logs in this same transaction
    (`person_runs.journal_run`): « stopped », whatever `status`, if it was stopped while at work.
    None: there is no such run (any more), or its end is already logged."""
    await person_runs.lock(db)
    organization_id, user_id = person_runs.owner(db)
    mine = (
        update(_runs)
        .where(_runs.c.organization_id == organization_id)
        .where(_runs.c.user_id == user_id)
        .where(_runs.c.id == run_id)
    )
    done: dict[str, Any] = {} if usage is None else _columns(usage)
    ended = await db.connection.execute(
        mine.where(_runs.c.status.in_(_ACTIVE)).values(
            **done,
            citations=_ITEM_CITATIONS.dump_python(tuple(item_citations), mode="json")
            if item_citations
            else [citation_reference(citation) for citation in citations],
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
        .values(**done, lease_expires_at=None, finished_at=now)
    )
    return "stopped" if stopped.rowcount == 1 else None


def _columns(usage: Usage) -> dict[str, Any]:
    return asdict(usage) | {"limits": list(usage.limits)}


def ended_run(
    run: Run,
    status: EndedStatus,
    usage: Usage,
    *,
    reason: WorkflowEndedReason | None = None,
    failed_step: int | None = None,
    readings: Sequence[DocumentRead] | None = None,
) -> EndedRun:
    """What the journal keeps of `run`."""
    if readings is None and run.held is not None and run.held.readings:
        readings = run.held.readings
    emails_read: int | None = None
    emails_partial: int | None = None
    emails_unread: int | None = None
    if readings is not None:
        emails_read = sum(d.reading == "full" for d in readings)
        emails_partial = sum(d.reading == "partial" for d in readings)
        emails_unread = sum(d.reading == "unread" for d in readings)
    elif run.source != "bases" and usage.model_calls == 0:
        emails_read = emails_partial = 0
        emails_unread = run.emails_kept or 0
    return EndedRun(
        run_id=run.id,
        workflow_id=run.workflow_id,
        user_id=run.user_id,
        model_id=run.model_id,
        blocks=[step.block for step in run.steps],
        status=status,
        limits=usage.limits,
        approvals=run.approvals,
        model_calls=usage.model_calls,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cost_micros=usage.spent_micros,
        reason=reason,
        failed_step=failed_step,
        source=run.source,
        emails_found=run.emails_found,
        emails_kept=run.emails_kept,
        emails_read=emails_read,
        emails_partial=emails_partial,
        emails_unread=emails_unread,
    )


# --- a run that waits (FR-16, FR-18, FR-19) ---


async def wait(
    db: RequestDb,
    run: Run,
    held: Held,
    usage: Usage,
    *,
    spent_micros: int,
    worked: timedelta,
    now: datetime,
) -> bool:
    """`run`, at work, waits for its person from the step `usage.step_index`, for 24 hours: what it
    `held`, all that it has done, and the time it `worked` since its start or its last approval.
    `spent_micros` of what was set aside for it are used, the rest is set aside for the wait: the
    last step of the transaction. False if it is not at work any more: nothing is written."""
    await person_runs.lock(db)
    organization_id, user_id = person_runs.owner(db)
    mine = (
        update(_runs)
        .where(_runs.c.organization_id == organization_id)
        .where(_runs.c.user_id == user_id)
        .where(_runs.c.id == run.id)
    )
    waiting = await db.connection.execute(
        mine.where(_runs.c.status == "running").values(
            **_columns(usage),
            status="waiting",
            pending=_HELD.dump_python(held, mode="json"),
            **(
                {"emails_found": len(held.material.emails)}
                if isinstance(held.material, FoundItems)
                else {}
            ),
            deadline=now + person_runs.APPROVAL_LIFETIME,
            lease_expires_at=None,
            worked_seconds=run.worked_seconds + math.ceil(worked.total_seconds()),
        )
    )
    if waiting.rowcount == 0:
        return False
    rest = await spending.split(
        db, run.reservation_id, spent_micros, now=now, lifetime=_WAIT_LIFETIME
    )
    await db.connection.execute(mine.values(reservation_id=rest.reservation_id))
    return True


async def end_waits(
    db: RequestDb,
    runs: Sequence[Run],
    status: EndedStatus,
    *,
    catalog: Catalog,
    now: datetime,
    reason: WorkflowEndedReason | None = None,
) -> bool:
    """End `runs`, which wait for the current person: their texts and answers are erased, one entry
    each, and what was set aside for them is given back, the last steps of the transaction. The
    caller holds the lock. The rows by identifier, then the months from the oldest: the same order
    for everyone (plan « Verrous »). `SpendingUnavailable`: the transaction is to be undone.
    False: none of them waited any more, the worker ended them meanwhile."""
    ended = [
        run
        for run in sorted(runs, key=lambda run: run.id)
        if await end(db, run.id, status, now=now, reason=reason) == status
    ]
    for run in ended:
        entry = ended_run(run, status, run.usage, reason=reason)
        await person_runs.journal_run(db, entry, catalog=catalog, now=now)
    for run in sorted(ended, key=lambda run: run.created_at):
        await spending.settle(db, run.reservation_id, 0, now=now)
    return bool(ended)


async def expire(db: RequestDb, *, catalog: Catalog, now: datetime) -> None:
    """The current person is back: their waits whose time is over end here, and so do their runs
    whose stream is dead, without waiting for the worker (plans « Qui termine quoi »). An account
    that cannot be used leaves these waits to it: they are not approved for all that."""
    organization_id, user_id = person_runs.owner(db)
    mine = (
        select(_runs.c.id)
        .where(_runs.c.organization_id == organization_id)
        .where(_runs.c.user_id == user_id)
    )
    overdue = and_(_runs.c.status == "waiting", _runs.c.deadline <= now)
    cut = _runs.c.lease_expires_at <= now  # only a run without an end has a lease
    if not (await db.connection.execute(mine.where(or_(overdue, cut)).limit(1))).first():
        return
    await person_runs.lock(db)
    await person_runs.workflow_at_work(db, catalog=catalog, now=now)
    found = (await db.connection.execute(mine.where(overdue))).scalars().all()
    # One may have been taken back since the line above: whoever does it does not wait for them.
    runs = [run for i in found if (run := await look(db, i)) is not None]
    await _end_overdue(db, runs, catalog=catalog, now=now)


async def _end_overdue(
    db: RequestDb, runs: Sequence[Run], *, catalog: Catalog, now: datetime
) -> None:
    try:
        async with db.connection.begin_nested():
            await end_waits(db, runs, "expired", catalog=catalog, now=now)
    except SpendingUnavailable:
        logger.warning("workflow_expiry_postponed organization_id=%s", db.organization_id)


@dataclass(frozen=True)
class Approved:
    """What goes on after an approval: `run`, as it was while it waited, with what its segments did
    until then; `held`, without the documents removed; `rest`, set aside for the work to come."""

    run: Run
    held: Held
    rest: Rest


async def approve(
    db: RequestDb,
    run_id: UUID,
    body: ApprovalRequest,
    *,
    may_go_on: Callable[[Run], Awaitable[bool]],
    catalog: Catalog,
    now: datetime,
) -> Approved:
    """The person approves what their run showed them (404 for any other), and it is at work again.
    Under their lock, in this order: it still waits, for this step (409 `approval_closed`); they
    may still launch its workflow, read under the lock of that one (404, spec 020); its time is
    not over (409 `approval_expired`); nothing else is at work (409 `run_in_progress`: it still
    waits); the documents kept are in its list (422 `documents_not_in_list`); then the permission,
    the bases and the model, read again by `may_go_on`, which raises `AccessLost` as in a segment.

    A wait whose time is over, or whose rights are lost, ends HERE, and the refusal is told all the
    same: both are committed (R5). What was set aside for the wait is split again, for the time of
    the work, as the last step."""
    await person_runs.lock(db)
    run = await find(db, run_id)
    if run.status != "waiting":
        raise approval_closed()
    assert run.held is not None and run.deadline is not None
    permissions, access = await _access_now(db, run.workflow_id)
    # Without `workflows:use`, `may_go_on` tells it, and the run ends.
    if access is None or (
        "workflows:use" in permissions and "workflow:launch" not in access.actions
    ):
        raise not_found()
    if run.deadline <= now:
        await _end_overdue(db, [run], catalog=catalog, now=now)
        await db.commit_and_raise(approval_expired())
    if body.step_index != run.usage.step_index:
        raise approval_closed()
    if await person_runs.at_work(db, catalog=catalog, now=now) is not None:
        raise person_runs.run_in_progress()
    held = _kept(run.held, body.document_ids)
    lost = await _lost(run, may_go_on)
    if lost is not None:
        reason, message = lost
        await end_waits(db, [run], "failed", catalog=catalog, now=now, reason=reason)
        await db.commit_and_raise(ApiError(409, reason, message))

    organization_id, user_id = person_runs.owner(db)
    mine = (
        update(_runs)
        .where(_runs.c.organization_id == organization_id)
        .where(_runs.c.user_id == user_id)
        .where(_runs.c.id == run_id)
    )
    approved = await db.connection.execute(
        mine.where(_runs.c.status == "waiting").values(
            status="running",
            step_index=run.usage.step_index + 1,
            approvals=run.approvals + 1,
            **({"emails_kept": len(held.emails)} if isinstance(held.material, FoundItems) else {}),
            pending=None,
            deadline=None,
            lease_expires_at=now + person_runs.LEASE,
            # Unknown again until this segment ends: if it dies, its calls are not known.
            model_calls=None,
            input_tokens=None,
            output_tokens=None,
        )
    )
    if approved.rowcount != 1:  # the worker, which does not take the lock, ended it meanwhile
        ended = await find(db, run_id)
        raise approval_expired() if ended.status == "expired" else approval_closed()
    rest = await spending.split(
        db, run.reservation_id, 0, now=now, lifetime=spending.LAUNCH_LIFETIME
    )
    await db.connection.execute(mine.values(reservation_id=rest.reservation_id))
    going_on = replace(
        run,
        approvals=run.approvals + 1,
        reservation_id=rest.reservation_id,
        emails_kept=len(held.emails) if isinstance(held.material, FoundItems) else run.emails_kept,
    )
    return Approved(going_on, held, rest)


def _kept(held: Held, document_ids: Sequence[UUID] | None) -> Held:
    """`held` with the documents kept only, in the order of the list. A text has no list: naming a
    document is then an error, as is approving a list without saying what is kept."""
    if isinstance(held.material, FoundItems):
        listed_emails = held.material.emails
        if document_ids is None or not {email.email_id for email in listed_emails}.issuperset(
            document_ids
        ):
            raise documents_not_in_list()
        kept_emails = tuple(email for email in listed_emails if email.email_id in document_ids)
        return replace(held, material=FoundItems(kept_emails), emails=kept_emails)
    if not isinstance(held.material, Found):
        if document_ids is not None:
            raise documents_not_in_list()
        return held
    listed = held.material.documents
    if document_ids is None or not {d.document_id for d in listed}.issuperset(document_ids):
        raise documents_not_in_list()
    kept = tuple(document for document in listed if document.document_id in document_ids)
    return replace(held, material=replace(held.material, documents=kept))


async def _lost(
    run: Run, may_go_on: Callable[[Run], Awaitable[bool]]
) -> tuple[WorkflowEndedReason, str] | None:
    """Why `run` can no longer go on, and what is told of it; None if it can."""
    try:
        if await may_go_on(run):
            return None
    except AccessLost:
        return "access_lost", "Some of the information of this run is no longer available."
    except SourceUnavailable as unavailable:
        return unavailable.reason, "This source is no longer available."
    return "model_not_allowed", "The model may no longer be used for these knowledge bases."


async def refuse(db: RequestDb, run_id: UUID, *, catalog: Catalog, now: datetime) -> None:
    """The person refuses what their run showed them: it is over (404 for any other, 409
    `approval_closed` if it does not wait)."""
    await person_runs.lock(db)
    run = await find(db, run_id)
    if run.status != "waiting":
        raise approval_closed()
    if not await end_waits(db, [run], "refused", catalog=catalog, now=now):
        await find(db, run_id)  # 404 if the workflow was taken back meanwhile
        raise approval_closed()


_END_WORKFLOW_RUNS: Final = text(
    "SELECT * FROM app_end_workflow_runs(:workflow_id, CAST(:kept AS uuid[]), :deleted, :now)"
)


async def end_for_deletion(
    db: RequestDb, workflow_id: UUID, *, catalog: Catalog, now: datetime
) -> None:
    """The workflow, locked by the caller, is about to be deleted in this transaction (spec 020,
    FR-12): a function of the database ends its runs, whoever launched them, and tells only those
    that waited: they are over, their budget given back, one entry each. One at work is stopped and
    detached from the workflow: its stream writes its end, or the worker if the stream is dead."""
    await _end_for_others(db, workflow_id, kept=[], deleted=True, catalog=catalog, now=now)


async def end_for_withdrawal(
    db: RequestDb, workflow_id: UUID, *, kept: Sequence[UUID], catalog: Catalog, now: datetime
) -> None:
    """The same for a workflow taken back, but for the people it is `kept` by, whatever the way
    (`workflow_access.who_may_launch`): theirs go on. The caller locked the workflow and wrote its
    shares BEFORE: a launch that comes after finds no access, one that came first is ended here.
    Nobody is told how many runs there were (FR-9). Call this last."""
    await _end_for_others(db, workflow_id, kept=kept, deleted=False, catalog=catalog, now=now)


async def _end_for_others(
    db: RequestDb,
    workflow_id: UUID,
    *,
    kept: Sequence[UUID],
    deleted: bool,
    catalog: Catalog,
    now: datetime,
) -> None:
    await spending.limit_waits(db)
    values = {"workflow_id": workflow_id, "kept": list(kept), "deleted": deleted, "now": now}
    for row in (await db.connection.execute(_END_WORKFLOW_RUNS, values)).all():
        ended = _ended_wait(row, row.user_id, "access_lost")
        await person_runs.journal_run(db, ended, catalog=catalog, now=now)


def _ended_wait(row: Row[Any], user_id: UUID, reason: WorkflowEndedReason) -> EndedRun:
    """A run that waited for `user_id`, as a function of the database tells it."""
    return EndedRun(
        run_id=row.run_id,
        workflow_id=row.workflow_id,
        user_id=user_id,
        model_id=row.model_id,
        blocks=row.blocks,
        status="stopped",
        limits=row.limits,
        approvals=row.approvals,
        model_calls=row.model_calls,
        input_tokens=row.input_tokens,
        output_tokens=row.output_tokens,
        cost_micros=row.spent_micros,
        source=row.source,
        emails_found=row.emails_found,
        emails_kept=row.emails_kept,
        reason=reason,
    )


_END_MEMBER_RUNS: Final = text("SELECT * FROM app_end_member_workflow_runs(:user_id, :now)")


async def end_for_departure(
    db: RequestDb, user_id: UUID, *, catalog: Catalog, now: datetime
) -> None:
    """The person `user_id` leaves the active organization, or its role loses `workflows:use`
    (FR-8): their runs end, in the transaction of the departure. Their rows are visible to nobody
    else, the administrator who removes them included: a function of the database ends them, and
    tells only what the journal keeps.

    A run that waits is over: its texts are erased, its budget given back, one entry. The one at
    work is stopped: its stream finds it before its next call to the model, then gives the rest
    back and logs it itself (`end`). The workflows stay, out of everybody's reach.

    The caller took the lock of this PERSON (`person_runs.lock(db, user_id)`) before any other: no
    launch nor approval of theirs can slip in. The turn of the platform, which every account of
    every organization waits for, is taken here: call this last, once all the rest is written."""
    await spending.limit_waits(db)
    rows = await db.connection.execute(_END_MEMBER_RUNS, {"user_id": user_id, "now": now})
    for row in rows.all():
        if row.previous_status == "running":
            continue
        ended = _ended_wait(row, user_id, "member_left")
        await person_runs.journal_run(db, ended, catalog=catalog, now=now)


async def source(db: RequestDb, run_id: UUID, n: int) -> tuple[Run, UUID]:
    """The person's run, and the passage of the source `n` of the text that waits or of the result
    that was shown; 404 if there is none."""
    run = await find(db, run_id)
    known = run.citations
    if run.held is not None and isinstance(run.held.material, WrittenText):
        known = run.held.material.sources
    if not 1 <= n <= len(known):
        raise not_found()
    return run, known[n - 1]


async def stop(db: RequestDb, run_id: UUID, *, catalog: Catalog, now: datetime) -> None:
    """The person stops their run (404 for any other). At work: its answers are erased; without a
    `finished_at`, its end is still to be logged and paid, by its stream (`end`), which knows what
    it used, or, if the stream is dead, by whoever comes first after the lease, which it keeps: the
    person (`person_runs.at_work`) or the worker. Waiting: it ends here. Over: 409."""
    await person_runs.lock(db)
    run = await find(db, run_id)
    if run.status == "waiting":
        if not await end_waits(db, [run], "stopped", catalog=catalog, now=now):
            await find(db, run_id)  # 404 if the workflow was taken back meanwhile
            raise approval_closed()
        return
    if run.status != "running":
        raise approval_closed()
    organization_id, user_id = person_runs.owner(db)
    stopped = await db.connection.execute(
        update(_runs)
        .where(_runs.c.organization_id == organization_id)
        .where(_runs.c.user_id == user_id)
        .where(_runs.c.id == run_id)
        .where(_runs.c.status == "running")
        .values(status="stopped", answers=None)
    )
    if stopped.rowcount != 1:  # the worker, or a withdrawal, which do not take the lock, came first
        await find(db, run_id)
        raise approval_closed()


def documents_not_in_list() -> ApiError:
    return ApiError(422, "documents_not_in_list", "Keep documents of the list only, at least one.")


def approval_closed() -> ApiError:
    return ApiError(409, "approval_closed", "This run is over, or no longer waits for you.")


def approval_expired() -> ApiError:
    return ApiError(409, "approval_expired", "The time to approve this step is over.")
