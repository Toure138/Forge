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
database connection is held, and no row locked, while the model runs. The agents' checkpointer
sees `{organization_id}/{user_id}/{conversation_id}`.

Spec 004, the RAG agent (`AgentSpec.uses_knowledge_bases`; FR-46, FR-51, FR-54): its requests
name their knowledge bases (`knowledge_base_ids`: 1 to `RAG_MAX_KNOWLEDGE_BASES` distinct ones, each
readable by the user, else the answer of the first one that is not), any other agent refuses them
(422 `knowledge_bases_not_supported`). The scope is confidential when one of its bases is: the
decision then only accepts the models permitted for confidential bases. Its question has the bound
of the direct search (422 of validation). Start: agent known -> question -> bases -> their levels
-> rules -> decide -> refusal journaled, OR connection released, question embedded by the injected
embedder (503 `embedding_model_unavailable`, journaled `agent.run` too) -> conversation and its
bases created (short transaction) -> graph built and run inside the error handling, with a
`RagContext` bound to the organization, the user, the bases and the vector. Until T049 and T050,
a next message and a stream of the RAG agent are refused (501 `not_implemented`) before any
conversation is created and any model is called.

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

An exception while the agent's graph is built or runs (constitution VIII, review m2) is logged on
`forge.agents` with the agent, the organization, the user and the model, never the user's
message; the client only gets a generic message, never the exception's text. A provider failure
(`classify_provider_error`, FR-26) is « model temporarily unavailable »: 503 `model_unavailable`
for `invoke`, an `error` event with `code: "model_unavailable"` for `stream`, logged without the
exception's text. Any other exception is an agent error: 500 `agent_error`, or
`code: "agent_error"`.
"""

import json
import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

import anyio
from fastapi import APIRouter, Query, Request
from fastapi.exceptions import RequestValidationError
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, ToolMessage
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine
from sse_starlette.sse import EventSourceResponse

from app.agents.rag.context import RagContext
from app.agents.registry import AgentRegistry, AgentSpec
from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.api.routes.models import catalog_model
from app.core.authz import OrgContext, require
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import Catalog, ModelEntry, ProviderErrorCategory, classify_provider_error
from app.db.context import RequestDb, RequestDbDep, organization_transaction
from app.ingestion.embedder import Embedder
from app.schemas.agents import AgentInfo, RunRequest, RunResponse
from app.schemas.audit import AuditDetailValue
from app.schemas.models import ModelRef, UsableModels
from app.schemas.search import MAX_SEARCH_KNOWLEDGE_BASES, SearchQuery
from app.services import audit, conversations, knowledge_bases, model_gateway, search
from app.services.model_gateway import ModelRefusal, RefusalCode, RunMode, RunResult

router = APIRouter(prefix="/agents", tags=["agents"])
logger = logging.getLogger("forge.agents")

AGENT_ERROR_MESSAGE = "The agent encountered an error."
MODEL_UNAVAILABLE_MESSAGE = (
    "The model is temporarily unavailable. Try again later or start a conversation with another "
    "model."
)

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
    # agent; `conversation_model_not_confidential` comes with its next message, T049).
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
}


def _registry(request: Request) -> AgentRegistry:
    registry: AgentRegistry = request.app.state.registry
    return registry


def agent_not_found() -> ApiError:
    return ApiError(404, "agent_not_found", "Agent not found.")


def _agent_spec(request: Request, name: str) -> AgentSpec:
    spec = _registry(request).spec(name)
    if spec is None:
        raise agent_not_found()
    return spec


def _text(message: BaseMessage) -> str:
    return str(message.text)


def model_ref(entry: ModelEntry) -> ModelRef:
    """The model of a conversation, as shown to its user (FR-21)."""
    return ModelRef(id=entry.id, display_name=entry.display_name, provider=entry.provider)


AgentsUse = Annotated[OrgContext, require("agents:use")]


def max_knowledge_bases(settings: Settings) -> int:
    """The most bases of one request (FR-46, R9): `RAG_MAX_KNOWLEDGE_BASES`, never above the bound
    of the contract (`MAX_SEARCH_KNOWLEDGE_BASES`, the platform default)."""
    return min(settings.rag_max_knowledge_bases, MAX_SEARCH_KNOWLEDGE_BASES)


def knowledge_bases_required(settings: Settings) -> ApiError:
    return ApiError(
        422,
        "knowledge_bases_required",
        f"This agent needs 1 to {max_knowledge_bases(settings)} distinct knowledge bases.",
    )


def knowledge_bases_not_supported() -> ApiError:
    return ApiError(
        422, "knowledge_bases_not_supported", "This agent does not use knowledge bases."
    )


@dataclass(frozen=True)
class KnowledgeBaseScope:
    """The bases of a RAG request, all readable by the user, and whether one is confidential."""

    knowledge_base_ids: list[UUID]
    confidential: bool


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
    None: a standard scope. The RAG agent requires 1 to `max_knowledge_bases` distinct bases (422
    `knowledge_bases_required`, before any base is read), each readable by the user
    (`require_readable`: the first one that is not refuses the whole request with its own answer,
    404 as a base that does not exist or 403 `not_a_knowledge_base_member`); the scope is
    confidential when one of them is (their levels only, never any content)."""
    if not spec.uses_knowledge_bases:
        if knowledge_base_ids is not None:
            raise knowledge_bases_not_supported()
        return None
    if (
        knowledge_base_ids is None
        or not 1 <= len(knowledge_base_ids) <= max_knowledge_bases(settings)
        or len(set(knowledge_base_ids)) != len(knowledge_base_ids)
    ):
        raise knowledge_bases_required(settings)
    bases = await knowledge_bases.require_readable(db, ctx, knowledge_base_ids, now=now)
    return KnowledgeBaseScope(list(knowledge_base_ids), knowledge_bases.confidential_scope(bases))


def _report_failure(
    ctx: OrgContext, name: str, mode: RunMode, entry: ModelEntry, exc: Exception
) -> ProviderErrorCategory | None:
    """Log the failure being handled on `forge.agents`, with who, where and which model; never
    the user's message (constitution VIII). Returns the provider error category, None for an
    agent error.

    A provider failure (FR-26, R11) is logged at ERROR WITHOUT the exception (no `exc_info`): its
    text may hold a provider detail or a key; only its category and class name are logged. Any
    other exception is an agent error, logged with its traceback (server side only)."""
    fields = {
        "agent": name,
        "mode": mode,
        "organization_id": str(ctx.organization_id),
        "user_id": str(ctx.principal.user_id),
        "model_id": entry.id,
        "provider": entry.provider,
    }
    category = classify_provider_error(exc)
    if category is None:
        logger.exception(
            "agent_error %s",
            " ".join(f"{key}={value}" for key, value in fields.items()),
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
    confidential = scope is not None and scope.confidential
    rules = await model_gateway.read_rules(db)
    required = spec.required_capabilities
    entries = model_gateway.usable_models(
        rules, catalog, settings, required, confidential=confidential
    )
    left_out = (
        model_gateway.not_permitted_for_confidential(rules, catalog, settings, required)
        if confidential
        else []
    )
    usable_ids = {entry.id for entry in entries}
    return UsableModels(
        models=[catalog_model(entry, settings) for entry in entries],
        default_model_id=rules.default_model_id if rules.default_model_id in usable_ids else None,
        confidential_scope=confidential,
        not_permitted_for_confidential=[catalog_model(entry, settings) for entry in left_out],
    )


@dataclass(frozen=True)
class RagRun:
    """What a RAG run needs besides its model (spec 004): the question (stripped), the bases of
    the conversation, the vector of the question and the embedding model that made it."""

    question: str
    knowledge_base_ids: list[UUID]
    vector: list[float]
    embedding_model_id: str


@dataclass(frozen=True)
class PreparedRun:
    """A run whose model is decided and whose conversation exists (committed, the request's
    connection released: nothing is held while the model runs)."""

    entry: ModelEntry
    thread_id: UUID
    config: dict[str, Any]
    rag: RagRun | None = None


def _refusal_details(
    refusal: ModelRefusal, catalog: Catalog, mode: RunMode
) -> dict[str, AuditDetailValue]:
    """Flat details of a refused run: ids from the catalog or closed lists, and at most the
    requested `model_id`, bounded by the `ModelId` pattern. Never any content (FR-29)."""
    entry = catalog.get(refusal.model_id) if refusal.model_id is not None else None
    return {
        "model_id": refusal.model_id,
        "provider": entry.provider if entry is not None else None,
        "mode": mode,
        "result": "refused",
        "reason": refusal.code,
    }


def not_implemented(message: str) -> ApiError:
    """A path of the RAG agent that is not there yet (T049: next message; T050: stream), refused
    before any conversation is created and any model is called (plan, « Note après T047 »)."""
    return ApiError(501, "not_implemented", message)


RAG_FOLLOW_UP_NOT_IMPLEMENTED = (
    "Continuing a conversation with this agent is not available yet. Start a new conversation."
)
RAG_STREAM_NOT_IMPLEMENTED = "Streaming is not available yet for this agent."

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
    name: str,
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
                target_id=name,
                details={
                    "model_id": entry.id,
                    "provider": entry.provider,
                    "mode": mode,
                    "result": "refused",
                    "reason": error.code,
                },
            )
        raise


async def _prepare(
    name: str,
    body: RunRequest,
    ctx: OrgContext,
    db: RequestDb,
    clock: Clock,
    request: Request,
    mode: RunMode,
) -> PreparedRun:
    """Decide the model, then create the conversation; a refusal is journaled and raised before
    anything is created, built or called (FR-17). Ends with the request's transaction committed
    and its connection released.

    Spec 004, the RAG agent (FR-46, FR-54): agent known -> question (`_rag_question`) -> bases
    (`_knowledge_base_scope`) -> rules -> `decide(…, confidential)` -> refusal journaled, OR the
    connection released, then the question embedded (503 journaled) -> the conversation and its
    bases created in a short transaction. Until T049 and T050, a next message or a stream is
    refused (501) before anything is created."""
    spec = _agent_spec(request, name)
    settings: Settings = request.app.state.settings
    catalog: Catalog = request.app.state.catalog
    question = body.message
    if spec.uses_knowledge_bases:
        if body.thread_id is not None:
            raise not_implemented(RAG_FOLLOW_UP_NOT_IMPLEMENTED)
        question = _rag_question(body.message)
    scope = await _knowledge_base_scope(
        db, ctx, spec, body.knowledge_base_ids, settings, clock.now()
    )
    rules = await model_gateway.read_rules(db)
    conversation_model_id: str | None = None
    if body.thread_id is not None:
        thread_id, conversation_model_id = await conversations.find(db, body.thread_id, name)
    decision = model_gateway.decide(
        rules=rules,
        catalog=catalog,
        settings=settings,
        required=spec.required_capabilities,
        requested_model_id=body.model_id,
        conversation_model_id=conversation_model_id,
        confidential=scope is not None and scope.confidential,
    )
    if isinstance(decision, ModelRefusal):
        status, message = REFUSALS[decision.code]
        await db.record_denial(
            ApiError(status, decision.code, message),
            action="agent.run",
            now=clock.now(),
            target_type="agent",
            target_id=name,
            details=_refusal_details(decision, catalog, mode),
        )
    if scope is None:
        if body.thread_id is None:
            thread_id = await conversations.create(db, name, decision.id, clock.now())
        await db.release()
        return PreparedRun(decision, thread_id, _config(ctx, thread_id))
    # The RAG agent: nothing is held while the question is embedded (up to
    # `EMBEDDING_QUERY_TIMEOUT_SECONDS`); its search reads the memberships again in the SQL.
    await db.release()
    vector = await _embed_rag_question(request, ctx, clock, name, mode, decision, question)
    if mode == "stream":
        raise not_implemented(RAG_STREAM_NOT_IMPLEMENTED)
    engine: AsyncEngine = request.app.state.engine
    async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
        thread_id = await conversations.create(
            tx, name, decision.id, clock.now(), knowledge_base_ids=scope.knowledge_base_ids
        )
    rag = RagRun(question, scope.knowledge_base_ids, vector, _embedder(request).model_id)
    return PreparedRun(decision, thread_id, _config(ctx, thread_id), rag)


def _config(ctx: OrgContext, thread_id: UUID) -> dict[str, Any]:
    key = conversations.checkpoint_key(ctx.organization_id, ctx.principal.user_id, thread_id)
    return {"configurable": {"thread_id": key}}


def _rag_context(request: Request, ctx: OrgContext, rag: RagRun) -> RagContext:
    """The run context of the RAG graph (plan « Contexte d'exécution »): the search and the
    citation check bound to the organization, the user, the bases of the conversation and the
    vector of the question; each call is a short transaction of its own, closed before the model
    is called, and reads the memberships again in the SQL (P10)."""
    settings: Settings = request.app.state.settings
    engine: AsyncEngine = request.app.state.engine
    user_id = ctx.principal.user_id

    async def find() -> list[search.Passage]:
        async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
            return await search.search(
                tx,
                user_id,
                rag.knowledge_base_ids,
                rag.vector,
                rag.embedding_model_id,
                settings.rag_top_k,
            )

    async def citable(chunk_ids: Sequence[UUID]) -> set[UUID]:
        async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
            return await search.still_citable(tx, user_id, chunk_ids)

    return RagContext(search=find, still_citable=citable, top_k=settings.rag_top_k)


async def _record_run(
    ctx: OrgContext,
    request: Request,
    clock: Clock,
    name: str,
    entry: ModelEntry,
    mode: RunMode,
    result: RunResult,
    category: ProviderErrorCategory | None = None,
) -> None:
    """The usage log entry of a run (FR-29), after it. A failure to write it is logged, and does
    not take the user's answer away (the model already answered)."""
    engine: AsyncEngine = request.app.state.engine
    try:
        await model_gateway.record_run(
            engine,
            ctx,
            agent=name,
            entry=entry,
            mode=mode,
            result=result,
            category=category,
            now=clock.now(),
        )
    except Exception:
        logger.exception(
            "usage_log_error agent=%s mode=%s organization_id=%s user_id=%s model_id=%s",
            name,
            mode,
            ctx.organization_id,
            ctx.principal.user_id,
            entry.id,
        )


def _failure_result(category: ProviderErrorCategory | None) -> RunResult:
    return "agent_error" if category is None else "provider_error"


@router.post("/{name}/invoke", name="invoke_agent", response_model=RunResponse)
async def invoke(
    name: str,
    body: RunRequest,
    ctx: AgentsUse,
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
) -> RunResponse:
    # Committed and connection released by `_prepare` before the model runs: no connection held,
    # no row (session, conversation) locked while it answers.
    run = await _prepare(name, body, ctx, db, clock, request, "invoke")
    try:
        # Built inside the error handling: a graph that cannot be built for the decided model is
        # an agent error, logged and journaled like any other (review m2).
        agent = _registry(request).get(name, run.entry)
        if run.rag is not None:
            # A new RAG conversation: no history yet; the answer is the verified one (T048 writes
            # the conversation's messages and returns `rag`).
            state = await agent.ainvoke(
                {"question": run.rag.question, "history": []},
                config=run.config,
                context=_rag_context(request, ctx, run.rag),
            )
            output = str(state["answer"])
        else:
            result = await agent.ainvoke(
                {"messages": [{"role": "user", "content": body.message}]}, config=run.config
            )
            output = _text(result["messages"][-1])
    except Exception as exc:
        # No other model is tried (FR-19): the failure is reported as it is.
        category = _report_failure(ctx, name, "invoke", run.entry, exc)
        await _record_run(
            ctx, request, clock, name, run.entry, "invoke", _failure_result(category), category
        )
        if category is not None:
            raise ApiError(503, "model_unavailable", MODEL_UNAVAILABLE_MESSAGE) from None
        raise ApiError(500, "agent_error", AGENT_ERROR_MESSAGE) from None
    await _record_run(ctx, request, clock, name, run.entry, "invoke", "completed")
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
    # Database work done here, before the response: the generator below never touches `db` (the
    # usage log is written by a transaction of its own, after the run).
    run = await _prepare(name, body, ctx, db, clock, request, "stream")
    registry = _registry(request)
    metadata = {"thread_id": str(run.thread_id), "model": model_ref(run.entry).model_dump()}

    async def events() -> AsyncIterator[dict[str, str]]:
        # Until the run ends, a cancellation (the client went away) or a closed generator leaves
        # "interrupted": the `finally` journals it, shielded from that cancellation.
        result: RunResult = "interrupted"
        category: ProviderErrorCategory | None = None
        try:
            yield _sse("metadata", metadata)
            try:
                # Built inside the error handling (review m2): a graph that cannot be built is an
                # `error` event `agent_error`, journaled like any other failure of the run.
                agent = registry.get(name, run.entry)
                async for msg, meta in agent.astream(
                    {"messages": [{"role": "user", "content": body.message}]},
                    config=run.config,
                    stream_mode="messages",
                ):
                    # Only the top-level agent's tokens are shown; sub-agent tokens
                    # (nested namespaces) stay internal.
                    if meta.get("checkpoint_ns", "").count("|") > 0:
                        continue
                    if isinstance(msg, AIMessageChunk):
                        for chunk in msg.tool_call_chunks or []:
                            if chunk.get("name"):
                                yield _sse("tool", {"name": chunk["name"], "status": "start"})
                        if text := _text(msg):
                            yield _sse("token", {"text": text})
                    elif isinstance(msg, AIMessage):
                        # A whole message: the model did not stream (« Comportement de
                        # l'agent »). LangGraph sends it only when no chunk of it was streamed:
                        # never twice.
                        for call in msg.tool_calls:
                            yield _sse("tool", {"name": call["name"], "status": "start"})
                        if text := _text(msg):
                            yield _sse("token", {"text": text})
                    elif isinstance(msg, ToolMessage):
                        yield _sse("tool", {"name": msg.name, "status": "end"})
                result = "completed"
            except Exception as exc:
                category = _report_failure(ctx, name, "stream", run.entry, exc)
                result = _failure_result(category)
                code = "agent_error" if category is None else "model_unavailable"
                message = AGENT_ERROR_MESSAGE if category is None else MODEL_UNAVAILABLE_MESSAGE
                yield _sse("error", {"code": code, "message": message})
            yield _sse("done", {})
        finally:
            with anyio.CancelScope(shield=True):
                await _record_run(ctx, request, clock, name, run.entry, "stream", result, category)

    return EventSourceResponse(events())


def _sse(event: str, data: dict[str, Any]) -> dict[str, str]:
    return {"event": event, "data": json.dumps(data)}
