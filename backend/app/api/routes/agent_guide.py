"""Making an assistant in a conversation (spec 049, plan « Serveur »).

GET    /agent-guide         -> `GuideState`: where I was, null without any
POST   /agent-guide         -> starts: the fixed first question; or, from a request (or that of an
                               answer of a discussion), what the model says next
POST   /agent-guide/answers -> the next question, or the card
POST   /agent-guide/back    -> the question before; no model
PUT    /agent-guide/draft   -> the card as the person changed it
POST   /agent-guide/agent   -> the assistant, made once
DELETE /agent-guide         -> 204, whether there was one or not

All need `configured_agents:create`. A call to the model holds no connection: what it says is
written only if nothing changed meanwhile, and a failure changes nothing. No text of a guide goes
to a log.
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Request

from app.agents.guide import agent as guide_agent
from app.agents.guide.agent import Facts, GuideUnreadableError
from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.api.events import run_account, spending_refusal
from app.api.routes.agents import (
    AGENT_ERROR_MESSAGE,
    MODEL_UNAVAILABLE_MESSAGE,
    RunAgent,
    forge_scope,
    model_refused,
    ranked_model,
    report_failure,
    spending_limit_reached,
)
from app.core.authz import OrgContext, require
from app.core.clock import Clock
from app.core.errors import ApiError
from app.core.llm import ModelEntry, bounded
from app.db.context import RequestDb, RequestDbDep, organization_transaction
from app.schemas.agent_guides import (
    MAX_ANSWER,
    AgentGuide,
    GuideAnswer,
    GuideDraft,
    GuideDraftSave,
    GuideQuestion,
    GuideRevision,
    GuideStart,
    GuideState,
    GuideTurn,
)
from app.schemas.audit import AuditDetailValue
from app.services import (
    agent_guides,
    conversations,
    knowledge_bases,
    missions,
    model_gateway,
)
from app.services.model_gateway import ModelRefusal, RunResult
from app.services.spending import SpendingRefused

router = APIRouter(prefix="/agent-guide", tags=["agent-guide"])

MayMake = Annotated[OrgContext, require("configured_agents:create")]


@router.get("", name="get_agent_guide", response_model=GuideState)
async def get_agent_guide(ctx: MayMake, db: RequestDbDep) -> GuideState:
    guide = await agent_guides.find(db)
    return GuideState(guide=None if guide is None else guide.view)


@router.post("", name="start_agent_guide", response_model=AgentGuide, status_code=201)
async def start_agent_guide(
    body: GuideStart, ctx: MayMake, db: RequestDbDep, clock: ClockDep, request: Request
) -> AgentGuide:
    await agent_guides.require_free(db, replace=body.replace)
    asked = body.request
    if body.message_id is not None and body.conversation_id is not None:
        found = await conversations.request_of(db, body.conversation_id, body.message_id)
        asked = found[:MAX_ANSWER]
    earlier: str | None = None
    if (
        body.request is not None
        and body.conversation_id is not None
        and body.mission_id is None
        and agent_guides.refers(body.request)
    ):
        earlier = await conversations.last_request(db, body.conversation_id)
    if earlier is not None:
        asked = f"{earlier}\n{body.request}"[:MAX_ANSWER]
    if asked is None:
        guide = await agent_guides.start(
            db, agent_guides.first(), None, confidential=False, now=clock.now()
        )
        return guide.view
    facts, confidential = await _discussion(db, ctx, clock, request, body.conversation_id)
    chosen: list[UUID] = []
    if body.mission_id is not None:
        mission = await missions.find(db, body.mission_id)
        chosen = await conversations.knowledge_bases_of(db, mission.conversation_id)
    elif earlier is not None and body.conversation_id is not None:
        chosen = await conversations.knowledge_bases_of(db, body.conversation_id)
    bases, facts, of_bases = await _readable(db, ctx, chosen, facts)
    confidential = confidential or of_bases
    turns = (GuideTurn(question=None, answer=asked),)
    found_next = await _next(
        db, ctx, clock, request, turns, facts, confidential, model_id=body.model_id
    )
    async with organization_transaction(
        request.app.state.engine, ctx.principal, ctx.organization_id
    ) as tx:
        await agent_guides.require_free(tx, replace=body.replace)
        guide = await agent_guides.start(
            tx,
            *agent_guides.after(turns, found_next, bases),
            confidential=confidential,
            now=clock.now(),
            knowledge_base_ids=bases,
        )
    return guide.view


@router.post("/answers", name="answer_agent_guide", response_model=AgentGuide)
async def answer_agent_guide(
    body: GuideAnswer, ctx: MayMake, db: RequestDbDep, clock: ClockDep, request: Request
) -> AgentGuide:
    before = await agent_guides.shown(db, body.revision)
    turns = before.answered(body.answer)
    facts, confidential = await _discussion(db, ctx, clock, request, body.conversation_id)
    bases, facts, of_bases = await _readable(db, ctx, before.knowledge_base_ids, facts)
    confidential = confidential or before.confidential or of_bases
    found = await _next(db, ctx, clock, request, turns, facts, confidential, model_id=body.model_id)
    async with organization_transaction(
        request.app.state.engine, ctx.principal, ctx.organization_id
    ) as tx:
        guide = await agent_guides.write(
            tx, before, *agent_guides.after(turns, found, bases), confidential=confidential
        )
    return guide.view


@router.post("/back", name="go_back_in_agent_guide", response_model=AgentGuide)
async def go_back_in_agent_guide(body: GuideRevision, ctx: MayMake, db: RequestDbDep) -> AgentGuide:
    guide = await agent_guides.shown(db, body.revision)
    turns = guide.before()
    if turns is None:
        raise agent_guides.guide_changed()
    return (await agent_guides.write(db, guide, turns, None)).view


@router.put("/draft", name="save_agent_guide_draft", response_model=AgentGuide)
async def save_agent_guide_draft(
    body: GuideDraftSave, ctx: MayMake, db: RequestDbDep
) -> AgentGuide:
    guide = await agent_guides.shown(db, body.revision)
    if guide.draft is None:
        raise agent_guides.guide_changed()
    return (await agent_guides.write(db, guide, guide.turns, body.draft)).view


@router.post("/agent", name="make_agent_from_guide", response_model=AgentGuide)
async def make_agent_from_guide(
    body: GuideRevision,
    ctx: MayMake,
    db: RequestDbDep,
    clock: ClockDep,
    catalog: CatalogDep,
    settings: SettingsDep,
) -> AgentGuide:
    made = await agent_guides.make(
        db, ctx, body.revision, catalog=catalog, settings=settings, now=clock.now()
    )
    return made.view


@router.delete("", name="cancel_agent_guide", status_code=204)
async def cancel_agent_guide(ctx: MayMake, db: RequestDbDep) -> None:
    await agent_guides.cancel(db)


async def _discussion(
    db: RequestDb, ctx: OrgContext, clock: Clock, request: Request, conversation_id: UUID | None
) -> tuple[Facts, bool]:
    """What the discussion says of its files, and its level (404 for one that is not theirs)."""
    if conversation_id is None:
        return Facts(), False
    scope = await forge_scope(db, ctx, clock, request, conversation_id, None)
    files = scope.files
    return Facts(has_table=files.tables > 0, has_file=files.total > 0), scope.confidential


async def _readable(
    db: RequestDb, ctx: OrgContext, chosen: Sequence[UUID], facts: Facts
) -> tuple[list[UUID], Facts, bool]:
    """Of the bases chosen with the request, those that the person can read now, and whether one
    of them is confidential (spec 060, FR-5). The model is told only that there are some."""
    if not chosen:
        return [], facts, False
    found = await knowledge_bases.readable_now(db, ctx, chosen)
    ids = [base.knowledge_base_id for base in found]
    return ids, replace(facts, has_bases=bool(ids)), knowledge_bases.confidential_scope(found)


async def _next(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    turns: Sequence[GuideTurn],
    facts: Facts,
    confidential: bool,
    *,
    model_id: str | None,
) -> GuideQuestion | GuideDraft:
    decided = await ranked_model(
        db,
        request,
        guide_agent.NAME,
        "balanced",
        requested_model_id=model_id,
        confidential=confidential,
    )
    if isinstance(decided, ModelRefusal):
        refusal = model_refused(decided)
        await db.record_denial(
            refusal,
            action="agent.run",
            now=clock.now(),
            target_type="agent",
            target_id=guide_agent.NAME,
            details={"model_id": decided.model_id, "reason": refusal.code},
        )
    await db.release()  # nothing is held during the call
    return await _call(
        request, ctx, clock, bounded(decided.entry, guide_agent.MOST_OUTPUT), turns, facts
    )


async def _call(
    request: Request,
    ctx: OrgContext,
    clock: Clock,
    entry: ModelEntry,
    turns: Sequence[GuideTurn],
    facts: Facts,
) -> GuideQuestion | GuideDraft:
    state, account = request.app.state, run_account(request.app.state, ctx)
    result: RunResult = "interrupted"  # unless told otherwise, the client went away
    category = None
    more: dict[str, AuditDetailValue] = {}
    try:
        agent: guide_agent.GuideAgent = state.registry.get(guide_agent.NAME, entry, account)
        found = await agent.next(turns, facts)
        result = "completed"
        return found
    except SpendingRefused as refused:
        result = "stopped"
        more = model_gateway.spending_stop_details(refused.limit)
        raise spending_limit_reached(
            spending_refusal(refused, free_model_available=False)
        ) from None
    except GuideUnreadableError:
        result = "agent_error"
        raise ApiError(503, "guide_failed", "The next question could not be prepared.") from None
    except Exception as exc:
        category = report_failure(ctx, RunAgent(guide_agent.NAME), "invoke", entry, exc)
        result = "agent_error" if category is None else "provider_error"
        if category is None:
            raise ApiError(500, "agent_error", AGENT_ERROR_MESSAGE) from None
        raise ApiError(503, "model_unavailable", MODEL_UNAVAILABLE_MESSAGE) from None
    finally:
        details = model_gateway.run_details(entry, "invoke", result, category)
        async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
            await model_gateway.journal_run(
                tx,
                agent=guide_agent.NAME,
                result=result,
                details=details | {"cost_micros": account.spent_micros} | more,
                now=clock.now(),
            )
