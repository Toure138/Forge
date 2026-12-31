"""Model gateway (spec 003, plan « Décision unique », ADR-0004): the model rules of the active
organization, and THE decision of the model of each run (`decide`, `usable_models`: pure).

The rules live in three columns of `organizations` (`allowed_model_ids`, `default_model_id` and,
since spec 004, `confidential_model_ids`), so they are isolated by the RLS of that table; every
query here ALSO filters explicitly on the active organization (constitution X).

Spec 004 (FR-53, FR-54, FR-56, plan P14): in a confidential scope (at least one readable knowledge
base of the run is confidential, a flag computed by the route from the levels of the bases
alone), a model is usable only if it is also permitted for confidential bases. The flag is one
more parameter of the same decision: the rule stays in one place, and no content reaches it.

Spec 013 (FR-8): a paid model whose price is not known is unusable for every agent: what a call
could cost cannot be bounded. Spec 012 (FR-18): an agent whose maximum cost is announced also
leaves out the models hosted by the platform (`requires_known_price`, from its spec).

The invariants of FR-10 (1 to 50 distinct allowed models, the default among them) and of spec
004 FR-53 (the permitted models distinct and among the allowed ones) are checked three times: by
the schema (422), here before any write (422 `invalid_model_rules`), and by the CHECK constraints
`ck_organizations_model_rules` and `ck_organizations_confidential_models`, the last barrier (a
violation there would be a 500).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import Catalog, ModelEntry, ProviderErrorCategory, model_status
from app.core.llm.catalog import Capability
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.schemas.audit import AuditAction, AuditDetailValue, AuditOutcome, AuditTargetType
from app.schemas.models import ModelRanks, Strength
from app.schemas.spending import SpendingLimit
from app.services import audit

if TYPE_CHECKING:
    from app.agents.assistant.external import ExternalUsage
    from app.core.authz import OrgContext

# Separator of the model ids in the flat audit `details` (a model id never contains a comma).
AUDIT_ID_SEPARATOR = ","


@dataclass(frozen=True)
class ModelRules:
    """The model rules of an organization (FR-7), the models permitted for confidential knowledge
    bases (spec 004, FR-53: a subset of the allowed ones), and the strength given to some of them
    (spec 038, FR-6)."""

    allowed_model_ids: tuple[str, ...]
    default_model_id: str
    confidential_model_ids: tuple[str, ...]
    ranks: ModelRanks = field(default_factory=ModelRanks)

    def model_of(self, strength: Strength) -> str:
        """The model asked for a work of this strength: `decide` still has to accept it."""
        ranked: str | None = getattr(self.ranks, strength)
        return ranked or self.default_model_id


_RULES: Final = (
    tables.organizations.c.allowed_model_ids,
    tables.organizations.c.default_model_id,
    tables.organizations.c.confidential_model_ids,
    tables.organizations.c.fast_model_id,
    tables.organizations.c.balanced_model_id,
    tables.organizations.c.strong_model_id,
)


def _rules(row: Any) -> ModelRules:
    ranks = ModelRanks(
        fast=row.fast_model_id, balanced=row.balanced_model_id, strong=row.strong_model_id
    )
    allowed, confidential = tuple(row.allowed_model_ids), tuple(row.confidential_model_ids)
    return ModelRules(allowed, row.default_model_id, confidential, ranks)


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
        f"Allow 1 to {tables.MAX_ALLOWED_MODELS} distinct models, the default model among them; "
        "only allowed models can be permitted for confidential knowledge bases, each once, or be "
        "given a strength.",
    )


def _organization_id(db: RequestDb) -> UUID:
    if db.organization_id is None:
        raise RuntimeError("model rules need the active organization (set_organization)")
    return db.organization_id


async def read_rules(db: RequestDb) -> ModelRules:
    """The rules of the active organization."""
    o = tables.organizations
    statement = select(*_RULES).where(o.c.id == _organization_id(db))
    return _rules((await db.connection.execute(statement)).one())


def _check_invariants(
    allowed: Sequence[str], default: str, confidential: Sequence[str], ranks: ModelRanks
) -> None:
    if not 1 <= len(allowed) <= tables.MAX_ALLOWED_MODELS:
        raise invalid_model_rules()
    if len(set(allowed)) != len(allowed) or default not in allowed:
        raise invalid_model_rules()
    if len(set(confidential)) != len(confidential) or not set(confidential) <= set(allowed):
        raise invalid_model_rules()
    if not ranks.ids <= set(allowed):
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
    # Spec 004 (FR-54, FR-56): a confidential scope.
    "model_not_confidential",
    "conversation_model_not_confidential",
    "no_confidential_model",
    # Spec 009 (FR-13): a configured agent.
    "agent_default_model_unavailable",
]


@dataclass(frozen=True)
class ModelRefusal:
    """Why no model runs: `model_id` is the id the refusal is about (journaled; the requested id
    for `model_not_allowed`, `conversation_model_fixed` and `model_not_confidential`), None for
    `no_usable_model` and `no_confidential_model`."""

    code: RefusalCode
    model_id: str | None


class ModelChooser(Protocol):
    """`decide` for the model of an existing conversation, as the agent routes give it to a service
    that needs its answer: they stay the only callers of `decide`."""

    async def __call__(
        self, db: RequestDb, agent_name: str, model_id: str, *, confidential: bool
    ) -> ModelEntry | ModelRefusal: ...


def _usable(
    model_id: str,
    rules: ModelRules,
    catalog: Catalog,
    settings: Settings,
    required: frozenset[Capability],
    requires_known_price: bool,
) -> ModelEntry | None:
    """The entry of `model_id` if it is usable (FR-16, FR-20): allowed by the active organization,
    in the catalog, available, with every capability the agent requires and a known price, unless
    the platform hosts it and the agent does not require one (`requires_known_price`). None
    otherwise (an id absent from the catalog included)."""
    if model_id not in rules.allowed_model_ids or not _is_available(model_id, catalog, settings):
        return None
    entry = catalog.require(model_id)
    if entry.cost is None and (requires_known_price or entry.pricing != "platform"):
        return None
    return entry if required <= entry.capabilities else None


def _permitted(model_id: str, rules: ModelRules, confidential: bool) -> bool:
    """Spec 004, FR-54: in a confidential scope, the model must also be permitted for
    confidential bases; in a standard scope, the list does not matter."""
    return not confidential or model_id in rules.confidential_model_ids


def usable_models(
    rules: ModelRules,
    catalog: Catalog,
    settings: Settings,
    required: frozenset[Capability],
    *,
    confidential: bool,
    requires_known_price: bool,
) -> list[ModelEntry]:
    """The models usable for an agent in the active organization, in catalog order (FR-16), and,
    in a confidential scope, permitted for confidential bases (spec 004, FR-54)."""
    return [
        entry
        for entry in catalog.entries
        if _usable(entry.id, rules, catalog, settings, required, requires_known_price) is not None
        and _permitted(entry.id, rules, confidential)
    ]


async def default_model_usable(
    db: RequestDb,
    model_id: str,
    *,
    catalog: Catalog,
    settings: Settings,
    requires_known_price: bool,
) -> bool:
    """Whether the organization allows `model_id` and the platform offers it, now."""
    usable = usable_models(
        await read_rules(db),
        catalog,
        settings,
        frozenset(),
        confidential=False,
        requires_known_price=requires_known_price,
    )
    return model_id in {entry.id for entry in usable}


async def check_default_model(
    db: RequestDb,
    model_id: str,
    *,
    catalog: Catalog,
    settings: Settings,
    requires_known_price: bool,
    action: AuditAction,
    target_type: AuditTargetType,
    target_id: UUID | None,
    now: datetime,
) -> None:
    """The default model of a configured agent or of a workflow (spec 009, FR-13; spec 018, FR-13)
    is allowed by the organization and available when it is chosen; otherwise 403
    `model_not_allowed`, audited as a refused `action`. ONE answer, as for a run (spec 003, AC-16).
    Whether it is permitted for confidential bases depends on the person who asks: checked at each
    message, or at each launch."""
    if await default_model_usable(
        db,
        model_id,
        catalog=catalog,
        settings=settings,
        requires_known_price=requires_known_price,
    ):
        return
    await db.record_denial(
        ApiError(403, "model_not_allowed", "This model is not allowed in your organization."),
        action=action,
        now=now,
        target_type=target_type,
        target_id=None if target_id is None else str(target_id),
        details={"reason": "model_not_allowed", "model_id": model_id},
    )


def not_permitted_for_confidential(
    rules: ModelRules,
    catalog: Catalog,
    settings: Settings,
    required: frozenset[Capability],
    *,
    requires_known_price: bool,
) -> list[ModelEntry]:
    """The models set aside by the confidentiality ALONE (spec 004, FR-70, plan
    `not_permitted_for_confidential`): usable in a standard scope, not permitted for confidential
    bases. In catalog order; an unusable model is never listed (it is not offered anyway)."""
    standard = usable_models(
        rules,
        catalog,
        settings,
        required,
        confidential=False,
        requires_known_price=requires_known_price,
    )
    return [entry for entry in standard if not _permitted(entry.id, rules, confidential=True)]


def decide(
    *,
    rules: ModelRules,
    catalog: Catalog,
    settings: Settings,
    required: frozenset[Capability],
    requested_model_id: str | None,
    conversation_model_id: str | None,
    agent_default_model_id: str | None,
    confidential: bool,
    requires_known_price: bool,
) -> ModelEntry | ModelRefusal:
    """THE decision of the model of a run (FR-30, plan « Décision unique »), taken before anything
    is created or called. Pure: no database, no network. It receives no content (message, prompt,
    document, passage, tool or model output), so none can change the model (FR-22); `confidential`
    says whether the scope holds a confidential knowledge base, computed from the levels of the
    bases alone (spec 004, FR-54), and `requires_known_price` is a constant of the agent (spec 012,
    FR-18). Never substitutes another model for an unusable or a not permitted one (FR-19, FR-56):
    the run is refused instead.

    A new conversation uses the user's choice, else the default of the configured agent
    (`agent_default_model_id`, spec 009, FR-13; None: it has none, or is a built-in one), else
    the organization's. An agent's default that is unusable, or not permitted for this scope, is
    refused: the organization's is not tried.

    Usability (spec 003) is checked before the confidentiality: a model that is unusable is
    refused as such, permitted or not; `model_not_confidential` and
    `conversation_model_not_confidential` mean « usable, but not permitted for this scope »."""

    def usable(model_id: str) -> ModelEntry | None:
        return _usable(model_id, rules, catalog, settings, required, requires_known_price)

    def any_usable(*, confidential: bool) -> bool:
        return bool(
            usable_models(
                rules,
                catalog,
                settings,
                required,
                confidential=confidential,
                requires_known_price=requires_known_price,
            )
        )

    if conversation_model_id is not None:
        if requested_model_id is not None and requested_model_id != conversation_model_id:
            return ModelRefusal("conversation_model_fixed", requested_model_id)
        entry = usable(conversation_model_id)
        if entry is None:
            return ModelRefusal("conversation_model_unavailable", conversation_model_id)
        if not _permitted(conversation_model_id, rules, confidential):
            return ModelRefusal("conversation_model_not_confidential", conversation_model_id)
        return entry
    if requested_model_id is not None:
        # One answer for unknown, not allowed (here: allowed elsewhere included), unavailable and
        # incompatible: nothing about the rules of other organizations shows (AC-16).
        entry = usable(requested_model_id)
        if entry is None:
            return ModelRefusal("model_not_allowed", requested_model_id)
        if not _permitted(requested_model_id, rules, confidential):
            return ModelRefusal("model_not_confidential", requested_model_id)
        return entry
    if agent_default_model_id is not None:
        entry = usable(agent_default_model_id)
        if entry is None or not _permitted(agent_default_model_id, rules, confidential):
            return ModelRefusal("agent_default_model_unavailable", agent_default_model_id)
        return entry
    if not any_usable(confidential=confidential):
        if any_usable(confidential=False):
            return ModelRefusal("no_confidential_model", None)  # only the confidentiality
        return ModelRefusal("no_usable_model", None)
    default = rules.default_model_id
    entry = usable(default)
    if entry is None or not _permitted(default, rules, confidential):
        return ModelRefusal("default_model_unavailable", default)
    return entry


def _audit_ids(ids: Sequence[str]) -> str:
    return AUDIT_ID_SEPARATOR.join(ids)


def _rank_details(before: ModelRules, after: ModelRules) -> dict[str, AuditDetailValue]:
    return {
        f"{when}_{strength}_model_id": model_id
        for when, rules in (("from", before), ("to", after))
        for strength, model_id in rules.ranks.model_dump().items()
    }


async def update_rules(
    db: RequestDb,
    *,
    allowed: Sequence[str],
    default: str,
    confidential: Sequence[str],
    catalog: Catalog,
    settings: Settings,
    now: datetime,
    ranks: ModelRanks | None = None,
) -> ModelRules:
    """Replace the rules of the active organization (FR-7, FR-10, FR-11, FR-15), and the models
    permitted for confidential knowledge bases (spec 004, FR-53).

    Invariants first (422), then the current rules are read and locked (`FOR UPDATE`: two
    concurrent updates are serialized, each one audits the rules it really replaced). Every model
    ADDED to the allowed list, and a NEW default, must be available, otherwise 409
    `model_not_available` and nothing changes. A model already allowed may stay allowed, and the
    current default may stay the default, after becoming unavailable (R2, FR-24: the organization
    stays in charge of its list). Capabilities are not checked (AC-23).

    The permitted models (RP8) are exactly `confidential`, a subset of `allowed` (422
    otherwise): the caller says which ones, the server adds none (the rule « a model whose data
    stay on the platform is permitted » applies to migration 0004 and to a new organization
    only). A model removed from the allowed ones is thus removed from the permitted ones too,
    never left there (`ck_organizations_confidential_models`). No availability is required to
    permit a model: it is already allowed, or added and then checked as such. The same goes for
    the strengths (spec 038, FR-6); `ranks` None: those of now, refused if one of them is not
    allowed any more.

    The allowed models and the permitted ones are sets: the same models in another order with
    the same default is no change, and writes nothing (no UPDATE, no audit entry). Otherwise the
    new lists are stored in the order given, and `models.rules_updated` records the rules before
    and after."""
    allowed = tuple(allowed)
    confidential = tuple(confidential)
    _check_invariants(allowed, default, confidential, ranks or ModelRanks())
    organization_id = _organization_id(db)
    o = tables.organizations
    locked = select(*_RULES).where(o.c.id == organization_id).with_for_update()
    before = _rules((await db.connection.execute(locked)).one())
    ranks = before.ranks if ranks is None else ranks
    _check_invariants(allowed, default, confidential, ranks)

    added = [model_id for model_id in allowed if model_id not in before.allowed_model_ids]
    if default != before.default_model_id:
        added.append(default)
    if not all(_is_available(model_id, catalog, settings) for model_id in added):
        raise model_not_available()

    after = ModelRules(allowed, default, confidential, ranks)
    if (
        set(after.allowed_model_ids) == set(before.allowed_model_ids)
        and after.default_model_id == before.default_model_id
        and set(after.confidential_model_ids) == set(before.confidential_model_ids)
        and after.ranks == before.ranks
    ):
        return before

    await db.connection.execute(
        update(o)
        .where(o.c.id == organization_id)
        .values(
            allowed_model_ids=list(after.allowed_model_ids),
            default_model_id=default,
            confidential_model_ids=list(after.confidential_model_ids),
            fast_model_id=ranks.fast,
            balanced_model_id=ranks.balanced,
            strong_model_id=ranks.strong,
        )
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
            # Spec 004 (FR-53, AC-67); an empty list is the empty string.
            "from_confidential_model_ids": _audit_ids(before.confidential_model_ids),
            "to_confidential_model_ids": _audit_ids(after.confidential_model_ids),
            **(_rank_details(before, after) if after.ranks != before.ranks else {}),
        },
    )
    return after


# --- usage log (FR-29, plan « Journal d'usage ») ---

RunMode = Literal["invoke", "stream", "confirmation"]
# How a run ended (a refusal, decided before any run, is journaled by the route with
# `db.record_denial`, `result: "refused"`).
RunResult = Literal[
    "completed", "provider_error", "agent_error", "interrupted", "stopped", "awaiting_confirmation"
]
RUN_OUTCOMES: Final[dict[RunResult, AuditOutcome]] = {
    "completed": "success",
    "awaiting_confirmation": "success",
    "provider_error": "error",
    "agent_error": "error",
    "interrupted": "error",  # the client went away: the run did not complete
    # Spec 012: rights lost, or a model no longer permitted, meanwhile; spec 013: a spending limit.
    "stopped": "denied",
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


@dataclass(frozen=True)
class ExternalRunUsage:
    server_id: UUID | None
    calls: int
    outcomes: Sequence["ExternalUsage"]


def external_run_details(usage: ExternalRunUsage) -> dict[str, AuditDetailValue]:
    """Only a server identifier, count, known tool names, kinds and closed outcomes."""
    details: dict[str, AuditDetailValue] = {
        "tool_server_id": str(usage.server_id) if usage.server_id is not None else None,
        "tool_calls": usage.calls,
    }
    for index, call in enumerate(usage.outcomes[:20], 1):
        details[f"tool_{index}_name"] = call.tool
        details[f"tool_{index}_kind"] = call.kind
        details[f"tool_{index}_outcome"] = call.outcome
    return details


def spending_stop_details(limit: SpendingLimit) -> dict[str, AuditDetailValue]:
    """Why a run stopped between two calls: the limit reached (spec 013, FR-22), no amount."""
    return {"reason": "spending_limit_reached", "spending_limit": limit}


@dataclass(frozen=True)
class RagRunUsage:
    """What the usage log keeps of a RAG run (spec 004, FR-67, plan « Journal d'usage »): the
    bases searched (the readable ones of the conversation) and whether some were not readable any
    more; for a run that completed, the document of each passage given to the model (in their
    order), the citations kept and removed, and the outcome. Identifiers and counts only: never
    the question, the answer, a text nor a name."""

    knowledge_base_ids: Sequence[UUID]
    partial_access: bool
    # None: the run did not complete. Of the bases only: never the identifier of a file attached to
    # the conversation (spec 017, FR-27), whose passages are only counted, in `passages`.
    passage_document_ids: Sequence[UUID] | None = None
    passages: int | None = None  # None: as many as `passage_document_ids`
    citations_kept: int = 0
    citations_removed: int = 0
    outcome: str | None = None
    # Spec 006 (FR-57): what Drive did for the question, numbers only (`drive_access`).
    drive: Mapping[str, AuditDetailValue] | None = None
    # Spec 007 (FR-23): the passages given by origin, numbers only (`search.origin_counts`).
    origins: Mapping[str, AuditDetailValue] | None = None
    # Spec 008 (FR-12): every finished call of the run, failed runs included. Tokens: None when a
    # provider gave no count for one of them.
    model_calls: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    second_search: bool = False
    # Spec 042 (FR-24): a question from the browser copilot, and whether a page came with it; None:
    # from Forge. Never its site.
    copilot_page: bool | None = None
    # Spec 048: what was calculated on an attached sheet; None: nothing was asked for.
    calculation: "CalculationUsage | None" = None


def rag_run_details(usage: RagRunUsage) -> dict[str, AuditDetailValue]:
    """The flat details of `usage`; ids comma-separated, each document once (at most `RAG_TOP_K`,
    the number of passages)."""
    details: dict[str, AuditDetailValue] = {
        "knowledge_base_ids": AUDIT_ID_SEPARATOR.join(str(kb) for kb in usage.knowledge_base_ids),
        "partial_access": usage.partial_access,
        "model_calls": usage.model_calls,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "second_search": usage.second_search,
    }
    if usage.calculation is not None:
        details |= usage.calculation.details()
    if usage.copilot_page is not None:
        details |= {"copilot": True, "page": usage.copilot_page}
    if usage.passage_document_ids is not None:
        documents = dict.fromkeys(usage.passage_document_ids)
        details |= {
            "passages": (
                len(usage.passage_document_ids) if usage.passages is None else usage.passages
            ),
            **(usage.origins or {}),
            "document_ids": AUDIT_ID_SEPARATOR.join(str(document) for document in documents),
            "citations_kept": usage.citations_kept,
            "citations_removed": usage.citations_removed,
            "outcome": usage.outcome,
            **(usage.drive or {}),
        }
    return details


RunStage = Literal["preparation", "analysis", "mission"]


@dataclass(frozen=True)
class AnalysisRunUsage:
    """What the usage log keeps of a run of the Analyst (spec 012, FR-24) or of a Mission (spec
    033, FR-29), whatever its end: identifiers, counts and names of limits. The tokens are None when
    a call did not tell them. `cost_micros` is what the account of the run counts (spec 013). Of an
    approved run (None for a preparation): the limits reached, the documents read; and, once
    completed, its citations. `tasks`: of a Mission that has a plan. `models`: those called, when
    Forge chose them (spec 038), and how many tasks were `redone` by the rank above."""

    stage: RunStage
    knowledge_base_ids: Sequence[UUID]
    model_calls: int
    input_tokens: int | None
    output_tokens: int | None
    cost_micros: int  # of this run alone
    limits: Sequence[str] | None = None
    document_ids: Sequence[UUID] | None = None
    citations: tuple[int, int] | None = None  # kept, removed
    tasks: "TasksUsage | None" = None
    models: Sequence[str] | None = None
    redone: int | None = None
    method_id: UUID | None = None  # of a Mission launched from a method (spec 039)


CalculationOutcome = Literal["done", "table_too_large", "no_table", "not_calculable"]


@dataclass(frozen=True)
class CalculationUsage:
    """What a Mission calculated (spec 035, FR-19): the operations, by their closed names, and how
    many rows were read, as a range. Neither a column, a value nor a recipe."""

    outcome: CalculationOutcome
    operations: Sequence[str] = ()
    rows: int = 0

    @property
    def rows_range(self) -> str:
        return next((name for most, name in _ROWS if self.rows < most), "<=50000")

    def details(self) -> dict[str, AuditDetailValue]:
        told: dict[str, AuditDetailValue] = {"calculation_outcome": self.outcome}
        if self.operations:
            told["calculation_operations"] = AUDIT_ID_SEPARATOR.join(self.operations)
            told["calculation_rows"] = self.rows_range
        return told


_ROWS: Final = ((100, "<100"), (1_000, "<1000"), (10_000, "<10000"))


@dataclass(frozen=True)
class WebUsage:
    """What a Mission sent to the web (spec 037, FR-18): numbers, never a word nor a site."""

    searches: int
    pages: int
    agreements: int  # asked for
    refused: int  # and not sent


@dataclass(frozen=True)
class ServicesUsage:
    """What a Mission took from the mail, the calendar and an external tool (spec 044, FR-16):
    numbers, never a word, a subject, an argument nor the name of a tool."""

    found: int
    kept: int
    calls: int
    failed: int
    agreements: int  # asked for
    refused: int


@dataclass(frozen=True)
class TasksUsage:
    """The tasks of a Mission: the capabilities used, the number of tasks and of their links, and,
    of a run, how many failed or were not done, how many were not needed, how many times the plan
    was revised, and how the result ended (spec 034), if there is one."""

    capabilities: Sequence[str]
    tasks: int
    dependencies: int
    failed: int | None = None
    avoided: int | None = None
    revisions: int | None = None
    ending: str | None = None
    calculation: CalculationUsage | None = None
    web: WebUsage | None = None
    services: ServicesUsage | None = None


def analysis_run_details(usage: AnalysisRunUsage) -> dict[str, AuditDetailValue]:
    details: dict[str, AuditDetailValue] = {
        "stage": usage.stage,
        "knowledge_base_ids": AUDIT_ID_SEPARATOR.join(map(str, usage.knowledge_base_ids)),
        "model_calls": usage.model_calls,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cost_micros": usage.cost_micros,
    }
    if usage.limits is not None:
        details["limits"] = AUDIT_ID_SEPARATOR.join(usage.limits)
    if usage.document_ids is not None:
        details["document_ids"] = AUDIT_ID_SEPARATOR.join(map(str, usage.document_ids))
    if usage.citations is not None:
        details["citations_kept"], details["citations_removed"] = usage.citations
    if usage.tasks is not None:
        details["capabilities"] = AUDIT_ID_SEPARATOR.join(usage.tasks.capabilities)
        details["tasks"] = usage.tasks.tasks
        details["dependencies"] = usage.tasks.dependencies
        if usage.tasks.failed is not None:
            details["tasks_failed"] = usage.tasks.failed
        if usage.tasks.avoided is not None:
            details["tasks_avoided"] = usage.tasks.avoided
        if usage.tasks.revisions is not None:
            details["revisions"] = usage.tasks.revisions
        if usage.tasks.ending is not None:
            details["ending"] = usage.tasks.ending
        if usage.tasks.calculation is not None:
            details |= usage.tasks.calculation.details()
        if (web := usage.tasks.web) is not None:
            details["web_searches"], details["web_pages"] = web.searches, web.pages
            details["web_agreements"], details["web_refused"] = web.agreements, web.refused
        if (services := usage.tasks.services) is not None:
            details["services_found"], details["services_kept"] = services.found, services.kept
            details["services_calls"], details["services_failed"] = services.calls, services.failed
            details["services_agreements"] = services.agreements
            details["services_refused"] = services.refused
    if usage.models is not None:
        details |= automatic_details(usage.models)
    if usage.redone is not None:
        details["tasks_redone"] = usage.redone
    if usage.method_id is not None:
        details["method_id"] = str(usage.method_id)
    return details


def automatic_details(models: Sequence[str]) -> dict[str, AuditDetailValue]:
    """A run whose model Forge chose, and all those that it called (spec 038, FR-15)."""
    return {"automatic": True, "models": AUDIT_ID_SEPARATOR.join(models)}


async def journal_run(
    db: RequestDb,
    *,
    agent: str,
    result: RunResult,
    details: Mapping[str, AuditDetailValue],
    now: datetime,
) -> None:
    """The `agent.run` entry of a run that is over, in the caller's transaction."""
    await audit.record(
        db,
        action="agent.run",
        outcome=RUN_OUTCOMES[result],
        now=now,
        target_type="agent",
        target_id=agent,
        details=details,
    )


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
    cost_micros: int,
    model_calls: int | None = None,
    reached: SpendingLimit | None = None,
    reason: str | None = None,
    rag: RagRunUsage | None = None,
    agent_kind: str | None = None,
    agent_version: int | Literal["trial"] | None = None,
    external: ExternalRunUsage | None = None,
    models: Sequence[str] | None = None,
) -> None:
    """Journal a run in the active organization's audit log (`agent.run`), AFTER it, in a short
    transaction of its own: no connection is held while the model answers. `cost_micros`: what the
    account of the run counts, never computed again (spec 013, FR-22); `model_calls`: those that
    `assistant` finished; `reached`: the spending limit that stopped it. A RAG run adds its
    usage (`rag_run_details`). A configured agent (spec 009) is journaled by its id (`agent`), with
    its `agent_kind` and the number of its version, or `trial` (spec 015); never by its name.
    `models`: those called, when Forge chose them (spec 038)."""
    details = run_details(entry, mode, result, category) | {"cost_micros": cost_micros}
    if model_calls is not None:
        details["model_calls"] = model_calls
    if reached is not None:
        details |= spending_stop_details(reached)
    if reason is not None:
        details["reason"] = reason
    if rag is not None:
        details |= rag_run_details(rag)
    if agent_kind is not None:
        details["agent_kind"] = agent_kind
    if agent_version is not None:
        details["agent_version"] = agent_version
    if external is not None:
        details |= external_run_details(external)
    if models is not None:
        details |= automatic_details(models)
    async with organization_transaction(engine, ctx.principal, ctx.organization_id) as db:
        await journal_run(db, agent=agent, result=result, details=details, now=now)
