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

GET  /agents                -> the agents (name, description)
GET  /agents/{name}/models  -> the models usable for this agent in the active organization
                               (allowed, available, with the agent's required capabilities)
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
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID

import anyio
from fastapi import APIRouter, Request
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, ToolMessage
from sqlalchemy.ext.asyncio import AsyncEngine
from sse_starlette.sse import EventSourceResponse

from app.agents.registry import AgentRegistry, AgentSpec
from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.api.routes.models import catalog_model
from app.core.authz import OrgContext, require
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import Catalog, ModelEntry, ProviderErrorCategory, classify_provider_error
from app.db.context import RequestDb, RequestDbDep
from app.schemas.agents import AgentInfo, RunRequest, RunResponse
from app.schemas.audit import AuditDetailValue
from app.schemas.models import ModelRef, UsableModels
from app.services import conversations, model_gateway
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
    # Spec 004 (FR-54, FR-56, plan P14): a scope holding a confidential knowledge base. Unreachable
    # until the RAG agent computes the scope (T046): the agents of spec 003 run without any base.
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
    _: AgentsUse,
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    request: Request,
) -> UsableModels:
    """FR-16, FR-23: the usable models of the ACTIVE organization, in catalog order; the
    organization's default when it is one of them, else null (FR-20, FR-25)."""
    spec = _agent_spec(request, name)
    rules = await model_gateway.read_rules(db)
    # No knowledge base in the agents of spec 003: a standard scope (spec 004 adds the RAG scope).
    entries = model_gateway.usable_models(
        rules, catalog, settings, spec.required_capabilities, confidential=False
    )
    usable_ids = {entry.id for entry in entries}
    return UsableModels(
        models=[catalog_model(entry, settings) for entry in entries],
        default_model_id=rules.default_model_id if rules.default_model_id in usable_ids else None,
    )


@dataclass(frozen=True)
class PreparedRun:
    """A run whose model is decided and whose conversation exists (committed with the request)."""

    entry: ModelEntry
    thread_id: UUID
    config: dict[str, Any]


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


async def _prepare(
    name: str, body: RunRequest, db: RequestDb, clock: Clock, request: Request, mode: RunMode
) -> PreparedRun:
    """Decide the model, then create the conversation; a refusal is journaled and raised before
    anything is created, built or called (FR-17)."""
    spec = _agent_spec(request, name)
    settings: Settings = request.app.state.settings
    catalog: Catalog = request.app.state.catalog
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
        confidential=False,  # no knowledge base yet: the scope of the RAG agent comes with T046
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
    if body.thread_id is None:
        thread_id = await conversations.create(db, name, decision.id, clock.now())
    if db.organization_id is None or db.user_id is None:  # set by `require`
        raise RuntimeError("agent runs need the active organization and the current user")
    key = conversations.checkpoint_key(db.organization_id, db.user_id, thread_id)
    return PreparedRun(decision, thread_id, {"configurable": {"thread_id": key}})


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
    run = await _prepare(name, body, db, clock, request, "invoke")
    # Committed and connection released before the model runs: no connection held, no row (session,
    # conversation) locked while it answers.
    await db.release()
    try:
        # Built inside the error handling: a graph that cannot be built for the decided model is
        # an agent error, logged and journaled like any other (review m2).
        agent = _registry(request).get(name, run.entry)
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": body.message}]}, config=run.config
        )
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
    return RunResponse(
        thread_id=run.thread_id,
        output=_text(result["messages"][-1]),
        model=model_ref(run.entry),
    )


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
    run = await _prepare(name, body, db, clock, request, "stream")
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
