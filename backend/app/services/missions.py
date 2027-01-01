"""The Missions: the plan, its approval, its tasks and its end (spec 033, plan P3 and P5; spec 034,
plan P11; ADR-0026).

A Mission belongs to one person, in one organization, in one conversation. Every query names both
explicitly, with RLS underneath: that of anyone else, administrators included, is
`conversation_not_found`, like one that does not exist. The approval is the move from `pending` to
`running`, once, for the offer that was shown. Each message of the conversation that gave something
has a row: a question asked, a plan, or neither.

Every change that starts, ends or answers a Mission first takes the lock of its person
(`person_runs.lock`), then that of the conversation, as for the analyses. What is kept is what the
person wrote and the plan, made from it: never a passage, a note or the text of a task. Of a
revision, only positions and closed words: a model wrote its tasks after reading documents.
"""

import hashlib
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any, Final, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError
from sqlalchemy import and_, func, insert, null, select, update

from app.agents.blocks.limits import Limits
from app.agents.capabilities.labels import Label, kept_label
from app.agents.capabilities.registry import SERVICES, WEB, WEB_SEARCH
from app.agents.mission.context import DocumentRead
from app.agents.mission.cost import documents_at_most, maximum_micros
from app.agents.mission.crew import Crew
from app.agents.mission.plan import Outcome
from app.core.authz import KbContext, OrgContext
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import Catalog, ModelEntry
from app.db import tables
from app.db.context import RequestDb
from app.regular.schedule import read_or_weekly
from app.schemas.activity import Activity, MissionAtWork, MissionOver, MissionWaiting
from app.schemas.agents import RagOutcome
from app.schemas.calculations import KeptCalculation, read_calculations
from app.schemas.missions import (
    MAX_FULL_REQUEST,
    AnswerSending,
    Finding,
    MissionBase,
    MissionEnding,
    MissionLimit,
    MissionOffer,
    MissionOrigin,
    MissionPlan,
    MissionRevision,
    MissionStatus,
    MissionTaskView,
    MissionTool,
    MissionToolView,
    MissionView,
    TaskModels,
    TaskState,
)
from app.schemas.models import ModelRef
from app.schemas.outside import KeptOutside, Service, ServiceReason
from app.schemas.search import Citation
from app.schemas.web import WebUse
from app.services import audit, person_runs, search
from app.services.analyses import PreparedBy, plan_not_pending
from app.services.conversations import (
    append_exchange,
    asked,
    conversation_not_found,
    knowledge_bases_of,
    requests_of,
    require_alive,
    visible,
)
from app.tool_servers.arguments import shown_arguments

AGENT_NAME: Final = person_runs.MISSION
EARLIER_REQUESTS: Final = 3
_LOOKED_BACK: Final = 20

Decision = Literal["approved", "refused", "abandoned"]
_STATUS: Final[dict[Outcome, MissionStatus]] = {
    "plan": "pending",
    "questions": "asking",
    "simple": "simple",
    "impossible": "impossible",
}
_WAITING: Final = ("asking", "pending")

_missions = tables.missions


@dataclass(frozen=True)
class Mission:
    id: UUID
    conversation_id: UUID
    model_id: str  # its own or, before the spec 040, the one of its conversation
    status: MissionStatus
    request: str
    full_request: str
    asked: bool
    plan: MissionPlan
    task_states: tuple[TaskState, ...]  # those of the plan, then of its revisions
    ending: MissionEnding | None
    findings: tuple[Finding, ...]
    revisions: tuple[MissionRevision, ...]
    models: TaskModels | None  # of an automatic Mission, once approved (spec 038)
    created_at: datetime
    expires_at: datetime
    message_id: UUID | None
    executed: MissionPlan | None = None  # what gave the result, when it is not `plan` (spec 039)
    method_id: UUID | None = None  # the method that it comes from, unless it was deleted
    from_method: MissionOrigin | None = None
    automatic: bool = False  # Forge chose its model, and may use the strong one
    regular_task_id: UUID | None = None  # made by this regular task (spec 063)

    @property
    def is_received(self) -> bool:
        """Launched from a method that somebody else shared (spec 039, FR-12)."""
        return self.from_method == "received"


@dataclass(frozen=True)
class Preparation:
    """What a message starts: a new Mission, or one that waited, answered or corrected. `earlier`:
    the other requests of the conversation."""

    request: str
    full_request: str
    previous: MissionPlan | None = None  # the plan corrected
    asked: bool = False  # a question was already asked
    earlier: tuple[str, ...] = ()
    method_id: UUID | None = None  # launched from this method (spec 039), its plan as it is
    from_method: MissionOrigin | None = None
    regular_task_id: UUID | None = None  # made by this regular task (spec 063)


# The offer of the moment for a waiting plan, or its own `ApiError`: given by the route, since
# `decide()` is only called there; with the model of each task, if there are several.
OfferNow = Callable[[Mission], Awaitable[tuple[MissionOffer, TaskModels | None]]]


def mission_changed() -> ApiError:
    return ApiError(409, "mission_changed", "What the plan needs has changed. Read it again.")


def mission_request_too_long() -> ApiError:
    return ApiError(
        422, "mission_request_too_long", "This request, with its corrections, is too long."
    )


def sending_not_pending() -> ApiError:
    return ApiError(409, "sending_not_pending", "This is not what the Mission asks any more.")


# --- reading ---


def _of_person(db: RequestDb) -> Any:
    organization_id, user_id = person_runs.owner(db)
    m = _missions
    return and_(m.c.organization_id == organization_id, m.c.user_id == user_id)


async def _select(db: RequestDb, *conditions: Any) -> list[Mission]:
    """The Missions of the current person in the active organization that meet `conditions`."""
    m, c = _missions, tables.conversations
    statement = (
        select(m, *model_of(m))
        .join(
            c,
            and_(
                c.c.organization_id == m.c.organization_id,
                c.c.user_id == m.c.user_id,
                c.c.id == m.c.conversation_id,
            ),
        )
        .where(_of_person(db), *conditions)
        .order_by(m.c.created_at, m.c.id)
    )
    return [from_row(row) for row in (await db.connection.execute(statement)).all()]


def model_of(m: Any) -> tuple[Any, Any]:
    """The model of a Mission `m`, joined with its conversation, for `from_row`."""
    c = tables.conversations
    return (
        func.coalesce(m.c.model_id, c.c.model_id).label("used_model_id"),
        func.coalesce(m.c.automatic, c.c.automatic).label("was_automatic"),
    )


def from_row(row: Any) -> Mission:
    """A row of `missions`, with its model (`model_of`)."""
    return Mission(
        id=row.id,
        conversation_id=row.conversation_id,
        model_id=row.used_model_id,
        automatic=row.was_automatic,
        status=row.status,
        request=row.request,
        full_request=row.full_request,
        asked=row.asked,
        plan=MissionPlan.model_validate(row.plan),
        task_states=tuple(row.task_states),
        ending=row.ending,
        findings=tuple(map(Finding.model_validate, row.findings)),
        revisions=tuple(map(MissionRevision.model_validate, row.revisions)),
        models=_read_models(row.models),
        created_at=row.created_at,
        expires_at=row.expires_at,
        message_id=row.message_id,
        executed=None if row.executed is None else MissionPlan.model_validate(row.executed),
        method_id=row.method_id,
        from_method=row.from_method,
        regular_task_id=row.regular_task_id,
    )


def _read_models(kept: Any) -> TaskModels | None:
    with suppress(ValidationError):
        return None if kept is None else TaskModels.model_validate(kept)
    return None


async def find(db: RequestDb, mission_id: UUID) -> Mission:
    """The current person's Mission; 404 `conversation_not_found` for any other."""
    found = await _select(db, _missions.c.id == mission_id)
    if not found:
        raise conversation_not_found()
    return found[0]


async def calculations_of(
    db: RequestDb, ctx: OrgContext, mission_id: UUID, *, now: datetime, retention_days: int
) -> list[KeptCalculation]:
    """What gives again those of the result of the current person's Mission, as long as the person
    can read it in their history; 404 `conversation_not_found` for any other."""
    m, c, answer = _missions, tables.conversations, tables.conversation_messages
    statement = (
        select(m.c.calculations)
        .select_from(
            m.join(c, c.c.id == m.c.conversation_id).join(answer, answer.c.id == m.c.message_id)
        )
        .where(
            _of_person(db),
            m.c.id == mission_id,
            m.c.status == "completed",
            answer.c.discarded.is_(False),
            visible(ctx, now, retention_days),
        )
    )
    kept = (await db.connection.execute(statement)).scalar_one_or_none()
    if kept is None:
        raise conversation_not_found()
    return read_calculations(kept)


@dataclass(frozen=True)
class FinishedMission:
    """What a method may be made from (spec 039): the Mission, the bases of its conversation, the
    documents that it read, the passages that its result cites, its web pages, and what it took
    outside Forge. `label`: the mark of its result (spec 044)."""

    mission: Mission
    knowledge_base_ids: list[UUID]
    document_ids: list[UUID]
    chunk_ids: list[UUID]
    web: WebUse | None
    label: str
    outside: KeptOutside | None


def mission_not_reusable() -> ApiError:
    return ApiError(409, "mission_not_reusable", "This mission cannot become a method.")


async def finished(
    db: RequestDb, ctx: OrgContext, mission_id: UUID, *, now: datetime, retention_days: int
) -> FinishedMission:
    """The current person's Mission, over and still in their history; 404 `conversation_not_found`
    for any other, 409 `mission_not_reusable` if its result is not complete, or if it was launched
    from a method that somebody else shared: its instructions are not theirs (spec 039, FR-1,
    FR-12)."""
    m, c, answer = _missions, tables.conversations, tables.conversation_messages
    statement = (
        select(m, *model_of(m), answer.c.citations.label("cited"))
        .select_from(
            m.join(c, c.c.id == m.c.conversation_id).join(answer, answer.c.id == m.c.message_id)
        )
        .where(
            _of_person(db),
            m.c.id == mission_id,
            m.c.status == "completed",
            answer.c.discarded.is_(False),
            visible(ctx, now, retention_days),
        )
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise conversation_not_found()
    mission = from_row(row)
    if mission.ending != "complete" or mission.is_received:
        raise mission_not_reusable()
    return FinishedMission(
        mission,
        await knowledge_bases_of(db, mission.conversation_id),
        list(dict.fromkeys(UUID(one["document_id"]) for one in row.readings)),
        list(dict.fromkeys(UUID(one["chunk_id"]) for one in row.cited if "chunk_id" in one)),
        read_web(row.web),
        row.label,
        read_outside(row.outside),
    )


def read_web(kept: Any) -> WebUse | None:
    """What a result took from the web, from its row."""
    with suppress(ValidationError):
        return None if kept is None else WebUse.model_validate(kept)
    return None


def read_outside(kept: Any) -> KeptOutside | None:
    """What a result took from the mail, the calendar and an external tool, from its row."""
    with suppress(ValidationError):
        return None if kept is None else KeptOutside.model_validate(kept)
    return None


@dataclass(frozen=True)
class KeptResult:
    """What is kept with a result (spec 044). `label`: the mark of what it was written from."""

    mission: Mission
    label: str
    outside: KeptOutside | None


async def of_message(db: RequestDb, conversation_id: UUID, message_id: UUID) -> KeptResult | None:
    """The current person's Mission that gave this answer. Whether the person may still read it is
    for the caller."""
    m, c = _missions, tables.conversations
    statement = (
        select(m, *model_of(m))
        .select_from(m.join(c, c.c.id == m.c.conversation_id))
        .where(
            _of_person(db),
            m.c.conversation_id == conversation_id,
            m.c.message_id == message_id,
            m.c.status == "completed",
        )
    )
    row = (await db.connection.execute(statement)).one_or_none()
    return None if row is None else KeptResult(from_row(row), row.label, read_outside(row.outside))


async def outside_of(
    db: RequestDb, ctx: OrgContext, mission_id: UUID, *, now: datetime, retention_days: int
) -> KeptOutside:
    """What the result of the current person's Mission cites of outside Forge, as long as they can
    read it in their history; 404 `conversation_not_found` for any other."""
    m, c, answer = _missions, tables.conversations, tables.conversation_messages
    statement = (
        select(m.c.outside)
        .select_from(
            m.join(c, c.c.id == m.c.conversation_id).join(answer, answer.c.id == m.c.message_id)
        )
        .where(
            _of_person(db),
            m.c.id == mission_id,
            m.c.status == "completed",
            answer.c.discarded.is_(False),
            visible(ctx, now, retention_days),
        )
    )
    kept = read_outside((await db.connection.execute(statement)).scalar_one_or_none())
    if kept is None:
        raise conversation_not_found()
    return kept


_MOST_TOLD: Final = 5


async def mine(db: RequestDb, ctx: OrgContext, *, now: datetime, retention_days: int) -> Activity:
    """The Missions of the current person that they are told of (specs 059, 064): at work, ended
    without them, and waiting for them; as long as their conversation is in the history."""
    m, c = _missions, tables.conversations
    statement = (
        select(m.c.id, m.c.conversation_id, m.c.request, m.c.status, m.c.sending, m.c.expires_at)
        .select_from(m.join(c, c.c.id == m.c.conversation_id))
        .where(_of_person(db), visible(ctx, now, retention_days))
    )
    at_work = statement.where(m.c.status == "running", m.c.lease_expires_at > now)
    over = statement.where(m.c.unseen).order_by(m.c.finished_at.desc(), m.c.id).limit(_MOST_TOLD)
    wait = (
        statement.where(m.c.status.in_(_WAITING), m.c.expires_at > now)
        .order_by(m.c.expires_at, m.c.id)
        .limit(_MOST_TOLD)
    )
    running = (await db.connection.execute(at_work)).one_or_none()
    return Activity(
        running=None
        if running is None
        else MissionAtWork(
            mission_id=running.id,
            conversation_id=running.conversation_id,
            request=running.request,
            asks=running.sending is not None and "agreed" not in running.sending,
        ),
        unseen=[
            MissionOver(
                mission_id=row.id,
                conversation_id=row.conversation_id,
                request=row.request,
                completed=row.status == "completed",
            )
            for row in (await db.connection.execute(over)).all()
        ],
        waiting=[
            MissionWaiting(
                mission_id=row.id,
                conversation_id=row.conversation_id,
                request=row.request,
                asks_questions=row.status == "asking",
                expires_at=row.expires_at,
            )
            for row in (await db.connection.execute(wait)).all()
        ],
    )


async def seen(db: RequestDb, mission_id: UUID) -> None:
    """The person knows how their Mission ended; 404 for any other."""
    await find(db, mission_id)
    m = _missions
    await db.connection.execute(
        update(m).where(_of_person(db), m.c.id == mission_id, m.c.unseen).values(unseen=False)
    )


async def waits(db: RequestDb, conversation_id: UUID, *, now: datetime) -> bool:
    """Whether a message goes on with something in this conversation: questions, or a plan that is
    not that of a method (`next_preparation`)."""
    m = _missions
    statement = select(m.c.id).where(
        _of_person(db),
        m.c.conversation_id == conversation_id,
        m.c.status.in_(_WAITING),
        m.c.expires_at > now,
        m.c.from_method.is_(None),
    )
    return (await db.connection.execute(statement.limit(1))).first() is not None


NAMED_FILES: Final = 30


async def files_named(db: RequestDb, knowledge_base_ids: Sequence[UUID]) -> list[tuple[UUID, str]]:
    """The files of these bases that a preparation may name, each with its base, the last added
    first (spec 058, FR-1): what was uploaded and that the person can read now. Without a reader of
    Drive, `search` leaves its files out: their rights are not checked here."""
    _, user_id = person_runs.owner(db)
    listed = await search.list_documents(
        db, user_id, knowledge_base_ids, NAMED_FILES, added_since=datetime.min.replace(tzinfo=UTC)
    )
    return [(one.knowledge_base_id, one.name) for one in listed]


async def next_preparation(
    db: RequestDb, conversation_id: UUID, message: str, *, forge: bool = False, now: datetime
) -> Preparation:
    """What `message` prepares in its conversation: the answer to the questions, or the correction
    of the plan, that still waits there; a new Mission otherwise. Nothing changes until something is
    prepared (`record`). `forge` (spec 040): the other requests are those of the whole discussion,
    whatever their mode. Never an answer: a plan holds nothing of a document."""
    m = _missions
    waiting = await _select(
        db, m.c.conversation_id == conversation_id, m.c.status.in_(_WAITING), m.c.expires_at > now
    )
    prepared = Preparation(message, message)
    # What was launched from a method is not corrected: its plan is frozen, and a correction would
    # tell the instructions of somebody else (spec 039). The message asks for a new Mission.
    if waiting and waiting[0].from_method is None:
        before = waiting[0]
        full = f"{before.full_request}\n\n{message}"
        if len(full) > MAX_FULL_REQUEST:
            raise mission_request_too_long()
        plan = before.plan if before.plan.tasks else None
        prepared = Preparation(message, full, plan, before.asked)
    others = (
        select(m.c.request)
        .where(_of_person(db), m.c.conversation_id == conversation_id)
        .order_by(m.c.created_at.desc(), m.c.id)
        .limit(_LOOKED_BACK)
    )
    rows: Sequence[str] = (
        await requests_of(db, conversation_id, _LOOKED_BACK)
        if forge
        else (await db.connection.execute(others)).scalars().all()
    )
    earlier = [text for text in dict.fromkeys(rows) if text not in prepared.full_request]
    return replace(prepared, earlier=tuple(reversed(earlier[:EARLIER_REQUESTS])))


# --- writing ---


async def _change(db: RequestDb, mission_id: UUID, before: MissionStatus, **values: Any) -> bool:
    """Change the current person's Mission if its status is still `before`; whether it was. What it
    was about to send is asked only while it runs (spec 037)."""
    m = _missions
    if "status" in values:
        values["sending"] = null()
    result = await db.connection.execute(
        update(m).where(_of_person(db), m.c.id == mission_id, m.c.status == before).values(**values)
    )
    return result.rowcount == 1


async def _record_decision(
    db: RequestDb, mission: Mission, decision: Decision, *, catalog: Catalog, now: datetime
) -> None:
    """What became of a plan (FR-29): the decision, the model and a number."""
    await audit.record(
        db,
        action="agent.plan_decided",
        outcome="success",
        now=now,
        target_type="agent",
        target_id=AGENT_NAME,
        details={
            "decision": decision,
            "model_id": mission.model_id,
            "provider": catalog.require(mission.model_id).provider,
            "tasks": len(mission.plan.tasks),
        },
    )


async def _close_waiting(
    db: RequestDb,
    mission: Mission,
    decision: Literal["refused", "abandoned"],
    *,
    catalog: Catalog,
    now: datetime,
) -> None:
    await _change(db, mission.id, mission.status, status=decision, finished_at=now)
    if mission.status == "pending":  # questions are no plan
        await _record_decision(db, mission, decision, catalog=catalog, now=now)


async def record(
    db: RequestDb,
    conversation_id: UUID,
    preparation: Preparation,
    outcome: Outcome,
    plan: MissionPlan,
    *,
    catalog: Catalog,
    now: datetime,
    by: PreparedBy | None = None,
) -> Mission:
    """What the preparation gave, about to be shown. What waited in the conversation until now is
    abandoned; a plan or questions then wait for `APPROVAL_LIFETIME`. `by`: without it, the model of
    the conversation."""
    await person_runs.lock(db)
    await require_alive(db, conversation_id)
    m = _missions
    for before in await _select(
        db, m.c.conversation_id == conversation_id, m.c.status.in_(_WAITING)
    ):
        await _close_waiting(db, before, "abandoned", catalog=catalog, now=now)
    organization_id, user_id = person_runs.owner(db)
    mission_id, status = uuid4(), _STATUS[outcome]
    await asked(db, conversation_id, preparation.request)
    await db.connection.execute(
        insert(m).values(
            id=mission_id,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conversation_id,
            request=preparation.request,
            full_request=preparation.full_request,
            asked=preparation.asked or outcome == "questions",
            plan=plan.model_dump(mode="json"),
            status=status,
            task_states=["waiting" for _ in plan.tasks],
            readings=[],
            limits=[],
            created_at=now,
            expires_at=now + person_runs.APPROVAL_LIFETIME,
            finished_at=None if status in _WAITING else now,
            method_id=preparation.method_id,
            from_method=preparation.from_method,
            regular_task_id=preparation.regular_task_id,
            model_id=None if by is None else by.model_id,
            automatic=None if by is None else by.automatic,
        )
    )
    return await find(db, mission_id)


async def _waiting_plan(
    db: RequestDb, mission_id: UUID, *, catalog: Catalog, now: datetime
) -> Mission:
    """The person's plan, still to be answered; 409 `plan_not_pending` otherwise. A plan found
    expired is abandoned, and that is committed although the request is refused."""
    await person_runs.lock(db)
    mission = await find(db, mission_id)
    if mission.status != "pending":
        raise plan_not_pending()
    if mission.expires_at <= now:
        await _close_waiting(db, mission, "abandoned", catalog=catalog, now=now)
        await db.commit_and_raise(plan_not_pending())
    return mission


async def approve(
    db: RequestDb,
    mission_id: UUID,
    fingerprint: str,
    *,
    offer_now: OfferNow,
    catalog: Catalog,
    now: datetime,
) -> Mission:
    """Start a plan, in the request's transaction, before any stream is opened. The checks come in
    this order: the person's plan (404), still waiting (409), the bases and the model now
    (`offer_now`), the same offer as the one that was shown (409), nothing else at work (409). A
    refusal leaves the plan waiting."""
    mission = await _waiting_plan(db, mission_id, catalog=catalog, now=now)
    offered, models = await offer_now(mission)
    if offered.fingerprint != fingerprint:
        raise mission_changed()
    if await person_runs.at_work(db, catalog=catalog, now=now) is not None:
        raise person_runs.run_in_progress()
    await _change(
        db,
        mission_id,
        "pending",
        status="running",
        lease_expires_at=now + person_runs.LEASE,
        models=null() if models is None else models.model_dump(mode="json"),
    )
    await _record_decision(db, mission, "approved", catalog=catalog, now=now)
    return await find(db, mission_id)


async def refuse(db: RequestDb, mission_id: UUID, *, catalog: Catalog, now: datetime) -> None:
    """The person refuses their plan: nothing is read, and no call to the model follows."""
    mission = await _waiting_plan(db, mission_id, catalog=catalog, now=now)
    await _close_waiting(db, mission, "refused", catalog=catalog, now=now)


async def keep_running(db: RequestDb, mission_id: UUID, *, now: datetime) -> bool:
    """Whether the person's Mission is still at work, its lease then extended: asked before each
    task and each call to the model."""
    await person_runs.lock(db)
    return await _change(db, mission_id, "running", lease_expires_at=now + person_runs.LEASE)


async def record_states(
    db: RequestDb,
    mission_id: UUID,
    states: Sequence[TaskState],
    revisions: Sequence[MissionRevision] = (),
) -> None:
    """Where the tasks are, those of `revisions` included; nothing once the Mission is over."""
    await _change(db, mission_id, "running", task_states=list(states), revisions=_dumped(revisions))


async def record_models(db: RequestDb, mission_id: UUID, models: TaskModels) -> None:
    """The same, for the tasks done again (spec 038)."""
    await _change(db, mission_id, "running", models=models.model_dump(mode="json"))


def _dumped(models: Sequence[BaseModel]) -> list[Any]:
    return [model.model_dump(mode="json") for model in models]


async def ask_sending(db: RequestDb, mission_id: UUID, sending_id: UUID) -> bool:
    """The Mission asks its person whether something may leave (spec 037, FR-7). What it is, only
    the stream says: nothing of it is written here. False: it is not at work any more."""
    return await _change(db, mission_id, "running", sending={"id": str(sending_id)})


async def answer_sending(db: RequestDb, mission_id: UUID, answer: AnswerSending) -> None:
    """The answer of its person, given once to the question of the moment; 409 otherwise."""
    await find(db, mission_id)
    m = _missions
    asked = str(answer.sending_id)
    given = {
        "id": asked,
        "agreed": answer.agreed,
        "words": answer.words,
        "kept": answer.kept,
    }
    result = await db.connection.execute(
        update(m)
        .where(_of_person(db), m.c.id == mission_id, m.c.status == "running")
        .where(m.c.sending == {"id": asked})
        .values(sending=given)
    )
    if result.rowcount != 1:
        raise sending_not_pending()


async def take_sending(
    db: RequestDb, mission_id: UUID, sending_id: UUID, *, last: bool
) -> AnswerSending | None:
    """The answer, erased once read; None while there is none. `last`: it is not waited for any
    more, and none will be accepted."""
    m = _missions
    statement = (
        select(m.c.sending)
        .where(_of_person(db), m.c.id == mission_id, m.c.status == "running")
        .with_for_update()
    )
    found: dict[str, Any] = (await db.connection.execute(statement)).scalar_one_or_none() or {}
    answered = found.get("id") == str(sending_id) and "agreed" in found
    if answered or last:
        await _change(db, mission_id, "running", sending=null())
    if not answered:
        return None
    return AnswerSending(
        sending_id=sending_id,
        agreed=found["agreed"],
        words=found["words"],
        kept=found.get("kept"),
    )


async def stop(db: RequestDb, mission_id: UUID) -> None:
    """The person stops their Mission (404 for any other); nothing if it is over. Without a
    `finished_at`, its end is still to be logged: by its stream (`close`), or by a later approval if
    the stream is dead (`person_runs.at_work`)."""
    await person_runs.lock(db)
    await find(db, mission_id)
    await _change(db, mission_id, "running", status="interrupted", lease_expires_at=None)


async def close(
    db: RequestDb,
    mission_id: UUID,
    status: Literal["interrupted", "failed"],
    *,
    unseen: bool = False,
    now: datetime,
) -> Literal["interrupted", "failed"] | None:
    """The end of a Mission without a result, for its stream: how it ended, which the caller logs in
    this same transaction. « interrupted », whatever `status`, once its person stopped it. None: its
    end is already logged. `unseen`: no page of the person shows it; that it was stopped, they
    know."""
    await person_runs.lock(db)
    if await _change(
        db,
        mission_id,
        "running",
        status=status,
        unseen=unseen,
        lease_expires_at=None,
        finished_at=now,
    ):
        return status
    m = _missions
    stopped = await db.connection.execute(
        update(m)
        .where(_of_person(db), m.c.id == mission_id)
        .where(m.c.status == "interrupted", m.c.finished_at.is_(None))
        .values(finished_at=now)
    )
    return "interrupted" if stopped.rowcount == 1 else None


async def finish(
    db: RequestDb,
    mission: Mission,
    *,
    answer: str,
    outcome: RagOutcome,
    citations: Sequence[Citation],
    states: Sequence[TaskState],
    readings: Sequence[DocumentRead],
    limits: Sequence[MissionLimit],
    ending: MissionEnding,
    findings: Sequence[Finding],
    revisions: Sequence[MissionRevision],
    label: Label,
    calculations: Sequence[KeptCalculation] = (),
    web: WebUse | None = None,
    outside: KeptOutside | None = None,
    executed: MissionPlan | None = None,
    unseen: bool = False,
    now: datetime,
) -> UUID | None:
    """Record the verified result, in one transaction: the exchange, the states of the tasks, how
    each document was read, what gives its calculations again, and what it took from the `web` and
    from `outside`. `executed`: the plan that really gave the result, when it is not the one
    approved (spec 039). `unseen`: no page of the person shows it (spec 059).
    `citations` and `readings`: of documents only. Returns the id of the answer;
    None, with nothing written, if the Mission is not at work any more."""
    await person_runs.lock(db)
    await require_alive(db, mission.conversation_id)
    if (await find(db, mission.id)).status != "running":
        return None
    message_id = await append_exchange(
        db,
        mission.conversation_id,
        question=mission.request,
        answer=answer,
        outcome=outcome,
        citations=citations,
        partial_access=None,
        now=now,
    )
    await _change(
        db,
        mission.id,
        "running",
        status="completed",
        unseen=unseen,
        lease_expires_at=None,
        finished_at=now,
        task_states=list(states),
        readings=[
            {
                "document_id": str(one.document_id),
                "knowledge_base_id": str(one.knowledge_base_id),
                "reading": one.reading,
            }
            for one in readings
        ],
        limits=list(limits),
        ending=ending,
        findings=_dumped(findings),
        revisions=_dumped(revisions),
        calculations=_dumped(calculations),
        web=null() if web is None else web.model_dump(mode="json"),
        outside=null() if outside is None else outside.model_dump(mode="json"),
        executed=null() if executed is None else executed.model_dump(mode="json"),
        label=kept_label(label),
        message_id=message_id,
    )
    return message_id


# --- what is shown ---


def bases_of(plan: MissionPlan) -> list[UUID]:
    """The bases that its tasks search, each once."""
    return list(dict.fromkeys(base for task in plan.tasks for base in task.knowledge_base_ids))


def model_ref(entry: ModelEntry) -> ModelRef:
    return ModelRef(id=entry.id, display_name=entry.display_name, provider=entry.provider)


def models_of(plan: MissionPlan, crew: Crew) -> TaskModels | None:
    """The model of each task; None when the same one does everything."""
    if crew.is_alone:
        return None
    entries = crew.for_tasks(plan.tasks, items=len(plan.expected_items))
    return TaskModels(tasks=tuple(None if one is None else model_ref(one) for one in entries))


def can_be_regular(mission: Mission) -> bool:
    """Whether its plan may be done again without its person (spec 063, FR-5): it only reads and
    writes inside Forge, and its instructions are theirs."""
    tasks = mission.plan.tasks
    return (
        bool(tasks)
        and not mission.is_received
        and not mission.plan.emails
        and all(task.capability not in WEB | SERVICES for task in tasks)
    )


def limits_of(mission: Mission, crew: Crew, settings: Settings) -> Limits:
    """What the run of this plan may use: the most that it can need, within the limits of the
    operator."""
    limits = Limits.from_settings(settings)
    tasks = mission.plan.tasks
    return replace(
        limits,
        documents=documents_at_most(tasks, limits),
        cost_micros=maximum_micros(
            crew,
            tasks,
            limits,
            items=len(mission.plan.expected_items),
            verifying=settings.missions_verify and bool(mission.plan.expected_items),
            emails=mission.plan.emails,
        ),
    )


def offer(
    mission: Mission,
    readable: Sequence[KbContext],
    crew: Crew,
    settings: Settings,
    services: Mapping[Service, str] = MappingProxyType({}),
) -> MissionOffer | None:
    """What an approval would agree to now, on the bases of the plan among those that the person can
    read, `readable`; None without any. A plan on the web, or on the `services` of the person, alone
    needs none of them (spec 037, spec 044). `services`: the level of each one that it uses."""
    used = set(bases_of(mission.plan))
    bases = sorted(
        (base for base in readable if base.knowledge_base_id in used),
        key=lambda base: str(base.knowledge_base_id),
    )
    if not bases and (used or not readable):
        return None
    limits, entry = limits_of(mission, crew, settings), crew.balanced
    minutes = int(limits.duration.total_seconds() // 60)
    agreed = {
        "mission": str(mission.id),
        "plan": mission.plan.model_dump(mode="json"),
        "bases": [[str(base.knowledge_base_id), base.name, base.level] for base in bases],
        "model": [entry.id, entry.provider, repr(entry.cost)],
        "limits": [limits.documents, minutes, limits.cost_micros],
    }
    if services:  # the servers and their tools are in the plan
        agreed["services"] = dict(sorted(services.items()))
    if not crew.is_alone:
        agreed["strong_model"] = [crew.strong.id, crew.strong.provider, repr(crew.strong.cost)]
    canonical = json.dumps(agreed, sort_keys=True, ensure_ascii=True).encode()
    return MissionOffer(
        fingerprint=hashlib.sha256(canonical).hexdigest(),
        knowledge_bases=[MissionBase(id=base.knowledge_base_id, name=base.name) for base in bases],
        model=model_ref(entry),
        models=[model_ref(one) for one in crew.entries],
        max_documents=limits.documents,
        max_minutes=minutes,
        max_cost_usd=limits.cost_micros / 1_000_000,
    )


def tool_view(tool: MissionTool) -> MissionToolView:
    """Every argument of every call, as it would leave."""
    return MissionToolView(
        server=tool.server,
        host=tool.host,
        name=tool.name,
        kind=tool.kind,
        calls=[shown_arguments(call) for call in tool.calls],
    )


def view(
    mission: Mission,
    names: Mapping[UUID, str],
    *,
    now: datetime,
    offer: MissionOffer | None = None,
    models: TaskModels | None = None,
    closed: Sequence[ServiceReason] = (),
    is_regular: bool = False,
) -> MissionView:
    """`names`: those of the bases that the person can read now. `models`: those that `offer` would
    give to the tasks; once approved, those that were agreed to. `closed`: why a service of the plan
    can no longer be used. What waited too long is abandoned,
    even if nothing wrote it yet; a task at work, or still to come, of a Mission that is over was
    not done."""
    plan, status = mission.plan, mission.status
    if status in _WAITING and mission.expires_at <= now:
        status, offer = "abandoned", None
    over = status in ("completed", "interrupted", "failed")
    given = mission.models or models or TaskModels(tasks=())
    by_task = [*given.tasks, *(None for _ in plan.tasks)]
    states: list[TaskState] = [
        "skipped" if over and state in ("waiting", "running") else state
        for state in mission.task_states
    ]
    return MissionView(
        mission_id=mission.id,
        status=status,
        understanding=plan.understanding,
        questions=list(plan.questions),
        tasks=[
            MissionTaskView(
                name=task.name,
                capability=task.capability,
                # Those of a method that somebody shared are its owner's (spec 039, FR-12); but
                # what leaves, or is looked for, is always shown to who agrees to it (spec 037,
                # FR-5; spec 044, FR-3).
                instructions=""
                if mission.is_received and task.capability != WEB_SEARCH.name
                else task.instructions,
                expected="" if mission.is_received else task.expected,
                after=list(task.after),
                knowledge_bases=[names[b] for b in task.knowledge_base_ids if b in names],
                max_documents=task.max_documents,
                recent_days=task.recent_days,
                addresses=list(task.addresses),
                words=task.words,
                period=task.period,
                tool=None if task.tool is None else tool_view(task.tool),
                state=state,
                model=model,
                redone=n in given.redone,
            )
            for n, (task, state, model) in enumerate(zip(plan.tasks, states, by_task, strict=False))
        ],
        not_possible=list(plan.not_possible),
        expected_items=list(plan.expected_items),
        slides=plan.slides,
        deposit=plan.deposit,
        emails=plan.emails,
        closed=list(dict.fromkeys([*plan.closed, *closed])),
        assistant=plan.assistant,
        revisions=list(mission.revisions),
        added=states[len(plan.tasks) :],
        ending=mission.ending,
        findings=list(mission.findings),
        offer=offer,
        expires_at=mission.expires_at,
        from_method=mission.from_method,
        regular=read_or_weekly(mission.full_request) if plan.regular else None,
        can_be_regular=can_be_regular(mission),
        is_regular=is_regular or mission.regular_task_id is not None,
    )
