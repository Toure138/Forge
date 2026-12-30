"""A discussion with « Forge » (spec 040; ADR-0031). Its messages go through the routes of the
agents (`forge: true`), and its mode through `POST /choices`, which also finds the actions.

GET  /forge          -> `ForgeStart`: the bases that a new discussion starts with
POST /forge/answers  -> `PrefilledAnswers`: what a request already answers to the questions of a
                        workflow, by one short call, word for word
POST /forge/actions  -> `ActionKept`: the person opened the screen of an action

All require `agents:use`, then the rights of the screen, refused and journaled as there. Nothing
here launches, saves nor shares anything: the screen does, with its own agreement (FR-10).
"""

from fastapi import APIRouter, Request

from app.agents.choice import reader
from app.api.dependencies import ClockDep, SettingsDep
from app.api.events import run_account
from app.api.routes.agents import (
    ASSISTANT_NAME,
    AgentsUse,
    ForgeMessage,
    forge_scope,
    model_refused,
    ranked_model,
)
from app.core.llm.errors import SpendingError
from app.db.context import RequestDbDep, organization_transaction
from app.schemas.audit import AuditDetailValue
from app.schemas.forge import (
    ActionKept,
    AnswersRequest,
    ForgeStart,
    OpenedAction,
    PrefilledAnswers,
)
from app.services import audit, conversations, forge, forge_actions, model_gateway
from app.services.model_gateway import ModelRefusal

router = APIRouter(prefix="/forge", tags=["forge"])


@router.get("", name="forge_start", response_model=ForgeStart)
async def forge_start(
    ctx: AgentsUse, db: RequestDbDep, clock: ClockDep, settings: SettingsDep
) -> ForgeStart:
    bases = await forge.last_bases(
        db, ctx, now=clock.now(), retention_days=settings.conversation_retention_days
    )
    return ForgeStart(knowledge_bases=bases)


@router.post("/answers", name="prefill_answers", response_model=PrefilledAnswers)
async def prefill_answers(
    body: AnswersRequest, ctx: AgentsUse, db: RequestDbDep, clock: ClockDep, request: Request
) -> PrefilledAnswers:
    """Empty answers whenever the model « rapide » may not be called or gives nothing: the person
    then fills them in, as always."""
    state = request.app.state
    questions = await forge_actions.questions_of(db, ctx, body.workflow_id)
    empty = PrefilledAnswers(answers=[None] * len(questions))
    if not questions:
        return empty
    scope = await forge_scope(db, ctx, clock, request, body.thread_id, None)
    decided = await ranked_model(db, request, reader.NAME, "fast", confidential=scope.confidential)
    await db.release()
    if isinstance(decided, ModelRefusal):
        return empty
    entry = reader.capped_for_answers(decided.entry, body.message, questions)
    if entry is None:
        return empty
    account = run_account(state, ctx)
    try:
        found = await state.registry.get(reader.NAME, entry, account).answers(
            body.message, questions
        )
    except SpendingError:
        return empty
    details = model_gateway.run_details(entry, "invoke", "completed", None)
    more: dict[str, AuditDetailValue] = {"stage": "answers", "cost_micros": account.spent_micros}
    async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
        await model_gateway.journal_run(
            tx, agent=reader.NAME, result="completed", details=details | more, now=clock.now()
        )
    return PrefilledAnswers(answers=found)


@router.post("/actions", name="open_action", response_model=ActionKept, status_code=201)
async def open_action(
    body: OpenedAction, ctx: AgentsUse, db: RequestDbDep, clock: ClockDep, request: Request
) -> ActionKept:
    """The request and what was opened go to the discussion, made for it if needed. No model is
    called; that of the direct answers is only the one that a discussion is created with."""
    now = clock.now()
    retention_days = request.app.state.settings.conversation_retention_days
    scope = await forge_scope(db, ctx, clock, request, body.thread_id, body.knowledge_base_ids)
    await forge_actions.require_open(db, ctx, body, now=now, retention_days=retention_days)
    thread_id = body.thread_id
    if thread_id is None:
        decided = await ranked_model(
            db, request, ASSISTANT_NAME, "balanced", confidential=scope.confidential
        )
        if isinstance(decided, ModelRefusal):
            raise model_refused(decided)
        thread_id = await conversations.create(
            db,
            conversations.FORGE,
            decided.entry.id,
            now,
            question=body.message,
            automatic=True,
        )
    await conversations.touch(db, thread_id, now)
    await ForgeMessage(body.knowledge_base_ids, scope.confidential).keep(db, thread_id)
    action: dict[str, str] = {"kind": body.kind} | (
        {} if body.screen is None else {"screen": body.screen}
    )
    await conversations.append_exchange(
        db,
        thread_id,
        question=body.message,
        answer="",
        outcome="unsourced",
        citations=[],
        partial_access=None,
        now=now,
        given_by=conversations.GivenBy("action", action=action),
    )
    details: dict[str, AuditDetailValue] = {"asked_action": body.kind}
    if body.screen is not None:
        details["screen"] = body.screen
    if body.target is not None:
        details |= {"opened": body.target, "opened_id": str(body.target_id)}
    await audit.record(
        db,
        action="agent.action_opened",
        outcome="success",
        now=now,
        target_type="agent",
        target_id=conversations.FORGE,
        details=details,
    )
    return ActionKept(thread_id=thread_id)
