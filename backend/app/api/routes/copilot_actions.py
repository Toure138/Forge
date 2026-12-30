"""The browser copilot acts on the page (spec 043, plan P2, P6, P7; ADR-0036). From the extension,
with a link that was made for it:

POST /copilot/actions       -> what a model proposes to do, checked by the code; nothing is done
POST /copilot/actions/done  -> what the person had done, in numbers

Forge acts on nothing: the extension shows the proposal, refuses by its own rules, asks and does.
The page, its elements and the values are never kept (FR-20).
"""

from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Request, Response

from app.agents.hands import agent as hands
from app.agents.hands.proposal import Asked, Checked
from app.api.dependencies import CatalogDep, ClockDep
from app.api.events import model_ref, run_account, spending_refusal
from app.api.routes import agents
from app.api.routes.agents import (
    AGENT_ERROR_MESSAGE,
    MODEL_UNAVAILABLE_MESSAGE,
    RunAgent,
    model_refused,
    ranked_model,
    report_failure,
    spending_limit_reached,
)
from app.core.authz import OrgContext, permission_denied, permissions_now, require_copilot
from app.core.errors import ApiError
from app.db.context import RequestDb, RequestDbDep, organization_transaction
from app.schemas.audit import AuditDetailValue
from app.schemas.copilot_actions import (
    CopilotActed,
    CopilotActionsProposal,
    CopilotActionsRequest,
)
from app.services import (
    audit,
    conversations,
    copilot_sites,
    knowledge_bases,
    model_gateway,
    organizations,
)
from app.services.document_access import DocumentAccess
from app.services.model_gateway import ModelRefusal, RunResult
from app.services.search import Passage
from app.services.spending import SpendingRefused

router = APIRouter(prefix="/copilot/actions", tags=["copilot"])

CopilotAct = Annotated[OrgContext, require_copilot("copilot:act")]

HISTORY_TITLE = "Action sur une page"


async def _refusal(db: RequestDb, ctx: OrgContext, body: CopilotActionsRequest) -> ApiError | None:
    """In this order: the copilot, acting, the site, the bases."""
    access = await organizations.copilot_access_now(db)
    refusal = agents.copilot_refusal(
        access, confidential_page=body.page.level == "confidential"
    ) or await copilot_sites.refusal_to_act(db, body.page.site)
    if refusal is not None:
        return refusal
    bases = await knowledge_bases.readable_now(db, ctx, body.knowledge_base_ids)
    if knowledge_bases.confidential_scope(bases):
        return ApiError(
            409, "copilot_actions_confidential", "A confidential base is never written in a page."
        )
    return None


@router.post("", name="propose_copilot_actions", response_model=CopilotActionsProposal)
async def propose_copilot_actions(
    body: CopilotActionsRequest,
    ctx: CopilotAct,
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
) -> CopilotActionsProposal:
    """Two calls at most. Journaled as a run of `hands`: numbers and closed words only."""
    now = clock.now()
    refusal = await _refusal(db, ctx, body)
    confidential = body.page.level == "confidential"
    entry = None
    if refusal is None:
        await knowledge_bases.require_readable(db, ctx, body.knowledge_base_ids, now=now)
        decided = await ranked_model(
            db,
            request,
            hands.NAME,
            "balanced",
            requested_model_id=body.model_id,
            confidential=confidential,
        )
        if isinstance(decided, ModelRefusal):
            refusal = model_refused(decided)
        else:
            entry = decided.entry
    if refusal is not None or entry is None:
        refusal = refusal or permission_denied()
        await db.record_denial(
            refusal,
            action="agent.run",
            now=now,
            target_type="agent",
            target_id=hands.NAME,
            details={"model_id": body.model_id, "mode": "invoke", "reason": refusal.code},
        )
    await db.release()
    state = request.app.state
    account = run_account(state, ctx)
    access = DocumentAccess(
        state.engine,
        ctx.principal,
        ctx.organization_id,
        body.knowledge_base_ids,
        drive=state.drive,
        embedder=state.embedder,
        settings=state.settings,
        clock=state.clock,
    )

    async def still_open() -> None:
        """Again before each call to the model, and before the answer leaves."""
        async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
            permissions = await permissions_now(tx, ctx.organization_id, ctx.principal.user_id)
            if "copilot:act" not in permissions:
                raise permission_denied()
            closed = await _refusal(tx, ctx, body)
            if closed is not None:
                raise closed
            if confidential:
                try:
                    await agents.require_confidential(tx, request, hands.NAME, entry)
                except agents.RunClosed as closing:
                    raise ApiError(409, closing.code, closing.message) from None

    result: RunResult = "interrupted"  # unless told otherwise, the client went away
    category = None
    more: dict[str, AuditDetailValue] = {}
    try:
        passages: Sequence[Passage] = ()
        if body.knowledge_base_ids:
            passages = await access.search(body.question, state.settings.rag_top_k)
        found = await state.registry.get(hands.NAME, entry, account).propose(
            Asked(body.question, body.page.text, body.elements, passages),
            site=body.page.site,
            before_call=still_open,
        )
        if not isinstance(found, Checked):
            result, more = "agent_error", {"refused_proposal": found}
            raise ApiError(502, "copilot_no_proposal", "The model gave no usable proposal.")
        await still_open()
        await _require_sources(access, found, passages)
        result = "completed"
        more = {
            "proposed": len(found.actions),
            "by_hand": len(found.by_hand),
            "flagged": sum(action.flagged for action in found.actions),
        }
        return CopilotActionsProposal(
            actions=list(found.actions), by_hand=list(found.by_hand), model=model_ref(entry)
        )
    except SpendingRefused as refused:
        result, more = "stopped", model_gateway.spending_stop_details(refused.limit)
        raise spending_limit_reached(
            spending_refusal(refused, free_model_available=False)
        ) from None
    except ApiError as error:
        if result == "interrupted":
            result, more = "stopped", {"reason": error.code}
        raise
    except Exception as exc:
        category = report_failure(ctx, RunAgent(hands.NAME), "invoke", entry, exc)
        result = "agent_error" if category is None else "provider_error"
        if category is None:
            raise ApiError(500, "agent_error", AGENT_ERROR_MESSAGE) from None
        raise ApiError(503, "model_unavailable", MODEL_UNAVAILABLE_MESSAGE) from None
    finally:
        details = model_gateway.run_details(entry, "invoke", result, category)
        async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
            await model_gateway.journal_run(
                tx,
                agent=hands.NAME,
                result=result,
                details=details | {"cost_micros": account.spent_micros} | more,
                now=clock.now(),
            )


async def _require_sources(
    access: DocumentAccess, found: Checked, passages: Sequence[Passage]
) -> None:
    """The passages given to the model may still be read by this person: a text that the model
    wrote may come from any of them."""
    used = {action.origin for action in found.actions}
    if not passages or not used & {"document", "written"}:
        return
    ids = {passage.chunk_id for passage in passages}
    if await access.still_citable(list(ids)) != ids:
        raise ApiError(409, "copilot_sources_changed", "A source can no longer be read.")


@router.post("/done", name="end_copilot_actions", status_code=204, response_class=Response)
async def end_copilot_actions(
    body: CopilotActed,
    ctx: CopilotAct,
    db: RequestDbDep,
    clock: ClockDep,
    catalog: CatalogDep,
) -> Response:
    """What was done stays told, even when an administrator has just turned it off."""
    entry = catalog.get(body.model_id)
    if entry is None:
        raise ApiError(422, "unknown_model", "Unknown model.")
    now = clock.now()
    done = _told(body)
    if done:
        thread_id: UUID = await conversations.create(
            db, agents.RAG_NAME, entry.id, now, question=HISTORY_TITLE, from_copilot=True
        )
        await conversations.append_exchange(
            db,
            thread_id,
            question=HISTORY_TITLE,
            answer=done,
            outcome="acted",
            citations=[],
            partial_access=None,
            now=now,
        )
    await audit.record(
        db,
        action="copilot.acted",
        outcome="success",
        now=now,
        target_type="agent",
        target_id=hands.NAME,
        details=body.model_dump(),
    )
    return Response(status_code=204)


def _told(body: CopilotActed) -> str:
    """« 6 champs remplis, 1 envoi confirmé » (FR-20): numbers only; empty when nothing was done."""

    def many(count: int, one: str, several: str) -> str:
        return f"{count} {one if count == 1 else several}"

    parts = [
        many(count, one, several)
        for count, one, several in (
            (body.filled, "champ rempli", "champs remplis"),
            (body.chosen, "choix fait", "choix faits"),
            (body.checked, "case changée", "cases changées"),
            (body.clicked - body.confirmed, "clic", "clics"),
            (body.confirmed, "envoi confirmé", "envois confirmés"),
            (body.uncertain, "geste incertain", "gestes incertains"),
        )
        if count > 0
    ]
    if parts and body.undone:
        parts.append("anciennes valeurs remises")
    return ", ".join(parts)
