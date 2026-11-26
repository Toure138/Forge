"""Model gateway (spec 003, plan « Décision unique », ADR-0004): the model rules of the active
organization, and THE decision of the model of each run (`decide`, `usable_models`: pure).

The rules live in two columns of `organizations` (`allowed_model_ids`, `default_model_id`), so
they are isolated by the RLS of that table; every query here ALSO filters explicitly on the active
organization (constitution X).

The invariants of FR-10 (1 to 50 distinct allowed models, the default among them) are checked
three times: by the schema (422), here before any write (422 `invalid_model_rules`), and by the
CHECK constraint `ck_organizations_model_rules`, the last barrier (a violation there would be a
500).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Final, Literal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import Catalog, ModelEntry, ProviderErrorCategory, model_status
from app.core.llm.catalog import Capability
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.schemas.audit import AuditDetailValue, AuditOutcome
from app.services import audit

if TYPE_CHECKING:
    from app.core.authz import OrgContext

# Separator of the model ids in the flat audit `details` (a model id never contains a comma).
AUDIT_ID_SEPARATOR = ","


@dataclass(frozen=True)
class ModelRules:
    """The model rules of an organization (FR-7)."""

    allowed_model_ids: tuple[str, ...]
    default_model_id: str


def model_not_available() -> ApiError:
    return ApiError(
        409,
        "model_not_available",
        "Only an available model of the catalog can be allowed or made the default.",
    )


def invalid_model_rules() -> ApiError:
    return ApiError(
        422,
        "invalid_model_rules",
        f"Allow 1 to {tables.MAX_ALLOWED_MODELS} distinct models, the default model among them.",
    )


def _organization_id(db: RequestDb) -> UUID:
    if db.organization_id is None:
        raise RuntimeError("model rules need the active organization (set_organization)")
    return db.organization_id


async def read_rules(db: RequestDb) -> ModelRules:
    """The rules of the active organization."""
    o = tables.organizations
    statement = select(o.c.allowed_model_ids, o.c.default_model_id).where(
        o.c.id == _organization_id(db)
    )
    row = (await db.connection.execute(statement)).one()
    return ModelRules(tuple(row.allowed_model_ids), row.default_model_id)


def _check_invariants(allowed: Sequence[str], default: str) -> None:
    if not 1 <= len(allowed) <= tables.MAX_ALLOWED_MODELS:
        raise invalid_model_rules()
    if len(set(allowed)) != len(allowed) or default not in allowed:
        raise invalid_model_rules()


def _is_available(model_id: str, catalog: Catalog, settings: Settings) -> bool:
    """FR-4, FR-11: in the catalog, provider configured, not retired (an unknown id is not)."""
    entry = catalog.get(model_id)
    return entry is not None and model_status(entry, settings) == "available"


RefusalCode = Literal[
    "model_not_allowed",
    "conversation_model_fixed",
    "conversation_model_unavailable",
    "default_model_unavailable",
    "no_usable_model",
]


@dataclass(frozen=True)
class ModelRefusal:
    """Why no model runs: `model_id` is the id the refusal is about (journaled; the requested id
    for `model_not_allowed` and `conversation_model_fixed`), None for `no_usable_model`."""

    code: RefusalCode
    model_id: str | None


def _usable(
    model_id: str,
    rules: ModelRules,
    catalog: Catalog,
    settings: Settings,
    required: frozenset[Capability],
) -> ModelEntry | None:
    """The entry of `model_id` if it is usable (FR-16, FR-20): allowed by the active organization,
    in the catalog, available, and with every capability the agent requires. None otherwise (an
    id absent from the catalog included)."""
    if model_id not in rules.allowed_model_ids or not _is_available(model_id, catalog, settings):
        return None
    entry = catalog.require(model_id)
    return entry if required <= entry.capabilities else None


def usable_models(
    rules: ModelRules, catalog: Catalog, settings: Settings, required: frozenset[Capability]
) -> list[ModelEntry]:
    """The models usable for an agent in the active organization, in catalog order (FR-16)."""
    return [
        entry
        for entry in catalog.entries
        if _usable(entry.id, rules, catalog, settings, required) is not None
    ]


def decide(
    *,
    rules: ModelRules,
    catalog: Catalog,
    settings: Settings,
    required: frozenset[Capability],
    requested_model_id: str | None,
    conversation_model_id: str | None,
) -> ModelEntry | ModelRefusal:
    """THE decision of the model of a run (FR-30, plan « Décision unique »), taken before anything
    is created or called. Pure: no database, no network. It receives no content (message, prompt,
    tool or model output), so none can change the model (FR-22). Never substitutes another model
    for an unusable one (FR-19): the run is refused instead."""
    if conversation_model_id is not None:
        if requested_model_id is not None and requested_model_id != conversation_model_id:
            return ModelRefusal("conversation_model_fixed", requested_model_id)
        entry = _usable(conversation_model_id, rules, catalog, settings, required)
        if entry is None:
            return ModelRefusal("conversation_model_unavailable", conversation_model_id)
        return entry
    if requested_model_id is not None:
        # One answer for unknown, not allowed (here: allowed elsewhere included), unavailable and
        # incompatible: nothing about the rules of other organizations shows (AC-16).
        entry = _usable(requested_model_id, rules, catalog, settings, required)
        return entry or ModelRefusal("model_not_allowed", requested_model_id)
    if not usable_models(rules, catalog, settings, required):
        return ModelRefusal("no_usable_model", None)
    entry = _usable(rules.default_model_id, rules, catalog, settings, required)
    return entry or ModelRefusal("default_model_unavailable", rules.default_model_id)


def _audit_ids(ids: Sequence[str]) -> str:
    return AUDIT_ID_SEPARATOR.join(ids)


async def update_rules(
    db: RequestDb,
    *,
    allowed: Sequence[str],
    default: str,
    catalog: Catalog,
    settings: Settings,
    now: datetime,
) -> ModelRules:
    """Replace the rules of the active organization (FR-7, FR-10, FR-11, FR-15).

    Invariants first (422), then the current rules are read and locked (`FOR UPDATE`: two
    concurrent updates are serialized, each one audits the rules it really replaced). Every model
    ADDED to the allowed list, and a NEW default, must be available, otherwise 409
    `model_not_available` and nothing changes. A model already allowed may stay allowed, and the
    current default may stay the default, after becoming unavailable (R2, FR-24: the organization
    stays in charge of its list). Capabilities are not checked (AC-23).

    The allowed models are a set: the same models in another order with the same default is no
    change, and writes nothing (no UPDATE, no audit entry). Otherwise the new list is stored in the
    order given, and `models.rules_updated` records the rules before and after."""
    allowed = tuple(allowed)
    _check_invariants(allowed, default)
    organization_id = _organization_id(db)
    o = tables.organizations
    current_row = (
        await db.connection.execute(
            select(o.c.allowed_model_ids, o.c.default_model_id)
            .where(o.c.id == organization_id)
            .with_for_update()
        )
    ).one()
    before = ModelRules(tuple(current_row.allowed_model_ids), current_row.default_model_id)

    added = [model_id for model_id in allowed if model_id not in before.allowed_model_ids]
    if default != before.default_model_id:
        added.append(default)
    if not all(_is_available(model_id, catalog, settings) for model_id in added):
        raise model_not_available()

    after = ModelRules(allowed, default)
    if set(after.allowed_model_ids) == set(before.allowed_model_ids) and (
        after.default_model_id == before.default_model_id
    ):
        return before

    await db.connection.execute(
        update(o)
        .where(o.c.id == organization_id)
        .values(allowed_model_ids=list(after.allowed_model_ids), default_model_id=default)
    )
    await audit.record(
        db,
        action="models.rules_updated",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(organization_id),
        details={
            "from_allowed_model_ids": _audit_ids(before.allowed_model_ids),
            "from_default_model_id": before.default_model_id,
            "to_allowed_model_ids": _audit_ids(after.allowed_model_ids),
            "to_default_model_id": after.default_model_id,
        },
    )
    return after


# --- usage log (FR-29, plan « Journal d'usage ») ---

RunMode = Literal["invoke", "stream"]
# How a run ended (a refusal, decided before any run, is journaled by the route with
# `db.record_denial`, `result: "refused"`).
RunResult = Literal["completed", "provider_error", "agent_error", "interrupted"]
RUN_OUTCOMES: Final[dict[RunResult, AuditOutcome]] = {
    "completed": "success",
    "provider_error": "error",
    "agent_error": "error",
    "interrupted": "error",  # the client went away: the run did not complete
}


def run_details(
    entry: ModelEntry,
    mode: RunMode,
    result: RunResult,
    category: ProviderErrorCategory | None = None,
) -> dict[str, AuditDetailValue]:
    """Flat details of a run: values from the catalog or from closed lists only, never any
    content of the conversation nor the text of an error (FR-29, AC-32)."""
    details: dict[str, AuditDetailValue] = {
        "model_id": entry.id,
        "provider": entry.provider,
        "mode": mode,
        "result": result,
    }
    if category is not None:
        details["category"] = category
    return details


async def record_run(
    engine: AsyncEngine,
    ctx: "OrgContext",
    *,
    agent: str,
    entry: ModelEntry,
    mode: RunMode,
    result: RunResult,
    category: ProviderErrorCategory | None,
    now: datetime,
) -> None:
    """Journal a run in the active organization's audit log (`agent.run`), AFTER it, in a short
    transaction of its own: no connection is held while the model answers."""
    async with organization_transaction(engine, ctx.principal, ctx.organization_id) as db:
        await audit.record(
            db,
            action="agent.run",
            outcome=RUN_OUTCOMES[result],
            now=now,
            target_type="agent",
            target_id=agent,
            details=run_details(entry, mode, result, category),
        )
