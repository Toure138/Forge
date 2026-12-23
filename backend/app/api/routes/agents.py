"""Agent endpoints. Every route needs `agents:use` in the active organization (`X-Organization-Id`,
FR-31): refusals (401, 403, 404, 409, 422) are JSON errors raised before any stream is opened.

`thread_id` is the id of a conversation (FR-32): created by the server, it can only be continued
by its owner, in its organization, with its agent (404 `conversation_not_found` otherwise).

The model of a run (spec 003, FR-30) is decided by `model_gateway.decide` from the rules of the
ACTIVE organization, the catalog, the configuration, the agent's required capabilities, the
user's explicit `model_id` and the conversation's own model; never from any content (FR-22).
Order: agent known -> rules -> existing conversation -> decide -> refusal (journaled
`agent.run` denied, nothing created, no model built or called) OR new conversation created with
its model -> transaction committed -> graph of (agent, model) -> model called. A conversation
keeps its model for its whole life (FR-18); no other model is ever substituted (FR-19).

The request's transaction is committed BEFORE the model is called: by `db.release()` in
`invoke`, by the end of the route function in `stream` (`RequestDbDep`, scope "function"). No
connection of the pool is held, and no row locked, while the model runs. The agents' checkpointer
sees `{organization_id}/{user_id}/{conversation_id}`.

Spec 004 (T052; FR-61, plan P17, R13): an agent whose memory is a checkpointer (`assistant`) gets,
for each run, an `AsyncPostgresSaver` on a connection dedicated to that run, outside the pool, set
on the user and the organization of the run, and closed once the run is over, also when it is
cancelled (`app.agents.checkpoints`); its graph is copied with it, inside the error handling, and
writes its checkpoints before each next step (`durability="sync"`). The conversations survive a
restart of the server.

Spec 004, the RAG agent (`AgentSpec.uses_knowledge_bases`; FR-46, FR-51, FR-54): its requests
name their knowledge bases (`knowledge_base_ids`: 1 to `RAG_MAX_KNOWLEDGE_BASES` distinct ones, each
readable by the user, else the answer of the first one that is not), any other agent refuses them
(422 `knowledge_bases_not_supported`). The scope is confidential when one of its bases is: the
decision then only accepts the models permitted for confidential bases. Its question has the bound
of the direct search (422 of validation). Start: agent known -> question -> bases -> their levels
-> rules -> decide -> refusal journaled, OR connection released, question embedded by the injected
embedder (503 `embedding_model_unavailable`, journaled `agent.run` too) -> conversation and its
bases created (short transaction) -> graph built and run inside the error handling, with a
`RagContext` bound to the organization, the user, the bases and the vector -> the exchange
appended to the conversation's memory (short transaction; references of the citations, never a
passage text) -> usage log entry with the RAG details (FR-67) -> `RunResponse.rag`. Next message
(FR-46, FR-47, FR-56): the conversation's bases are fixed (409
`conversation_knowledge_bases_fixed` for another set), the scope is recomputed (the bases readable
now; partial access reported; none -> 409 `no_readable_knowledge_base`), the level checked again
(409 `conversation_model_not_confidential`, no other model), and the last
`RAG_HISTORY_TURNS` turns are sent back without their markers. A stream of the RAG agent (T050,
FR-50) has every refusal before its first event, then its own events (below).

GET  /agents                -> the agents (name, description)
GET  /agents/{name}/models  -> the models usable for this agent in the active organization
                               (allowed, available, with the agent's required capabilities);
                               for `rag`, on `?knowledge_base_ids=…` (confidential scope)
POST /agents/{name}/invoke  -> full answer (JSON), with the conversation's model
POST /agents/{name}/stream  -> Server-Sent Events:
    event: metadata  data: {"thread_id": ..., "model": {"id", "display_name", "provider"}}
    event: token     data: {"text": ...}   (the whole answer at once for a model that does
                                           not stream)
    event: tool      data: {"name": ..., "status": "start"|"end"}
    event: error     data: {"code": "model_unavailable"|"agent_error", "message": generic}
    event: done      data: {}
  for the RAG agent (spec 004, FR-50; plan « Événements SSE »), in this order:
    event: metadata  (as above)
    event: notice    data: {"code": "partial_access", "readable": N, "total": M}   (FR-47, if any)
    event: step      data: {"name": "retrieval", "status": "start"}, then
                           {"name": "retrieval", "status": "end", "passages": k, "documents": d}
    event: step      data: {"name": "generation"}     (only when passages were found)
    event: token     data: {"text": ...}              (the model's raw text, node `generate` only)
    event: step      data: {"name": "verification"}
    event: final     data: {"text", "outcome", "citations", "message_id"}: the VERIFIED answer,
                           which replaces the streamed text (FR-45, AC-60)
    event: error     (as above; no `final` then)
    event: done      data: {}

An exception while the agent's graph is built or runs (constitution VIII, review m2) is logged on
`forge.agents` with the agent, the organization, the user and the model, never the user's
message; the client only gets a generic message, never the exception's text. A provider failure
(`classify_provider_error`, FR-26) is « model temporarily unavailable »: 503 `model_unavailable`
for `invoke`, an `error` event with `code: "model_unavailable"` for `stream`, logged without the
exception's text. Any other exception is an agent error: 500 `agent_error`, or
`code: "agent_error"`.

Spec 009, the configured agents (`configured_router`; ADR-0012): the same graph, preparation and
events as `rag`, on an agent let in by `require_agent("agent:run")` and read again at each message.
GET  /configured-agents/{agent_id}/models -> the models usable by this person with this agent
POST /configured-agents/{agent_id}/stream -> the events of the RAG agent
The bases come from the agent, never from the request (`_prepare_configured`): the rights are those
of the person who asks. The journals name the agent by its id.

Spec 012, the Analyst (`AgentSpec.requires_approval`; ADR-0014): `stream` only prepares a plan, with
the checks of `rag` and a model of known price; its events are in `api/analysis_runs.py`, and the
approval in `routes/analyses.py`. `invoke` is a 422 `agent_requires_approval`.
"""

import logging
from collections.abc import AsyncIterator, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
from typing import Annotated, Any, NoReturn
from uuid import UUID

import anyio
from fastapi import APIRouter, Query, Request
from fastapi.exceptions import RequestValidationError
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, ToolMessage
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine
from sse_starlette.sse import EventSourceResponse

from app.agents.analyst.prompts import HISTORY_TURNS
from app.agents.blocks.write import AccessLost
from app.agents.checkpoints import conversation_checkpointer
from app.agents.rag.context import ModelCall, QueryEmbeddingError, RagContext
from app.agents.registry import AgentRegistry, AgentSpec
from app.api import analysis_runs
from app.api.analysis_runs import AnalystRun
from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.api.events import (
    AGENT_ERROR_MESSAGE,
    MODEL_UNAVAILABLE_MESSAGE,
    model_ref,
    run_account,
    sse,
)
from app.api.routes.models import catalog_model
from app.core.authz import (
    AgentContext,
    KbContext,
    OrgContext,
    agent_not_found,
    permissions_now,
    require,
    require_agent,
)
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import Catalog, ModelEntry, ProviderErrorCategory, classify_provider_error
from app.core.security_log import without_texts
from app.db.context import RequestDb, RequestDbDep, organization_transaction
from app.db.tables import CONFIGURED_AGENT_NAME
from app.ingestion.embedder import Embedder
from app.schemas.agents import (
    AgentInfo,
    PartialAccess,
    RagFinal,
    RagResult,
    RunRequest,
    RunResponse,
)
from app.schemas.audit import AuditDetailValue
from app.schemas.configured_agents import ConfiguredRunRequest
from app.schemas.models import UsableModels
from app.schemas.search import SearchQuery
from app.services import (
    analyses,
    audit,
    configured_agents,
    conversations,
    drive_access,
    knowledge_bases,
    model_gateway,
    search,
)
from app.services.analyses import Analysis
from app.services.configured_agents import RunConfiguration
from app.services.drive_access import DriveScope, Retrieval
from app.services.model_gateway import (
    ModelRefusal,
    ModelRules,
    RagRunUsage,
    RefusalCode,
    RunMode,
    RunResult,
)

router = APIRouter(prefix="/agents", tags=["agents"])
# Spec 009: the routes that run a configured agent are here, next to the only calls of `decide`.
configured_router = APIRouter(prefix="/configured-agents", tags=["configured-agents"])
logger = logging.getLogger("forge.agents")

# The answer to each refusal of `decide` (plan « Décision unique »). `model_not_allowed` is ONE
# answer for an unknown, not allowed (allowed elsewhere included), unavailable or incompatible
# model: nothing about other organizations' rules shows (AC-16).
REFUSALS: dict[RefusalCode, tuple[int, str]] = {
    "model_not_allowed": (
        403,
        "This model is not allowed for this agent in your organization.",
    ),
    "conversation_model_fixed": (409, "The model of a conversation cannot be changed."),
    "conversation_model_unavailable": (
        409,
        "The model of this conversation is no longer usable. Start a new conversation.",
    ),
    "default_model_unavailable": (
        409,
        "The default model of your organization is unavailable. Choose another model or contact "
        "an administrator.",
    ),
    "no_usable_model": (
        409,
        "No model is usable for this agent in your organization. Contact an administrator.",
    ),
    # Spec 004 (FR-54, FR-56, plan P14): a scope holding a confidential knowledge base (the RAG
    # agent; `conversation_model_not_confidential` for its next message).
    "model_not_confidential": (
        403,
        "This model is not permitted for confidential knowledge bases in your organization.",
    ),
    "conversation_model_not_confidential": (
        409,
        "The model of this conversation is not permitted for a confidential knowledge base. "
        "Start a new conversation.",
    ),
    "no_confidential_model": (
        409,
        "No model is permitted for confidential knowledge bases in your organization. Contact an "
        "administrator.",
    ),
    # Spec 009 (FR-13): never replaced by the organization's default.
    "agent_default_model_unavailable": (
        409,
        "The default model of this agent cannot be used here. Choose another model.",
    ),
}


def _registry(request: Request) -> AgentRegistry:
    registry: AgentRegistry = request.app.state.registry
    return registry


def _agent_spec(request: Request, name: str) -> AgentSpec:
    spec = _registry(request).spec(name)
    if spec is None:
        raise agent_not_found()
    return spec


def _text(message: BaseMessage) -> str:
    return str(message.text)


AgentsUse = Annotated[OrgContext, require("agents:use")]


@dataclass(frozen=True)
class RunAgent:
    """The agent of a run: `name`, its graph in the registry, and for a configured agent (spec
    009) its configuration, read for this message."""

    name: str
    configured: RunConfiguration | None = None

    @property
    def target_id(self) -> str:
        """What the audit log and `forge.agents` call it: a configured agent by its id only."""
        return self.name if self.configured is None else str(self.configured.agent_id)

    @property
    def configured_kind(self) -> str | None:
        return None if self.configured is None else self.configured.kind

    @property
    def conversation_key(self) -> tuple[str, UUID | None]:
        """What its conversations carry (`conversations.find`): (agent name, configured agent)."""
        if self.configured is None:
            return self.name, None
        return CONFIGURED_AGENT_NAME, self.configured.agent_id


def knowledge_bases_not_supported() -> ApiError:
    return ApiError(
        422, "knowledge_bases_not_supported", "This agent does not use knowledge bases."
    )


def agent_requires_approval() -> ApiError:
    return ApiError(
        422,
        "agent_requires_approval",
        "This agent only answers once its plan is approved: use the stream.",
    )


def conversation_knowledge_bases_fixed() -> ApiError:
    return ApiError(
        409,
        "conversation_knowledge_bases_fixed",
        "The knowledge bases of a conversation cannot be changed. Start a new conversation.",
    )


def no_readable_knowledge_base() -> ApiError:
    return ApiError(
        409,
        "no_readable_knowledge_base",
        "You can no longer read any knowledge base of this conversation.",
    )


def no_readable_agent_knowledge_base() -> ApiError:
    """Spec 009 (FR-11): neither the bases nor their number; the list names the agent's owner."""
    return ApiError(
        409,
        "no_readable_agent_knowledge_base",
        "You cannot read any knowledge base of this agent. Contact its owner.",
    )


@dataclass(frozen=True)
class KnowledgeBaseScope:
    """The bases of a RAG request that the user can read (those searched), whether one is
    confidential, and how many bases the conversation has (more than the readable ones: partial
    access, FR-47)."""

    knowledge_base_ids: list[UUID]
    confidential: bool
    total: int

    @property
    def partial_access(self) -> PartialAccess | None:
        readable = len(self.knowledge_base_ids)
        return PartialAccess(readable=readable, total=self.total) if readable < self.total else None


def too_many_agent_knowledge_bases() -> ApiError:
    """Only an agent made before the operator lowered `RAG_MAX_KNOWLEDGE_BASES`."""
    return ApiError(
        409,
        "too_many_agent_knowledge_bases",
        "This agent uses more knowledge bases than allowed. Contact its owner.",
    )


def _scope_refusal(
    readable: Sequence[KbContext], settings: Settings, *, new_conversation: bool
) -> ApiError | None:
    """Why a person who can read `readable`, of the bases of a configured agent, cannot ask it:
    none, or more than one request may search. As for `rag`, the limit is that of a NEW
    conversation."""
    if not readable:
        return no_readable_agent_knowledge_base()
    if new_conversation and len(readable) > knowledge_bases.max_per_request(settings):
        return too_many_agent_knowledge_bases()
    return None


def _readable_scope(readable: list[KbContext], total: int) -> KnowledgeBaseScope:
    return KnowledgeBaseScope(
        [base.knowledge_base_id for base in readable],
        knowledge_bases.confidential_scope(readable),
        total=total,
    )


def _check_knowledge_base_ids(knowledge_base_ids: list[UUID] | None, settings: Settings) -> None:
    """1 to `knowledge_bases.max_per_request` distinct bases (422 `knowledge_bases_required`),
    before any is read."""
    if (
        knowledge_base_ids is None
        or not 1 <= len(knowledge_base_ids) <= knowledge_bases.max_per_request(settings)
        or len(set(knowledge_base_ids)) != len(knowledge_base_ids)
    ):
        raise knowledge_bases.knowledge_bases_required(settings)


async def _knowledge_base_scope(
    db: RequestDb,
    ctx: OrgContext,
    spec: AgentSpec,
    knowledge_base_ids: list[UUID] | None,
    settings: Settings,
    now: datetime,
) -> KnowledgeBaseScope | None:
    """The bases of a request, by the agent's spec (spec 004, FR-46, FR-51, FR-54).

    An agent without knowledge bases refuses any (422 `knowledge_bases_not_supported`) and gets
    None: a standard scope. The RAG agent requires 1 to `knowledge_bases.max_per_request`
    distinct bases (422 `knowledge_bases_required`, before any base is read), each readable by
    the user (`require_readable`: the first one that is not refuses the whole request with its own
    answer, 404 as a base that does not exist or 403 `not_a_knowledge_base_member`); the scope is
    confidential when one of them is (their levels only, never any content)."""
    if not spec.uses_knowledge_bases:
        if knowledge_base_ids is not None:
            raise knowledge_bases_not_supported()
        return None
    _check_knowledge_base_ids(knowledge_base_ids, settings)
    assert knowledge_base_ids is not None
    bases = await knowledge_bases.require_readable(db, ctx, knowledge_base_ids, now=now)
    return KnowledgeBaseScope(
        list(knowledge_base_ids),
        knowledge_bases.confidential_scope(bases),
        total=len(knowledge_base_ids),
    )


def _report_failure(
    ctx: OrgContext, agent: RunAgent, mode: RunMode, entry: ModelEntry, exc: Exception
) -> ProviderErrorCategory | None:
    """Log the failure being handled on `forge.agents`, with who, where and which model; never
    the user's message (constitution VIII). Returns the provider error category, None for an
    agent error.

    A provider failure (FR-26, R11) is logged at ERROR WITHOUT the exception (no `exc_info`): its
    text may hold a provider detail or a key; only its category and class name are logged. Any
    other exception is an agent error, logged with its traceback (server side only),
    without the texts of the exceptions, which may quote a content (spec 009, FR-22)."""
    fields = {
        "agent": agent.target_id,
        "mode": mode,
        "organization_id": str(ctx.organization_id),
        "user_id": str(ctx.principal.user_id),
        "model_id": entry.id,
        "provider": entry.provider,
    }
    category = classify_provider_error(exc)
    if category is None:
        logger.error(
            "agent_error %s",
            " ".join(f"{key}={value}" for key, value in fields.items()),
            exc_info=without_texts(exc),
            extra={"agent_error": fields},
        )
        return None
    fields |= {"category": category, "exception": type(exc).__name__}
    logger.error(
        "model_error %s",
        " ".join(f"{key}={value}" for key, value in fields.items()),
        extra={"model_error": fields},
    )
    return category


@router.get("", name="list_agents", response_model=list[AgentInfo])
async def list_agents(_: AgentsUse, request: Request) -> list[AgentInfo]:
    return [AgentInfo(name=a.name, description=a.description) for a in _registry(request).list()]


@router.get("/{name}/models", name="list_agent_models", response_model=UsableModels)
async def list_agent_models(
    name: str,
    ctx: AgentsUse,
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    clock: ClockDep,
    request: Request,
    knowledge_base_ids: Annotated[
        list[UUID] | None,
        Query(
            description=(
                "The knowledge bases of a NEW conversation with an agent that uses them (`rag`), "
                "repeated: required for it, refused for any other agent."
            )
        ),
    ] = None,
) -> UsableModels:
    """FR-16, FR-23: the usable models of the ACTIVE organization, in catalog order; the
    organization's default when it is one of them, else null (FR-20, FR-25).

    Spec 004 (FR-54, FR-70): agent known -> bases (`_knowledge_base_scope`: required for `rag`,
    refused otherwise, each readable) -> their levels -> rules -> the usable models of that scope;
    in a confidential scope, those left out by confidentiality alone are listed too."""
    spec = _agent_spec(request, name)
    scope = await _knowledge_base_scope(db, ctx, spec, knowledge_base_ids, settings, clock.now())
    rules = await model_gateway.read_rules(db)
    return _usable_models(
        rules,
        catalog,
        settings,
        spec,
        confidential=scope is not None and scope.confidential,
        default_model_id=rules.default_model_id,
    )


def _usable_models(
    rules: ModelRules,
    catalog: Catalog,
    settings: Settings,
    spec: AgentSpec,
    *,
    confidential: bool,
    default_model_id: str,
) -> UsableModels:
    """The models usable in a scope; `default_model_id`, the one a run without a choice would use,
    is null when it is not one of them (no other takes its place)."""
    required = spec.required_capabilities
    priced = spec.requires_known_price
    entries = model_gateway.usable_models(
        rules, catalog, settings, required, confidential=confidential, requires_known_price=priced
    )
    left_out = (
        model_gateway.not_permitted_for_confidential(
            rules, catalog, settings, required, requires_known_price=priced
        )
        if confidential
        else []
    )
    usable_ids = {entry.id for entry in entries}
    return UsableModels(
        models=[catalog_model(entry, settings) for entry in entries],
        default_model_id=default_model_id if default_model_id in usable_ids else None,
        confidential_scope=confidential,
        not_permitted_for_confidential=[catalog_model(entry, settings) for entry in left_out],
    )


AgentRun = Annotated[AgentContext, require_agent("agent:run")]


@configured_router.get(
    "/{agent_id}/models", name="list_configured_agent_models", response_model=UsableModels
)
async def list_configured_agent_models(
    ctx: AgentRun,
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    request: Request,
) -> UsableModels:
    """Spec 009 (FR-13): the usable models for a NEW conversation of this person with this agent,
    in the scope of the bases they can read now, never the owner's. Preselected: the agent's
    default, else the organization's."""
    agent = await configured_agents.run_configuration(db, ctx.org, ctx.agent_id)
    readable = await knowledge_bases.readable_now(db, ctx.org, agent.knowledge_base_ids)
    refusal = _scope_refusal(readable, settings, new_conversation=True)
    if refusal is not None:
        raise refusal
    rules = await model_gateway.read_rules(db)
    return _usable_models(
        rules,
        catalog,
        settings,
        _agent_spec(request, agent.kind),
        confidential=knowledge_bases.confidential_scope(readable),
        default_model_id=agent.default_model_id or rules.default_model_id,
    )


@dataclass(frozen=True)
class RagRun:
    """What a RAG run needs besides its model (spec 004): the question (stripped), the bases
    searched (those of the conversation the user can read now), the vector of the question and
    the embedding model that made it, the past turns sent to the model, and the partial access
    (None when every base of the conversation is readable)."""

    question: str
    knowledge_base_ids: list[UUID]
    vector: list[float]
    embedding_model_id: str
    history: list[tuple[str, str]] = field(default_factory=list)
    partial_access: PartialAccess | None = None
    # Spec 006: the Drive side of the question, known before the graph runs (`_with_drive`).
    drive: DriveScope | None = None
    # What each search gave (spec 008: two at most), in order: the last one for the citations'
    # check, all of them for the usage log.
    retrieval: list[Retrieval] = field(default_factory=list)
    # The finished calls to the model, for the usage log (spec 008, FR-12).
    calls: list[ModelCall] = field(default_factory=list)
    # Spec 009: the untrusted instructions of the configured agent, for the prompt alone.
    instructions: str = ""


@dataclass(frozen=True)
class PreparedRun:
    """A run whose model is decided and whose conversation exists (committed, the request's
    connection released: nothing is held while the model runs)."""

    entry: ModelEntry
    thread_id: UUID
    config: dict[str, Any]
    rag: RagRun | None = None


def _run_refusal_details(
    agent: RunAgent, model_id: str | None, catalog: Catalog, mode: RunMode, reason: str
) -> dict[str, AuditDetailValue]:
    """Flat details of a refused run: ids from the catalog or closed lists, and at most the
    requested `model_id`, bounded by the `ModelId` pattern. Never any content (FR-29)."""
    entry = catalog.get(model_id) if model_id is not None else None
    details: dict[str, AuditDetailValue] = {
        "model_id": model_id,
        "provider": entry.provider if entry is not None else None,
        "mode": mode,
        "result": "refused",
        "reason": reason,
    }
    if agent.configured_kind is not None:
        details["agent_kind"] = agent.configured_kind
    return details


async def _conversation_scope(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    knowledge_base_ids: list[UUID] | None,
    *,
    model_id: str,
    catalog: Catalog,
    clock: Clock,
    agent: RunAgent,
    mode: RunMode,
) -> KnowledgeBaseScope:
    """The scope of a next message of a RAG conversation (FR-46, FR-47, FR-8), recomputed at
    each message: the conversation's bases (fixed: a request that names another set is refused,
    409 `conversation_knowledge_bases_fixed`) that the user can read NOW; none left -> 409
    `no_readable_knowledge_base`. Both refusals are journaled `agent.run` with the conversation's
    model, like the refusals of the decision, before any vector and any model."""
    stored = await conversations.knowledge_bases_of(db, conversation_id)
    if knowledge_base_ids is not None and set(knowledge_base_ids) != set(stored):
        await _refuse_run(
            db, conversation_knowledge_bases_fixed(), model_id, catalog, clock, agent, mode
        )
    readable = await knowledge_bases.readable_now(db, ctx, stored)
    if not readable:
        await _refuse_run(db, no_readable_knowledge_base(), model_id, catalog, clock, agent, mode)
    return _readable_scope(readable, len(stored))


async def _refuse_run(
    db: RequestDb,
    error: ApiError,
    model_id: str | None,
    catalog: Catalog,
    clock: Clock,
    agent: RunAgent,
    mode: RunMode,
) -> NoReturn:
    """A refused run is journaled `agent.run`, then its error raised."""
    await db.record_denial(
        error,
        action="agent.run",
        now=clock.now(),
        target_type="agent",
        target_id=agent.target_id,
        details=_run_refusal_details(agent, model_id, catalog, mode, error.code),
    )


# The question of a RAG run has the bound of the direct search (decision after T045).
_RAG_QUESTION: TypeAdapter[str] = TypeAdapter(SearchQuery)


def _rag_question(message: str) -> str:
    """`message` stripped of its surrounding blanks, 1 to 2 000 characters (the bound of the
    embedding service, `SearchRequest.query`); otherwise a 422 of validation located at
    `body.message`, the same error as the direct search's. Checked once the agent is known, so that
    `RunRequest.message`, common to every agent, keeps `assistant`'s contract."""
    try:
        return _RAG_QUESTION.validate_python(message)
    except ValidationError as error:
        raise RequestValidationError(
            [
                {**detail, "loc": ("body", "message", *detail["loc"])}
                for detail in error.errors(include_url=False)
            ]
        ) from None


def _embedder(request: Request) -> Embedder:
    embedder: Embedder = request.app.state.embedder
    return embedder


async def _embed_rag_question(
    request: Request,
    ctx: OrgContext,
    clock: Clock,
    agent: RunAgent,
    mode: RunMode,
    entry: ModelEntry,
    question: str,
) -> list[float]:
    """The vector of the question, computed by the application's embedder with no connection
    held (`search.embed_question`). Unavailable or too slow: the 503 `embedding_model_unavailable`
    is journaled `agent.run` like the refusals of the decision (the decided model, never the
    question), in a short transaction of its own, then raised (R8)."""
    settings: Settings = request.app.state.settings
    try:
        return await search.embed_question(
            _embedder(request),
            question,
            timeout_seconds=settings.embedding_query_timeout_seconds,
            organization_id=ctx.organization_id,
            user_id=ctx.principal.user_id,
        )
    except ApiError as error:
        engine: AsyncEngine = request.app.state.engine
        async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
            await audit.record(
                tx,
                action="agent.run",
                outcome="denied",
                now=clock.now(),
                target_type="agent",
                target_id=agent.target_id,
                details=_run_refusal_details(
                    agent, entry.id, request.app.state.catalog, mode, error.code
                ),
            )
        raise


@dataclass(frozen=True)
class Asked:
    """A message whose agent, bases and model are decided, still in the request's transaction:
    `question` (stripped for the agents that use bases), the conversation it continues, if any,
    and its bases."""

    entry: ModelEntry
    question: str
    thread_id: UUID | None
    scope: KnowledgeBaseScope | None


async def _prepare(
    name: str,
    body: RunRequest,
    ctx: OrgContext,
    db: RequestDb,
    clock: Clock,
    request: Request,
    mode: RunMode,
) -> PreparedRun:
    """Decide the model (`_ask`), then create the conversation; a refusal is journaled and raised
    before anything is created, built or called (FR-17). Ends with the request's transaction
    committed and its connection released.

    Spec 004, the RAG agent (FR-46, FR-54): agent known -> question (`_rag_question`) -> bases
    (`_knowledge_base_scope`) -> rules -> `decide(…, confidential)` -> refusal journaled, OR the
    connection released, then the question embedded (503 journaled) -> the conversation and its
    bases created in a short transaction. Its next message (T049; FR-46, FR-47, FR-56): question
    -> the set of bases, if given, well formed (422) -> the conversation (404) -> its scope,
    recomputed (`_conversation_scope`: 409 if another set is named or no base is readable any
    more) -> its last turns -> rules -> `decide(…, conversation's model, confidential)` (409
    `conversation_model_not_confidential`, no other model) -> released -> embedded. Both modes
    share this order: every refusal comes before a stream's first event."""
    asked = await _ask(name, body, ctx, db, clock, request, mode)
    thread_id = asked.thread_id
    if asked.scope is None:
        if thread_id is None:
            thread_id = await conversations.create(db, name, asked.entry.id, clock.now())
        await db.release()
        return PreparedRun(asked.entry, thread_id, _config(ctx, thread_id))
    history: list[tuple[str, str]] = []
    if thread_id is not None:
        settings: Settings = request.app.state.settings
        history = await conversations.history(db, thread_id, settings.rag_history_turns)
    return await _start_rag(
        db,
        ctx,
        clock,
        request,
        mode,
        RunAgent(name),
        asked.entry,
        asked.question,
        asked.scope,
        thread_id=thread_id,
        conversation_bases=asked.scope.knowledge_base_ids,
        history=history,
    )


async def _ask(
    name: str,
    body: RunRequest,
    ctx: OrgContext,
    db: RequestDb,
    clock: Clock,
    request: Request,
    mode: RunMode,
) -> Asked:
    """The checks of a message to a built-in agent, in the order of `_prepare`."""
    spec = _agent_spec(request, name)
    agent = RunAgent(name)
    settings: Settings = request.app.state.settings
    question = body.message
    thread_id: UUID | None = None
    conversation_model_id: str | None = None
    if spec.uses_knowledge_bases:
        question = _rag_question(body.message)
    if spec.uses_knowledge_bases and body.thread_id is not None:
        if body.knowledge_base_ids is not None:
            _check_knowledge_base_ids(body.knowledge_base_ids, settings)
        thread_id, conversation_model_id = await conversations.find(
            db, body.thread_id, *agent.conversation_key
        )
        scope: KnowledgeBaseScope | None = await _conversation_scope(
            db,
            ctx,
            thread_id,
            body.knowledge_base_ids,
            model_id=conversation_model_id,
            catalog=request.app.state.catalog,
            clock=clock,
            agent=agent,
            mode=mode,
        )
    else:
        scope = await _knowledge_base_scope(
            db, ctx, spec, body.knowledge_base_ids, settings, clock.now()
        )
        if body.thread_id is not None:
            thread_id, conversation_model_id = await conversations.find(
                db, body.thread_id, *agent.conversation_key
            )
    entry = await _decided(
        db,
        clock,
        request,
        mode,
        agent,
        requested_model_id=body.model_id,
        conversation_model_id=conversation_model_id,
        confidential=scope is not None and scope.confidential,
    )
    return Asked(entry, question, thread_id, scope)


async def _decided(
    db: RequestDb,
    clock: Clock,
    request: Request,
    mode: RunMode,
    agent: RunAgent,
    *,
    requested_model_id: str | None,
    conversation_model_id: str | None,
    confidential: bool,
) -> ModelEntry:
    """The model of the run, by the active organization's rules; a refusal is journaled and
    raised."""
    catalog: Catalog = request.app.state.catalog
    spec = _agent_spec(request, agent.name)
    decision = model_gateway.decide(
        rules=await model_gateway.read_rules(db),
        catalog=catalog,
        settings=request.app.state.settings,
        required=spec.required_capabilities,
        requested_model_id=requested_model_id,
        conversation_model_id=conversation_model_id,
        agent_default_model_id=(
            None if agent.configured is None else agent.configured.default_model_id
        ),
        confidential=confidential,
        requires_known_price=spec.requires_known_price,
    )
    if isinstance(decision, ModelRefusal):
        status, message = REFUSALS[decision.code]
        error = ApiError(status, decision.code, message)
        await _refuse_run(db, error, decision.model_id, catalog, clock, agent, mode)
    return decision


async def _start_rag(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    mode: RunMode,
    agent: RunAgent,
    entry: ModelEntry,
    question: str,
    scope: KnowledgeBaseScope,
    *,
    thread_id: UUID | None,
    conversation_bases: Sequence[UUID],
    history: list[tuple[str, str]],
) -> PreparedRun:
    """The end of the preparation of a RAG run, its model decided: nothing is held while the
    question is embedded (up to `EMBEDDING_QUERY_TIMEOUT_SECONDS`), then a new conversation
    (`thread_id` None) is created on `conversation_bases` in a short transaction. The search reads
    the memberships again in the SQL."""
    await db.release()
    vector = await _embed_rag_question(request, ctx, clock, agent, mode, entry, question)
    if thread_id is None:
        engine: AsyncEngine = request.app.state.engine
        agent_name, configured_agent_id = agent.conversation_key
        async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
            thread_id = await conversations.create(
                tx,
                agent_name,
                entry.id,
                clock.now(),
                knowledge_base_ids=conversation_bases,
                configured_agent_id=configured_agent_id,
            )
    rag = RagRun(
        question,
        scope.knowledge_base_ids,
        vector,
        _embedder(request).model_id,
        history=history,
        partial_access=scope.partial_access,
        instructions="" if agent.configured is None else agent.configured.instructions,
    )
    return PreparedRun(entry, thread_id, _config(ctx, thread_id), rag)


async def _prepare_configured(
    body: ConfiguredRunRequest,
    ctx: OrgContext,
    agent_id: UUID,
    db: RequestDb,
    clock: Clock,
    request: Request,
) -> tuple[RunAgent, PreparedRun]:
    """A message to a configured agent (spec 009, plan « Flux d'un message », steps 3 to 8), like
    `_prepare` for `rag` except for its bases, never named by the request. A new conversation
    records ALL the bases plugged into the agent: an access obtained later then counts. A next
    message keeps, of those, the ones still plugged in (FR-17): a base added since is for new
    conversations only. Of either, only those the person who asks can read now are searched
    (FR-10); none, or too many for a new conversation -> 409, journaled, before the model is
    decided."""
    configuration = await configured_agents.run_configuration(db, ctx, agent_id)
    agent = RunAgent(configuration.kind, configuration)
    settings: Settings = request.app.state.settings
    bases = configuration.knowledge_base_ids
    history: list[tuple[str, str]] = []
    thread_id: UUID | None = None
    conversation_model_id: str | None = None
    if body.thread_id is not None:
        thread_id, conversation_model_id = await conversations.find(
            db, body.thread_id, *agent.conversation_key
        )
        recorded = await conversations.knowledge_bases_of(db, thread_id)
        bases = [base for base in recorded if base in bases]
        history = await conversations.history(db, thread_id, settings.rag_history_turns)
    readable = await knowledge_bases.readable_now(db, ctx, bases)
    refusal = _scope_refusal(readable, settings, new_conversation=thread_id is None)
    if refusal is not None:
        await _refuse_run(
            db,
            refusal,
            conversation_model_id or body.model_id,
            request.app.state.catalog,
            clock,
            agent,
            "stream",
        )
    scope = _readable_scope(readable, len(bases))
    entry = await _decided(
        db,
        clock,
        request,
        "stream",
        agent,
        requested_model_id=body.model_id,
        conversation_model_id=conversation_model_id,
        confidential=scope.confidential,
    )
    run = await _start_rag(
        db,
        ctx,
        clock,
        request,
        "stream",
        agent,
        entry,
        body.message,
        scope,
        thread_id=thread_id,
        conversation_bases=bases,
        history=history,
    )
    return agent, run


def _config(ctx: OrgContext, thread_id: UUID) -> dict[str, Any]:
    key = conversations.checkpoint_key(ctx.organization_id, ctx.principal.user_id, thread_id)
    return {"configurable": {"thread_id": key}}


# --- the Analyst (spec 012): its streams are in `api/analysis_runs.py` ---


async def _stream_plan(
    name: str, body: RunRequest, ctx: OrgContext, db: RequestDb, clock: Clock, request: Request
) -> EventSourceResponse:
    """The preparation of a plan, every refusal coming first, as for `rag`. The plan that waited in
    the conversation is abandoned by the message itself, whatever comes of it."""
    asked = await _ask(name, body, ctx, db, clock, request, "stream")
    assert asked.scope is not None  # `uses_knowledge_bases`
    thread_id, history = asked.thread_id, []
    if thread_id is None:
        thread_id = await conversations.create(
            db,
            name,
            asked.entry.id,
            clock.now(),
            knowledge_base_ids=asked.scope.knowledge_base_ids,
        )
    else:
        history = await analyses.history(db, thread_id, HISTORY_TURNS)
        catalog: Catalog = request.app.state.catalog
        await analyses.abandon_pending(db, thread_id, catalog=catalog, now=clock.now())
    run = await _analyst_run(db, ctx, request, asked.entry, thread_id, asked.scope)
    return analysis_runs.preparation(run, asked.question, history)


async def approved_run(
    db: RequestDb, ctx: OrgContext, clock: Clock, request: Request, plan: Analysis
) -> AnalystRun:
    """What the approval of `plan` starts (`routes/analyses.py`), its bases and its model checked
    now as for the next message of a RAG conversation: a refusal is journaled, then raised."""
    agent, catalog = RunAgent(analyses.AGENT_NAME), request.app.state.catalog
    scope = await _conversation_scope(
        db,
        ctx,
        plan.conversation_id,
        None,
        model_id=plan.model_id,
        catalog=catalog,
        clock=clock,
        agent=agent,
        mode="stream",
    )
    entry = await _decided(
        db,
        clock,
        request,
        "stream",
        agent,
        requested_model_id=None,
        conversation_model_id=plan.model_id,
        confidential=scope.confidential,
    )
    return await _analyst_run(db, ctx, request, entry, plan.conversation_id, scope)


async def _analyst_run(
    db: RequestDb,
    ctx: OrgContext,
    request: Request,
    entry: ModelEntry,
    thread_id: UUID,
    scope: KnowledgeBaseScope,
) -> AnalystRun:
    bases = scope.knowledge_base_ids
    return AnalystRun(
        state=request.app.state,
        ctx=ctx,
        entry=entry,
        conversation_id=thread_id,
        knowledge_base_ids=bases,
        partial_access=scope.partial_access,
        drive_may_be_missing=await search.mounted(db, ctx.principal.user_id, bases),
        still_permitted=partial(_still_permitted, request, ctx, bases, entry),
    )


async def _still_permitted(
    request: Request, ctx: OrgContext, knowledge_base_ids: Sequence[UUID], entry: ModelEntry
) -> bool:
    """Whether `entry` may still be given the bases of a run of the Analyst, asked before each call
    to it (FR-15, FR-18): the person's permission, the bases they can read, their levels and the
    rules, all read again. `AccessLost` when they can read none."""
    spec = _agent_spec(request, analyses.AGENT_NAME)
    async with organization_transaction(
        request.app.state.engine, ctx.principal, ctx.organization_id
    ) as tx:
        permissions = await permissions_now(tx, ctx.organization_id, ctx.principal.user_id)
        readable = await knowledge_bases.readable_now(tx, ctx, knowledge_base_ids)
        if "agents:use" not in permissions or not readable:
            raise AccessLost
        rules = await model_gateway.read_rules(tx)
    decision = model_gateway.decide(
        rules=rules,
        catalog=request.app.state.catalog,
        settings=request.app.state.settings,
        required=spec.required_capabilities,
        requested_model_id=None,
        conversation_model_id=entry.id,
        agent_default_model_id=None,
        confidential=knowledge_bases.confidential_scope(readable),
        requires_known_price=spec.requires_known_price,
    )
    return isinstance(decision, ModelEntry)


async def _with_drive(request: Request, ctx: OrgContext, rag: RagRun) -> RagRun:
    """Spec 006: the reader of the question, or why there is none, before the graph runs (no
    connection held: Google may be asked for an access token). The notice is then known before the
    steps (FR-43)."""
    scope = await drive_access.drive_scope(
        request.app.state.engine,
        ctx.principal,
        ctx.organization_id,
        rag.knowledge_base_ids,
        drive=getattr(request.app.state, "drive", None),
        permitted="drive:connect" in ctx.permissions,
    )
    return replace(rag, drive=scope)


async def _bases_for_model(
    request: Request, ctx: OrgContext, rag: RagRun, entry: ModelEntry
) -> list[UUID]:
    """The bases of the question that its model may still be given (spec 008, FR-9): when `entry`
    is not, or no longer, permitted for confidential bases, those that are confidential NOW are
    left out. Their levels and the rules may have changed while the model was writing."""
    async with organization_transaction(
        request.app.state.engine, ctx.principal, ctx.organization_id
    ) as tx:
        bases = await knowledge_bases.readable_now(tx, ctx, rag.knowledge_base_ids)
        rules = await model_gateway.read_rules(tx)
    decision = model_gateway.decide(
        rules=rules,
        catalog=request.app.state.catalog,
        settings=request.app.state.settings,
        required=frozenset(),
        requested_model_id=None,
        conversation_model_id=entry.id,
        agent_default_model_id=None,
        confidential=True,
        requires_known_price=False,  # only the confidentiality is asked again here
    )
    if isinstance(decision, ModelRefusal):
        bases = [base for base in bases if not knowledge_bases.confidential_scope([base])]
    return [base.knowledge_base_id for base in bases]


def _rag_context(request: Request, ctx: OrgContext, rag: RagRun, entry: ModelEntry) -> RagContext:
    """The run context of the RAG graph (plan « Contexte d'exécution »): the search and the
    citation check bound to the organization, the user and the bases of the conversation; each call
    is a short transaction of its own, closed before the model is called, and reads the memberships
    again in the SQL (P10). The graph gives the text only (spec 008, FR-8): None for the question
    as written, with its vector already computed; another text is embedded here, no connection
    held. A search that follows a call to the model reads again what may have changed meanwhile: the
    levels of the bases (`_bases_for_model`) and the Drive connection (`drive_access.scope_now`)."""
    settings: Settings = request.app.state.settings
    engine: AsyncEngine = request.app.state.engine
    user_id = ctx.principal.user_id

    scope = rag.drive or drive_access.DriveScope(has_mount=False, state="unavailable")

    async def find(query: str | None) -> list[search.Passage]:
        vector = rag.vector
        if query is not None:
            try:
                vector = await search.embed_question(
                    _embedder(request),
                    query,
                    timeout_seconds=settings.embedding_query_timeout_seconds,
                    organization_id=ctx.organization_id,
                    user_id=user_id,
                )
            except ApiError as error:
                raise QueryEmbeddingError from error
        kb_ids, drive = rag.knowledge_base_ids, scope
        if query is not None or rag.history or rag.retrieval:
            kb_ids = await _bases_for_model(request, ctx, rag, entry)
            if not kb_ids:
                return []
            drive = await drive_access.scope_now(engine, ctx.principal, ctx.organization_id, scope)
        # Spec 006: the intersection (pre-filter in the SQL, then the live check with the reader's
        # own token); a passage left out is replaced by the next one.
        retrieval = await drive_access.passages_in(
            engine,
            ctx.principal,
            ctx.organization_id,
            kb_ids,
            vector,
            rag.embedding_model_id,
            settings.rag_top_k,
            question=rag.question if query is None else query,
            scope=drive,
            settings=settings,
            clock=request.app.state.clock,
            reranker=request.app.state.reranker,
        )
        rag.retrieval.append(retrieval)
        return retrieval.passages

    async def citable(chunk_ids: Sequence[UUID]) -> set[UUID]:
        # A Drive passage stays citable only if its file was allowed during this very message.
        retrieval = rag.retrieval[-1] if rag.retrieval else None
        async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
            return await search.still_citable(
                tx,
                user_id,
                chunk_ids,
                drive=None if retrieval is None else retrieval.reader,
                allowed_files=() if retrieval is None else retrieval.allowed_files,
            )

    return RagContext(
        search=find,
        still_citable=citable,
        top_k=settings.rag_top_k,
        robust=settings.rag_robust_steps,
        record_call=rag.calls.append,
        instructions=rag.instructions,
    )


async def _record_run(
    ctx: OrgContext,
    request: Request,
    clock: Clock,
    agent: RunAgent,
    entry: ModelEntry,
    mode: RunMode,
    result: RunResult,
    category: ProviderErrorCategory | None = None,
    rag: RagRunUsage | None = None,
) -> None:
    """The usage log entry of a run (FR-29; spec 004, FR-67: with the usage of a RAG run), after
    it. A failure to write it is logged, and does not take the user's answer away (the model
    already answered)."""
    engine: AsyncEngine = request.app.state.engine
    try:
        await model_gateway.record_run(
            engine,
            ctx,
            agent=agent.target_id,
            entry=entry,
            mode=mode,
            result=result,
            category=category,
            now=clock.now(),
            rag=rag,
            agent_kind=agent.configured_kind,
        )
    except Exception:
        logger.exception(
            "usage_log_error agent=%s mode=%s organization_id=%s user_id=%s model_id=%s",
            agent.target_id,
            mode,
            ctx.organization_id,
            ctx.principal.user_id,
            entry.id,
        )


def _failure_result(category: ProviderErrorCategory | None) -> RunResult:
    return "agent_error" if category is None else "provider_error"


async def _fail_invoke(
    exc: Exception,
    ctx: OrgContext,
    request: Request,
    clock: Clock,
    agent: RunAgent,
    entry: ModelEntry,
    rag: RagRunUsage | None = None,
) -> ApiError:
    """A run of `invoke` failed: logged, journaled, and the error to raise. No other model is
    tried (FR-19): the failure is reported as it is."""
    category = _report_failure(ctx, agent, "invoke", entry, exc)
    await _record_run(
        ctx, request, clock, agent, entry, "invoke", _failure_result(category), category, rag
    )
    if category is not None:
        return ApiError(503, "model_unavailable", MODEL_UNAVAILABLE_MESSAGE)
    return ApiError(500, "agent_error", AGENT_ERROR_MESSAGE)


@asynccontextmanager
async def _graph_for_run(
    request: Request, ctx: OrgContext, name: str, entry: ModelEntry
) -> AsyncIterator[Any]:
    """The graph of (agent, model) for one run, its calls paid by the person who asks. With a
    `checkpointer` memory (`assistant`), a copy of it with the run's own checkpointer: a dedicated
    connection, set on the run's user and organization, closed when the block ends, whatever the
    end (`conversation_checkpointer`).
    Entered inside the error handling: a graph that cannot be built, or a database that refuses
    the connection, is an agent error like any other."""
    graph = _registry(request).get(name, entry, run_account(request.app.state, ctx))
    spec = _agent_spec(request, name)
    if spec.persistence != "checkpointer":
        yield graph
        return
    settings: Settings = request.app.state.settings
    async with conversation_checkpointer(
        settings, ctx.organization_id, ctx.principal.user_id
    ) as saver:
        yield graph.copy(update={"checkpointer": saver})


def _rag_scope(rag: RagRun) -> RagRunUsage:
    """What the usage log keeps of any RAG run, failed or interrupted included: its scope, and what
    it cost so far (spec 008, FR-12)."""
    return RagRunUsage(
        rag.knowledge_base_ids,
        partial_access=rag.partial_access is not None,
        model_calls=len(rag.calls),
        input_tokens=_total(call.input_tokens for call in rag.calls),
        output_tokens=_total(call.output_tokens for call in rag.calls),
        second_search=len(rag.retrieval) > 1,
    )


def _total(tokens: Iterable[int | None]) -> int | None:
    """None as soon as one call gives no count: an unknown total rather than a wrong one."""
    counts = list(tokens)
    known = [count for count in counts if count is not None]
    return sum(known) if len(known) == len(counts) else None


def _rag_usage(rag: RagRun, state: dict[str, Any]) -> RagRunUsage:
    """The usage of a completed RAG run (FR-67): its scope, the passages given to the model (their
    documents, and spec 007: how many by each ranking), the citations kept and removed, the
    outcome. Never a text nor a name."""
    passages = state.get("passages", [])
    return replace(
        _rag_scope(rag),
        passage_document_ids=[passage.document_id for passage in passages],
        origins=search.origin_counts(passages),
        citations_kept=len(state["citations"]),
        citations_removed=state["citations_removed"],
        outcome=state["outcome"],
        drive=(
            drive_access.usage_details(
                drive_access.total_usage(
                    [r.usage for r in rag.retrieval],
                    passages=sum(passage.drive_file_id is not None for passage in passages),
                )
            )
            if rag.retrieval
            else None
        ),
    )


def _rag_input(rag: RagRun) -> dict[str, Any]:
    return {"question": rag.question, "history": rag.history}


async def _append_exchange(
    ctx: OrgContext, request: Request, clock: Clock, run: PreparedRun, rag: RagRun, state: Any
) -> UUID:
    """The exchange of a finished RAG run, appended to the conversation's memory in a short
    transaction (references of the citations only, never a passage text); the answer's id."""
    engine: AsyncEngine = request.app.state.engine
    async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
        return await conversations.append_exchange(
            tx,
            run.thread_id,
            question=rag.question,
            answer=state["answer"],
            outcome=state["outcome"],
            citations=state["citations"],
            partial_access=rag.partial_access,
            now=clock.now(),
        )


async def _invoke_rag(
    agent: RunAgent,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    run: PreparedRun,
    rag: RagRun,
) -> RunResponse:
    """A RAG run (plan « Après le graphe »): the graph, built inside the error handling, runs with
    the past turns and a `RagContext` (no connection held while the model answers); then the
    exchange is appended to the conversation's memory, without any passage text, in a short
    transaction; then the usage log entry (FR-67). The answer is the verified one."""
    try:
        graph = _registry(request).get(agent.name, run.entry, run_account(request.app.state, ctx))
        state = await graph.ainvoke(
            _rag_input(rag), config=run.config, context=_rag_context(request, ctx, rag, run.entry)
        )
        message_id = await _append_exchange(ctx, request, clock, run, rag, state)
    except Exception as exc:
        raise await _fail_invoke(
            exc, ctx, request, clock, agent, run.entry, _rag_scope(rag)
        ) from None
    usage = _rag_usage(rag, state)
    await _record_run(ctx, request, clock, agent, run.entry, "invoke", "completed", rag=usage)
    return RunResponse(
        thread_id=run.thread_id,
        output=state["answer"],
        model=model_ref(run.entry),
        rag=RagResult(
            outcome=state["outcome"],
            citations=state["citations"],
            partial_access=rag.partial_access,
            message_id=message_id,
            drive_notice=None if rag.drive is None else rag.drive.notice,
            searched_question=state["query"],
        ),
    )


@router.post("/{name}/invoke", name="invoke_agent", response_model=RunResponse)
async def invoke(
    name: str,
    body: RunRequest,
    ctx: AgentsUse,
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
) -> RunResponse:
    if _agent_spec(request, name).requires_approval:
        raise agent_requires_approval()
    # Committed and connection released by `_prepare` before the model runs: no connection held,
    # no row (session, conversation) locked while it answers.
    run = await _prepare(name, body, ctx, db, clock, request, "invoke")
    if run.rag is not None:
        rag = await _with_drive(request, ctx, run.rag)
        return await _invoke_rag(RunAgent(name), ctx, clock, request, run, rag)
    try:
        # Built inside the error handling: a graph that cannot be built for the decided model is
        # an agent error, logged and journaled like any other (review m2).
        async with _graph_for_run(request, ctx, name, run.entry) as graph:
            result = await graph.ainvoke(
                {"messages": [{"role": "user", "content": body.message}]},
                config=run.config,
                durability="sync",
            )
        output = _text(result["messages"][-1])
    except Exception as exc:
        raise await _fail_invoke(exc, ctx, request, clock, RunAgent(name), run.entry) from None
    await _record_run(ctx, request, clock, RunAgent(name), run.entry, "invoke", "completed")
    return RunResponse(thread_id=run.thread_id, output=output, model=model_ref(run.entry))


@router.post("/{name}/stream", name="stream_agent")
async def stream(
    name: str,
    body: RunRequest,
    ctx: AgentsUse,
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
) -> EventSourceResponse:
    if _agent_spec(request, name).requires_approval:
        return await _stream_plan(name, body, ctx, db, clock, request)
    # Database work done here, before the response: the generator below never touches `db` (the
    # usage log is written by a transaction of its own, after the run).
    run = await _prepare(name, body, ctx, db, clock, request, "stream")
    agent = RunAgent(name)
    if run.rag is not None:
        return await _rag_response(agent, ctx, clock, request, run, run.rag)
    metadata = _metadata(run)

    async def events() -> AsyncIterator[dict[str, str]]:
        # Until the run ends, a cancellation (the client went away) or a closed generator leaves
        # "interrupted": the `finally` journals it, shielded from that cancellation.
        result: RunResult = "interrupted"
        category: ProviderErrorCategory | None = None
        try:
            yield sse("metadata", metadata)
            try:
                # Built inside the error handling (review m2): a graph that cannot be built, or a
                # checkpointer that cannot connect, is an `error` event `agent_error`, journaled
                # like any other failure of the run. The run's checkpointer connection is closed
                # when this block ends, also by a cancellation (the client went away).
                async with _graph_for_run(request, ctx, name, run.entry) as graph:
                    async for msg, meta in graph.astream(
                        {"messages": [{"role": "user", "content": body.message}]},
                        config=run.config,
                        stream_mode="messages",
                        durability="sync",
                    ):
                        # Only the top-level agent's tokens are shown; sub-agent tokens
                        # (nested namespaces) stay internal.
                        if meta.get("checkpoint_ns", "").count("|") > 0:
                            continue
                        if isinstance(msg, AIMessageChunk):
                            for chunk in msg.tool_call_chunks or []:
                                if chunk.get("name"):
                                    yield sse("tool", {"name": chunk["name"], "status": "start"})
                            if text := _text(msg):
                                yield sse("token", {"text": text})
                        elif isinstance(msg, AIMessage):
                            # A whole message: the model did not stream (« Comportement de
                            # l'agent »). LangGraph sends it only when no chunk of it was streamed:
                            # never twice.
                            for call in msg.tool_calls:
                                yield sse("tool", {"name": call["name"], "status": "start"})
                            if text := _text(msg):
                                yield sse("token", {"text": text})
                        elif isinstance(msg, ToolMessage):
                            yield sse("tool", {"name": msg.name, "status": "end"})
                result = "completed"
            except Exception as exc:
                category = _report_failure(ctx, agent, "stream", run.entry, exc)
                result = _failure_result(category)
                code = "agent_error" if category is None else "model_unavailable"
                message = AGENT_ERROR_MESSAGE if category is None else MODEL_UNAVAILABLE_MESSAGE
                yield sse("error", {"code": code, "message": message})
            yield sse("done", {})
        finally:
            with anyio.CancelScope(shield=True):
                await _record_run(ctx, request, clock, agent, run.entry, "stream", result, category)

    return EventSourceResponse(events())


@configured_router.post("/{agent_id}/stream", name="stream_configured_agent")
async def stream_configured(
    body: ConfiguredRunRequest,
    ctx: AgentRun,
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
) -> EventSourceResponse:
    """Spec 009: a message to a configured agent, with the events of the RAG agent. Every refusal is
    a JSON error before any of them, with nothing created and no model called."""
    agent, run = await _prepare_configured(body, ctx.org, ctx.agent_id, db, clock, request)
    assert run.rag is not None  # `_start_rag`: every kind works on knowledge bases
    return await _rag_response(agent, ctx.org, clock, request, run, run.rag)


def _metadata(run: PreparedRun) -> dict[str, Any]:
    return {"thread_id": str(run.thread_id), "model": model_ref(run.entry).model_dump()}


async def _rag_response(
    agent: RunAgent,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    run: PreparedRun,
    rag: RagRun,
) -> EventSourceResponse:
    rag = await _with_drive(request, ctx, rag)
    return EventSourceResponse(_rag_events(agent, ctx, clock, request, run, rag))


def _generation_text(message: Any, meta: dict[str, Any]) -> str:
    """The text of a fragment of the RAG graph's model: only from the node `generate` (spec 008:
    the nodes that write the text of a search call the model too, their fragments are dropped), ""
    for anything else."""
    if meta.get("langgraph_node") != "generate" or not isinstance(
        message, AIMessage | AIMessageChunk
    ):
        return ""
    return _text(message)


async def _rag_events(
    agent: RunAgent,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    run: PreparedRun,
    rag: RagRun,
) -> AsyncIterator[dict[str, str]]:
    """The events of a streamed RAG run (module docstring; plan « Événements SSE »). The graph,
    built inside the error handling, streams its steps (`custom`), the fragments of its model
    (`messages`, node `generate` only) and its state (`values`: the
    last one is the final state). Once it is over, the exchange is appended to the conversation's
    memory, then `final` gives the verified answer. Until then, a cancellation (the client went
    away) leaves "interrupted": the `finally` journals it, with the run's scope, shielded from that
    cancellation."""
    result: RunResult = "interrupted"
    category: ProviderErrorCategory | None = None
    usage: RagRunUsage | None = None
    try:
        yield sse("metadata", _metadata(run))
        if rag.partial_access is not None:
            yield sse("notice", {"code": "partial_access", **rag.partial_access.model_dump()})
        if rag.drive is not None and rag.drive.notice is not None:
            yield sse("notice", {"code": "drive_excluded", "reason": rag.drive.notice})
        try:
            graph = _registry(request).get(
                agent.name, run.entry, run_account(request.app.state, ctx)
            )
            state: dict[str, Any] = {}
            async for stream_mode, chunk in graph.astream(
                _rag_input(rag),
                config=run.config,
                context=_rag_context(request, ctx, rag, run.entry),
                stream_mode=["messages", "custom", "values"],
            ):
                if stream_mode == "values":
                    state = chunk
                elif stream_mode == "custom":
                    if chunk.get("event") == "step":
                        yield sse("step", chunk["data"])
                elif text := _generation_text(*chunk):
                    yield sse("token", {"text": text})
            message_id = await _append_exchange(ctx, request, clock, run, rag, state)
            usage = _rag_usage(rag, state)
            result = "completed"
            final = RagFinal(
                text=state["answer"],
                outcome=state["outcome"],
                citations=state["citations"],
                message_id=message_id,
                searched_question=state["query"],
            )
            yield sse("final", final.model_dump(mode="json"))
        except Exception as exc:
            category = _report_failure(ctx, agent, "stream", run.entry, exc)
            result = _failure_result(category)
            code = "agent_error" if category is None else "model_unavailable"
            message_text = AGENT_ERROR_MESSAGE if category is None else MODEL_UNAVAILABLE_MESSAGE
            yield sse("error", {"code": code, "message": message_text})
        yield sse("done", {})
    finally:
        with anyio.CancelScope(shield=True):
            await _record_run(
                ctx,
                request,
                clock,
                agent,
                run.entry,
                "stream",
                result,
                category,
                _rag_scope(rag) if usage is None else usage,
            )
