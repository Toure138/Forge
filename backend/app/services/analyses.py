"""The analyses of the Analyst: the plan, its approval and its end (spec 012; ADR-0014; plan « Flux
d'une analyse », « Statuts », « Verrous »; FR-4, FR-5, FR-9, FR-13, FR-14, FR-21 to FR-25).

An analysis belongs to one person, in one organization, in one conversation. Every query names
both explicitly, with RLS underneath: the analysis of anyone else, administrators included, is
`conversation_not_found`, like one that does not exist. The approval is the move from `pending` to
`running`, once. Nothing here ever holds a document name, a passage nor a note.

Every change starts with a lock of the transaction, one per person and organization, shared with
the runs of the workflows (`person_runs.lock`, spec 018), taken BEFORE the lock of the conversation
(`conversations.append_exchange`): one order, hence no deadlock. The statuses are read under it;
the two unique indexes of migration 0011 remain a second barrier.

Postgres lets `forge_app` add a row to `analysis_documents` (it can neither change nor delete
one, but its reading): the documents are only ever written with their plan, here, in the same
transaction.
"""

from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal
from uuid import UUID, uuid4

from sqlalchemy import and_, func, insert, or_, select, update

from app.agents.rag.citations import strip_citation_markers
from app.core.errors import ApiError
from app.core.llm import Catalog
from app.db import tables
from app.db.context import RequestDb
from app.schemas.agents import RagOutcome
from app.schemas.analyses import AnalysisLimit, AnalysisReading, AnalysisStatus, DocumentReading
from app.schemas.audit import AuditDetailValue
from app.schemas.search import Citation
from app.services import audit, person_runs
from app.services.conversations import (
    append_exchange,
    asked,
    conversation_not_found,
    require_alive,
)
from app.services.document_access import PlannedReading

AGENT_NAME: Final = person_runs.ANALYST
PLAN_LIFETIME: Final = timedelta(hours=1)
LEASE: Final = person_runs.LEASE

Decision = Literal["approved", "refused", "abandoned"]

_analyses = tables.analyses
_documents = tables.analysis_documents


@dataclass(frozen=True)
class PreparedBy:
    """The model that prepared a plan, and whether Forge chose it (spec 040): the messages of one
    discussion may each have their own."""

    model_id: str
    automatic: bool


@dataclass(frozen=True)
class NewPlan:
    """What the preparation gives to record: the documents in the order they will be read."""

    request: str
    understanding: str
    documents: Sequence[PlannedReading]
    searches_used: int
    spent_micros: int
    max_cost_micros: int
    limits: Sequence[AnalysisLimit]


@dataclass(frozen=True)
class Analysis:
    id: UUID
    conversation_id: UUID
    model_id: str  # its own or, before the spec 040, the one of its conversation
    automatic: bool
    status: AnalysisStatus
    request: str
    understanding: str
    documents: list[PlannedReading]  # without those removed by the person
    searches_used: int
    spent_micros: int  # while preparing
    max_cost_micros: int
    limits: list[AnalysisLimit]
    expires_at: datetime
    lease_expires_at: datetime | None


def _owner(db: RequestDb) -> tuple[UUID, UUID]:
    if db.organization_id is None or db.user_id is None:
        raise RuntimeError("analyses need the active organization and the current user")
    return db.organization_id, db.user_id


async def _select(db: RequestDb, *conditions: Any) -> list[Analysis]:
    """The analyses of the current person in the active organization that meet `conditions`."""
    organization_id, user_id = _owner(db)
    a, c, d = _analyses, tables.conversations, _documents
    statement = (
        select(
            a,
            func.coalesce(a.c.model_id, c.c.model_id).label("used_model_id"),
            func.coalesce(a.c.automatic, c.c.automatic).label("was_automatic"),
        )
        .join(
            c,
            and_(
                c.c.organization_id == a.c.organization_id,
                c.c.user_id == a.c.user_id,
                c.c.id == a.c.conversation_id,
            ),
        )
        .where(a.c.organization_id == organization_id)
        .where(a.c.user_id == user_id)
        .where(*conditions)
    )
    found = []
    for row in (await db.connection.execute(statement)).all():
        documents = (
            select(
                d.c.document_id,
                d.c.knowledge_base_id,
                d.c.planned_characters,
                d.c.total_characters,
            )
            .where(d.c.organization_id == organization_id)
            .where(d.c.user_id == user_id)
            .where(d.c.analysis_id == row.id)
            .where(d.c.reading != "removed")
            .order_by(d.c.position)
        )
        found.append(
            Analysis(
                id=row.id,
                conversation_id=row.conversation_id,
                model_id=row.used_model_id,
                automatic=row.was_automatic,
                status=row.status,
                request=row.request,
                understanding=row.understanding,
                documents=[
                    PlannedReading(*document)
                    for document in (await db.connection.execute(documents)).all()
                ],
                searches_used=row.searches_used,
                spent_micros=row.spent_micros,
                max_cost_micros=row.max_cost_micros,
                limits=list(row.limits),
                expires_at=row.expires_at,
                lease_expires_at=row.lease_expires_at,
            )
        )
    return found


# Refuses (with its own `ApiError`) an approval whose bases are no longer readable, or whose model
# is no longer permitted: given by the route, since `decide()` is only called there.
StillPermitted = Callable[[Analysis], Awaitable[None]]


def plan_not_pending() -> ApiError:
    return ApiError(409, "plan_not_pending", "This plan can no longer be answered.")


def analysis_already_running() -> ApiError:
    return ApiError(409, "analysis_already_running", "Another analysis is already running.")


def documents_not_in_plan() -> ApiError:
    return ApiError(
        422, "documents_not_in_plan", "Keep at least one document of the plan, and no other."
    )


async def find(db: RequestDb, analysis_id: UUID) -> Analysis:
    """The current person's analysis; 404 `conversation_not_found` for any other."""
    found = await _select(db, _analyses.c.id == analysis_id)
    if not found:
        raise conversation_not_found()
    return found[0]


async def _change(
    db: RequestDb, analysis_id: UUID, before: AnalysisStatus, *conditions: Any, **values: Any
) -> bool:
    """Change the current person's analysis if its status is still `before` (and `conditions` are
    met); whether it was."""
    organization_id, user_id = _owner(db)
    a = _analyses
    result = await db.connection.execute(
        update(a)
        .where(a.c.organization_id == organization_id)
        .where(a.c.user_id == user_id)
        .where(a.c.id == analysis_id)
        .where(a.c.status == before)
        .where(*conditions)
        .values(**values)
    )
    return result.rowcount == 1


async def _record_decision(
    db: RequestDb,
    analysis: Analysis,
    decision: Decision,
    *,
    kept: int,
    catalog: Catalog,
    now: datetime,
) -> None:
    """FR-24: what became of a plan, in identifiers and numbers. Of a plan refused or abandoned,
    no document is kept."""
    details: dict[str, AuditDetailValue] = {
        "decision": decision,
        "model_id": analysis.model_id,
        "provider": catalog.require(analysis.model_id).provider,
        "documents_kept": kept,
        "documents_removed": len(analysis.documents) - kept,
    }
    await audit.record(
        db,
        action="agent.plan_decided",
        outcome="success",
        now=now,
        target_type="agent",
        target_id=AGENT_NAME,
        details=details,
    )


async def _close_plan(
    db: RequestDb,
    analysis: Analysis,
    decision: Literal["refused", "abandoned"],
    *,
    catalog: Catalog,
    now: datetime,
) -> None:
    await _change(db, analysis.id, "pending", status=decision, finished_at=now)
    await _record_decision(db, analysis, decision, kept=0, catalog=catalog, now=now)


async def abandon_pending(
    db: RequestDb, conversation_id: UUID, *, catalog: Catalog, now: datetime
) -> None:
    """A new message in the conversation: its waiting plan, if any, can no longer be approved."""
    await person_runs.lock(db)
    for plan in await _select(
        db, _analyses.c.conversation_id == conversation_id, _analyses.c.status == "pending"
    ):
        await _close_plan(db, plan, "abandoned", catalog=catalog, now=now)


async def _insert(
    db: RequestDb,
    conversation_id: UUID,
    plan: NewPlan,
    by: PreparedBy | None,
    *,
    now: datetime,
    **values: Any,
) -> UUID:
    """The row of an analysis, with its documents."""
    organization_id, user_id = _owner(db)
    analysis_id = uuid4()
    await asked(db, conversation_id, plan.request)
    await db.connection.execute(
        insert(_analyses).values(
            id=analysis_id,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conversation_id,
            request=plan.request,
            understanding=plan.understanding,
            searches_used=plan.searches_used,
            spent_micros=plan.spent_micros,
            max_cost_micros=plan.max_cost_micros,
            limits=list(plan.limits),
            created_at=now,
            expires_at=now + PLAN_LIFETIME,
            model_id=None if by is None else by.model_id,
            automatic=None if by is None else by.automatic,
            **values,
        )
    )
    if plan.documents:
        await db.connection.execute(
            insert(_documents),
            [
                {
                    "organization_id": organization_id,
                    "user_id": user_id,
                    "analysis_id": analysis_id,
                    "document_id": document.document_id,
                    "knowledge_base_id": document.knowledge_base_id,
                    "position": position,
                    "planned_characters": document.planned_characters,
                    "total_characters": document.total_characters,
                    "reading": "planned",
                }
                for position, document in enumerate(plan.documents)
            ],
        )
    return analysis_id


async def record_plan(
    db: RequestDb,
    conversation_id: UUID,
    plan: NewPlan,
    *,
    by: PreparedBy | None = None,
    catalog: Catalog,
    now: datetime,
) -> Analysis:
    """The plan about to be shown, waiting for the approval of its person for `PLAN_LIFETIME`. Any
    other plan waiting in the conversation (two messages at once) is abandoned first. `by`: without
    it, that of the conversation."""
    if not plan.documents:
        raise ValueError("a plan has at least one document")
    await require_alive(db, conversation_id)
    await abandon_pending(db, conversation_id, catalog=catalog, now=now)
    return await find(db, await _insert(db, conversation_id, plan, by, now=now, status="pending"))


async def history(db: RequestDb, conversation_id: UUID, turns: int) -> list[tuple[str, str | None]]:
    """The last `turns` requests of a conversation, oldest first, each with the result shown (its
    citation markers removed) or None: refused, stopped or failed, it still helps to understand
    the next one (AC-19). A result comes from documents: untrusted."""
    organization_id, user_id = _owner(db)
    a, m = _analyses, tables.conversation_messages
    statement = (
        select(a.c.request, m.c.content)
        .outerjoin(
            m,
            and_(
                m.c.organization_id == a.c.organization_id,
                m.c.user_id == a.c.user_id,
                m.c.conversation_id == a.c.conversation_id,
                m.c.id == a.c.message_id,
            ),
        )
        .where(a.c.organization_id == organization_id)
        .where(a.c.user_id == user_id)
        .where(a.c.conversation_id == conversation_id)
        .order_by(a.c.created_at.desc(), a.c.id)
        .limit(turns)
    )
    rows = (await db.connection.execute(statement)).all()
    return [
        (row.request, None if row.content is None else strip_citation_markers(row.content))
        for row in reversed(rows)
    ]


async def _waiting_plan(
    db: RequestDb, analysis_id: UUID, *, catalog: Catalog, now: datetime
) -> Analysis:
    """The person's plan, still to be answered; 409 `plan_not_pending` otherwise. A plan found
    expired is abandoned, and that is committed although the request is refused."""
    await person_runs.lock(db)
    plan = await find(db, analysis_id)
    if plan.status != "pending":
        raise plan_not_pending()
    if plan.expires_at <= now:
        await _close_plan(db, plan, "abandoned", catalog=catalog, now=now)
        await db.commit_and_raise(plan_not_pending())
    return plan


async def approve(
    db: RequestDb,
    analysis_id: UUID,
    document_ids: Collection[UUID],
    *,
    still_permitted: StillPermitted,
    catalog: Catalog,
    now: datetime,
) -> Analysis:
    """Start the analysis of a plan with the documents kept (plan « Accord »), in the request's
    transaction, before any stream is opened. The checks come in this order: the person's plan
    (404), still waiting (409), the documents kept, all of the plan (422), the bases and the model
    (`still_permitted`), nothing else at work (409). A refusal leaves the plan waiting."""
    plan = await _waiting_plan(db, analysis_id, catalog=catalog, now=now)
    kept, planned = set(document_ids), {document.document_id for document in plan.documents}
    if not kept or not kept <= planned:
        raise documents_not_in_plan()
    await still_permitted(plan)
    await _require_none_at_work(db, catalog=catalog, now=now)

    cut = any(
        document.planned_characters < document.total_characters
        for document in plan.documents
        if document.document_id in kept
    )
    # The documents removed may be the only ones that the volume cut (FR-12).
    limits = [limit for limit in plan.limits if limit != "volume" or cut]
    await _change(
        db,
        analysis_id,
        "pending",
        status="running",
        lease_expires_at=now + LEASE,
        limits=limits,
    )
    await _set_reading(db, analysis_id, planned - kept, "removed")
    await _record_decision(db, plan, "approved", kept=len(kept), catalog=catalog, now=now)
    return await find(db, analysis_id)


async def _require_none_at_work(db: RequestDb, *, catalog: Catalog, now: datetime) -> None:
    """FR-13, and spec 018, FR-14: neither another analysis, nor a Mission, nor a run of a workflow
    at work."""
    match await person_runs.at_work(db, catalog=catalog, now=now):
        case "analysis":
            raise analysis_already_running()
        case "workflow" | "mission":
            raise person_runs.run_in_progress()


async def _set_reading(
    db: RequestDb, analysis_id: UUID, document_ids: Collection[UUID], reading: AnalysisReading
) -> None:
    """How documents still « planned » were read, or that they were removed."""
    organization_id, user_id = _owner(db)
    d = _documents
    await db.connection.execute(
        update(d)
        .where(d.c.organization_id == organization_id)
        .where(d.c.user_id == user_id)
        .where(d.c.analysis_id == analysis_id)
        .where(d.c.document_id.in_(list(document_ids)))
        .where(d.c.reading == "planned")
        .values(reading=reading)
    )


async def refuse(db: RequestDb, analysis_id: UUID, *, catalog: Catalog, now: datetime) -> None:
    """The person refuses their plan: nothing is read, and no call to the model follows."""
    plan = await _waiting_plan(db, analysis_id, catalog=catalog, now=now)
    await _close_plan(db, plan, "refused", catalog=catalog, now=now)


async def keep_running(db: RequestDb, analysis_id: UUID, *, now: datetime) -> bool:
    """Whether the person's analysis is still running, its lease then extended: asked before each
    call to the model. False once it was stopped, ended, or replaced after its lease."""
    await person_runs.lock(db)
    return await _change(db, analysis_id, "running", lease_expires_at=now + LEASE)


async def end(
    db: RequestDb,
    analysis_id: UUID,
    status: Literal["interrupted", "failed"],
    *,
    now: datetime,
) -> bool:
    """End a running analysis without a result; False if it was not running any more."""
    await person_runs.lock(db)
    return await _change(
        db, analysis_id, "running", status=status, lease_expires_at=None, finished_at=now
    )


async def stop(db: RequestDb, analysis_id: UUID) -> None:
    """FR-14: the person stops their analysis (404 for any other); nothing if it is over. Without a
    `finished_at`, its end is still to be logged: by its stream (`close`), which knows what it
    used, or by a later approval if the stream is dead (`person_runs.at_work`)."""
    await person_runs.lock(db)
    await find(db, analysis_id)
    await _change(db, analysis_id, "running", status="interrupted", lease_expires_at=None)


async def close(
    db: RequestDb,
    analysis_id: UUID,
    status: Literal["interrupted", "failed"],
    *,
    now: datetime,
) -> Literal["interrupted", "failed"] | None:
    """The end of an analysis without a result, for its stream: how it ended, which the caller logs
    in this same transaction. « interrupted », whatever `status`, once its person stopped it. None:
    its end is already logged. Hence one entry for each analysis, whoever ends it."""
    if await end(db, analysis_id, status, now=now):
        return status
    stopped = _analyses.c.finished_at.is_(None)
    if await _change(db, analysis_id, "interrupted", stopped, finished_at=now):
        return "interrupted"
    return None


async def finish(
    db: RequestDb,
    analysis: Analysis,
    *,
    answer: str,
    outcome: RagOutcome,
    citations: Sequence[Citation],
    readings: Mapping[UUID, DocumentReading],
    limits: Sequence[AnalysisLimit],
    truncated: bool,
    now: datetime,
) -> UUID | None:
    """Record the verified result, in one transaction: the exchange, how each document was read
    (« unread » when `readings` does not tell) and the status. Returns the id of the answer; None,
    with nothing written, if the analysis is not running any more."""
    await person_runs.lock(db)
    await require_alive(db, analysis.conversation_id)
    if (await find(db, analysis.id)).status != "running":
        return None
    message_id = await append_exchange(
        db,
        analysis.conversation_id,
        question=analysis.request,
        answer=answer,
        outcome=outcome,
        citations=citations,
        partial_access=None,
        now=now,
    )
    await _change(
        db,
        analysis.id,
        "running",
        status="completed",
        lease_expires_at=None,
        finished_at=now,
        limits=list(limits),
        truncated=truncated,
        message_id=message_id,
    )
    by_reading: dict[DocumentReading, list[UUID]] = {"full": [], "partial": [], "unread": []}
    for document in analysis.documents:
        by_reading[readings.get(document.document_id, "unread")].append(document.document_id)
    for reading, document_ids in by_reading.items():
        await _set_reading(db, analysis.id, document_ids, reading)
    return message_id


async def is_incomplete(db: RequestDb, message_id: UUID) -> bool:
    """Whether the result with this answer said so: a limit, its text cut, or a document that was
    not read whole (spec 012, FR-12)."""
    organization_id, user_id = _owner(db)
    a, d = _analyses, tables.analysis_documents
    not_whole = select(d.c.document_id).where(
        d.c.analysis_id == a.c.id, d.c.reading.in_(("partial", "unread"))
    )
    statement = select(
        or_(func.cardinality(a.c.limits) > 0, a.c.truncated, not_whole.exists())
    ).where(
        a.c.organization_id == organization_id,
        a.c.user_id == user_id,
        a.c.message_id == message_id,
    )
    return bool((await db.connection.execute(statement)).scalar_one())


async def record_empty(
    db: RequestDb,
    conversation_id: UUID,
    plan: NewPlan,
    *,
    answer: str,
    outcome: RagOutcome,
    by: PreparedBy | None = None,
    catalog: Catalog,
    now: datetime,
) -> UUID:
    """FR-6: a preparation that found no document. The exchange is kept, with nothing to approve;
    returns the id of the answer."""
    await abandon_pending(db, conversation_id, catalog=catalog, now=now)
    message_id = await append_exchange(
        db,
        conversation_id,
        question=plan.request,
        answer=answer,
        outcome=outcome,
        citations=[],
        partial_access=None,
        now=now,
    )
    await _insert(
        db,
        conversation_id,
        plan,
        by,
        now=now,
        status="empty",
        finished_at=now,
        message_id=message_id,
    )
    return message_id
