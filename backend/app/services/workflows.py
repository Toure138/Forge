"""The workflows of an organization (spec 018, plan « Droits et confidentialité »; spec 020, plan
« Droits », « Trois lecteurs, trois schémas »).

What a person may do with a workflow comes from `authz.workflow_actions` alone (`authorize`). Every
query names the organization explicitly, with RLS underneath; those that read the owner's texts or
write name the owner too. A person the workflow is not shared with, administrators included, gets
`not_found`, as for one that does not exist. It gives no right on its bases: only a base being
added must be readable, and one that is out of reach since then is shown without its name.

No name, instruction nor question goes to a log: the audit entries hold the names of the fields
and two numbers, or who gets or loses a share, by their identifier. Every change of its content
starts with the lock of the person (`person_runs.lock`), which also serializes their launches;
sharing it starts with the membership of the person named, if any. The workflow comes after.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final
from uuid import UUID, uuid4

from sqlalchemy import (
    ColumnElement,
    FromClause,
    Row,
    and_,
    delete,
    func,
    insert,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from app.auth.users import normalize_email
from app.core.authz import (
    KnowledgeBaseRole,
    OrgContext,
    Role,
    WorkflowAction,
    WorkflowContext,
    kb_access,
    knowledge_base_not_found,
    permission_denied,
    permissions_for,
    workflow_actions,
)
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import Catalog
from app.core.security_log import security_event
from app.db import tables
from app.db.context import RequestDb
from app.schemas.audit import AuditAction, AuditDetailValue
from app.schemas.configured_agents import ConfiguredAgentScope, ConfiguredAgentShare
from app.schemas.invitations import UserRef
from app.schemas.methods import Method
from app.schemas.workflows import (
    PERSONAL_MODES,
    AskStep,
    MethodSummary,
    MethodUse,
    Question,
    RunStep,
    SearchStep,
    WaitingRun,
    WorkflowAdminItem,
    WorkflowDetail,
    WorkflowInput,
    WorkflowKnowledgeBase,
    WorkflowSource,
    WorkflowStep,
    WorkflowSummary,
    broken_rule,
)
from app.services import (
    audit,
    knowledge_bases,
    model_gateway,
    people,
    person_runs,
    workflow_access,
    workflow_runs,
)
from app.services.method_plans import steps_of
from app.services.spending import MICROS_PER_DOLLAR

MAX_WORKFLOWS: Final = 50  # per person and organization; for a creation only
# Why a share by name ended without being taken back by the owner (`workflow.unshared`).
BECAME_OWNER: Final = "became_owner"

_workflows = tables.workflows
_plugged = tables.workflow_knowledge_bases
_shares = tables.workflow_shares
_owners = tables.users.alias("owners")


def too_many_workflows() -> ApiError:
    return ApiError(409, "too_many_workflows", "You have reached the maximum number of workflows.")


def _require_possible(body: WorkflowInput) -> None:
    """FR-5: 422 `invalid_workflow`, with the rule broken and the step to change."""
    refusal = broken_rule(body.steps, body.knowledge_base_ids)
    if refusal is not None:
        raise ApiError(422, "invalid_workflow", "These steps cannot follow.", workflow=refusal)


# --- the gate of the routes of a workflow (spec 020, FR-4, FR-6) ---


async def authorize(
    db: RequestDb,
    ctx: OrgContext,
    workflow_id: UUID,
    action: WorkflowAction,
    *,
    now: datetime,
    lock: bool = False,
) -> WorkflowContext:
    """Steps 2 to 5 of `authz.require_workflow` (step 1, `workflows:use`, is the route's).

    `lock`: the same decision on the row locked `FOR UPDATE`, for a service about to write: an
    owner replaced since the gate read the workflow is refused as the gate would. Taken after the
    person, before the runs."""
    user_id = ctx.principal.user_id
    if lock:
        await workflow_access.lock(db, ctx.organization_id, workflow_id, "change")
    access = await workflow_access.read(
        db, ctx.organization_id, user_id, ctx.permissions, workflow_id
    )
    if access is None or action not in access.actions:
        if access is not None and "workflow:launch" in access.actions:
            await db.record_denial(
                permission_denied(),
                action="permission.denied",
                now=now,
                target_type="workflow",
                target_id=str(workflow_id),
                details={"permission": action},
            )
        # Same answer, same log, whether the workflow is missing, of another organization
        # (invisible under RLS) or not shared with this person (FR-6).
        security_event(
            "workflow_access_denied", user_id=user_id, organization_id=ctx.organization_id
        )
        raise workflow_runs.not_found()
    return WorkflowContext(ctx, workflow_id, access.is_owner, access.actions)


# --- reading ---


async def _count_bases(
    db: RequestDb, ctx: OrgContext, workflow_ids: Sequence[UUID]
) -> dict[UUID, tuple[int, int]]:
    """Of the bases plugged into each workflow: how many the current person can read now, and how
    many there are. Neither which ones, nor why (FR-27 of spec 018)."""
    m = tables.knowledge_base_members
    mine = and_(
        m.c.organization_id == _plugged.c.organization_id,
        m.c.knowledge_base_id == _plugged.c.knowledge_base_id,
        m.c.user_id == ctx.principal.user_id,
    )
    statement = (
        select(_plugged.c.workflow_id, m.c.role)
        .select_from(_plugged.outerjoin(m, mine))
        .where(_plugged.c.organization_id == ctx.organization_id)
        .where(_plugged.c.workflow_id.in_(workflow_ids))
    )
    counts = {workflow_id: (0, 0) for workflow_id in workflow_ids}
    for row in (await db.connection.execute(statement)).all():
        role = None if row.role is None else KnowledgeBaseRole(row.role)
        readable = kb_access(ctx.permissions, role, "kb:read", administer=False) == "member"
        known, total = counts[row.workflow_id]
        counts[row.workflow_id] = (known + readable, total + 1)
    return counts


def _with_owners() -> FromClause:
    """The workflows, each with its owner (`_owners`), if they are still a member whose role has
    workflows. Someone who left, or became a Guest, stays in `owner_user_id` in case they come
    back, but nobody is told who they were (FR-17, FR-18)."""
    m = tables.memberships
    in_place = and_(
        m.c.organization_id == _workflows.c.organization_id,
        m.c.user_id == _workflows.c.owner_user_id,
        m.c.role.in_([role for role in Role if "workflows:use" in permissions_for(role)]),
    )
    return _workflows.outerjoin(m, in_place).outerjoin(_owners, _owners.c.id == m.c.user_id)


def _scope(row: Row[Any]) -> ConfiguredAgentScope:
    if row.shared_with_organization:
        return "organization"
    return "people" if row.shared_with_people else "private"


async def list_mine(db: RequestDb, ctx: OrgContext) -> list[WorkflowSummary]:
    """The workflows the current person may launch, by name: theirs, and those shared with them, by
    name or with the organization. `workflow_actions` decides, not the query, which only narrows
    the candidates. Of the steps, their block and their name; of an owner who left, or whose role
    has no workflow any more, nothing (FR-5, FR-17)."""
    me = ctx.principal.user_id
    shared_by_name = workflow_access.has_shares(_shares.c.user_id == me)
    statement = (
        select(
            _workflows.c.id,
            _workflows.c.name,
            _workflows.c.description,
            _workflows.c.steps,
            _workflows.c.method,
            _workflows.c.owner_user_id,
            _workflows.c.shared_with_organization,
            shared_by_name.label("shared_by_name"),
            workflow_access.has_shares().label("shared_with_people"),
            _owners.c.name.label("owner_name"),
        )
        .select_from(_with_owners())
        .where(_workflows.c.organization_id == ctx.organization_id)
        .where(
            or_(
                _workflows.c.owner_user_id == me,
                _workflows.c.shared_with_organization,
                shared_by_name,
            )
        )
        .order_by(_workflows.c.name, _workflows.c.id)
    )
    rows = [
        row
        for row in (await db.connection.execute(statement)).all()
        if "workflow:launch"
        in workflow_actions(
            ctx.permissions,
            is_owner=row.owner_user_id == me,
            shared_by_name=row.shared_by_name,
            shared_with_organization=row.shared_with_organization,
        )
    ]
    counts = await _count_bases(db, ctx, [row.id for row in rows])
    waiting = await workflow_runs.waiting(db)
    mine = any(row.method is not None and row.owner_user_id == me for row in rows)
    runs = await audit.my_method_runs(db) if mine else {}
    return [
        _summary(row, me, counts[row.id], waiting.get(row.id, []), runs.get(row.id)) for row in rows
    ]


def personal_search_of(steps: Sequence[WorkflowStep]) -> SearchStep | None:
    """The search in a source of the person, their mail or their calendar, if there is one."""
    return next(
        (s for s in steps if isinstance(s, SearchStep) and s.mode in PERSONAL_MODES),
        None,
    )


def source_of(search: SearchStep | None) -> WorkflowSource:
    if search is None:
        return "bases"
    return "mail" if search.mode == "mail" else "calendar"


def _use(runs: audit.MethodRuns | None) -> MethodUse:
    if runs is None:
        return MethodUse(launches=0, complete=0)
    return MethodUse(
        launches=runs.runs,
        complete=runs.complete,
        average_cost_usd=runs.micros / runs.runs / MICROS_PER_DOLLAR,
    )


def _summary(
    row: Row[Any],
    me: UUID,
    bases: tuple[int, int],
    waiting: list[WaitingRun],
    runs: audit.MethodRuns | None,
) -> WorkflowSummary:
    is_owner = row.owner_user_id == me
    method = None if row.method is None else Method.model_validate(row.method)
    steps = [] if method else workflow_runs.STEPS.validate_python(row.steps)
    readable, total = bases
    return WorkflowSummary(
        id=row.id,
        name=row.name,
        description=row.description,
        is_owner=is_owner,
        owner_name=row.owner_name,
        steps=[RunStep(block=step.block, name=step.name) for step in steps],
        questions=[Question(text=one.question, kind="short") for one in method.variables]
        if method
        else [q for step in steps if isinstance(step, AskStep) for q in step.questions],
        readable_knowledge_bases=readable,
        total_knowledge_bases=total,
        source=source_of(personal_search_of(steps)),
        waiting_runs=waiting,
        scope=_scope(row) if is_owner else None,
        method=MethodSummary(steps=steps_of(method.plan), use=_use(runs) if is_owner else None)
        if method
        else None,
    )


def method_confirmation_required() -> ApiError:
    return ApiError(
        409, "method_confirmation_required", "Read all the texts of this method before sharing it."
    )


async def _require_read_again(db: RequestDb, workflow_id: UUID, *, read_again: bool) -> None:
    """Spec 039, FR-13: a method that comes from a confidential base is shared once its owner said
    that they read all its texts again."""
    if read_again:
        return
    organization_id, _ = person_runs.owner(db)
    confidential = (
        select(_workflows.c.method["confidential"].as_boolean())
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.id == workflow_id)
    )
    if (await db.connection.execute(confidential)).scalar_one():
        raise method_confirmation_required()


def is_method(yes: bool) -> ColumnElement[bool]:
    """A method (spec 039) is a row of `workflows` that its own routes read (`services/methods.py`):
    neither is found by the routes of the other."""
    return _workflows.c.method.is_not(None) if yes else _workflows.c.method.is_(None)


async def own_row(db: RequestDb, workflow_id: UUID, *, method: bool = False) -> Row[Any]:
    """The current person's own workflow, or `method`; 404 `not_found` for any other."""
    organization_id, user_id = person_runs.owner(db)
    statement = (
        select(_workflows)
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.owner_user_id == user_id)
        .where(_workflows.c.id == workflow_id, is_method(method))
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise workflow_runs.not_found()
    return row


async def plugged_ids(db: RequestDb, workflow_id: UUID) -> list[UUID]:
    """The bases plugged into a workflow that the caller has just read for the current person,
    readable or not."""
    organization_id, _ = person_runs.owner(db)
    statement = (
        select(_plugged.c.knowledge_base_id)
        .where(_plugged.c.organization_id == organization_id)
        .where(_plugged.c.workflow_id == workflow_id)
        .order_by(_plugged.c.knowledge_base_id)
    )
    return list((await db.connection.execute(statement)).scalars())


async def named(db: RequestDb, workflow_id: UUID) -> list[ConfiguredAgentShare]:
    """The people a workflow, that the caller has just read for its owner, is shared with by
    name."""
    organization_id, _ = person_runs.owner(db)
    u = tables.users
    statement = (
        select(_shares.c.user_id, u.c.name, u.c.email)
        .join(u, u.c.id == _shares.c.user_id)
        .where(_shares.c.organization_id == organization_id)
        .where(_shares.c.workflow_id == workflow_id)
        .order_by(u.c.name, _shares.c.user_id)
    )
    return [
        ConfiguredAgentShare(user_id=row.user_id, name=row.name, email=row.email)
        for row in (await db.connection.execute(statement)).all()
    ]


async def get(db: RequestDb, ctx: OrgContext, workflow_id: UUID) -> WorkflowDetail:
    """The whole workflow, for its owner. A base they can no longer read has no name, whatever the
    reason (FR-27); it comes after the others."""
    row = await own_row(db, workflow_id)
    plugged = await plugged_ids(db, workflow_id)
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
        shared_with_organization=row.shared_with_organization,
        shares=await named(db, workflow_id),
    )


@dataclass(frozen=True)
class Launchable:
    """What a launch takes from a workflow; `knowledge_base_ids`: all of those plugged into it.
    None of it is shown as it is to whoever launches: these are the texts of its owner (FR-5)."""

    id: UUID
    revision: UUID
    name: str
    default_model_id: str | None
    steps: tuple[WorkflowStep, ...]
    knowledge_base_ids: list[UUID]

    @property
    def personal_search(self) -> SearchStep | None:
        return personal_search_of(self.steps)


async def to_launch(
    db: RequestDb, ctx: OrgContext, workflow_id: UUID, *, now: datetime
) -> Launchable:
    """For its owner and for whoever received it; 404 `not_found` for anyone else. The launch reads
    this right again under its locks (`workflow_runs.create`)."""
    await authorize(db, ctx, workflow_id, "workflow:launch", now=now)
    statement = (
        select(
            _workflows.c.id,
            _workflows.c.revision,
            _workflows.c.name,
            _workflows.c.default_model_id,
            _workflows.c.steps,
        )
        .where(_workflows.c.organization_id == ctx.organization_id)
        .where(_workflows.c.id == workflow_id, is_method(False))
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:  # deleted since
        raise workflow_runs.not_found()
    return Launchable(
        id=row.id,
        revision=row.revision,
        name=row.name,
        default_model_id=row.default_model_id,
        steps=workflow_runs.STEPS.validate_python(row.steps),
        knowledge_base_ids=await plugged_ids(db, workflow_id),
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
) -> None:
    """FR-35: the names of the fields that changed, and the size of the workflow."""
    details: dict[str, AuditDetailValue] = {"fields": ",".join(sorted(fields))} if fields else {}
    details |= {"step_count": step_count, "knowledge_base_count": knowledge_base_count}
    await record_details(db, action, workflow_id, details, now=now)


async def record_details(
    db: RequestDb,
    action: AuditAction,
    workflow_id: UUID,
    details: Mapping[str, AuditDetailValue],
    *,
    now: datetime,
) -> None:
    await audit.record(
        db,
        action=action,
        outcome="success",
        now=now,
        target_type="workflow",
        target_id=str(workflow_id),
        details=details,
    )


async def plug(db: RequestDb, workflow_id: UUID, bases: Sequence[UUID], now: datetime) -> None:
    """Plug `bases`, just checked as readable. One deleted meanwhile (foreign key) answers as a
    base that does not exist: the workflow itself cannot go, its owner's lock is held."""
    if not bases:
        return
    organization_id, _ = person_runs.owner(db)
    rows = [
        {
            "organization_id": organization_id,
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


async def unplug(db: RequestDb, workflow_id: UUID, bases: Sequence[UUID]) -> None:
    if bases:
        organization_id, _ = person_runs.owner(db)
        await db.connection.execute(
            delete(_plugged)
            .where(_plugged.c.organization_id == organization_id)
            .where(_plugged.c.workflow_id == workflow_id)
            .where(_plugged.c.knowledge_base_id.in_(bases))
        )


def _steps(body: WorkflowInput) -> list[dict[str, Any]]:
    return [step.model_dump(mode="json") for step in body.steps]


async def require_room(db: RequestDb) -> None:
    """Whether the current person may own one workflow more. Two creations at the same time wait for
    each other (`person_runs.lock`); a request for a proposal (spec 021) only tells it early."""
    organization_id, user_id = person_runs.owner(db)
    owned = (
        select(func.count())
        .select_from(_workflows)
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.owner_user_id == user_id)
    )
    if (await db.connection.execute(owned)).scalar_one() >= MAX_WORKFLOWS:
        raise too_many_workflows()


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
    await require_room(db)
    organization_id, user_id = person_runs.owner(db)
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
            shared_with_organization=False,
            revision=uuid4(),
            created_at=now,
            updated_at=now,
        )
    )
    await plug(db, workflow_id, body.knowledge_base_ids, now)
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
    with. The right to change it is read again on the locked workflow."""
    await person_runs.lock(db)
    await authorize(db, ctx, workflow_id, "workflow:manage", now=now, lock=True)
    current = await own_row(db, workflow_id)
    _require_possible(body)
    plugged = await plugged_ids(db, workflow_id)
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
    # A launch agreed to before is refused, and nobody learns more (`workflow_runs.Offer`).
    renewed = {"revision": uuid4()} if "steps" in values else {}
    await db.connection.execute(
        update(_workflows)
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.owner_user_id == user_id)
        .where(_workflows.c.id == workflow_id)
        .values(**values, **renewed, updated_at=now)
    )
    await unplug(db, workflow_id, removed)
    await plug(db, workflow_id, added, now)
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
    db: RequestDb, ctx: WorkflowContext, *, catalog: Catalog, now: datetime
) -> None:
    """FR-12, FR-15: its owner or an administrator deletes the workflow, its links to the bases and
    its runs that are over (`ON DELETE CASCADE`).
    Those that wait or work are ended first (`workflow_runs.end_for_deletion`): each has its own
    entry, now or once its stream is over. The shares go first: always written before the runs."""
    organization_id, workflow_id = ctx.org.organization_id, ctx.workflow_id
    await person_runs.lock(db)
    held = await authorize(db, ctx.org, workflow_id, "workflow:delete", now=now, lock=True)
    mine = and_(_workflows.c.organization_id == organization_id, _workflows.c.id == workflow_id)
    m = _workflows.c.method
    size = select(
        func.jsonb_array_length(func.coalesce(m["plan"]["tasks"], _workflows.c.steps)).label("n"),
        m.is_not(None).label("is_method"),
    ).where(mine)
    held_size = (await db.connection.execute(size)).one()
    details: dict[str, AuditDetailValue] = {"method": True} if held_size.is_method else {}
    details |= {
        "step_count": held_size.n,
        "knowledge_base_count": len(await plugged_ids(db, workflow_id)),
        "by_administrator": not held.is_owner,
    }
    await db.connection.execute(
        delete(_shares)
        .where(_shares.c.organization_id == organization_id)
        .where(_shares.c.workflow_id == workflow_id)
    )
    await workflow_runs.end_for_deletion(db, workflow_id, catalog=catalog, now=now)
    await db.connection.execute(delete(_workflows).where(mine))
    await record_details(db, "workflow.deleted", workflow_id, details, now=now)


# --- administration (spec 020, FR-14 to FR-17) ---


async def list_all(
    db: RequestDb, organization_id: UUID, *, workflow_id: UUID | None = None
) -> list[WorkflowAdminItem]:
    """FR-14: every workflow of the organization (or `workflow_id` alone), private ones included,
    by name, for its administrators; a method is told as one. Neither its description, a step, a
    base nor a run is even selected, and an owner who left has no name (FR-17)."""
    statement = (
        select(
            _workflows.c.id,
            _workflows.c.name,
            _owners.c.id.label("owner_id"),
            _owners.c.name.label("owner_name"),
            _workflows.c.shared_with_organization,
            workflow_access.has_shares().label("shared_with_people"),
            _workflows.c.created_at,
            is_method(True).label("is_method"),
        )
        .select_from(_with_owners())
        .where(_workflows.c.organization_id == organization_id)
        .order_by(_workflows.c.name, _workflows.c.id)
    )
    if workflow_id is not None:
        statement = statement.where(_workflows.c.id == workflow_id)
    return [
        WorkflowAdminItem(
            id=row.id,
            name=row.name,
            owner=None
            if row.owner_id is None
            else UserRef(user_id=row.owner_id, name=row.owner_name),
            scope=_scope(row),
            created_at=row.created_at,
            is_method=row.is_method,
        )
        for row in (await db.connection.execute(statement)).all()
    ]


async def assign_owner(
    db: RequestDb, ctx: WorkflowContext, *, user_id: UUID, catalog: Catalog, now: datetime
) -> WorkflowAdminItem:
    """FR-15: give the workflow to a member who may own one: 422 `person_not_eligible` for a Guest
    and for anyone else. It gives them no right on its bases, and is not limited to MAX_WORKFLOWS.
    Their share by name ends: they would keep it unseen once the workflow changes hands again. The
    former owner keeps it only if it is shared with them; otherwise their runs end (FR-12).
    `workflow.owner_changed`, and `workflow.admin_access` too when administrators designate
    themselves, which opens the instructions to them. Nothing is written if the person already owns
    it. The person is locked before the workflow: their departure waits, or comes first."""
    organization_id = ctx.org.organization_id
    person = await people.lock_eligible(
        db, organization_id, tables.users.c.id == user_id, "workflows:use"
    )
    if person is None:
        raise people.person_not_eligible("workflow")
    await authorize(db, ctx.org, ctx.workflow_id, "workflow:assign_owner", now=now, lock=True)
    (current,) = await list_all(db, organization_id, workflow_id=ctx.workflow_id)
    former = None if current.owner is None else current.owner.user_id
    if former == user_id:
        return current
    await db.connection.execute(
        update(_workflows)
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.id == ctx.workflow_id)
        .values(owner_user_id=user_id, updated_at=now)
    )
    came: dict[str, AuditDetailValue] = {"user_id": str(user_id)}
    changed = came | {"from_user_id": None if former is None else str(former)}
    await record_details(db, "workflow.owner_changed", ctx.workflow_id, changed, now=now)
    if user_id == ctx.org.principal.user_id:
        await record_details(db, "workflow.admin_access", ctx.workflow_id, came, now=now)
    ended = await db.connection.execute(
        delete(_shares)
        .where(_shares.c.organization_id == organization_id)
        .where(_shares.c.workflow_id == ctx.workflow_id)
        .where(_shares.c.user_id == user_id)
        .returning(_shares.c.user_id)
    )
    if ended.one_or_none() is not None:
        useless = came | {"scope": "person", "reason": BECAME_OWNER}
        await record_details(db, "workflow.unshared", ctx.workflow_id, useless, now=now)
    (assigned,) = await list_all(db, organization_id, workflow_id=ctx.workflow_id)
    await _end_runs_without_access(db, ctx, catalog=catalog, now=now)
    return assigned


# --- sharing (spec 020, FR-1 to FR-3) ---


def workflow_already_shared() -> ApiError:
    return ApiError(
        409, "workflow_already_shared", "This workflow is already shared with this person."
    )


def share_not_found() -> ApiError:
    """Same answer for anyone the workflow is not shared with by name, known or not."""
    return ApiError(404, "share_not_found", "Share not found.")


async def _end_runs_without_access(
    db: RequestDb, ctx: WorkflowContext, *, catalog: Catalog, now: datetime
) -> None:
    """FR-12: a share was just taken back, or the owner replaced: end the runs of whoever may not
    launch any more."""
    kept = await workflow_access.who_may_launch(db, ctx.org.organization_id, ctx.workflow_id)
    if kept is not None:
        await workflow_runs.end_for_withdrawal(
            db, ctx.workflow_id, kept=kept, catalog=catalog, now=now
        )


async def set_sharing(
    db: RequestDb,
    ctx: WorkflowContext,
    *,
    with_organization: bool,
    read_again: bool = False,
    catalog: Catalog,
    now: datetime,
) -> None:
    """FR-1: share the workflow with the whole organization, but for its Guests, or no longer: the
    runs of those it is not shared with by name then end (FR-12). The shares by name stay. Nothing
    is written when it is so already."""
    await authorize(db, ctx.org, ctx.workflow_id, "workflow:manage", now=now, lock=True)
    if with_organization:
        await _require_read_again(db, ctx.workflow_id, read_again=read_again)
    changed = (
        update(_workflows)
        .where(_workflows.c.organization_id == ctx.org.organization_id)
        .where(_workflows.c.owner_user_id == ctx.org.principal.user_id)
        .where(_workflows.c.id == ctx.workflow_id)
        .where(_workflows.c.shared_with_organization != with_organization)
        .values(shared_with_organization=with_organization, updated_at=now)
        .returning(_workflows.c.id)
    )
    if (await db.connection.execute(changed)).one_or_none() is None:
        return
    action: AuditAction = "workflow.shared" if with_organization else "workflow.unshared"
    await record_details(db, action, ctx.workflow_id, {"scope": "organization"}, now=now)
    if not with_organization:
        await _end_runs_without_access(db, ctx, catalog=catalog, now=now)


async def share(
    db: RequestDb,
    ctx: WorkflowContext,
    *,
    email: str,
    read_again: bool = False,
    now: datetime,
) -> ConfiguredAgentShare:
    """FR-1, FR-2: share the workflow by name with the member of the organization who has this
    address: 422 `person_not_eligible` for anyone else, a Guest included; 409
    `workflow_already_shared` for its owner and for whoever already has it. It gives no right on
    its bases (FR-3). The person is locked before the workflow: their departure waits, then takes
    the share away."""
    organization_id = ctx.org.organization_id
    person = await people.lock_eligible(
        db,
        organization_id,
        tables.users.c.email_normalized == normalize_email(email),
        "workflows:use",
    )
    if person is None:
        raise people.person_not_eligible("workflow")
    await authorize(db, ctx.org, ctx.workflow_id, "workflow:manage", now=now, lock=True)
    await _require_read_again(db, ctx.workflow_id, read_again=read_again)
    if person.user_id == ctx.org.principal.user_id:  # the owner: only they manage it
        raise workflow_already_shared()
    created = (
        pg_insert(_shares)
        .values(
            organization_id=organization_id,
            workflow_id=ctx.workflow_id,
            user_id=person.user_id,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=[_shares.c.workflow_id, _shares.c.user_id])
        .returning(_shares.c.user_id)
    )
    if (await db.connection.execute(created)).one_or_none() is None:
        raise workflow_already_shared()
    details = {"scope": "person", "user_id": str(person.user_id)}
    await record_details(db, "workflow.shared", ctx.workflow_id, details, now=now)
    return ConfiguredAgentShare(user_id=person.user_id, name=person.name, email=person.email)


async def unshare(
    db: RequestDb, ctx: WorkflowContext, *, user_id: UUID, catalog: Catalog, now: datetime
) -> None:
    """Take the share by name back: 404 `share_not_found` if there is none. The person may still
    have the workflow with the whole organization; otherwise their runs end (FR-12)."""
    await authorize(db, ctx.org, ctx.workflow_id, "workflow:manage", now=now, lock=True)
    deleted = (
        delete(_shares)
        .where(_shares.c.organization_id == ctx.org.organization_id)
        .where(_shares.c.workflow_id == ctx.workflow_id)
        .where(_shares.c.user_id == user_id)
        .returning(_shares.c.user_id)
    )
    if (await db.connection.execute(deleted)).one_or_none() is None:
        raise share_not_found()
    details = {"scope": "person", "user_id": str(user_id)}
    await record_details(db, "workflow.unshared", ctx.workflow_id, details, now=now)
    await _end_runs_without_access(db, ctx, catalog=catalog, now=now)


async def release_person(
    db: RequestDb, user_id: UUID, *, reason: people.ReleaseReason, now: datetime
) -> None:
    """FR-17, FR-18: take away the shares `user_id` received in the active organization, one
    `workflow.unshared` each, then say with one `workflow.ownerless` each, private or not, that
    their own workflows have no owner any more. In the caller's transaction, BEFORE their
    membership is deleted (the shares hold it without a cascade) or changed.

    Nothing is written in a workflow: having no owner is deduced from the memberships
    (`_with_owners`), so the runs of the others go on, and whoever comes back finds again what
    nobody was given meanwhile. A Guest who leaves had no workflow any more: no entry. All of them
    are locked, by id: two departures never wait for each other in a circle, and a designation at
    the same time comes before or after."""
    organization_id = db.organization_id
    if organization_id is None:
        raise RuntimeError("releasing a person needs the active organization (set_organization)")
    received = (
        select(_shares.c.workflow_id)
        .where(_shares.c.organization_id == organization_id)
        .where(_shares.c.user_id == user_id)
    )
    await db.connection.execute(
        select(_workflows.c.id)
        .where(_workflows.c.organization_id == organization_id)
        .where(or_(_workflows.c.owner_user_id == user_id, _workflows.c.id.in_(received)))
        .order_by(_workflows.c.id)
        .with_for_update()
    )
    lost = (
        await db.connection.execute(
            delete(_shares)
            .where(_shares.c.organization_id == organization_id)
            .where(_shares.c.user_id == user_id)
            .returning(_shares.c.workflow_id)
        )
    ).scalars()
    details = {"scope": "person", "user_id": str(user_id), "reason": reason}
    for workflow_id in sorted(lost):
        await record_details(db, "workflow.unshared", workflow_id, details, now=now)
    left = (
        select(_workflows.c.id)
        .select_from(_with_owners())
        .where(_workflows.c.organization_id == organization_id)
        .where(_owners.c.id == user_id)
        .order_by(_workflows.c.id)
    )
    for workflow_id in (await db.connection.execute(left)).scalars().all():
        who = {"user_id": str(user_id)}
        await record_details(db, "workflow.ownerless", workflow_id, who, now=now)
