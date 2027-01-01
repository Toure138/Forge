"""The automatic choice (spec 038, plan P3; ADR-0030).

POST /choices  -> `ChoiceView`: the mode, by a rule, and its model, for a request that the person is
                  about to send (`agents:use`)

Nothing is started nor kept but an entry of the audit log, without any text. The bases are checked
first; then the model « rapide » records the facts, if it may be called for them; then the rule
chooses, and the model of the mode is decided like that of any run: the refusals are the same, and
no other model takes its place. A mode that the person chose asks nothing of a model.

In a discussion with « Forge » (spec 040, plan P5), the same facts may name an action: `action` then
says what the person may open instead of an answer, found without any other call. Nothing is
launched by it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

from fastapi import APIRouter, Request
from langchain_core.messages import HumanMessage

from app.agents.analyst.prompts import first_call_bytes
from app.agents.assistant.graph import INSTRUCTIONS_BYTES
from app.agents.blocks.limits import largest_call
from app.agents.choice import reader
from app.agents.choice.facts import RecordFacts
from app.agents.choice.prompts import EARLIER
from app.agents.choice.rules import RULES_VERSION, Chosen, action_of, choose
from app.agents.mission.cost import preparation_micros
from app.agents.rag.calculating import ATTEMPTS as CALCULATION_ATTEMPTS
from app.agents.rag.calculating import form_bytes
from app.agents.rag.prompts import answer_bytes, contextualize_messages, rephrase_messages
from app.agents.registry import AgentRegistry
from app.api.dependencies import ClockDep
from app.api.events import model_ref, run_account
from app.api.routes.agents import (
    AgentsUse,
    agent_spec,
    check_knowledge_base_ids,
    forge_scope,
    model_refused,
    ranked_model,
)
from app.core.authz import OrgContext
from app.core.clock import Clock
from app.core.config import Settings
from app.core.llm import ModelEntry, input_bytes, reserved_micros
from app.core.llm.errors import SpendingError
from app.db.context import RequestDb, RequestDbDep, organization_transaction
from app.schemas.audit import AuditDetailValue
from app.schemas.choices import ChoiceRequest, ChoiceView, Mode
from app.schemas.forge import ForgeAction
from app.schemas.models import Strength
from app.services import (
    audit,
    conversation_reading,
    conversations,
    forge_actions,
    knowledge_bases,
    missions,
    search,
)
from app.services.model_gateway import ModelRefusal

router = APIRouter(prefix="/choices", tags=["choices"])

AGENTS: Final[dict[Mode, str]] = {
    "direct": "assistant",
    "question": "rag",
    "analysis": "analyst",
    "mission": "mission",
}


@router.post("", name="choose_mode", response_model=ChoiceView)
async def choose_mode(
    body: ChoiceRequest, ctx: AgentsUse, db: RequestDbDep, clock: ClockDep, request: Request
) -> ChoiceView:
    state = request.app.state
    asked = await _asked(body, ctx, db, clock, request)
    confidential = asked.confidential
    details: dict[str, AuditDetailValue] = {}
    facts: RecordFacts | None = None
    if body.mode is None and asked.mission_waits:
        await db.release()
        chosen = Chosen("mission", "mission_waiting")
    elif body.mode is None:
        facts, details = await read_facts(
            db, ctx, request, body.message, asked.earlier, confidential=confidential
        )
        offered = _offered(ctx, state.registry)
        if asked.files_only:
            offered -= {"analysis", "mission"}
        chosen = choose(facts, offered, can_read=asked.has_bases or asked.files_only)
    else:
        await db.release()
        chosen = Chosen(body.mode, "person")

    agent = AGENTS[chosen.mode]
    spec = agent_spec(request, agent)
    # What the assistant is given comes from no base, but in a discussion with « Forge ».
    scope = confidential and (body.forge or chosen.mode != "direct")
    # Its preparation, the costliest call of a Mission at that point, asks for the strong one.
    strengths: tuple[Strength, ...] = (chosen.strength,)
    if chosen.mode == "mission":
        strengths = ("balanced", "strong")
    details |= {
        "mode": chosen.mode,
        "rule": chosen.rule,
        "rules_version": RULES_VERSION,
        "strength": chosen.strength,
        "mode_by": "automatic" if body.mode is None else "person",
        "model_by": "automatic" if body.model_id is None else "person",
    }
    async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
        action = None
        if body.forge and body.mode is None and not asked.mission_waits:
            action = await _action(tx, ctx, request, clock, body, facts)
        if action is not None:
            details |= {"asked_action": action.kind, "action_allowed": action.allowed}
        entries: list[ModelEntry] = []
        for strength in strengths:
            decided = await ranked_model(
                tx, request, agent, strength, requested_model_id=body.model_id, confidential=scope
            )
            if isinstance(decided, ModelRefusal):
                refusal = model_refused(decided)
                details |= {"model_id": decided.model_id, "reason": refusal.code}
                await tx.record_denial(
                    refusal,
                    action="agent.mode_chosen",
                    now=clock.now(),
                    target_type="agent",
                    target_id=agent,
                    details=details,
                )
            entries.append(decided.entry)
        entry, costliest = entries[0], entries[-1]
        await audit.record(
            tx,
            action="agent.mode_chosen",
            outcome="success",
            now=clock.now(),
            target_type="agent",
            target_id=agent,
            details=details | {"model_id": entry.id, "provider": entry.provider},
        )
    micros, cost_of = _most(
        chosen.mode, spec.capped(costliest), body.message, asked.history, calculates=asked.sheets
    )
    return ChoiceView(
        mode=chosen.mode,
        agent=agent,
        rule=chosen.rule,
        mode_by="automatic" if body.mode is None else "person",
        model=model_ref(entry),
        model_by="automatic" if body.model_id is None else "person",
        max_cost_usd=None if micros is None else micros / 1_000_000,
        cost_of=cost_of,
        suggested=chosen.suggested,
        needs_bases=chosen.mode != "direct"
        and not asked.has_bases
        and not (chosen.mode == "question" and asked.files_only),
        action=action,
    )


async def _action(
    db: RequestDb,
    ctx: OrgContext,
    request: Request,
    clock: Clock,
    body: ChoiceRequest,
    facts: RecordFacts | None,
) -> ForgeAction | None:
    if facts is None:
        return await forge_actions.named(db, ctx, body.message)
    asked = action_of(facts)
    if asked is None:
        return None
    return await forge_actions.propose(
        db,
        ctx,
        asked,
        body.message,
        thread_id=body.thread_id,
        now=clock.now(),
        retention_days=request.app.state.settings.conversation_retention_days,
    )


@dataclass(frozen=True)
class _Asked:
    """What a request comes with. `files_only`: files attached to a discussion without any base;
    `sheets`: a file or a document of the bases may be calculated on (specs 048 and 061).
    `history`: the size of what goes with it, for its cost, never its content. `earlier`: the last
    requests of the person, the oldest first."""

    has_bases: bool
    confidential: bool
    files_only: bool = False
    sheets: bool = False
    mission_waits: bool = False
    history: Sequence[tuple[str, str]] = ()
    earlier: Sequence[str] = ()


async def _asked(
    body: ChoiceRequest, ctx: OrgContext, db: RequestDb, clock: Clock, request: Request
) -> _Asked:
    settings: Settings = request.app.state.settings
    if body.forge:
        scope = await forge_scope(db, ctx, clock, request, body.thread_id, body.knowledge_base_ids)
        waits, history, earlier = False, list[tuple[str, str]](), list[str]()
        if body.thread_id is not None:
            waits = await missions.waits(db, body.thread_id, now=clock.now())
            history = await conversation_reading.unchecked_history(
                db, ctx, body.thread_id, settings.rag_history_turns, clock.now()
            )
            earlier = await conversations.requests_of(db, body.thread_id, EARLIER)
        has_bases = bool(scope.knowledge_base_ids)
        files_only = scope.files.total > 0 and not has_bases
        return _Asked(
            has_bases,
            scope.confidential,
            files_only,
            scope.files.tables > 0
            or await search.may_hold_tables(db, ctx.principal.user_id, scope.knowledge_base_ids),
            waits,
            history,
            earlier[::-1],
        )
    if not body.knowledge_base_ids:
        return _Asked(False, False)
    check_knowledge_base_ids(body.knowledge_base_ids, settings)
    bases = await knowledge_bases.require_readable(
        db, ctx, body.knowledge_base_ids, now=clock.now()
    )
    sheets = await search.may_hold_tables(db, ctx.principal.user_id, body.knowledge_base_ids)
    return _Asked(True, knowledge_bases.confidential_scope(bases), sheets=sheets)


def _offered(ctx: OrgContext, registry: AgentRegistry) -> frozenset[Mode]:
    """The modes that exist here for this person."""
    offered: set[Mode] = {"direct"}
    if "knowledge_bases:use" in ctx.permissions:
        offered |= {
            mode for mode in ("question", "analysis", "mission") if registry.spec(AGENTS[mode])
        }
    return frozenset(offered)


async def read_facts(
    db: RequestDb,
    ctx: OrgContext,
    request: Request,
    message: str,
    earlier: Sequence[str] = (),
    *,
    confidential: bool,
) -> tuple[RecordFacts | None, dict[str, AuditDetailValue]]:
    """The facts, and what the journal says of the call. None without a call when the model
    « rapide » may not be used for these bases, or could cost too much. A limit of spending gives
    no fact either: the request itself is then refused, with its own answer."""
    state = request.app.state
    decided = await ranked_model(db, request, reader.NAME, "fast", confidential=confidential)
    await db.release()
    if isinstance(decided, ModelRefusal):
        return None, {}
    entry = reader.capped(decided.entry, message, earlier)
    if entry is None:
        return None, {}
    account = run_account(state, ctx)
    try:
        facts = await state.registry.get(reader.NAME, entry, account).facts(message, earlier)
    except SpendingError:
        facts = None
    return facts, {"facts_model_id": entry.id, "cost_micros": account.spent_micros}


def _most(
    mode: Mode,
    entry: ModelEntry,
    message: str,
    history: Sequence[tuple[str, str]],
    *,
    calculates: bool = False,
) -> tuple[int | None, Literal["answer", "call", "preparation"]]:
    """The most that the first run of this mode can cost, in millionths of a dollar (None: a model
    of the platform), and what that covers."""
    free = entry.pricing == "platform"
    match mode:
        case "direct":
            # As many calls as the assistant needs: only the first is known.
            past = [HumanMessage(text) for exchange in history for text in exchange]
            size = INSTRUCTIONS_BYTES + input_bytes([*past, HumanMessage(message)])
            return None if free else reserved_micros(entry, size), "call"
        case "question":
            if free:
                return None, "answer"
            # Two answers at most, and another wording of the question between them.
            rewritten = (
                contextualize_messages(message, history) if history else rephrase_messages(message)
            )
            most = reserved_micros(entry, input_bytes(rewritten))
            if calculates:  # spec 048: twice the operations, then one answer from the result
                most += CALCULATION_ATTEMPTS * reserved_micros(entry, form_bytes())
            size = answer_bytes(message, history, calculates=calculates)
            return 2 * reserved_micros(entry, size) + most, "answer"
        case "analysis":
            if free:
                return None, "preparation"
            first = reserved_micros(entry, first_call_bytes(message, history))
            return 2 * (first + largest_call(entry)), "preparation"
        case "mission":
            return None if free else preparation_micros(entry), "preparation"
