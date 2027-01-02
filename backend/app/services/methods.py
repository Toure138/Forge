"""The methods of an organization (spec 039, plan P1 to P4): a Mission that worked, kept as a
frozen plan.

A method is a row of `workflows`: who may read, launch, share, administer and delete it is decided
there (`services/workflows.py`), and it counts among the workflows of its owner. What this module
adds: making one from a Mission, reading it and changing its texts.

What is private in a Mission is taken out of the draft (`method_texts.Cleaner`); what is kept is
exactly what the person read and sent back. The plan that a revision changed is only shown while
everything that it read can still be read: its instructions may owe something to a document. It is
never shown when the Mission read the mail, the calendar or the answers of a tool (spec 044).

No text goes to a log: the audit entries hold the names of the fields and numbers.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Literal
from uuid import UUID, uuid4

from sqlalchemy import exists, insert, select, update

from app.agents.capabilities.registry import CAPABILITIES, SERVICES, WEB
from app.core.authz import KbContext, OrgContext, permissions_now
from app.core.errors import ApiError
from app.core.llm import Catalog
from app.db import tables
from app.db.context import RequestDb
from app.schemas.audit import AuditAction, AuditDetailValue
from app.schemas.methods import (
    Method,
    MethodBase,
    MethodDetail,
    MethodLaunched,
    MethodRefusal,
    MethodTaskView,
    MethodTexts,
    MethodTool,
)
from app.schemas.missions import MissionCapability, MissionPlan, MissionTask
from app.schemas.workflows import MAX_KNOWLEDGE_BASES
from app.services import (
    conversations,
    email_rules,
    knowledge_bases,
    missions,
    person_runs,
    workflow_access,
    workflow_runs,
    workflows,
)
from app.services.document_access import DocumentAccess
from app.services.knowledge_bases import CONFIDENTIAL_LEVEL
from app.services.method_plans import (
    TooLong,
    WrongAnswers,
    calls_of,
    filled,
    frozen,
    on_call,
    rewritten,
    with_calls,
)
from app.services.method_texts import REMOVED, Cleaner, without_holes
from app.services.mission_services import Now
from app.services.missions import FinishedMission, Mission, Preparation

_workflows = tables.workflows
_FIELDS: Final = ("name", "description")


def method_unavailable() -> ApiError:
    """Deleted since, or not shared with the person any more: nothing says which."""
    return ApiError(409, "method_unavailable", "The method of this mission is not available.")


def method_bases_missing() -> ApiError:
    """FR-10: neither which one, nor why."""
    return ApiError(409, "method_bases_missing", "You cannot read all the bases of this method.")


def method_capability_unavailable() -> ApiError:
    return ApiError(
        409, "method_capability_unavailable", "This method needs something that is not available."
    )


def invalid_method(refusal: MethodRefusal) -> ApiError:
    return ApiError(422, "invalid_method", "This method cannot be saved.", method=refusal)


# --- what a Mission gives ---


@dataclass(frozen=True)
class Draft:
    """`plan`: without what Forge recognized as private (`removed` times); `addresses`: the names of
    the variables that took the place of the web pages."""

    plan: MissionPlan = field(repr=False)
    addresses: tuple[str, ...]
    removed: int


async def draft_of(source: FinishedMission, access: DocumentAccess) -> Draft:
    """No connection of the request is held here: Google may be asked."""
    listing = await access.list_documents(source.document_ids) if source.document_ids else None
    documents = [] if listing is None else listing.documents
    passages = await access.passages(source.chunk_ids) if source.chunk_ids else []
    everything = len(documents) == len(source.document_ids) and len(passages) == len(
        source.chunk_ids
    )
    mission = source.mission
    pages = source.web.sources if source.web is not None else []
    cleaner = Cleaner(
        mission.full_request,
        [one.name for one in documents] + [page.title for page in pages if page.title],
        [one.text for one in passages]
        + [page.extract for page in pages]
        + ([] if source.outside is None else [tool.extract for tool in source.outside.tools]),
    )
    outside = any(task.capability in SERVICES for task in mission.plan.tasks)
    revised = mission.executed if everything and not outside else None
    plan, addresses = frozen(revised or mission.plan)
    return Draft(_cleaned(plan, cleaner), addresses, cleaner.removed)


def _cleaned(plan: MissionPlan, cleaner: Cleaner) -> MissionPlan:
    clean, understanding = cleaner.clean, plan.understanding
    goal = clean(understanding.goal)

    def instructions(task: MissionTask) -> str:
        """The words of a search: a hole finds nothing, hence the rest of them, or else the goal."""
        text = clean(task.instructions)
        if task.capability not in ("search", "web_search") or REMOVED not in text:
            return text
        return without_holes(text) or without_holes(goal) or text

    return plan.model_copy(
        update={
            "understanding": understanding.model_copy(
                update={
                    "goal": goal,
                    "deliverable": clean(understanding.deliverable),
                    "constraints": tuple(map(clean, understanding.constraints)),
                }
            ),
            "tasks": tuple(
                task.model_copy(
                    update={
                        "name": clean(task.name),
                        "instructions": instructions(task),
                        "expected": clean(task.expected),
                        "words": None if task.words is None else clean(task.words),
                        "tool": with_calls(task, (on_call(one, clean) for one in calls_of(task))),
                    }
                )
                for task in plan.tasks
            ),
            "expected_items": tuple(
                item.model_copy(update={"text": clean(item.text)}) for item in plan.expected_items
            ),
        }
    )


async def from_confidential(db: RequestDb, source: FinishedMission) -> bool:
    """Whether the Mission used something confidential, or could read a base that is so now
    (FR-13): the texts of its method go to no other model."""
    return source.label == "private_confidential" or await any_confidential(
        db, source.knowledge_base_ids
    )


async def any_confidential(db: RequestDb, knowledge_base_ids: Sequence[UUID]) -> bool:
    """Whether one of them is confidential now, readable or not."""
    organization_id, _ = person_runs.owner(db)
    b = tables.knowledge_bases
    statement = select(
        exists().where(
            b.c.organization_id == organization_id,
            b.c.id.in_(knowledge_base_ids),
            b.c.level == CONFIDENTIAL_LEVEL,
        )
    )
    return bool((await db.connection.execute(statement)).scalar_one())


# --- what is shown ---


def whole(plan: MissionPlan, names: Mapping[UUID, str]) -> dict[str, Any]:
    """Every text of `plan`, for its owner. `names`: of the bases that they can read now."""
    return {
        "goal": plan.understanding.goal,
        "deliverable": plan.understanding.deliverable,
        "constraints": list(plan.understanding.constraints),
        "tasks": [
            MethodTaskView(
                name=task.name,
                capability=task.capability,
                instructions=task.instructions,
                expected=task.expected,
                after=list(task.after),
                knowledge_bases=[
                    MethodBase(id=base, name=names.get(base)) for base in task.knowledge_base_ids
                ],
                max_documents=task.max_documents,
                recent_days=task.recent_days,
                words=task.words,
                period=task.period,
                tool=None
                if task.tool is None
                else MethodTool(
                    server=task.tool.server,
                    host=task.tool.host,
                    name=task.tool.name,
                    kind=task.tool.kind,
                    calls=list(task.tool.calls),
                ),
            )
            for task in plan.tasks
        ],
        "expected_items": list(plan.expected_items),
    }


async def names_of(db: RequestDb, ctx: OrgContext, plan: MissionPlan) -> dict[UUID, str]:
    readable = await knowledge_bases.readable_now(db, ctx, missions.bases_of(plan))
    return {base.knowledge_base_id: base.name for base in readable}


async def get(db: RequestDb, ctx: OrgContext, method_id: UUID) -> MethodDetail:
    """The whole method, for its owner; 404 `not_found` for any other, and for a workflow."""
    row = await workflows.own_row(db, method_id, method=True)
    method = Method.model_validate(row.method)
    return MethodDetail(
        id=row.id,
        name=row.name,
        description=row.description,
        variables=list(method.variables),
        confidential=method.confidential,
        shared_with_organization=row.shared_with_organization,
        shares=await workflows.named(db, method_id),
        **whole(method.plan, await names_of(db, ctx, method.plan)),
    )


# --- writing ---


def _checked(plan: MissionPlan, texts: MethodTexts, *, confidential: bool) -> Method:
    method = rewritten(plan, texts, confidential=confidential)
    if isinstance(method, MethodRefusal):
        raise invalid_method(method)
    if len(missions.bases_of(method.plan)) > MAX_KNOWLEDGE_BASES:
        raise invalid_method(MethodRefusal(rule="too_many_bases"))
    return method


async def create(
    db: RequestDb,
    ctx: OrgContext,
    source: FinishedMission,
    draft: Draft,
    texts: MethodTexts,
    *,
    now: datetime,
) -> MethodDetail:
    """FR-1 to FR-5: a private method of the current person, with `texts` on the tasks of the
    Mission, on bases that they can read now. One that only uses the web keeps those of the
    conversation: a Mission always has one."""
    await person_runs.lock(db)
    await workflows.require_room(db)
    method = _checked(
        draft.plan,
        texts,
        confidential=await from_confidential(db, source),
    )
    bases = missions.bases_of(method.plan)
    if bases:
        await knowledge_bases.require_readable(db, ctx, bases, now=now)
    organization_id, user_id = person_runs.owner(db)
    method_id = uuid4()
    await db.connection.execute(
        insert(_workflows).values(
            id=method_id,
            organization_id=organization_id,
            owner_user_id=user_id,
            name=texts.name,
            description=texts.description,
            steps=[],
            method=method.model_dump(mode="json"),
            shared_with_organization=False,
            revision=uuid4(),
            created_at=now,
            updated_at=now,
        )
    )
    plugged = bases or source.knowledge_base_ids[:MAX_KNOWLEDGE_BASES]
    await workflows.plug(db, method_id, plugged, now)
    await _record(db, "workflow.created", method_id, method, len(plugged), now=now)
    return await get(db, ctx, method_id)


async def change(
    db: RequestDb, ctx: OrgContext, method_id: UUID, texts: MethodTexts, *, now: datetime
) -> MethodDetail:
    """FR-6: its texts, its questions and its bases. A capability and a link between tasks have no
    way in. Only a base ADDED must be readable now, as for a workflow."""
    await person_runs.lock(db)
    await workflows.authorize(db, ctx, method_id, "workflow:manage", now=now, lock=True)
    row = await workflows.own_row(db, method_id, method=True)
    before = Method.model_validate(row.method)
    method = _checked(before.plan, texts, confidential=before.confidential)
    values: dict[str, Any] = {
        name: new for name in _FIELDS if (new := getattr(texts, name)) != getattr(row, name)
    }
    if method != before:
        values |= {"method": method.model_dump(mode="json"), "revision": uuid4()}
    if not values:
        return await get(db, ctx, method_id)
    plugged = await workflows.plugged_ids(db, method_id)
    # One that only uses the web keeps those it has.
    wanted = missions.bases_of(method.plan) or plugged
    added = [base for base in wanted if base not in plugged]
    await knowledge_bases.require_readable(db, ctx, added, now=now)
    organization_id, user_id = person_runs.owner(db)
    await db.connection.execute(
        update(_workflows)
        .where(_workflows.c.organization_id == organization_id)
        .where(_workflows.c.owner_user_id == user_id)
        .where(_workflows.c.id == method_id)
        .values(**values, updated_at=now)
    )
    if "revision" in values:
        await email_rules.method_changed(db, method_id, now)
    await workflows.unplug(db, method_id, [base for base in plugged if base not in wanted])
    await workflows.plug(db, method_id, added, now)
    fields = [name for name in values if name != "revision"]
    await _record(db, "workflow.updated", method_id, method, len(wanted), fields=fields, now=now)
    return await get(db, ctx, method_id)


async def _record(
    db: RequestDb,
    action: AuditAction,
    method_id: UUID,
    method: Method,
    knowledge_base_count: int,
    *,
    now: datetime,
    fields: Sequence[str] = (),
) -> None:
    details: dict[str, AuditDetailValue] = {"fields": ",".join(sorted(fields))} if fields else {}
    details |= {
        "method": True,
        "step_count": len(method.plan.tasks),
        "knowledge_base_count": knowledge_base_count,
    }
    await workflows.record_details(db, action, method_id, details, now=now)


# --- launch (plan P6) ---


@dataclass(frozen=True)
class Launchable:
    """What a launch takes from a method. `readable`: of its bases, those that the person can read
    now, out of `total`. None of its texts is shown as it is to whoever launches it."""

    id: UUID
    name: str
    description: str
    method: Method = field(repr=False)
    is_owner: bool
    readable: list[KbContext]
    total: int

    @property
    def has_its_bases(self) -> bool:
        """All those of its plan: with one less, a frozen plan would give another result without
        saying so. One that only uses the web needs one base, like any Mission."""
        if missions.bases_of(self.method.plan):
            return len(self.readable) == self.total
        return bool(self.readable)


async def to_launch(
    db: RequestDb, ctx: OrgContext, method_id: UUID, *, now: datetime, lock: bool = False
) -> Launchable:
    """For its owner and for whoever received it; 404 `not_found` for anyone else, and for a
    workflow. `lock`: for a launch, under the lock of the person; whoever takes the share back or
    deletes the method waits."""
    if lock:
        await person_runs.lock(db)
        await workflow_access.lock(db, ctx.organization_id, method_id, "use")
    held = await workflows.authorize(db, ctx, method_id, "workflow:launch", now=now)
    statement = (
        select(_workflows.c.name, _workflows.c.description, _workflows.c.method)
        .where(_workflows.c.organization_id == ctx.organization_id)
        .where(_workflows.c.id == method_id, workflows.is_method(True))
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise workflow_runs.not_found()
    method = Method.model_validate(row.method)
    bases = missions.bases_of(method.plan) or await workflows.plugged_ids(db, method_id)
    readable = await knowledge_bases.readable_now(db, ctx, bases)
    return Launchable(
        method_id, row.name, row.description, method, held.is_owner, readable, len(bases)
    )


def missing_capabilities(
    ctx: OrgContext, method: Method, *, web: bool, services: Now
) -> list[MissionCapability | Literal["emails"]]:
    """Those of its plan that the person may not use now (FR-10), each once. `web`: whether the
    organization and the platform open it to them. `services`: their own mail and calendar, and the
    external tool that the plan was made with (spec 044, FR-15), and whether they may send
    emails, if it prepares some (spec 041)."""
    needed = dict.fromkeys(task.capability for task in method.plan.tasks)
    missing: list[MissionCapability | Literal["emails"]] = [
        name
        for name in needed
        if CAPABILITIES[name].permission not in ctx.permissions
        or (name in WEB and not web)
        or (name in SERVICES and name not in services.levels)
    ]
    if "mail_sending_disabled" in services.closed:
        missing.append("emails")
    return missing


async def launch(
    db: RequestDb,
    launched: Launchable,
    answers: Sequence[str],
    model_id: str,
    *,
    catalog: Catalog,
    now: datetime,
) -> MethodLaunched:
    """A new conversation with the plan of the method, its answers in their place, that waits for
    the approval of the person like any other (FR-7, FR-8). No model is called."""
    try:
        filled_in = filled(launched.name, launched.method, answers)
    except WrongAnswers:
        raise ApiError(
            422, "invalid_method_answer", "An answer is missing, or is not what is asked for."
        ) from None
    except TooLong:
        raise ApiError(
            422, "method_answer_too_long", "With these answers, a text of the plan is too long."
        ) from None
    conversation_id = await conversations.create(
        db,
        missions.AGENT_NAME,
        model_id,
        now,
        knowledge_base_ids=[base.knowledge_base_id for base in launched.readable],
        question=filled_in.request,
    )
    mission = await missions.record(
        db,
        conversation_id,
        Preparation(
            filled_in.request,
            filled_in.full_request,
            method_id=launched.id,
            from_method="own" if launched.is_owner else "received",
        ),
        "plan",
        filled_in.plan,
        catalog=catalog,
        now=now,
    )
    return MethodLaunched(conversation_id=conversation_id, mission_id=mission.id)


async def still_open(db: RequestDb, ctx: OrgContext, mission: Mission) -> bool:
    """Whether a Mission may still be approved or go on, as far as its method is concerned: it is
    not deleted, and the person may still launch it (FR-9, FR-12)."""
    if mission.from_method is None:
        return True
    if mission.method_id is None:
        return False
    person = ctx.principal.user_id
    access = await workflow_access.read(
        db,
        ctx.organization_id,
        person,
        await permissions_now(db, ctx.organization_id, person),
        mission.method_id,
    )
    return access is not None and "workflow:launch" in access.actions
