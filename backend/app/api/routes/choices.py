"""The automatic choice (spec 038, plan P3; ADR-0030).

POST /choices  -> `ChoiceView`: the mode, by a rule, and its model, for a request that the person is
                  about to send (`agents:use`)

Nothing is started nor kept but an entry of the audit log, without any text. The bases are checked
first; then the model « rapide » records the facts, if it may be called for them; then the rule
chooses, and the model of the mode is decided like that of any run: the refusals are the same, and
no other model takes its place. A mode that the person chose asks nothing of a model.
"""

from typing import Final, Literal

from fastapi import APIRouter, Request
from langchain_core.messages import HumanMessage

from app.agents.analyst.prompts import first_call_bytes
from app.agents.assistant.graph import INSTRUCTIONS_BYTES
from app.agents.blocks.limits import largest_call
from app.agents.choice import reader
from app.agents.choice.facts import RecordFacts
from app.agents.choice.rules import RULES_VERSION, Chosen, choose
from app.agents.mission.cost import preparation_micros
from app.agents.rag.prompts import answer_bytes, rephrase_messages
from app.agents.registry import AgentRegistry
from app.api.dependencies import ClockDep
from app.api.events import model_ref, run_account
from app.api.routes.agents import (
    AgentsUse,
    agent_spec,
    check_knowledge_base_ids,
    model_refused,
    ranked_model,
)
from app.core.authz import OrgContext
from app.core.llm import ModelEntry, input_bytes, reserved_micros
from app.core.llm.errors import SpendingError
from app.db.context import RequestDb, RequestDbDep, organization_transaction
from app.schemas.audit import AuditDetailValue
from app.schemas.choices import ChoiceRequest, ChoiceView, Mode
from app.schemas.models import Strength
from app.services import audit, knowledge_bases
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
    confidential = False
    if body.knowledge_base_ids:
        check_knowledge_base_ids(body.knowledge_base_ids, state.settings)
        bases = await knowledge_bases.require_readable(
            db, ctx, body.knowledge_base_ids, now=clock.now()
        )
        confidential = knowledge_bases.confidential_scope(bases)

    details: dict[str, AuditDetailValue] = {}
    if body.mode is None:
        facts, details = await _facts(db, ctx, request, body.message, confidential=confidential)
        chosen = choose(facts, _offered(ctx, state.registry))
    else:
        await db.release()
        chosen = Chosen(body.mode, "person")

    agent = AGENTS[chosen.mode]
    spec = agent_spec(request, agent)
    # What the assistant is given comes from no base.
    scope = confidential and chosen.mode != "direct"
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
    micros, cost_of = _most(chosen.mode, spec.capped(costliest), body.message)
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
        needs_bases=chosen.mode != "direct" and not body.knowledge_base_ids,
    )


def _offered(ctx: OrgContext, registry: AgentRegistry) -> frozenset[Mode]:
    """The modes that exist here for this person."""
    offered: set[Mode] = {"direct"}
    if "knowledge_bases:use" in ctx.permissions:
        offered |= {
            mode for mode in ("question", "analysis", "mission") if registry.spec(AGENTS[mode])
        }
    return frozenset(offered)


async def _facts(
    db: RequestDb, ctx: OrgContext, request: Request, message: str, *, confidential: bool
) -> tuple[RecordFacts | None, dict[str, AuditDetailValue]]:
    """The facts, and what the journal says of the call. None without a call when the model
    « rapide » may not be used for these bases, or could cost too much. A limit of spending gives
    no fact either: the request itself is then refused, with its own answer."""
    state = request.app.state
    decided = await ranked_model(db, request, reader.NAME, "fast", confidential=confidential)
    await db.release()
    if isinstance(decided, ModelRefusal):
        return None, {}
    entry = reader.capped(decided.entry, message)
    if entry is None:
        return None, {}
    account = run_account(state, ctx)
    try:
        facts = await state.registry.get(reader.NAME, entry, account).facts(message)
    except SpendingError:
        facts = None
    return facts, {"facts_model_id": entry.id, "cost_micros": account.spent_micros}


def _most(
    mode: Mode, entry: ModelEntry, message: str
) -> tuple[int | None, Literal["answer", "call", "preparation"]]:
    """The most that the first run of this mode can cost, in millionths of a dollar (None: a model
    of the platform), and what that covers."""
    free = entry.pricing == "platform"
    match mode:
        case "direct":
            # As many calls as the assistant needs: only the first is known.
            size = INSTRUCTIONS_BYTES + input_bytes([HumanMessage(message)])
            return None if free else reserved_micros(entry, size), "call"
        case "question":
            if free:
                return None, "answer"
            # Two answers at most, and another wording of the question between them.
            rephrased = reserved_micros(entry, input_bytes(rephrase_messages(message)))
            return 2 * reserved_micros(entry, answer_bytes(message, [])) + rephrased, "answer"
        case "analysis":
            if free:
                return None, "preparation"
            first = reserved_micros(entry, first_call_bytes(message, []))
            return 2 * (first + largest_call(entry)), "preparation"
        case "mission":
            return None if free else preparation_micros(entry), "preparation"
