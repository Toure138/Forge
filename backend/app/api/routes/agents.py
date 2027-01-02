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
    event: tool      data: {"name": ..., "status": "start"|"end"|"skipped"}   (skipped: the tool
                           answered with an error, which is not told, and the answer goes on)
    event: notice    data: {"code": "spending_limit_reached", "spending": …}: stopped between two
                           calls, what is shown stays; {"code": "answer_truncated"}: its maximum
                           length stopped the answer (spec 013; `RunResponse.incomplete`)
    event: error     data: {"code": "model_unavailable"|"agent_error", "message": generic}
    event: done      data: {}
  for the RAG agent (spec 004, FR-50; plan « Événements SSE »), in this order:
    event: metadata  (as above, and "answer_id": the `message_id` of `final`, spec 025)
    event: notice    data: {"code": "partial_access", "readable": N, "total": M}   (FR-47, if any)
    event: step      data: {"name": "retrieval", "status": "start"}, then
                           {"name": "retrieval", "status": "end", "passages": k, "documents": d}
    event: step      data: {"name": "generation"}     (only when passages were found)
    event: token     data: {"text": ...}              (the model's raw text, node `generate` only)
    event: step      data: {"name": "verification"}
    event: step      data: {"name": ..., "status": "skipped"}: the step at work, one that the
                           answer does without, came to nothing; never why (spec 026, FR-10)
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
approval in `routes/analyses.py`. `invoke` is a 422 `agent_requires_approval`. The same for the
Missions (spec 033): `api/mission_runs.py`, `routes/missions.py`.

Spec 018, the graph of the workflows (`AgentSpec.listed`): here, only its usable models can be asked
for. It is not in the list, and `invoke` and `stream` answer as for an unknown agent.

Spec 013, the spending limits: once every right is checked, the first necessary call is paid in the
transaction that creates the conversation (`_open_account`): 409 `spending_limit_reached`, with
`spending`, and nothing is created. The other calls pay for themselves on the way
(`MeteredModel`): `rag` skips the optional steps it cannot pay, `assistant` stops between two calls.
"""

import logging
from collections.abc import AsyncGenerator, AsyncIterator, Iterable, Iterator, Sequence
from contextlib import aclosing, asynccontextmanager, contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
from typing import Annotated, Any, Literal, NoReturn
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request
from fastapi.exceptions import RequestValidationError
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    ToolMessage,
)
from langchain_core.outputs import LLMResult
from langgraph.types import Command
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncEngine
from sse_starlette.sse import EventSourceResponse

from app.agents.analyst.prompts import HISTORY_TURNS, first_call_bytes
from app.agents.assistant.external import ExternalTools, ExternalUsage, reserved_external_bytes
from app.agents.assistant.graph import INSTRUCTIONS_BYTES
from app.agents.assistant.graph import NAME as ASSISTANT_NAME
from app.agents.blocks.write import AccessLost
from app.agents.checkpoints import conversation_checkpointer, kept_messages
from app.agents.mission.cost import first_call_bytes as first_mission_call_bytes
from app.agents.mission.crew import Crew
from app.agents.proposal import agent as proposal
from app.agents.rag.calculating import Failed, Made, QuestionCalculator
from app.agents.rag.context import ModelCall, QueryEmbeddingError, RagContext, RunClosed
from app.agents.rag.graph import NAME as RAG_NAME
from app.agents.rag.page import SharedPage, shared_page
from app.agents.rag.prompts import UNANSWERED_ANSWER, answer_bytes, within_room
from app.agents.registry import AgentRegistry, AgentSpec
from app.agents.workflow import graph as workflow
from app.agents.workflow.context import Held
from app.api import analysis_runs, mission_runs
from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.api.events import (
    AGENT_ERROR_MESSAGE,
    MODEL_UNAVAILABLE_MESSAGE,
    SPENDING_LIMIT_MESSAGE,
    RunStream,
    answer_originals,
    drive_scope,
    model_ref,
    paying,
    run_account,
    spending_refusal,
    sse,
)
from app.api.plan_runs import PlanRun
from app.api.usable_models import usable_models
from app.api.workflow_streams import NOTHING_HELD, Segment
from app.core.aio import whatever_happens
from app.core.authz import (
    AgentContext,
    KbContext,
    OrganizationPermission,
    OrganizationSuspended,
    OrgContext,
    agent_not_found,
    permissions_now,
    require,
    require_agent,
)
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import (
    Catalog,
    ModelEntry,
    ProviderErrorCategory,
    classify_provider_error,
    input_bytes,
    reserved_micros,
    stopped_by_maximum,
)
from app.core.security_log import without_texts
from app.db.context import RequestDb, RequestDbDep, organization_transaction
from app.db.tables import CONFIGURED_AGENT_NAME
from app.ingestion.embedder import Embedder
from app.schemas.agents import (
    AgentInfo,
    AttachmentsNotReady,
    AttachmentsPartlyRead,
    CalculationFailed,
    IncompleteReason,
    NamedBase,
    PartialAccess,
    RagFinal,
    RagResult,
    RunRequest,
    RunResponse,
)
from app.schemas.answer_blocks import AnswerBlock, GalleryBlock
from app.schemas.audit import AuditDetailValue
from app.schemas.calculations import KeptCalculation
from app.schemas.configured_agents import ConfiguredRunRequest
from app.schemas.copilot import CopilotAccess, CopilotAsk, CopilotFinal, CopilotScope
from app.schemas.missions import MissionOffer, MissionPlan, MissionView
from app.schemas.models import Strength, UsableModels
from app.schemas.regular_tasks import Schedule
from app.schemas.search import CitedSource, SearchQuery
from app.schemas.spending import SpendingLimit, SpendingRefusal
from app.schemas.tool_servers import (
    ConfirmationDecision,
    ConfirmationEvent,
    ToolServerAdmin,
    ToolServerMetadata,
)
from app.services import (
    agent_drafts,
    agent_guides,
    analyses,
    audit,
    configured_agents,
    conversation_reading,
    conversations,
    copilot_sites,
    drive_access,
    drive_files,
    galleries,
    knowledge_bases,
    methods,
    mission_services,
    missions,
    model_gateway,
    organizations,
    regular_tasks,
    search,
    shown_sources,
    spending,
    tool_confirmations,
    web_settings,
)
from app.services import forge as forge_bases
from app.services.analyses import Analysis
from app.services.answer_blocks import blocks_of, direct_blocks
from app.services.attached_tables import AnswerOriginals
from app.services.calculations import refs_of
from app.services.configured_agents import RunConfiguration
from app.services.conversations import NO_FILES, ConversationFiles
from app.services.document_access import PREPARATION, BasesNow, plugged_bases
from app.services.drive_access import CheckBudget, DriveScope, FileAccess, Retrieval
from app.services.missions import Mission
from app.services.model_gateway import (
    CalculationUsage,
    ModelRefusal,
    RagRunUsage,
    RefusalCode,
    RunMode,
    RunResult,
)
from app.services.personal_access import NOT_AUTHORIZED, SourceUnavailable, source_level_now
from app.services.spending import PrepaidAccount, RunAccount, SpendingRefused
from app.services.tool_servers import ToolServers, not_connected
from app.services.workflow_runs import Run as WorkflowRun

router = APIRouter(prefix="/agents", tags=["agents"])
# Spec 009: the routes that run a configured agent are here, next to the only calls of `decide`.
configured_router = APIRouter(prefix="/configured-agents", tags=["configured-agents"])
confirmation_router = APIRouter(prefix="/tool-confirmations", tags=["tool-confirmations"])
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


def agent_spec(request: Request, name: str) -> AgentSpec:
    spec = _registry(request).spec(name)
    if spec is None:
        raise agent_not_found()
    return spec


def _spoken_to(request: Request, name: str) -> AgentSpec:
    """The agent a message is sent to: one that is not listed (spec 018) is an unknown one."""
    spec = agent_spec(request, name)
    if not spec.listed:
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
    forge: bool = False  # asked in a discussion with « Forge » (spec 040)
    # Spec 049: the instructions of an assistant being made, tried on this message; no agent yet.
    tried: str = field(default="", repr=False)

    @property
    def target_id(self) -> str:
        """What the audit log and `forge.agents` call it: a configured agent by its id only."""
        return self.name if self.configured is None else str(self.configured.agent_id)

    @property
    def configured_kind(self) -> str | None:
        return None if self.configured is None else self.configured.kind

    @property
    def configured_version(self) -> int | Literal["trial"] | None:
        """What the usage log says of it (spec 015, FR-29)."""
        if self.configured is None:
            return None
        return "trial" if self.configured.version is None else self.configured.version

    @property
    def trial_of(self) -> UUID | None:
        """The agent whose draft this run tries (spec 015)."""
        if self.configured is None or self.configured.version is not None:
            return None
        return self.configured.agent_id

    @property
    def conversation_key(self) -> tuple[str, UUID | None]:
        """What its conversations carry (`conversations.find`): (agent name, configured agent)."""
        if self.forge:
            return conversations.FORGE, None
        if self.configured is None:
            return self.name, None
        # A trial does not name the agent: no one finds it as a conversation with it (spec 015).
        published = self.configured.version is not None
        return CONFIGURED_AGENT_NAME, self.configured.agent_id if published else None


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


def conversation_closed() -> ApiError:
    """Spec 017 (FR-5): the conversation can no longer go on; the history says why (spec 014)."""
    return ApiError(409, "conversation_closed", "This conversation is closed.")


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


def agent_needs_file() -> ApiError:
    """Spec 049 (FR-9): the agent has no base at all, and nothing was given to it yet."""
    return ApiError(409, "agent_needs_file", "This agent works on a file: attach one first.")


def spending_limit_reached(told: SpendingRefusal) -> ApiError:
    return ApiError(409, "spending_limit_reached", SPENDING_LIMIT_MESSAGE, spending=told)


@dataclass(frozen=True)
class KnowledgeBaseScope:
    """The bases of a RAG request that the user can read (those searched), whether one is
    confidential, or a file of the conversation is (spec 017, FR-19), how many bases the
    conversation has (more than the readable ones: partial access, FR-47), and its files."""

    knowledge_base_ids: list[UUID]
    confidential: bool
    total: int
    files: ConversationFiles = NO_FILES

    @property
    def partial_access(self) -> PartialAccess | None:
        readable = len(self.knowledge_base_ids)
        return PartialAccess(readable=readable, total=self.total) if readable < self.total else None


@dataclass(frozen=True)
class ForgeMessage:
    """What a message changes of its discussion with « Forge » (spec 040, `keep_scope`). `chosen`:
    the bases sent with it, all of them; None: those of the discussion. `used`: those of the
    shared agent that it goes to."""

    chosen: Sequence[UUID] | None
    confidential: bool
    used: Sequence[UUID] = ()

    async def keep(self, db: RequestDb, conversation_id: UUID) -> None:
        await conversations.keep_scope(
            db,
            conversation_id,
            active=self.chosen,
            used=self.used,
            confidential=self.confidential,
        )


async def forge_scope(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    conversation_id: UUID | None,
    knowledge_base_ids: list[UUID] | None,
) -> KnowledgeBaseScope:
    """The scope of a message to « Forge » (spec 040, FR-5, FR-6), whatever its mode: the bases sent
    with it (none is allowed, each must be readable), else those of its discussion that the person
    can read now. 404 `conversation_not_found` for any conversation that is not one of theirs with
    « Forge ». Confidential as soon as anything of the discussion is, or was: its earlier exchanges
    go to the model too."""
    settings: Settings = request.app.state.settings
    files, discussion = NO_FILES, None
    if conversation_id is not None:
        await conversations.find(
            db,
            conversation_id,
            conversations.FORGE,
            ctx=ctx,
            now=clock.now(),
            retention_days=settings.conversation_retention_days,
        )
        discussion = await conversations.discussion_of(db, conversation_id)
        files = await conversations.files_of(db, conversation_id)
    if knowledge_base_ids is not None:
        check_knowledge_base_ids(knowledge_base_ids, settings, with_file=True)
        total = len(knowledge_base_ids)
        readable = await knowledge_bases.require_readable(
            db, ctx, knowledge_base_ids, now=clock.now()
        )
    else:
        active = [] if discussion is None else discussion.active
        total = len(active)
        readable = await knowledge_bases.readable_now(db, ctx, active)
    scope = _readable_scope(readable, total, files)
    if not scope.confidential and conversation_id is not None and discussion is not None:
        held = await conversations.holds_confidential(db, ctx, conversation_id, discussion)
        scope = replace(scope, confidential=held)
    return scope


def too_many_agent_knowledge_bases() -> ApiError:
    """Only an agent made before the operator lowered `RAG_MAX_KNOWLEDGE_BASES`."""
    return ApiError(
        409,
        "too_many_agent_knowledge_bases",
        "This agent uses more knowledge bases than allowed. Contact its owner.",
    )


def agent_scope_refusal(
    readable: Sequence[KbContext],
    settings: Settings,
    *,
    new_conversation: bool,
    has_bases: bool,
    with_file: bool = False,
) -> ApiError | None:
    """Why a person who can read `readable`, of the bases of a configured agent, cannot ask it:
    none, or more than one request may search. As for `rag`, the limit is that of a NEW
    conversation. `with_file` (spec 017, FR-3): none is enough. An agent without any base
    (`has_bases` false; spec 049, FR-9) asks for a file: nothing is hidden from the person."""
    if not readable and not with_file:
        return no_readable_agent_knowledge_base() if has_bases else agent_needs_file()
    if new_conversation and len(readable) > knowledge_bases.max_per_request(settings):
        return too_many_agent_knowledge_bases()
    return None


def copilot_refusal(access: CopilotAccess, *, confidential_page: bool) -> ApiError | None:
    """What the organization does not allow of the browser copilot (spec 042, FR-20)."""
    if access == "off":
        return ApiError(403, "copilot_off", "The copilot is off in this organization.")
    if confidential_page and access != "confidential":
        return ApiError(
            403,
            "copilot_confidential_off",
            "Confidential pages are not allowed here.",
        )
    return None


def _readable_scope(
    readable: list[KbContext], total: int, files: ConversationFiles = NO_FILES
) -> KnowledgeBaseScope:
    return KnowledgeBaseScope(
        [base.knowledge_base_id for base in readable],
        knowledge_bases.confidential_scope(readable) or files.confidential,
        total=total,
        files=files,
    )


def check_knowledge_base_ids(
    knowledge_base_ids: list[UUID] | None, settings: Settings, *, with_file: bool = False
) -> None:
    """1 to `knowledge_bases.max_per_request` distinct bases (422 `knowledge_bases_required`),
    before any is read; none is enough `with_file` (spec 017, FR-3)."""
    if (
        knowledge_base_ids is None
        or not (0 if with_file else 1)
        <= len(knowledge_base_ids)
        <= knowledge_bases.max_per_request(settings)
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
    *,
    with_file: bool = False,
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
    if with_file and knowledge_base_ids is None:
        knowledge_base_ids = []
    check_knowledge_base_ids(knowledge_base_ids, settings, with_file=with_file)
    assert knowledge_base_ids is not None
    bases = await knowledge_bases.require_readable(db, ctx, knowledge_base_ids, now=now)
    return KnowledgeBaseScope(
        list(knowledge_base_ids),
        knowledge_bases.confidential_scope(bases),
        total=len(knowledge_base_ids),
    )


def report_failure(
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


# Spec 017 (FR-19, AC-6): given, a file starts the conversation: a base is no longer required.
AttachmentScope = Annotated[
    bool | None,
    Query(
        description=(
            "Given when a file starts the NEW conversation (`rag` or a configured agent), true if "
            "that file is confidential: no knowledge base is then required."
        )
    ),
]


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
    tool_server_id: UUID | None = None,
    confidential_attachment: AttachmentScope = None,
) -> UsableModels:
    """FR-16, FR-23: the usable models of the ACTIVE organization, in catalog order; the
    organization's default when it is one of them, else null (FR-20, FR-25).

    Spec 004 (FR-54, FR-70): agent known -> bases (`_knowledge_base_scope`: required for `rag`,
    refused otherwise, each readable) -> their levels -> rules -> the usable models of that scope;
    in a confidential scope, those left out by confidentiality alone are listed too."""
    spec = agent_spec(request, name)
    external_confidential = False
    if tool_server_id is not None:
        if name != "assistant":
            raise ApiError(
                422,
                "tool_servers_not_supported",
                "External tools are only available for the assistant.",
            )
        servers: ToolServers = request.app.state.tool_servers
        external_confidential = await servers.is_confidential(db, tool_server_id)
    scope = await _knowledge_base_scope(
        db,
        ctx,
        spec,
        knowledge_base_ids,
        settings,
        clock.now(),
        with_file=name == "rag" and confidential_attachment is not None,
    )
    rules = await model_gateway.read_rules(db)
    return usable_models(
        rules,
        catalog,
        settings,
        spec,
        confidential=external_confidential
        or (scope is not None and (scope.confidential or bool(confidential_attachment))),
        default_model_id=rules.default_model_id,
    )


AgentRun = Annotated[AgentContext, require_agent("agent:run")]
AgentManaged = Annotated[AgentContext, require_agent("agent:manage")]  # a trial (spec 015)


@configured_router.get(
    "/{agent_id}/models", name="list_configured_agent_models", response_model=UsableModels
)
async def list_configured_agent_models(
    ctx: AgentRun,
    db: RequestDbDep,
    request: Request,
    confidential_attachment: AttachmentScope = None,
) -> UsableModels:
    """Spec 009 (FR-13): the usable models for a NEW conversation of this person with this agent,
    in the scope of the bases they can read now, never the owner's. Preselected: the agent's
    default, else the organization's."""
    agent = await configured_agents.run_configuration(db, ctx.org, ctx.agent_id)
    return await _models_of_agent(db, ctx.org, request, agent, confidential_attachment)


@configured_router.get(
    "/{agent_id}/draft/models",
    name="list_configured_agent_draft_models",
    response_model=UsableModels,
)
async def list_configured_agent_draft_models(
    ctx: AgentManaged, db: RequestDbDep, request: Request
) -> UsableModels:
    """Spec 015 (FR-11): the same for a new trial, from the draft as it is saved."""
    agent = await configured_agents.trial_configuration(db, ctx.org, ctx.agent_id)
    return await _models_of_agent(db, ctx.org, request, agent, None)


async def _models_of_agent(
    db: RequestDb,
    ctx: OrgContext,
    request: Request,
    agent: RunConfiguration,
    confidential_attachment: bool | None,
) -> UsableModels:
    catalog: Catalog = request.app.state.catalog
    settings: Settings = request.app.state.settings
    readable = await knowledge_bases.readable_now(db, ctx, agent.knowledge_base_ids)
    refusal = agent_scope_refusal(
        readable,
        settings,
        new_conversation=True,
        has_bases=True,
        # Without a base, the person chooses the model, then attaches the file (spec 049).
        with_file=confidential_attachment is not None or not agent.knowledge_base_ids,
    )
    if refusal is not None:
        raise refusal
    rules = await model_gateway.read_rules(db)
    return usable_models(
        rules,
        catalog,
        settings,
        agent_spec(request, agent.kind),
        confidential=knowledge_bases.confidential_scope(readable) or bool(confidential_attachment),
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
    # Spec 006: the reader of the question, or why there is none, known before the graph runs.
    drive: DriveScope | None = None
    # What each search gave (spec 008: two at most), in order: the last one for the citations'
    # check, all of them for the usage log.
    retrieval: list[Retrieval] = field(default_factory=list)
    # The finished calls to the model, for the usage log (spec 008, FR-12).
    calls: list[ModelCall] = field(default_factory=list)
    # Spec 009: the untrusted instructions of the configured agent, for the prompt alone.
    instructions: str = ""
    # Spec 061: the configured agent to introduce when the question is about it.
    introduced: RunConfiguration | None = field(default=None, repr=False)
    # Spec 027: a table was asked for, for this question only: never kept nor shown.
    as_table: bool = False
    # Spec 017: the files of the conversation, as they were when the question came.
    files: ConversationFiles = NO_FILES
    # Spec 061: a sheet of the conversation or of its bases may be calculated on.
    calculates: bool = False
    # Spec 047: what was given of the files read at once, when it is not all of them.
    partly_read: list[AttachmentsPartlyRead] = field(default_factory=list)
    # Spec 025: the id of the answer, if it is saved; told before the graph runs.
    answer_id: UUID = field(default_factory=uuid4)
    # Spec 042: what a question of the browser copilot has besides; None: from Forge.
    copilot: "CopilotRun | None" = field(default=None, repr=False)
    # Spec 040: in a discussion with « Forge », what is kept of who answered.
    given_by: conversations.GivenBy | None = None


@dataclass(frozen=True)
class DirectRun:
    """A direct answer in a discussion with « Forge » (spec 040): the assistant gets the earlier
    exchanges, whatever their mode, as messages, and keeps nothing itself."""

    question: str
    history: list[tuple[str, str]] = field(repr=False)
    answer_id: UUID = field(default_factory=uuid4)

    def messages(self) -> list[BaseMessage]:
        past = [
            message
            for question, answer in self.history
            for message in (HumanMessage(question), AIMessage(answer or UNANSWERED_ANSWER))
        ]
        messages: list[BaseMessage] = [*past, HumanMessage(self.question)]
        for message in messages:  # LangGraph streams a message that it has not seen
            message.id = str(uuid4())
        return messages


@dataclass(frozen=True)
class CopilotRun:
    """A question from a browser (spec 042). `page`: the one it came with, for this run only;
    `confidential`: the page, or something of the conversation, is."""

    page: SharedPage | None = field(repr=False)
    kept: conversations.PageKept | None = field(repr=False)
    confidential: bool

    @property
    def confidential_page(self) -> bool:
        return self.kept is not None and self.kept.level == "confidential"


@dataclass(frozen=True)
class Decided:
    """The model of a run and, for a refusal of the account (spec 013, FR-11), whether the person
    may use one of the platform here: permitted for this agent and these bases. `automatic`: Forge
    chose it, and those of the other ranks may serve too (spec 038); `preparing`: the fast one, if
    it may word the searches of `rag`."""

    entry: ModelEntry
    free_model_available: bool
    automatic: bool = False
    preparing: ModelEntry | None = None


@dataclass(frozen=True)
class ToolSelection:
    had_server: bool
    server: ToolServerAdmin | None = field(repr=False)
    notice: Literal["removed", "not_allowed", "unreachable", "not_connected"] | None = None


@dataclass(frozen=True)
class PreparedRun:
    """A run whose model is decided, whose first necessary call is paid and whose conversation
    exists (committed, the request's connection released: nothing is held while the model runs).
    `account`, that of the person who asks, holds what was set aside: whoever receives the run
    closes it."""

    decided: Decided
    thread_id: UUID
    config: dict[str, Any]
    account: RunAccount
    rag: RagRun | None = None
    tool_selection: ToolSelection | None = field(default=None, repr=False)
    confirmation_usage: ExternalUsage | None = None
    # Spec 040, in a discussion with « Forge » only. `confidential`: its model must stay permitted
    # for what is confidential.
    direct: DirectRun | None = field(default=None, repr=False)
    confidential: bool = False

    @property
    def entry(self) -> ModelEntry:
        return self.decided.entry


def _run_refusal_details(
    agent: RunAgent, model_id: str | None, catalog: Catalog, mode: RunMode, error: ApiError
) -> dict[str, AuditDetailValue]:
    """Flat details of a refused run: ids from the catalog or closed lists, and at most the
    requested `model_id`, bounded by the `ModelId` pattern. Never any content (FR-29). For a
    spending limit, the one reached, without any amount (spec 013, FR-22)."""
    entry = catalog.get(model_id) if model_id is not None else None
    details: dict[str, AuditDetailValue] = {
        "model_id": model_id,
        "provider": entry.provider if entry is not None else None,
        "mode": mode,
        "result": "refused",
        "reason": error.code,
    }
    if error.spending is not None:
        details["spending_limit"] = error.spending.limit
    if agent.configured_kind is not None:
        details["agent_kind"] = agent.configured_kind
        details["agent_version"] = agent.configured_version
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
    with_page: bool = False,
) -> KnowledgeBaseScope:
    """The scope of a next message of a RAG conversation (FR-46, FR-47, FR-8), recomputed at
    each message: the conversation's bases (fixed: a request that names another set is refused,
    409 `conversation_knowledge_bases_fixed`) that the user can read NOW; none left -> 409
    `no_readable_knowledge_base`, unless a file is attached to it (spec 017, FR-3). Both refusals
    are journaled `agent.run` with the conversation's model, like the refusals of the decision,
    before any vector and any model."""
    stored = await conversations.knowledge_bases_of(db, conversation_id)
    if knowledge_base_ids is not None and set(knowledge_base_ids) != set(stored):
        await _refuse_run(
            db, conversation_knowledge_bases_fixed(), model_id, catalog, clock, agent, mode
        )
    readable = await knowledge_bases.readable_now(db, ctx, stored)
    files = await conversations.files_of(db, conversation_id)
    if not readable and not files.total and not with_page:  # a page is enough (spec 042)
        await _refuse_run(db, no_readable_knowledge_base(), model_id, catalog, clock, agent, mode)
    return _readable_scope(readable, len(stored), files)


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
        details=_run_refusal_details(agent, model_id, catalog, mode, error),
    )


@contextmanager
def _opening(ctx: OrgContext, agent: RunAgent, mode: RunMode, entry: ModelEntry) -> Iterator[None]:
    """The transaction that opens a run: when it fails, for example because the account cannot be
    used (FR-10), the run ends like any other failure of an agent, nothing created nor called."""
    try:
        yield
    except ApiError:
        raise
    except Exception as exc:
        report_failure(ctx, agent, mode, entry, exc)
        raise ApiError(500, "agent_error", AGENT_ERROR_MESSAGE) from None


async def _open_account(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    mode: RunMode,
    agent: RunAgent,
    decided: Decided,
    size: int,
    *,
    answer: bool,
) -> RunAccount:
    """The account of the run, its first necessary call (`size` bytes at most) already set aside:
    the last step of the transaction `db`, after every right was checked (FR-21). A limit reached
    undoes that transaction, is journaled, and says no amount (FR-11, FR-20). `answer`: the
    opening pays for the answer, not for what comes before it. A model of the platform asks for
    nothing."""
    state, entry = request.app.state, decided.entry
    if entry.pricing == "platform":
        return run_account(state, ctx)
    spec = agent_spec(request, agent.name)
    amount = reserved_micros(spec.capped(entry), size)
    caps = spending.Caps.from_settings(state.settings)
    try:
        opening = await spending.open_run(db, amount, caps=caps, now=clock.now(), answer=answer)
    except SpendingRefused as refused:
        told = spending_refusal(refused, free_model_available=decided.free_model_available)
        await _refuse_run(
            db, spending_limit_reached(told), entry.id, state.catalog, clock, agent, mode
        )
    return run_account(state, ctx, opening, parallel=spec.parallel_calls)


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
                    agent, entry.id, request.app.state.catalog, mode, error
                ),
            )
        raise


@dataclass(frozen=True)
class Asked:
    """A message whose agent, bases and model are decided, still in the request's transaction:
    `question` (stripped for the agents that use bases), the conversation it continues, if any,
    and its bases."""

    decided: Decided
    question: str
    thread_id: UUID | None
    scope: KnowledgeBaseScope | None
    tool_selection: ToolSelection | None = field(default=None, repr=False)
    forge: ForgeMessage | None = None  # of a discussion with « Forge » (spec 040)
    tried: str = field(default="", repr=False)  # `RunAgent.tried` (spec 049)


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
    share this order: every refusal comes before a stream's first event.

    Spec 013: the spending limits come last of all, with the conversation (`_open_account`)."""
    asked = await _ask(name, body, ctx, db, clock, request, mode)
    thread_id = asked.thread_id
    if asked.forge is not None and name == ASSISTANT_NAME:
        return await _start_direct(db, ctx, clock, request, asked, body.stopped_answer_ids or ())
    if asked.scope is None:
        agent, entry = RunAgent(name), asked.decided.entry
        with _opening(ctx, agent, mode, entry):
            size = INSTRUCTIONS_BYTES + input_bytes([HumanMessage(body.message)])
            selection = asked.tool_selection
            selected_server = selection.server if selection is not None else None
            if selected_server is not None and selection is not None and selection.notice is None:
                size += reserved_external_bytes(selected_server)
            if thread_id is None:
                thread_id = await conversations.create(
                    db,
                    name,
                    entry.id,
                    clock.now(),
                    tool_server_id=selected_server.id if selected_server is not None else None,
                    question=body.message,
                    automatic=asked.decided.automatic,
                )
            elif entry.pricing != "platform":  # read again whole, at each message
                account = run_account(request.app.state, ctx)
                async with _graph_for_run(request, ctx, name, entry, account) as graph:
                    size += input_bytes(await kept_messages(graph, _config(ctx, thread_id)))
            account = await _open_account(
                db, ctx, clock, request, mode, agent, asked.decided, size, answer=False
            )
            await conversations.touch(db, thread_id, clock.now())
            if selection is not None and selection.had_server:
                await tool_confirmations.supersede(db, thread_id, clock.now())
            await db.release()
        return PreparedRun(
            asked.decided, thread_id, _config(ctx, thread_id), account, tool_selection=selection
        )
    return await _start_rag(
        db,
        ctx,
        clock,
        request,
        mode,
        RunAgent(name, forge=body.forge, tried=asked.tried),
        asked.decided,
        asked.question,
        asked.scope,
        thread_id=thread_id,
        conversation_bases=asked.scope.knowledge_base_ids,
        stopped_answer_ids=body.stopped_answer_ids or (),
        as_table=body.as_table,
        forge=asked.forge,
    )


async def _start_direct(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    asked: Asked,
    stopped_answer_ids: Sequence[UUID],
) -> PreparedRun:
    """The end of the preparation of a direct answer in a discussion with « Forge », its model
    decided, like `_start_rag`: the earlier exchanges are checked again, Google being asked with no
    connection held, then the discussion, its bases and the first call go together."""
    assert asked.forge is not None and asked.scope is not None  # `_ask_forge`
    agent, decided, thread_id = RunAgent(ASSISTANT_NAME, forge=True), asked.decided, asked.thread_id
    state = request.app.state
    await db.release()
    history: list[tuple[str, str]] = []
    if thread_id is not None:
        async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
            checked = await conversation_reading.checked_history(
                tx,
                ctx,
                thread_id,
                state.settings.rag_history_turns,
                FileAccess(state.engine, state.drive, state.settings, clock),
                CheckBudget(),
                forge=clock.now(),
                stopped=stopped_answer_ids,
            )
        history = [(question, answer or "") for question, answer in checked]
    direct = DirectRun(asked.question, history)
    size = INSTRUCTIONS_BYTES + input_bytes(direct.messages())
    with _opening(ctx, agent, "stream", decided.entry):
        async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
            if thread_id is None:
                thread_id = await conversations.create(
                    tx,
                    conversations.FORGE,
                    decided.entry.id,
                    clock.now(),
                    question=asked.question,
                    automatic=decided.automatic,
                )
            account = await _open_account(
                tx, ctx, clock, request, "stream", agent, decided, size, answer=False
            )
            await conversations.mark_discarded(tx, thread_id, stopped_answer_ids)
            await conversations.touch(tx, thread_id, clock.now())
            await asked.forge.keep(tx, thread_id)
    return PreparedRun(
        decided,
        thread_id,
        {},
        account,
        direct=direct,
        confidential=asked.forge.confidential,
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
    spec = _spoken_to(request, name)
    if body.forge:
        return await _ask_forge(name, body, ctx, db, clock, request, mode)
    if body.tool_server_id is not None and name != "assistant":
        raise ApiError(
            422,
            "tool_servers_not_supported",
            "External tools are only available for the assistant.",
        )
    agent = RunAgent(name)
    settings: Settings = request.app.state.settings
    question = body.message
    thread_id: UUID | None = None
    conversation_model_id: str | None = None
    if spec.uses_knowledge_bases:
        question = _rag_question(body.message)
    if spec.uses_knowledge_bases and body.thread_id is not None:
        if body.knowledge_base_ids is not None:
            check_knowledge_base_ids(body.knowledge_base_ids, settings)
        thread_id, conversation_model_id = await conversations.find(
            db,
            body.thread_id,
            *agent.conversation_key,
            ctx=ctx,
            now=clock.now(),
            retention_days=settings.conversation_retention_days,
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
                db,
                body.thread_id,
                *agent.conversation_key,
                ctx=ctx,
                now=clock.now(),
                retention_days=settings.conversation_retention_days,
            )
    selection = await _tool_selection(db, request, name, body, thread_id, mode)
    external_confidential = (
        selection is not None
        and selection.server is not None
        and selection.server.level == "confidential"
    )
    decided = await _decided(
        db,
        clock,
        request,
        mode,
        agent,
        requested_model_id=body.model_id,
        conversation_model_id=conversation_model_id,
        confidential=external_confidential or (scope is not None and scope.confidential),
    )
    automatic = (
        body.automatic if thread_id is None else await conversations.is_automatic(db, thread_id)
    )
    confidential = scope is not None and scope.confidential
    decided = await _chosen_by_forge(db, request, name, decided, automatic, confidential)
    return Asked(decided, question, thread_id, scope, selection)


async def _chosen_by_forge(
    db: RequestDb,
    request: Request,
    name: str,
    decided: Decided,
    automatic: bool,
    confidential: bool,
) -> Decided:
    """`decided`, with the fast model for the searches of `rag` when Forge chose (spec 038)."""
    decided = replace(decided, automatic=automatic)
    if automatic and name == RAG_NAME:
        fast = await ranked_model(db, request, name, "fast", confidential=confidential)
        if isinstance(fast, Decided) and fast.entry.id != decided.entry.id:
            decided = replace(decided, preparing=fast.entry)
    return decided


async def _ask_forge(
    name: str,
    body: RunRequest,
    ctx: OrgContext,
    db: RequestDb,
    clock: Clock,
    request: Request,
    mode: RunMode,
) -> Asked:
    """The checks of a message to « Forge », sent to the agent of its mode (spec 040, FR-1, FR-2):
    the model is decided for this message alone, by the rules of the first one of a conversation,
    and for all that the discussion holds."""
    spec = agent_spec(request, name)
    if mode != "stream":
        raise ApiError(422, "forge_needs_stream", "A discussion with Forge requires streaming.")
    if body.tool_server_id is not None:
        raise ApiError(
            422,
            "tool_servers_not_supported",
            "External tools are only available for the assistant.",
        )
    question = _rag_question(body.message) if spec.uses_knowledge_bases else body.message
    if body.guide_revision is not None:
        if name != RAG_NAME:
            raise ApiError(422, "guide_needs_rag", "An assistant is tried on a question only.")
        return await _try_card(question, body.guide_revision, body, ctx, db, clock, request)
    agent = RunAgent(name, forge=True)
    scope = await forge_scope(db, ctx, clock, request, body.thread_id, body.knowledge_base_ids)
    enough = scope.knowledge_base_ids or (name == RAG_NAME and scope.files.total)
    if spec.uses_knowledge_bases and not enough:
        if not scope.total:
            raise knowledge_bases.knowledge_bases_required(request.app.state.settings)
        catalog: Catalog = request.app.state.catalog
        error = no_readable_knowledge_base()
        await _refuse_run(db, error, body.model_id, catalog, clock, agent, mode)
    decided = await _decided(
        db,
        clock,
        request,
        mode,
        agent,
        requested_model_id=body.model_id,
        conversation_model_id=None,
        confidential=scope.confidential,
    )
    decided = await _chosen_by_forge(db, request, name, decided, body.automatic, scope.confidential)
    message = ForgeMessage(body.knowledge_base_ids, scope.confidential)
    return Asked(decided, question, body.thread_id, scope, forge=message)


async def _try_card(
    question: str,
    revision: UUID,
    body: RunRequest,
    ctx: OrgContext,
    db: RequestDb,
    clock: Clock,
    request: Request,
) -> Asked:
    """A question to the assistant that the person is making (spec 049, FR-7), as to a shared agent
    in the discussion (`_prepare_shared_agent`): the bases of its card and the files of the
    discussion, which keeps its own bases. Nothing is made."""
    guide = await agent_guides.shown(db, revision)
    if guide.draft is None:
        raise agent_guides.guide_changed()
    agent, bases = RunAgent(RAG_NAME, forge=True), guide.draft.knowledge_base_ids
    held = await forge_scope(db, ctx, clock, request, body.thread_id, None)
    readable = await knowledge_bases.readable_now(db, ctx, bases)
    refusal = agent_scope_refusal(
        readable,
        request.app.state.settings,
        new_conversation=True,
        has_bases=bool(bases),
        with_file=held.files.total > 0,
    )
    if refusal is not None:
        catalog: Catalog = request.app.state.catalog
        await _refuse_run(db, refusal, body.model_id, catalog, clock, agent, "stream")
    scope = _readable_scope(readable, len(bases), held.files)
    # What the card was made from counts too: its instructions may tell it.
    confidential = scope.confidential or held.confidential or guide.confidential
    scope = replace(scope, confidential=confidential)
    decided = await _decided(
        db,
        clock,
        request,
        "stream",
        agent,
        requested_model_id=body.model_id,
        conversation_model_id=None,
        confidential=confidential,
    )
    return Asked(
        decided,
        question,
        body.thread_id,
        scope,
        forge=ForgeMessage(None, confidential, used=bases),
        tried=guide.draft.instructions,
    )


async def _tool_selection(
    db: RequestDb,
    request: Request,
    name: str,
    body: RunRequest,
    thread_id: UUID | None,
    mode: RunMode,
) -> ToolSelection | None:
    if name != "assistant":
        return None
    if thread_id is None:
        server_id, had_server = body.tool_server_id, body.tool_server_id is not None
    else:
        server_id, had_server = await conversations.tool_server_of(db, thread_id)
        if "tool_server_id" in body.model_fields_set and body.tool_server_id != server_id:
            raise ApiError(
                409,
                "conversation_tool_server_fixed",
                "The tool server is fixed for this conversation.",
            )
    if mode == "invoke" and had_server:
        raise ApiError(422, "tool_servers_need_stream", "External tools require streaming.")
    if not had_server:
        return None
    if server_id is None:
        return ToolSelection(True, None, "removed")
    service: ToolServers = request.app.state.tool_servers
    try:
        server = await service.for_run(db, server_id)
    except ApiError as error:
        if thread_id is not None and error.code == "tool_server_not_found":
            return ToolSelection(True, None, "removed")
        raise
    if thread_id is None:
        if not service.available:
            raise ApiError(409, "tool_servers_unavailable", "External tools are not available.")
        if not server.is_on:
            raise ApiError(409, "tool_server_unavailable", "Tool server is not available.")
        if not server.is_ready:
            raise not_connected()
    if not service.available or not server.is_on:
        return ToolSelection(True, server, "not_allowed")
    return ToolSelection(True, server, None if server.is_ready else "not_connected")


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
) -> Decided:
    """The model of the run, by the active organization's rules; a refusal is journaled and
    raised."""
    decided = await _choice(
        db,
        request,
        agent.name,
        requested_model_id=requested_model_id,
        conversation_model_id=conversation_model_id,
        agent_default_model_id=(
            None if agent.configured is None else agent.configured.default_model_id
        ),
        confidential=confidential,
    )
    if isinstance(decided, ModelRefusal):
        catalog: Catalog = request.app.state.catalog
        error = model_refused(decided)
        await _refuse_run(db, error, decided.model_id, catalog, clock, agent, mode)
    return decided


def model_refused(refusal: ModelRefusal) -> ApiError:
    status, message = REFUSALS[refusal.code]
    return ApiError(status, refusal.code, message)


def model_chooser(request: Request) -> model_gateway.ModelChooser:
    """The decision for a conversation reopened from the history (spec 014, FR-14): whether its
    model may still answer. Given by this module, the only caller of `decide()`."""

    async def choose(
        db: RequestDb, agent_name: str, model_id: str, *, confidential: bool
    ) -> ModelEntry | ModelRefusal:
        decided = await _choice(
            db,
            request,
            agent_name,
            requested_model_id=None,
            conversation_model_id=model_id,
            agent_default_model_id=None,
            confidential=confidential,
        )
        return decided if isinstance(decided, ModelRefusal) else decided.entry

    return choose


async def ranked_model(
    db: RequestDb,
    request: Request,
    agent_name: str,
    strength: Strength,
    *,
    requested_model_id: str | None = None,
    confidential: bool,
) -> Decided | ModelRefusal:
    """The model for a work of this strength (spec 038, FR-6): the one asked for, else the one of
    this rank, else the organization's, like the first message of a conversation. A rank that may
    not be used is refused: nothing takes its place."""
    if requested_model_id is None:
        rules = await model_gateway.read_rules(db)
        requested_model_id = getattr(rules.ranks, strength)
    return await _choice(
        db,
        request,
        agent_name,
        requested_model_id=requested_model_id,
        conversation_model_id=None,
        agent_default_model_id=None,
        confidential=confidential,
    )


async def attachment_model(
    db: RequestDb,
    clock: Clock,
    request: Request,
    agent: RunAgent,
    *,
    requested_model_id: str | None,
    conversation_model_id: str | None,
    confidential: bool,
    confidential_file: bool,
) -> ModelEntry:
    """The model of the conversation that receives a file (spec 017, FR-5, FR-19), by the rules of
    a message; a refusal is journaled like that of a run, without anything of the file.
    `confidential`: the scope without this file. A conversation that cannot go on is closed,
    whatever the file; one that can, but not with a confidential file, says so."""
    if conversation_model_id is None:
        scope = confidential or confidential_file
        if agent.forge and requested_model_id is None:
            # That of the questions that Forge gives a model to (spec 040).
            requested_model_id = (await model_gateway.read_rules(db)).ranks.balanced
        decided = await _decided(
            db,
            clock,
            request,
            "stream",
            agent,
            requested_model_id=requested_model_id,
            conversation_model_id=None,
            confidential=scope,
        )
        return decided.entry
    choose = model_chooser(request)
    catalog: Catalog = request.app.state.catalog
    entry = await choose(db, agent.name, conversation_model_id, confidential=confidential)
    if isinstance(entry, ModelRefusal):
        # Journaled with its own reason, told as a closed conversation.
        await db.record_denial(
            conversation_closed(),
            action="agent.run",
            now=clock.now(),
            target_type="agent",
            target_id=agent.target_id,
            details=_run_refusal_details(
                agent, conversation_model_id, catalog, "stream", model_refused(entry)
            ),
        )
    if confidential_file and not confidential:
        checked = await choose(db, agent.name, conversation_model_id, confidential=True)
        if isinstance(checked, ModelRefusal):
            error = model_refused(checked)
            await _refuse_run(db, error, conversation_model_id, catalog, clock, agent, "stream")
    return entry


async def _choice(
    db: RequestDb,
    request: Request,
    agent_name: str,
    *,
    requested_model_id: str | None,
    conversation_model_id: str | None,
    agent_default_model_id: str | None,
    confidential: bool,
) -> Decided | ModelRefusal:
    catalog: Catalog = request.app.state.catalog
    settings: Settings = request.app.state.settings
    spec = agent_spec(request, agent_name)
    rules = await model_gateway.read_rules(db)
    decision = model_gateway.decide(
        rules=rules,
        catalog=catalog,
        settings=settings,
        required=spec.required_capabilities,
        requested_model_id=requested_model_id,
        conversation_model_id=conversation_model_id,
        agent_default_model_id=agent_default_model_id,
        confidential=confidential,
        requires_known_price=spec.requires_known_price,
    )
    if isinstance(decision, ModelRefusal):
        return decision
    usable = model_gateway.usable_models(
        rules,
        catalog,
        settings,
        spec.required_capabilities,
        confidential=confidential,
        requires_known_price=spec.requires_known_price,
    )
    return Decided(decision, any(entry.pricing == "platform" for entry in usable))


async def _start_rag(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    mode: RunMode,
    agent: RunAgent,
    decided: Decided,
    question: str,
    scope: KnowledgeBaseScope,
    *,
    thread_id: UUID | None,
    conversation_bases: Sequence[UUID],
    stopped_answer_ids: Sequence[UUID],
    as_table: bool,
    copilot: CopilotRun | None = None,
    forge: ForgeMessage | None = None,
) -> PreparedRun:
    """The end of the preparation of a RAG run, its model decided: nothing is held while the
    question is embedded (up to `EMBEDDING_QUERY_TIMEOUT_SECONDS`) and Google asked for an access
    token; then, in a short transaction, a new conversation (`thread_id` None) is created on
    `conversation_bases` and the answer is paid (spec 013): neither exists without the other, and
    what is set aside depends on the messages alone, never on what the search will find. The search
    reads the memberships again in the SQL."""
    await db.release()
    if thread_id is not None and scope.files.from_drive:  # spec 053: before anything is spent
        state = request.app.state
        access = FileAccess(state.engine, state.drive, state.settings, clock)
        await drive_files.require_open(access, ctx, thread_id, state.store)
    entry = decided.entry
    page = None if copilot is None else copilot.page
    vector: list[float] = []
    # Nothing to search beside a page alone (spec 042); and files read at once have no vector: a
    # question about them needs no embedding service (spec 047, FR-2).
    searched = bool(scope.knowledge_base_ids) or scope.files.by_vector
    if searched and (page is None or not page.alone):
        vector = await _embed_rag_question(request, ctx, clock, agent, mode, entry, question)
    drive = await drive_scope(request.app.state, ctx, scope.knowledge_base_ids)
    instructions = agent.tried if agent.configured is None else agent.configured.instructions
    state = request.app.state
    engine: AsyncEngine = state.engine
    history: list[tuple[str, str]] = []
    if thread_id is not None:
        async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
            checked = await conversation_reading.checked_history(
                tx,
                ctx,
                thread_id,
                state.settings.rag_history_turns,
                FileAccess(engine, state.drive, state.settings, clock),
                drive.budget,
                forge=None if forge is None else clock.now(),
                stopped=stopped_answer_ids,
            )
        history = [(asked, answer or "") for asked, answer in checked]
    calculates = scope.files.tables > 0 and copilot is None
    if not calculates and copilot is None:
        async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
            user_id = ctx.principal.user_id
            calculates = await search.may_hold_tables(tx, user_id, scope.knowledge_base_ids)
    about = agent.configured is not None
    size = answer_bytes(question, history, instructions, as_table, page, calculates, about)
    agent_name, configured_agent_id = agent.conversation_key
    with _opening(ctx, agent, mode, entry):
        async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
            if thread_id is None:
                trial_of = agent.trial_of
                if trial_of is not None and agent.configured is not None:
                    # Spec 015: of the draft that was read, and the only one it has (FR-12).
                    await agent_drafts.hold(tx, ctx, trial_of, agent.configured.revision)
                    await agent_drafts.delete_trial(tx, ctx, trial_of)
                thread_id = await conversations.create(
                    tx,
                    agent_name,
                    entry.id,
                    clock.now(),
                    knowledge_base_ids=conversation_bases if forge is None else (),
                    configured_agent_id=configured_agent_id,
                    trial_agent_id=trial_of,
                    question=question,
                    from_copilot=copilot is not None,
                    automatic=decided.automatic,
                )
            account = await _open_account(
                tx, ctx, clock, request, mode, agent, decided, size, answer=True
            )
            await conversations.mark_discarded(tx, thread_id, stopped_answer_ids)
            await conversations.touch(tx, thread_id, clock.now())
            if forge is not None:
                await forge.keep(tx, thread_id)
    given_by = None
    if forge is not None:
        shared = None if agent.configured is None else agent.configured.agent_id
        given_by = conversations.GivenBy(
            "question" if shared is None else "agent", entry.id, shared
        )
    rag = RagRun(
        question,
        scope.knowledge_base_ids,
        vector,
        _embedder(request).model_id,
        history=history,
        partial_access=scope.partial_access,
        drive=drive,
        instructions=instructions,
        as_table=as_table,
        files=scope.files,
        calculates=calculates,
        introduced=agent.configured,
        copilot=copilot,
        given_by=given_by,
    )
    return PreparedRun(
        decided,
        thread_id,
        _config(ctx, thread_id),
        account,
        rag,
        confidential=forge is not None and forge.confidential,
    )


async def copilot_models(
    db: RequestDb, ctx: OrgContext, clock: Clock, request: Request, body: CopilotScope
) -> UsableModels:
    """The models for a new conversation of the browser copilot (spec 042, FR-13): the strictest
    level of the page and of the bases decides."""
    bases = await knowledge_bases.require_readable(
        db, ctx, body.knowledge_base_ids, now=clock.now()
    )
    rules = await model_gateway.read_rules(db)
    return usable_models(
        rules,
        request.app.state.catalog,
        request.app.state.settings,
        agent_spec(request, RAG_NAME),
        confidential=body.confidential_page or knowledge_bases.confidential_scope(bases),
        default_model_id=rules.default_model_id,
    )


async def prepare_copilot(
    db: RequestDb, ctx: OrgContext, clock: Clock, request: Request, body: CopilotAsk
) -> PreparedRun:
    """A question of the browser copilot to `rag` (spec 042, plan P4), in the order of `_prepare`:
    every refusal comes before anything is created or called, and is journaled without the site.
    Its conversations are its own: the link of a browser goes on with no other (FR-17). With a
    page, no base is needed; the strictest level of the page, of the bases and of the conversation
    decides of the model."""
    agent, page = RunAgent(RAG_NAME), body.page
    settings: Settings = request.app.state.settings
    catalog: Catalog = request.app.state.catalog
    is_confidential = page is not None and page.level == "confidential"
    refusal = copilot_refusal(ctx.copilot_access, confidential_page=is_confidential)
    if refusal is None and page is not None:
        forbidden = await copilot_sites.all_forbidden(db)
        if copilot_sites.is_forbidden(page.site, forbidden):
            refusal = ApiError(
                403, "copilot_site_forbidden", "This site is forbidden to the copilot."
            )
    if refusal is not None:
        await _refuse_run(db, refusal, body.model_id, catalog, clock, agent, "stream")
    thread_id: UUID | None = None
    conversation_model_id: str | None = None
    if body.thread_id is not None:
        thread_id, conversation_model_id = await conversations.find(
            db,
            body.thread_id,
            *agent.conversation_key,
            from_copilot=True,
            ctx=ctx,
            now=clock.now(),
            retention_days=settings.conversation_retention_days,
        )
        scope = await _conversation_scope(
            db,
            ctx,
            thread_id,
            body.knowledge_base_ids,
            model_id=conversation_model_id,
            catalog=catalog,
            clock=clock,
            agent=agent,
            mode="stream",
            with_page=page is not None,
        )
    else:
        ids = body.knowledge_base_ids or []
        check_knowledge_base_ids(ids, settings, with_file=page is not None)
        bases = await knowledge_bases.require_readable(db, ctx, ids, now=clock.now())
        scope = _readable_scope(bases, len(ids))
    decided = await _decided(
        db,
        clock,
        request,
        "stream",
        agent,
        requested_model_id=body.model_id,
        conversation_model_id=conversation_model_id,
        confidential=scope.confidential or is_confidential,
    )
    shared = kept = None
    if page is not None:
        alone = not scope.knowledge_base_ids and not scope.files.total
        shared = shared_page(site=page.site, title=page.title, text=page.text, alone=alone)
        kept = conversations.PageKept(page.site, page.level)
    return await _start_rag(
        db,
        ctx,
        clock,
        request,
        "stream",
        agent,
        decided,
        body.question,
        scope,
        thread_id=thread_id,
        conversation_bases=scope.knowledge_base_ids,
        stopped_answer_ids=(),
        as_table=False,
        copilot=CopilotRun(shared, kept, scope.files.confidential or is_confidential),
    )


async def _copilot_may_go_on(
    db: RequestDb, ctx: OrgContext, request: Request, run: CopilotRun, entry: ModelEntry
) -> None:
    """Read again just before each call to the model (FR-20): the setting, the permission, and
    whether `entry` may still be given a confidential page."""
    if "copilot:use" not in await permissions_now(db, ctx.organization_id, ctx.principal.user_id):
        raise RunClosed("permission_denied", "Permission denied.")
    access = await organizations.copilot_access_now(db)
    refusal = copilot_refusal(access, confidential_page=run.confidential_page)
    if refusal is not None:
        raise RunClosed(refusal.code, refusal.message)
    if run.confidential:
        await require_confidential(db, request, RAG_NAME, entry)


async def require_confidential(
    db: RequestDb, request: Request, agent_name: str, entry: ModelEntry
) -> None:
    """`entry` may still be given something confidential, asked before each call to it."""
    decided = await _choice(
        db,
        request,
        agent_name,
        requested_model_id=None,
        conversation_model_id=entry.id,
        agent_default_model_id=None,
        confidential=True,
    )
    if isinstance(decided, ModelRefusal):
        raise RunClosed(decided.code, REFUSALS[decided.code][1])


async def _prepare_configured(
    body: ConfiguredRunRequest,
    ctx: OrgContext,
    agent_id: UUID,
    db: RequestDb,
    clock: Clock,
    request: Request,
    *,
    trial: bool = False,
) -> tuple[RunAgent, PreparedRun]:
    """A message to a configured agent (spec 009, plan « Flux d'un message », steps 3 to 8), like
    `_prepare` for `rag` except for its bases, never named by the request. A new conversation
    records ALL the bases plugged into the agent: an access obtained later then counts. A next
    message keeps, of those, the ones still plugged in (FR-17): a base added since is for new
    conversations only. Of either, only those the person who asks can read now are searched
    (FR-10); none (without a file attached to the conversation, spec 017), or too many for a new
    conversation -> 409, journaled, before the model is decided. `trial` (spec 015): the same with
    the draft, in the trial of the owner."""
    read = configured_agents.trial_configuration if trial else configured_agents.run_configuration
    configuration = await read(db, ctx, agent_id)
    if body.forge and not trial:
        return await _prepare_shared_agent(body, ctx, configuration, db, clock, request)
    agent = RunAgent(configuration.kind, configuration)
    settings: Settings = request.app.state.settings
    bases = configuration.knowledge_base_ids
    thread_id: UUID | None = None
    conversation_model_id: str | None = None
    files = NO_FILES
    if body.thread_id is not None:
        thread_id, conversation_model_id = await conversations.find(
            db,
            body.thread_id,
            *agent.conversation_key,
            trial_agent_id=agent.trial_of,
            ctx=ctx,
            now=clock.now(),
            retention_days=settings.conversation_retention_days,
        )
        files = await conversations.files_of(db, thread_id)
        recorded = await conversations.knowledge_bases_of(db, thread_id)
        bases = [base for base in recorded if base in bases]
    readable = await knowledge_bases.readable_now(db, ctx, bases)
    refusal = agent_scope_refusal(
        readable,
        settings,
        new_conversation=thread_id is None,
        has_bases=bool(configuration.knowledge_base_ids),
        with_file=files.total > 0,
    )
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
    scope = _readable_scope(readable, len(bases), files)
    decided = await _decided(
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
        decided,
        body.message,
        scope,
        thread_id=thread_id,
        conversation_bases=bases,
        stopped_answer_ids=body.stopped_answer_ids or (),
        as_table=body.as_table,
    )
    return agent, run


async def _prepare_shared_agent(
    body: ConfiguredRunRequest,
    ctx: OrgContext,
    configuration: RunConfiguration,
    db: RequestDb,
    clock: Clock,
    request: Request,
) -> tuple[RunAgent, PreparedRun]:
    """A question to a shared agent in a discussion with « Forge » (spec 040, FR-8): on its bases of
    now that the person can read, each question being on its own; those of the discussion stay as
    they are. What the discussion holds counts for the level, its exchanges being sent too."""
    agent = RunAgent(configuration.kind, configuration, forge=True)
    held = await forge_scope(db, ctx, clock, request, body.thread_id, None)
    bases = configuration.knowledge_base_ids
    readable = await knowledge_bases.readable_now(db, ctx, bases)
    refusal = agent_scope_refusal(
        readable,
        request.app.state.settings,
        new_conversation=True,
        has_bases=bool(bases),
        with_file=held.files.total > 0,
    )
    if refusal is not None:
        catalog: Catalog = request.app.state.catalog
        await _refuse_run(db, refusal, body.model_id, catalog, clock, agent, "stream")
    scope = _readable_scope(readable, len(bases), held.files)
    scope = replace(scope, confidential=scope.confidential or held.confidential)
    decided = await _decided(
        db,
        clock,
        request,
        "stream",
        agent,
        requested_model_id=body.model_id,
        conversation_model_id=None,
        confidential=scope.confidential,
    )
    run = await _start_rag(
        db,
        ctx,
        clock,
        request,
        "stream",
        agent,
        decided,
        body.message,
        scope,
        thread_id=body.thread_id,
        conversation_bases=(),
        stopped_answer_ids=body.stopped_answer_ids or (),
        as_table=body.as_table,
        forge=ForgeMessage(None, scope.confidential, used=bases),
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
    the conversation is abandoned by the message itself, whatever comes of it, unless a spending
    limit refuses that message (spec 013): its first call, whose size is known, is paid last."""
    asked = await _ask(name, body, ctx, db, clock, request, "stream")
    assert asked.scope is not None  # `uses_knowledge_bases`
    agent, decided, forge = RunAgent(name, forge=body.forge), asked.decided, asked.forge
    thread_id = asked.thread_id
    history: list[tuple[str, str | None]] = []
    state = request.app.state
    budget = CheckBudget()
    await db.release()
    if thread_id is not None:
        async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
            history = await conversation_reading.checked_history(
                tx,
                ctx,
                thread_id,
                HISTORY_TURNS,
                FileAccess(state.engine, state.drive, state.settings, clock),
                budget,
                analyst=True,
                forge=None if forge is None else clock.now(),
                bounds=PREPARATION,
                stopped=body.stopped_answer_ids or (),
            )
    with _opening(ctx, agent, "stream", decided.entry):
        async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
            if thread_id is None:
                thread_id = await conversations.create(
                    tx,
                    agent.conversation_key[0],
                    decided.entry.id,
                    clock.now(),
                    knowledge_base_ids=() if forge else asked.scope.knowledge_base_ids,
                    question=asked.question,
                    automatic=decided.automatic,
                )
            else:
                await analyses.abandon_pending(
                    tx, thread_id, catalog=state.catalog, now=clock.now()
                )
            if forge is not None:
                await conversations.mark_discarded(tx, thread_id, body.stopped_answer_ids or ())
                await forge.keep(tx, thread_id)
            run = await _plan_run(tx, ctx, request, name, decided, thread_id, asked.scope)
            run = replace(run, preparation_budget=budget)
            size = first_call_bytes(asked.question, history)
            account = await _open_account(
                tx, ctx, clock, request, "stream", agent, decided, size, answer=False
            )
            await conversations.touch(tx, thread_id, clock.now())
    return analysis_runs.preparation(run, asked.question, history, account)


async def approved_run(
    db: RequestDb, ctx: OrgContext, clock: Clock, request: Request, plan: Analysis
) -> PlanRun:
    """What the approval of `plan` starts (`routes/analyses.py`), its bases and its model checked
    now as for the next message of a RAG conversation: a refusal is journaled, then raised."""
    return await _approved(db, ctx, clock, request, analyses.AGENT_NAME, plan)


async def _approved(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    name: str,
    plan: Analysis | Mission,
) -> PlanRun:
    catalog: Catalog = request.app.state.catalog
    discussion = await conversations.discussion_of(db, plan.conversation_id)
    agent = RunAgent(name, forge=discussion is not None)
    if discussion is None:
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
    else:
        # Spec 040: a plan is on its own bases, whatever the discussion searches since.
        planned = _bases_of(plan) or discussion.active or discussion.recorded
        readable = await knowledge_bases.readable_now(db, ctx, planned)
        if not readable:
            error = no_readable_knowledge_base()
            await _refuse_run(db, error, plan.model_id, catalog, clock, agent, "stream")
        held = await conversations.holds_confidential(db, ctx, plan.conversation_id, discussion)
        scope = replace(_readable_scope(readable, len(planned)), confidential=held)
    decided = await _decided(
        db,
        clock,
        request,
        "stream",
        agent,
        requested_model_id=None,
        conversation_model_id=plan.model_id,
        confidential=scope.confidential,
    )
    decided = replace(decided, automatic=plan.automatic)
    return await _plan_run(db, ctx, request, name, decided, plan.conversation_id, scope)


def _bases_of(plan: Analysis | Mission) -> list[UUID]:
    if isinstance(plan, Mission):
        return missions.bases_of(plan.plan)
    return list(dict.fromkeys(document.knowledge_base_id for document in plan.documents))


async def pay_analysis(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    run: PlanRun,
    plan: Analysis,
) -> PrepaidAccount:
    """What pays for the whole analysis of `plan`, its preparation already counted."""
    amount = analysis_runs.left_to_pay(plan, request.app.state.settings)
    return await _pay_approved(db, ctx, clock, request, analyses.AGENT_NAME, run, plan.id, amount)


async def _pay_approved(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    name: str,
    run: PlanRun,
    plan_id: UUID,
    amount: int,
) -> PrepaidAccount:
    """What pays for an approved run (spec 013, FR-14): the most it can still cost, set aside under
    the identifier of its plan as the last step of its approval, `db`, after every right. A limit
    reached, or an account that cannot be used, undoes the approval: the plan still waits."""
    agent, state = RunAgent(name), request.app.state
    with _opening(ctx, agent, "stream", run.entry):
        try:
            await spending.reserve(
                db,
                plan_id,
                amount,
                caps=spending.Caps.from_settings(state.settings),
                now=clock.now(),
                lifetime=spending.LAUNCH_LIFETIME,
            )
        except SpendingRefused as refused:
            told = spending_refusal(
                refused, free_model_available=run.free_model_available, needed_micros=amount
            )
            error = spending_limit_reached(told)
            await _refuse_run(db, error, run.entry.id, state.catalog, clock, agent, "stream")
    return PrepaidAccount(plan_id, amount)


async def _plan_run(
    db: RequestDb,
    ctx: OrgContext,
    request: Request,
    name: str,
    decided: Decided,
    thread_id: UUID,
    scope: KnowledgeBaseScope,
) -> PlanRun:
    bases, entry = scope.knowledge_base_ids, decided.entry
    return PlanRun(
        state=request.app.state,
        ctx=ctx,
        entry=entry,
        free_model_available=decided.free_model_available,
        conversation_id=thread_id,
        knowledge_base_ids=bases,
        partial_access=scope.partial_access,
        drive_may_be_missing=await search.mounted(db, ctx.principal.user_id, bases),
        still_permitted=partial(_still_permitted, request, ctx, name, thread_id, bases, [entry]),
        automatic=decided.automatic,
        confidential=scope.confidential,
    )


async def _still_permitted(
    request: Request,
    ctx: OrgContext,
    name: str,
    conversation_id: UUID,
    knowledge_base_ids: Sequence[UUID],
    entries: Sequence[ModelEntry],
    plan: MissionPlan | None = None,
    *,
    confidential: bool = False,
) -> bool:
    """Whether all of `entries` may still be given the bases of a run of the agent `name`, asked
    before each call to one of them (FR-15, FR-18): the person's permission, the bases they can
    read, their levels, that of a discussion with « Forge » (spec 040), and the rules, all read
    again. `AccessLost` when they can read none. `plan`: of a Mission, whose services count too
    (spec 044); `confidential`: one of them was when it started, and may have been read."""

    async def bases(db: RequestDb) -> Sequence[UUID]:
        return knowledge_base_ids

    async with organization_transaction(
        request.app.state.engine, ctx.principal, ctx.organization_id
    ) as tx:
        discussion = await conversations.discussion_of(tx, conversation_id)
        held = discussion is not None and await conversations.holds_confidential(
            tx, ctx, conversation_id, discussion
        )
        if plan is not None:
            services = await mission_services.now(tx, ctx, request.app.state, plan)
            held = held or confidential or services.confidential
        return await _may_receive(
            tx, request, ctx, name, "agents:use", bases, entries, confidential=held
        )


async def _may_receive(
    db: RequestDb,
    request: Request,
    ctx: OrgContext,
    agent_name: str,
    permission: OrganizationPermission,
    bases_now: BasesNow,
    entries: Sequence[ModelEntry],
    *,
    confidential: bool = False,
) -> bool:
    """What `_still_permitted` asks, for the run of any agent, in the transaction `db`.
    `confidential`: whatever the level of the bases."""
    await organizations.require_open(db)
    spec = agent_spec(request, agent_name)
    permissions = await permissions_now(db, ctx.organization_id, ctx.principal.user_id)
    readable = await knowledge_bases.readable_now(db, ctx, await bases_now(db))
    if permission not in permissions or not readable:
        raise AccessLost
    rules = await model_gateway.read_rules(db)
    decisions = [
        model_gateway.decide(
            rules=rules,
            catalog=request.app.state.catalog,
            settings=request.app.state.settings,
            required=spec.required_capabilities,
            requested_model_id=None,
            conversation_model_id=entry.id,
            agent_default_model_id=None,
            confidential=confidential or knowledge_bases.confidential_scope(readable),
            requires_known_price=spec.requires_known_price,
        )
        for entry in entries
    ]
    return all(isinstance(decision, ModelEntry) for decision in decisions)


# --- the Missions (spec 033): their streams are in `api/mission_runs.py` ---


async def _crew(
    db: RequestDb, request: Request, decided: Decided, *, confidential: bool
) -> Crew | ModelRefusal:
    """The models of a Mission (spec 038, FR-7): that of its conversation and, if Forge chose it,
    the strong one of the organization. One that may not be used here is refused, never replaced."""
    rules = await model_gateway.read_rules(db) if decided.automatic else None
    if rules is None or rules.ranks.strong in (None, decided.entry.id):
        return Crew.alone(decided.entry)
    strong = await ranked_model(
        db, request, missions.AGENT_NAME, "strong", confidential=confidential
    )
    return strong if isinstance(strong, ModelRefusal) else Crew(decided.entry, strong.entry)


async def _crew_of_run(
    db: RequestDb, clock: Clock, request: Request, decided: Decided, *, confidential: bool
) -> Crew:
    """The same, a refusal being journaled, then raised."""
    crew = await _crew(db, request, decided, confidential=confidential)
    if isinstance(crew, ModelRefusal):
        error, catalog = model_refused(crew), request.app.state.catalog
        agent = RunAgent(missions.AGENT_NAME)
        await _refuse_run(db, error, crew.model_id, catalog, clock, agent, "stream")
    return crew


async def _stream_mission(
    body: RunRequest, ctx: OrgContext, db: RequestDb, clock: Clock, request: Request
) -> EventSourceResponse:
    """The preparation of a plan, every refusal coming first, as for `rag`. What waits in the
    conversation goes on waiting until something else is prepared."""
    name = missions.AGENT_NAME
    asked = await _ask(name, body, ctx, db, clock, request, "stream")
    assert asked.scope is not None  # `uses_knowledge_bases`
    agent, decided, scope = RunAgent(name, forge=body.forge), asked.decided, asked.scope
    forge = asked.forge
    thread_id, question = asked.thread_id, asked.question
    preparation = missions.Preparation(question, question)
    if thread_id is not None:
        preparation = await missions.next_preparation(
            db, thread_id, question, forge=body.forge, now=clock.now()
        )
    readable = await knowledge_bases.readable_now(db, ctx, scope.knowledge_base_ids)
    files = await missions.files_named(db, [base.knowledge_base_id for base in readable])
    engine = request.app.state.web_engine
    web = engine is not None and (await web_settings.rules_now(db, ctx.principal.user_id)).allowed
    offered = await mission_services.offered(
        db, ctx, request.app.state, confidential=forge is not None and scope.confidential
    )
    if forge is not None and scope.confidential:
        web = False  # spec 040: the requests of the discussion may tell something confidential
    crew = await _crew_of_run(db, clock, request, decided, confidential=scope.confidential)
    with _opening(ctx, agent, "stream", decided.entry):
        if thread_id is None:
            thread_id = await conversations.create(
                db,
                agent.conversation_key[0],
                decided.entry.id,
                clock.now(),
                knowledge_base_ids=() if forge else scope.knowledge_base_ids,
                question=question,
                automatic=decided.automatic,
            )
        if forge is not None:
            await conversations.mark_discarded(db, thread_id, body.stopped_answer_ids or ())
            await forge.keep(db, thread_id)
        run = await _plan_run(db, ctx, request, name, decided, thread_id, scope)
        bases_used = scope.knowledge_base_ids
        used = partial(_still_permitted, request, ctx, name, thread_id, bases_used, crew.entries)
        run = replace(run, crew=crew, still_permitted=used)
        account = await _open_account(
            db,
            ctx,
            clock,
            request,
            "stream",
            agent,
            replace(decided, entry=crew.strong),
            first_mission_call_bytes(),
            answer=False,
        )
        await conversations.touch(db, thread_id, clock.now())

    async def shown(tx: RequestDb, mission: Mission) -> MissionView:
        return await mission_view(tx, ctx, clock, request, mission)

    bases = [(base.knowledge_base_id, base.name) for base in readable]
    return mission_runs.preparation(
        run, preparation, bases, shown, account, web=web, offered=offered, files=files
    )


async def mission_view(
    db: RequestDb, ctx: OrgContext, clock: Clock, request: Request, mission: Mission
) -> MissionView:
    """`mission` as its person sees it now, with what an approval would agree to. Without an offer
    when it cannot be approved any more: an expired plan, no base left, a model refused."""
    state, now, offer, models = request.app.state, clock.now(), None, None
    recorded = await conversations.knowledge_bases_of(db, mission.conversation_id)
    readable = await knowledge_bases.readable_now(db, ctx, recorded)
    waiting = mission.status == "pending" and mission.expires_at > now
    services = await mission_services.now(db, ctx, state, mission.plan) if waiting else None
    can_go_on = services is not None and not services.closed
    if can_go_on and readable and await methods.still_open(db, ctx, mission):
        assert services is not None
        confidential = knowledge_bases.confidential_scope(readable)
        discussion = await conversations.discussion_of(db, mission.conversation_id)
        if discussion is not None:
            confidential = await conversations.holds_confidential(
                db, ctx, mission.conversation_id, discussion
            )
        confidential = confidential or services.confidential
        decided = await _choice(
            db,
            request,
            missions.AGENT_NAME,
            requested_model_id=None,
            conversation_model_id=mission.model_id,
            agent_default_model_id=None,
            confidential=confidential,
        )
        crew: Crew | ModelRefusal
        if isinstance(decided, ModelRefusal):
            crew = decided
        else:
            decided = replace(decided, automatic=mission.automatic)
            crew = await _crew(db, request, decided, confidential=confidential)
        if not isinstance(crew, ModelRefusal):
            offer = missions.offer(mission, readable, crew, state.settings, services.levels)
            models = missions.models_of(mission.plan, crew)
    names = {base.knowledge_base_id: base.name for base in readable}
    closed = () if services is None else services.closed
    return missions.view(
        mission,
        names,
        now=now,
        offer=offer,
        models=models,
        closed=closed,
        is_regular=await regular_tasks.comes_from(db, mission.id),
    )


async def make_regular(
    db: RequestDb,
    ctx: OrgContext,
    mission: Mission,
    run: PlanRun,
    offer: MissionOffer,
    schedule: Schedule,
    *,
    now: datetime,
) -> UUID:
    """`mission`, whose approval `run` and `offer` stand for, done again at the dates of `schedule`
    (spec 063). All the bases of its plan are needed: with one less, it would give another result
    without saying so."""
    planned = missions.bases_of(mission.plan)
    readable = await knowledge_bases.readable_now(db, ctx, planned)
    if len(readable) != len(planned):
        raise regular_tasks.mission_not_regular()
    return await regular_tasks.create(
        db,
        mission,
        schedule,
        terms=regular_tasks.terms_of(readable, run.models),
        max_cost_micros=regular_tasks.micros_of(offer),
        now=now,
    )


async def approved_mission(
    db: RequestDb, ctx: OrgContext, clock: Clock, request: Request, mission: Mission
) -> tuple[PlanRun, MissionOffer]:
    """What the approval of `mission` starts (`routes/missions.py`), on the bases of its plan alone
    (those of the conversation when it only uses the web, spec 037),
    and what it agrees to: a refusal is journaled, then raised."""
    name, state = missions.AGENT_NAME, request.app.state
    if not await methods.still_open(db, ctx, mission):
        await _refuse_run(
            db,
            methods.method_unavailable(),
            mission.model_id,
            state.catalog,
            clock,
            RunAgent(name),
            "stream",
        )
    run = await _approved(db, ctx, clock, request, name, mission)
    services = await mission_services.now(db, ctx, state, mission.plan)
    if services.closed:
        await _refuse_run(
            db,
            missions.mission_changed(),
            run.entry.id,
            state.catalog,
            clock,
            RunAgent(name),
            "stream",
        )
    planned = missions.bases_of(mission.plan)
    everything = await knowledge_bases.readable_now(db, ctx, run.knowledge_base_ids)
    readable = [one for one in everything if not planned or one.knowledge_base_id in planned]
    crew = await _crew_of_run(
        db,
        clock,
        request,
        Decided(run.entry, run.free_model_available, run.automatic),
        confidential=run.confidential
        or services.confidential
        or knowledge_bases.confidential_scope(everything),
    )
    offer = missions.offer(mission, readable, crew, state.settings, services.levels)
    if offer is None:
        await _refuse_run(
            db,
            no_readable_knowledge_base(),
            run.entry.id,
            state.catalog,
            clock,
            RunAgent(name),
            "stream",
        )
    used = [base.id for base in offer.knowledge_bases] or list(run.knowledge_base_ids)

    async def still_permitted() -> bool:
        if mission.from_method is not None:
            async with organization_transaction(
                state.engine, ctx.principal, ctx.organization_id
            ) as tx:
                if not await methods.still_open(tx, ctx, mission):
                    raise AccessLost
        return await _still_permitted(
            request,
            ctx,
            name,
            mission.conversation_id,
            used,
            crew.entries,
            mission.plan,
            confidential=services.confidential,
        )

    return replace(run, knowledge_base_ids=used, still_permitted=still_permitted, crew=crew), offer


async def method_model(
    db: RequestDb,
    clock: Clock,
    request: Request,
    *,
    requested_model_id: str | None,
    confidential: bool,
) -> ModelEntry:
    """The model of a Mission launched from a method (spec 039, FR-9): the one that the person
    chose, else the organization's. A refusal is journaled like that of a Mission, and raised."""
    decided = await _decided(
        db,
        clock,
        request,
        "stream",
        RunAgent(missions.AGENT_NAME),
        requested_model_id=requested_model_id,
        conversation_model_id=None,
        confidential=confidential,
    )
    return decided.entry


async def pay_mission(
    db: RequestDb,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    run: PlanRun,
    mission: Mission,
) -> PrepaidAccount:
    """What pays for the whole run of `mission`: the most that its offer announced."""
    limits = missions.limits_of(mission, run.models, request.app.state.settings)
    return await _pay_approved(
        db, ctx, clock, request, missions.AGENT_NAME, run, mission.id, limits.cost_micros
    )


# --- the workflows (spec 018): their routes are in `routes/workflows.py` ---


async def workflow_model(
    db: RequestDb,
    request: Request,
    *,
    requested_model_id: str | None,
    default_model_id: str | None,
    confidential: bool,
) -> Decided:
    """The model of a launch (FR-13): the one the person chose, else that of the workflow, else
    that of the organization. A refusal is raised; the caller journals that of a launch."""
    decided = await _choice(
        db,
        request,
        workflow.NAME,
        requested_model_id=requested_model_id,
        conversation_model_id=None,
        agent_default_model_id=default_model_id,
        confidential=confidential,
    )
    if isinstance(decided, ModelRefusal):
        raise model_refused(decided)
    return decided


async def workflow_may_go_on(
    db: RequestDb, request: Request, ctx: OrgContext, run: WorkflowRun, entry: ModelEntry
) -> bool:
    """Whether `entry` may still be given the bases of `run`: those of its launch that are still
    plugged into the workflow, and that the person can read now (FR-28, FR-30, FR-32). `AccessLost`
    when none is left, or without `workflows:use`."""
    await organizations.require_open(db)
    if run.source != "bases":
        level = await source_level_now(db, ctx, run.source)
        state = request.app.state
        if not (state.mail if run.source == "mail" else state.calendar).available:
            raise SourceUnavailable(NOT_AUTHORIZED[run.source])
        spec = agent_spec(request, workflow.NAME)
        decision = model_gateway.decide(
            rules=await model_gateway.read_rules(db),
            catalog=request.app.state.catalog,
            settings=request.app.state.settings,
            required=spec.required_capabilities,
            requested_model_id=None,
            conversation_model_id=entry.id,
            agent_default_model_id=None,
            confidential=level == "confidential",
            requires_known_price=spec.requires_known_price,
        )
        return isinstance(decision, ModelEntry)
    bases = plugged_bases(run.workflow_id, run.knowledge_base_ids)
    return await _may_receive(db, request, ctx, workflow.NAME, "workflows:use", bases, [entry])


def workflow_segment(
    request: Request,
    ctx: OrgContext,
    entry: ModelEntry,
    run: WorkflowRun,
    account: PrepaidAccount,
    *,
    started_at: datetime,
    start: int = 0,
    held: Held = NOTHING_HELD,
) -> Segment:
    """What a launch or an approval opens the stream of. Before each call to the model, it asks
    again whether the run may go on (`workflow_may_go_on`), in a transaction of its own."""

    async def still_permitted() -> bool:
        async with organization_transaction(
            request.app.state.engine, ctx.principal, ctx.organization_id
        ) as tx:
            return await workflow_may_go_on(tx, request, ctx, run, entry)

    return Segment(
        state=request.app.state,
        ctx=ctx,
        entry=entry,
        run=run,
        account=account,
        still_permitted=still_permitted,
        started_at=started_at,
        start=start,
        held=held,
    )


# --- the proposals of a workflow (spec 021): their routes are in `routes/workflow_proposals.py` ---


async def proposal_model(db: RequestDb, request: Request, *, model_id: str) -> ModelEntry:
    """The model that the person chose for a proposal (FR-4). It receives nothing of a base: the
    rule of the confidential ones applies when the workflow is launched (FR-21). A refusal is
    raised; the caller journals it."""
    decided = await _choice(
        db,
        request,
        proposal.NAME,
        requested_model_id=model_id,
        conversation_model_id=None,
        agent_default_model_id=None,
        confidential=False,
    )
    if isinstance(decided, ModelRefusal):
        raise model_refused(decided)
    return decided.entry


async def proposal_may_go_on(
    db: RequestDb, request: Request, ctx: OrgContext, entry: ModelEntry
) -> bool:
    """Whether `entry` may still be asked, before each call. `AccessLost` without
    `workflows:use`."""
    await organizations.require_open(db)
    if "workflows:use" not in await permissions_now(db, ctx.organization_id, ctx.principal.user_id):
        raise AccessLost
    decided = await _choice(
        db,
        request,
        proposal.NAME,
        requested_model_id=None,
        conversation_model_id=entry.id,
        agent_default_model_id=None,
        confidential=False,
    )
    return isinstance(decided, Decided)


async def _scope_for_model(
    request: Request,
    ctx: OrgContext,
    rag: RagRun,
    entry: ModelEntry,
    attached: search.AttachedTo | None,
) -> tuple[list[UUID], search.AttachedTo | None]:
    """The bases and the files of the question that its model may still be given (spec 008, FR-9;
    spec 017, FR-19): when `entry` is not, or no longer, permitted for confidential content, what is
    confidential NOW is left out. The levels and the rules may have changed while the model was
    writing."""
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
        if attached is not None:
            attached = replace(attached, standard_only=True)
    return [base.knowledge_base_id for base in bases], attached


def _rag_context(request: Request, ctx: OrgContext, rag: RagRun, run: PreparedRun) -> RagContext:
    """The run context of the RAG graph (plan « Contexte d'exécution »): the search and the
    citation check bound to the organization, the user and the bases of the conversation; each call
    is a short transaction of its own, closed before the model is called, and reads the memberships
    again in the SQL (P10). The graph gives the text only (spec 008, FR-8): None for the question
    as written, with its vector already computed; another text is embedded here, no connection
    held. A search that follows a call to the model reads again what may have changed meanwhile: the
    levels of the bases (`_scope_for_model`) and the Drive connection (`drive_access.scope_now`).
    The files attached to the conversation, if any, are searched with its bases (spec 017)."""
    settings: Settings = request.app.state.settings
    engine: AsyncEngine = request.app.state.engine
    user_id = ctx.principal.user_id
    entry, conversation_id, preparing = run.entry, run.thread_id, run.decided.preparing

    scope = rag.drive or drive_access.DriveScope(has_mount=False, state="unavailable")
    attached = (
        # `_start_rag` has asked Google about those taken from a Drive (spec 053).
        search.AttachedTo(conversation_id, drive_checked=True) if rag.files.total else None
    )

    async def alive() -> None:
        async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
            await conversations.require_alive(tx, conversation_id)
            if rag.copilot is not None:
                await _copilot_may_go_on(tx, ctx, request, rag.copilot, entry)
            if run.confidential:
                await require_confidential(tx, request, RAG_NAME, entry)

    searched: Sequence[UUID] = rag.knowledge_base_ids

    async def find(query: str | None) -> list[search.Passage]:
        nonlocal attached, searched
        vector = rag.vector
        if query is not None and vector:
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
            kb_ids, attached = await _scope_for_model(request, ctx, rag, entry, attached)
            searched = kb_ids
            if not kb_ids and attached is None:
                return []
            drive = await drive_access.scope_now(engine, ctx.principal, ctx.organization_id, scope)
        at_once: list[search.Passage] = []
        if attached is not None and rag.files.immediate:  # spec 047: first, and without a vector
            async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
                at_once, total = await search.immediate_passages(
                    tx, user_id, attached, query_text=query or rag.question
                )
            at_once = within_room(at_once, 0.5 if vector else 1.0)
            partly = len(at_once) < total
            rag.partly_read[:] = (
                [AttachmentsPartlyRead(read=len(at_once), total=total)] if partly else []
            )
        if not vector:
            return at_once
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
            attached=attached,
        )
        rag.retrieval.append(retrieval)
        return [*at_once, *retrieval.passages]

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
                attached=attached,
            )

    def sheets() -> AnswerOriginals:
        # Of the bases and the files that this model may still be given: `find` came before.
        return answer_originals(request.app.state, ctx, searched, attached)

    async def about() -> str:
        assert rag.introduced is not None
        async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
            return await configured_agents.introduction(
                tx, ctx, rag.introduced, rag.knowledge_base_ids
            )

    calculator = None
    if rag.calculates:
        calculator = QuestionCalculator(
            request.app.state.calculations,
            sheets,
            request.app.state.clock.now().date(),
            attached=rag.files.tables > 0,
            able="tools" in entry.capabilities,
        )
    return RagContext(
        calculator=calculator,
        about=None if rag.introduced is None else about,
        search=find,
        still_citable=citable,
        top_k=settings.rag_top_k + (search.IMMEDIATE_WHOLE if rag.files.immediate else 0),
        robust=settings.rag_robust_steps,
        record_call=rag.calls.append,
        check_alive=alive,
        instructions=rag.instructions,
        as_table=rag.as_table,
        page=None if rag.copilot is None else rag.copilot.page,
        questions_only=rag.files.pages or rag.copilot is not None,
        preparing=(
            None if preparing is None else _registry(request).model("rag", preparing, run.account)
        ),
    )


@dataclass
class _StreamEnd:
    """How a stream ended, told by its events and written once they are over (`RunStream`):
    "interrupted" unless they told otherwise, because the client went away or because they never
    began."""

    result: RunResult = "interrupted"
    category: ProviderErrorCategory | None = None
    reached: SpendingLimit | None = None
    rag: RagRunUsage | None = None  # of a completed RAG run
    reason: str | None = None


class _FinishedCalls(AsyncCallbackHandler):
    """How many calls to the model a run of `assistant` finished, for the usage log, as for `rag`:
    those of its sub-agents and of its summaries receive the callbacks of the run too."""

    def __init__(self) -> None:
        self.count = 0

    async def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        self.count += 1


def _models_called(run: PreparedRun) -> list[str] | None:
    """Those of an automatic conversation (spec 038, FR-15); None for any other."""
    if not run.decided.automatic:
        return None
    preparing, calls = run.decided.preparing, [] if run.rag is None else run.rag.calls
    prepared = preparing is not None and any(call.preparing for call in calls)
    return [run.entry.id, *([preparing.id] if preparing is not None and prepared else [])]


async def _record_run(
    ctx: OrgContext,
    request: Request,
    clock: Clock,
    agent: RunAgent,
    run: PreparedRun,
    mode: RunMode,
    result: RunResult,
    category: ProviderErrorCategory | None = None,
    rag: RagRunUsage | None = None,
    *,
    calls: _FinishedCalls | None = None,
    reached: SpendingLimit | None = None,
    reason: str | None = None,
    external: ExternalTools | None = None,
) -> None:
    """The usage log entry of a run (FR-29; spec 004, FR-67: with the usage of a RAG run), after
    it: once its account is closed, which alone knows what it cost (spec 013, FR-22). A failure to
    write it is logged, and does not take the user's answer away (the model already answered)."""
    engine: AsyncEngine = request.app.state.engine
    entry = run.entry
    # Already closed by `paying`, unless the page was closed before the run entered it.
    await whatever_happens(run.account.close())
    selection = run.tool_selection
    usage = None
    if selection is not None and selection.had_server:
        calls_count = external.outcome_count if external is not None else 0
        outcomes = external.outcomes if external is not None else []
        if calls_count == 0 and run.confirmation_usage is not None:
            calls_count, outcomes = 1, [run.confirmation_usage]
        usage = model_gateway.ExternalRunUsage(
            selection.server.id if selection.server is not None else None, calls_count, outcomes
        )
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
            cost_micros=run.account.spent_micros,
            model_calls=None if calls is None else calls.count,
            reached=reached,
            reason=reason,
            rag=rag,
            agent_kind=agent.configured_kind,
            agent_version=agent.configured_version,
            external=usage,
            models=_models_called(run),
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


async def _ensure_run_alive(ctx: OrgContext, request: Request, conversation_id: UUID) -> None:
    engine: AsyncEngine = request.app.state.engine
    async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
        await conversations.require_alive(tx, conversation_id)


async def _run_over(
    ctx: OrgContext, request: Request, conversation_id: UUID, exc: Exception
) -> ApiError | None:
    """Why a run that raised `exc` had to stop, whatever it was doing: its conversation was deleted
    (spec 014), or the deletion of its organization is asked (spec 030). None: it failed."""
    try:
        if isinstance(exc, conversations.ConversationGone | OrganizationSuspended):
            raise exc
        await _ensure_run_alive(ctx, request, conversation_id)
    except conversations.ConversationGone:
        return ApiError(404, "conversation_deleted", "Conversation deleted.")
    except OrganizationSuspended as suspended:
        return suspended
    return None


async def _fail_invoke(
    exc: Exception,
    ctx: OrgContext,
    request: Request,
    clock: Clock,
    agent: RunAgent,
    run: PreparedRun,
    rag: RagRunUsage | None = None,
    calls: _FinishedCalls | None = None,
) -> ApiError:
    """A run of `invoke` failed: logged, journaled, and the error to raise. No other model is
    tried (FR-19): the failure is reported as it is."""
    over = await _run_over(ctx, request, run.thread_id, exc)
    if over is not None:
        await _record_run(
            ctx,
            request,
            clock,
            agent,
            run,
            "invoke",
            "stopped",
            rag=rag,
            calls=calls,
            reason=over.code,
        )
        return over
    category = report_failure(ctx, agent, "invoke", run.entry, exc)
    result = _failure_result(category)
    await _record_run(ctx, request, clock, agent, run, "invoke", result, category, rag, calls=calls)
    if category is not None:
        return ApiError(503, "model_unavailable", MODEL_UNAVAILABLE_MESSAGE)
    return ApiError(500, "agent_error", AGENT_ERROR_MESSAGE)


@asynccontextmanager
async def _graph_for_run(
    request: Request,
    ctx: OrgContext,
    name: str,
    entry: ModelEntry,
    account: RunAccount,
    external: ExternalTools | None = None,
    conversation_id: UUID | None = None,
    direct: PreparedRun | None = None,
) -> AsyncIterator[Any]:
    """The graph of (agent, model) for one run, its calls paid by `account`. With a
    `checkpointer` memory (`assistant`), a copy of it with the run's own checkpointer: a dedicated
    connection, set on the run's user and organization, closed when the block ends, whatever the
    end (`conversation_checkpointer`).
    `direct`: the run of a direct answer in a discussion with « Forge » (spec 040), which gives the
    earlier exchanges itself: the graph keeps nothing, and its model is asked for again before each
    call when the discussion is confidential.
    Entered inside the error handling: a graph that cannot be built, or a database that refuses
    the connection, is an agent error like any other."""

    async def alive() -> None:
        if conversation_id is not None:
            await _ensure_run_alive(ctx, request, conversation_id)
        if direct is not None and direct.confidential:
            async with organization_transaction(
                request.app.state.engine, ctx.principal, ctx.organization_id
            ) as tx:
                await require_confidential(tx, request, name, entry)

    graph = _registry(request).get(
        name,
        entry,
        account,
        external=external,
        alive=alive if conversation_id is not None else None,
    )
    spec = agent_spec(request, name)
    if spec.persistence != "checkpointer" or direct is not None:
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
        copilot_page=None if rag.copilot is None else rag.copilot.page is not None,
    )


def _total(tokens: Iterable[int | None]) -> int | None:
    """None as soon as one call gives no count: an unknown total rather than a wrong one."""
    counts = list(tokens)
    known = [count for count in counts if count is not None]
    return sum(known) if len(known) == len(counts) else None


def _rag_usage(rag: RagRun, state: dict[str, Any]) -> RagRunUsage:
    """The usage of a completed RAG run (FR-67): its scope, the passages given to the model (their
    documents, and spec 007: how many by each ranking), the citations kept and removed, the
    outcome. Never a text nor a name, nor an identifier of an attached file (spec 017, FR-27)."""
    passages = state.get("passages", [])
    return replace(
        _rag_scope(rag),
        passage_document_ids=[p.document_id for p in passages if not p.attachment],
        passages=len(passages),
        origins=search.origin_counts(passages),
        citations_kept=len(state["citations"]) + len(state.get("page_excerpts", ())),
        citations_removed=state["citations_removed"],
        outcome=state["outcome"],
        calculation=_calculation_usage(state),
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


def _kept_calculations(state: Any) -> list[KeptCalculation]:
    made = state.get("calculation")
    return made.kept if isinstance(made, Made) else []


def _calculation_failed(state: Any) -> CalculationFailed | None:
    """What the person is told (spec 048, FR-6): nothing when a question that asks for no
    calculation comes with a sheet that cannot be calculated on."""
    failed = state.get("calculation")
    if not isinstance(failed, Failed) or not (failed.asked or any(failed.doubtful)):
        return None
    return CalculationFailed(cause=failed.cause, doubtful=any(failed.doubtful))


def _calculation_usage(state: Any) -> CalculationUsage | None:
    made = state.get("calculation")
    if isinstance(made, Made):
        results = [one.made.result for one in made.all]
        operations = tuple(name for one in results for name in one.operations)
        return CalculationUsage("done", operations, max(one.rows_read for one in results))
    return CalculationUsage(made.cause) if isinstance(made, Failed) else None


async def _append_exchange(
    ctx: OrgContext, request: Request, clock: Clock, run: PreparedRun, rag: RagRun, state: Any
) -> tuple[UUID, list[CitedSource], list[AnswerBlock | GalleryBlock]]:
    """The exchange of a finished RAG run, appended to the conversation's memory in a short
    transaction (references of the citations only, never a passage text); the answer's id, its
    sources as they are sent to this person, and its blocks."""
    engine: AsyncEngine = request.app.state.engine
    async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
        message_id = await conversations.append_exchange(
            tx,
            run.thread_id,
            question=rag.question,
            answer=state["answer"],
            outcome=state["outcome"],
            citations=state["citations"],
            partial_access=rag.partial_access,
            now=clock.now(),
            answer_id=rag.answer_id,
            page=None if rag.copilot is None else rag.copilot.kept,
            page_excerpts=state.get("page_excerpts", ()),
            given_by=rag.given_by,
            calculations=_kept_calculations(state),
        )
        sources = await shown_sources.shown(tx, state["citations"])
        # A browser linked to the copilot opens no image of a document (spec 042).
        gallery = (
            await galleries.of_answer(tx, ctx, state["citations"], state["outcome"])
            if rag.copilot is None
            else []
        )
    # The charts of a verified answer (spec 027), from the passages it cites, then its images (spec
    # 028): never kept.
    truncated = state.get("truncated", False)
    right = {one.n: one.right for one in _kept_calculations(state)}
    charts = blocks_of(state["answer"], state["citations"], state["outcome"], truncated, right)
    return message_id, sources, [*charts, *gallery]


async def _elsewhere(
    ctx: OrgContext, request: Request, rag: RagRun, state: dict[str, Any]
) -> NamedBase | None:
    """Another base to propose for a question of a discussion with « Forge » that found nothing
    (spec 040, FR-7)."""
    if rag.given_by is None or rag.given_by.mode != "question" or state["outcome"] == "answered":
        return None
    if not rag.vector:  # nothing was searched by the sense (spec 047)
        return None
    with suppress(search.SearchFailed):  # the answer is already kept
        async with organization_transaction(
            request.app.state.engine, ctx.principal, ctx.organization_id
        ) as tx:
            return await forge_bases.elsewhere(
                tx,
                ctx,
                request.app.state.settings,
                question=rag.question,
                vector=rag.vector,
                model_id=rag.embedding_model_id,
                searched=rag.knowledge_base_ids,
                found=state.get("passages", []),
            )
    return None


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
        async with paying(run.account):
            graph = _registry(request).get(agent.name, run.entry, run.account)
            context = _rag_context(request, ctx, rag, run)
            state = await graph.ainvoke(_rag_input(rag), config=run.config, context=context)
        message_id, sources, blocks = await _append_exchange(ctx, request, clock, run, rag, state)
    except Exception as exc:
        raise await _fail_invoke(exc, ctx, request, clock, agent, run, _rag_scope(rag)) from None
    usage = _rag_usage(rag, state)
    await _record_run(ctx, request, clock, agent, run, "invoke", "completed", rag=usage)
    return RunResponse(
        thread_id=run.thread_id,
        output=state["answer"],
        model=model_ref(run.entry),
        rag=RagResult(
            outcome=state["outcome"],
            citations=sources,
            partial_access=rag.partial_access,
            message_id=message_id,
            drive_notice=None if rag.drive is None else rag.drive.notice,
            searched_question=state["query"],
            truncated=state.get("truncated", False),
            blocks=blocks,
            calculations=refs_of(_kept_calculations(state)),
            calculation_failed=_calculation_failed(state),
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
    if _spoken_to(request, name).requires_approval:
        raise agent_requires_approval()
    # Committed and connection released by `_prepare` before the model runs: no connection held,
    # no row (session, conversation) locked while it answers.
    run = await _prepare(name, body, ctx, db, clock, request, "invoke")
    if run.rag is not None:
        return await _invoke_rag(RunAgent(name), ctx, clock, request, run, run.rag)
    agent, asked = RunAgent(name), HumanMessage(body.message, id=str(uuid4()))
    result: RunResult = "completed"
    incomplete: IncompleteReason | None = None
    calls = _FinishedCalls()
    reached: SpendingLimit | None = None
    try:
        try:
            # Built inside the error handling: a graph that cannot be built for the decided model
            # is an agent error, logged and journaled like any other (review m2).
            async with (
                paying(run.account),
                _graph_for_run(
                    request, ctx, name, run.entry, run.account, conversation_id=run.thread_id
                ) as graph,
            ):
                state = await graph.ainvoke(
                    {"messages": [asked]},
                    config={**run.config, "callbacks": [calls]},
                    durability="sync",
                )
            await _ensure_run_alive(ctx, request, run.thread_id)
            output = _text(state["messages"][-1])
            incomplete = "max_output" if _is_cut(state["messages"][-1]) else None
        except SpendingRefused as refused:
            # Between two calls, a sub-agent's included: what is written for this message stays. On
            # another connection: LangGraph may have cut a write of a second sub-agent, which
            # closes the one of the run.
            await _ensure_run_alive(ctx, request, run.thread_id)
            async with _graph_for_run(request, ctx, name, run.entry, run.account) as graph:
                output = _written_after(asked, await kept_messages(graph, run.config))
            result, incomplete, reached = "stopped", "spending_limit", refused.limit
    except Exception as exc:
        raise await _fail_invoke(exc, ctx, request, clock, agent, run, calls=calls) from None
    await _record_run(
        ctx, request, clock, agent, run, "invoke", result, calls=calls, reached=reached
    )
    return RunResponse(
        thread_id=run.thread_id,
        output=output,
        model=model_ref(run.entry),
        incomplete=incomplete,
    )


def _is_cut(message: BaseMessage) -> bool:
    """Whether the last message of `assistant` was stopped by its maximum length (FR-13)."""
    return isinstance(message, AIMessage) and stopped_by_maximum(message)


def _written_after(asked: HumanMessage, messages: Sequence[BaseMessage]) -> str:
    """The texts that `assistant` wrote for the message `asked`: "" when it had written none, never
    those of an earlier message."""
    ids = [message.id for message in messages]
    since = messages[ids.index(asked.id) :] if asked.id in ids else []
    texts = [_text(message) for message in since if isinstance(message, AIMessage)]
    return "\n\n".join(text for text in texts if text.strip())


@router.post("/{name}/stream", name="stream_agent")
async def stream(
    name: str,
    body: RunRequest,
    ctx: AgentsUse,
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
) -> EventSourceResponse:
    if _spoken_to(request, name).requires_approval:
        if name == missions.AGENT_NAME:
            return await _stream_mission(body, ctx, db, clock, request)
        return await _stream_plan(name, body, ctx, db, clock, request)
    # Database work done here, before the response: the generator below never touches `db` (the
    # usage log is written by a transaction of its own, after the run).
    run = await _prepare(name, body, ctx, db, clock, request, "stream")
    agent = RunAgent(name, forge=body.forge)
    if run.rag is not None:
        return _rag_response(agent, ctx, clock, request, run, run.rag)
    if run.direct is not None:
        messages = {"messages": run.direct.messages()}
        return _assistant_response(agent, ctx, clock, request, run, messages, "stream")
    return _assistant_response(
        agent,
        ctx,
        clock,
        request,
        run,
        {"messages": [{"role": "user", "content": body.message}]},
        "stream",
    )


@asynccontextmanager
async def _external_for_run(
    request: Request, ctx: OrgContext, run: PreparedRun
) -> AsyncIterator[ExternalTools | None]:
    selection = run.tool_selection
    if selection is None or selection.server is None or selection.notice is not None:
        yield None
        return
    service: ToolServers = request.app.state.tool_servers
    async with service.external_run(ctx, selection.server) as external:
        yield external


async def _append_direct(
    ctx: OrgContext, request: Request, clock: Clock, run: PreparedRun, said: Sequence[str]
) -> None:
    """The exchange of a direct answer, appended to its discussion with « Forge » (spec 040): the
    text as it was shown."""
    direct, engine = run.direct, request.app.state.engine
    assert direct is not None
    async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
        await conversations.append_exchange(
            tx,
            run.thread_id,
            question=direct.question,
            answer="".join(said),
            outcome="unsourced",
            citations=[],
            partial_access=None,
            now=clock.now(),
            answer_id=direct.answer_id,
            given_by=conversations.GivenBy("direct", run.entry.id),
        )


def _assistant_response(
    agent: RunAgent,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    run: PreparedRun,
    graph_input: Any,
    mode: RunMode,
) -> EventSourceResponse:
    metadata, end, calls = _metadata(run), _StreamEnd(), _FinishedCalls()
    external_usage: ExternalTools | None = None
    direct, said = run.direct, list[str]()
    if direct is not None:
        metadata["answer_id"] = str(direct.answer_id)
    response: RunStream

    async def events() -> AsyncGenerator[dict[str, str]]:
        nonlocal external_usage
        cut = False
        pending: ConfirmationEvent | None = None
        yield sse("metadata", metadata)
        try:
            # Built inside the error handling (review m2): a graph that cannot be built, or a
            # checkpointer that cannot connect, is an `error` event `agent_error`, journaled
            # like any other failure of the run. The run's checkpointer connection is closed
            # when this block ends, also by a cancellation (the client went away).
            async with paying(run.account), _external_for_run(request, ctx, run) as external:
                external_usage = external
                selection = run.tool_selection
                if selection is not None and (selection.notice is not None or external is None):
                    yield sse(
                        "notice",
                        {
                            "code": "external_tools_unavailable",
                            "reason": selection.notice or "unreachable",
                        },
                    )
                async with (
                    _graph_for_run(
                        request,
                        ctx,
                        agent.name,
                        run.entry,
                        run.account,
                        external,
                        conversation_id=run.thread_id,
                        direct=None if direct is None else run,
                    ) as graph,
                    aclosing(
                        graph.astream(
                            graph_input,
                            config={**run.config, "callbacks": [calls]},
                            stream_mode=["messages", "values", "custom"],
                            durability="sync" if direct is None else None,
                        )
                    ) as chunks,
                ):
                    async for stream_mode, chunk in chunks:
                        if stream_mode == "values":
                            cut = _is_cut(chunk["messages"][-1])  # the last one tells
                            continue
                        if stream_mode == "custom":
                            if chunk.get("event") == "external_call":
                                yield sse("external_call", chunk["data"])
                            continue
                        msg, meta = chunk
                        # Only the top-level agent's tokens are shown; sub-agent tokens
                        # (nested namespaces) stay internal.
                        if meta.get("checkpoint_ns", "").count("|") > 0:
                            continue
                        if isinstance(msg, AIMessageChunk):
                            for part in msg.tool_call_chunks or []:
                                part_name = part.get("name")
                                if part_name and not part_name.startswith("ext_"):
                                    yield sse("tool", {"name": part_name, "status": "start"})
                            if text := _text(msg):
                                said.append(text)
                                yield sse("token", {"text": text})
                        elif isinstance(msg, AIMessage):
                            # A whole message: the model did not stream (« Comportement de
                            # l'agent »). LangGraph sends it only when no chunk of it was streamed:
                            # never twice.
                            for call in msg.tool_calls:
                                if not call["name"].startswith("ext_"):
                                    yield sse("tool", {"name": call["name"], "status": "start"})
                            if text := _text(msg):
                                said.append(text)
                                yield sse("token", {"text": text})
                        elif isinstance(msg, ToolMessage):
                            # Nothing of its text, an error included (spec 026, FR-13).
                            status = "skipped" if msg.status == "error" else "end"
                            if not (msg.name or "").startswith("ext_"):
                                yield sse("tool", {"name": msg.name, "status": status})
                    if external is not None:
                        snapshot = await graph.aget_state(run.config)
                        if snapshot.interrupts:
                            if len(snapshot.interrupts) != 1:
                                raise RuntimeError("Unexpected concurrent external interruptions")
                            async with organization_transaction(
                                request.app.state.engine, ctx.principal, ctx.organization_id
                            ) as tx:
                                pending = await tool_confirmations.create(
                                    tx,
                                    run.thread_id,
                                    external,
                                    snapshot.interrupts[0].value,
                                    clock.now(),
                                )
            await _ensure_run_alive(ctx, request, run.thread_id)
            if direct is not None:
                await _append_direct(ctx, request, clock, run, said)
            end.result = "awaiting_confirmation" if pending is not None else "completed"
            if pending is not None:
                yield sse("confirmation", pending.model_dump(mode="json"))
            elif cut:
                yield sse("notice", {"code": "answer_truncated"})
            # Spec 065. After an agreement, the text goes on from an earlier run: its lines are not
            # those of this one.
            if pending is None and isinstance(graph_input, dict):
                asked = [m.text for m in graph_input["messages"] if isinstance(m, HumanMessage)]
                if charts := direct_blocks("".join(said), "\n".join(asked), cut):
                    yield sse("blocks", {"blocks": [one.model_dump(mode="json") for one in charts]})
        except SpendingRefused as refused:
            # Between two calls, a sub-agent's included: what is shown stays (FR-12).
            over = await _run_over(ctx, request, run.thread_id, refused)
            if over is not None:
                end.result, end.reason = "stopped", over.code
                yield sse("error", {"code": over.code, "message": over.message})
                yield sse("done", {})
                return
            end.result, end.reached = "stopped", refused.limit
            if direct is not None and said:
                await _append_direct(ctx, request, clock, run, said)
            told = spending_refusal(
                refused, free_model_available=run.decided.free_model_available
            ).model_dump(mode="json", exclude_none=True)
            yield sse("notice", {"code": "spending_limit_reached", "spending": told})
        except RunClosed as closed:
            end.result = "stopped"
            yield sse("error", {"code": closed.code, "message": closed.message})
        except Exception as exc:
            over = await _run_over(ctx, request, run.thread_id, exc)
            if over is not None:
                end.result, end.reason = "stopped", over.code
                yield sse("error", {"code": over.code, "message": over.message})
                yield sse("done", {})
                return
            end.category = report_failure(ctx, agent, mode, run.entry, exc)
            end.result = _failure_result(end.category)
            code = "agent_error" if end.category is None else "model_unavailable"
            message = AGENT_ERROR_MESSAGE if end.category is None else MODEL_UNAVAILABLE_MESSAGE
            yield sse("error", {"code": code, "message": message})
        yield sse("done", {})

    async def write_end() -> None:
        try:
            if direct is not None and not response.done_delivered:
                async with organization_transaction(
                    request.app.state.engine, ctx.principal, ctx.organization_id
                ) as tx:
                    await conversations.mark_discarded(tx, run.thread_id, [direct.answer_id])
        finally:
            await _record_run(
                ctx,
                request,
                clock,
                agent,
                run,
                mode,
                end.result,
                end.category,
                calls=calls,
                reached=end.reached,
                reason=end.reason,
                external=external_usage,
            )

    response = RunStream(events(), write_end)
    return response


async def _reject_confirmation(
    db: RequestDb,
    row: RowMapping,
    error: ApiError,
    model_id: str,
    catalog: Catalog,
    clock: Clock,
    *,
    status: tool_confirmations.DecisionStatus | None = None,
) -> NoReturn:
    if status is not None:
        await tool_confirmations.consume(db, row["id"], status, clock.now())
    details = _run_refusal_details(RunAgent("assistant"), model_id, catalog, "confirmation", error)
    details.update(
        tool_server_id=str(row["server_id"]) if row["server_id"] else None,
        tool_calls=1,
        tool_1_name=row["tool_name"],
        tool_1_kind="action",
        tool_1_outcome="expired" if status == "expired" else "withdrawn",
    )
    await audit.record(
        db,
        action="agent.run",
        outcome="denied",
        now=clock.now(),
        target_type="agent",
        target_id="assistant",
        details=details,
    )
    await db.commit_and_raise(error)


@confirmation_router.post("/{confirmation_id}", name="decide_tool_confirmation")
async def decide_tool_confirmation(
    confirmation_id: UUID,
    body: ConfirmationDecision,
    ctx: AgentsUse,
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
) -> EventSourceResponse:
    row = await tool_confirmations.locked(db, confirmation_id)
    thread_id, model_id = await conversations.find(
        db,
        row["conversation_id"],
        "assistant",
        ctx=ctx,
        now=clock.now(),
        retention_days=request.app.state.settings.conversation_retention_days,
    )
    catalog: Catalog = request.app.state.catalog
    if row["status"] != "pending":
        await _reject_confirmation(
            db,
            row,
            ApiError(409, "confirmation_closed", "Confirmation is closed."),
            model_id,
            catalog,
            clock,
        )
    if row["expires_at"] <= clock.now():
        await _reject_confirmation(
            db,
            row,
            ApiError(409, "confirmation_expired", "Confirmation has expired."),
            model_id,
            catalog,
            clock,
            status="expired",
        )

    server_id, _ = await conversations.tool_server_of(db, thread_id)
    service: ToolServers = request.app.state.tool_servers
    server: ToolServerAdmin | None = None
    if server_id is not None and server_id == row["server_id"]:
        try:
            server = await service.for_run(db, server_id, lock=False)
        except ApiError as error:
            if error.code != "tool_server_not_found":
                raise
    permitted = server is not None and service.available and server.is_ready
    if body.decision == "approve":
        valid = (
            permitted
            and server is not None
            and any(
                tool.name == row["tool_name"]
                and tool.open
                and tool.kind == "action"
                and tool.fingerprint == row["fingerprint"]
                for tool in server.tools
            )
        )
        if not valid:
            await _reject_confirmation(
                db,
                row,
                ApiError(409, "confirmation_withdrawn", "Confirmation is no longer available."),
                model_id,
                catalog,
                clock,
                status="withdrawn",
            )
    agent = RunAgent("assistant")
    decided = await _decided(
        db,
        clock,
        request,
        "confirmation",
        agent,
        requested_model_id=None,
        conversation_model_id=model_id,
        confidential=server is not None and server.level == "confidential",
    )
    config = _config(ctx, thread_id)
    with _opening(ctx, agent, "confirmation", decided.entry):
        async with _graph_for_run(
            request, ctx, agent.name, decided.entry, run_account(request.app.state, ctx)
        ) as graph:
            snapshot = await graph.aget_state(config)
            if len(snapshot.interrupts) != 1 or not tool_confirmations.matches_pause(
                row, snapshot.interrupts[0].value
            ):
                await _reject_confirmation(
                    db,
                    row,
                    ApiError(409, "confirmation_withdrawn", "Confirmation is no longer available."),
                    model_id,
                    catalog,
                    clock,
                    status="withdrawn",
                )
            size = INSTRUCTIONS_BYTES + input_bytes(snapshot.values.get("messages", []))
        if permitted and server is not None:
            size += reserved_external_bytes(server)
        if body.decision == "approve":
            # Bound the result that may be added before the model's first resumed turn.
            size += service.limits.max_result_chars * 6 + 512
        consumed = await tool_confirmations.consume(
            db,
            confirmation_id,
            "approved" if body.decision == "approve" else "refused",
            clock.now(),
        )
        if not consumed:
            raise ApiError(409, "confirmation_closed", "Confirmation is closed.")
        account = await _open_account(
            db, ctx, clock, request, "confirmation", agent, decided, size, answer=False
        )
        await db.release()
    selection = ToolSelection(
        True, server, None if permitted else "removed" if server is None else "not_allowed"
    )
    run = PreparedRun(
        decided,
        thread_id,
        config,
        account,
        tool_selection=selection,
        confirmation_usage=ExternalUsage(
            row["tool_name"],
            "action",
            "withdrawn" if body.decision == "approve" else "refused_by_person",
        ),
    )
    command: Command[Any] = Command(
        resume={
            "tool_call_id": row["tool_call_id"],
            "decision": body.decision,
            "fingerprint": row["fingerprint"],
            "arguments_digest": row["arguments_digest"],
        }
    )
    return _assistant_response(agent, ctx, clock, request, run, command, "confirmation")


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
    return _rag_response(agent, ctx.org, clock, request, run, run.rag)


@configured_router.post("/{agent_id}/draft/stream", name="stream_configured_agent_trial")
async def stream_trial(
    body: ConfiguredRunRequest,
    ctx: AgentManaged,
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
) -> EventSourceResponse:
    """Spec 015 (FR-11): a message of the owner to their draft, in its only trial. Without
    `thread_id`, a new trial takes the place of the one before."""
    agent, run = await _prepare_configured(
        body, ctx.org, ctx.agent_id, db, clock, request, trial=True
    )
    assert run.rag is not None
    return _rag_response(agent, ctx.org, clock, request, run, run.rag)


def _metadata(run: PreparedRun) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "thread_id": str(run.thread_id),
        "model": model_ref(run.entry).model_dump(),
    }
    selection = run.tool_selection
    if selection is not None and selection.had_server:
        server = selection.server
        metadata["tool_server"] = (
            None
            if server is None
            else ToolServerMetadata(id=server.id, name=server.name, host=server.host).model_dump(
                mode="json"
            )
        )
    return metadata


def stream_copilot(
    ctx: OrgContext, clock: Clock, request: Request, run: PreparedRun
) -> EventSourceResponse:
    """Spec 042: the events of the RAG agent; `final` is a `CopilotFinal`."""
    assert run.rag is not None  # `prepare_copilot`
    return _rag_response(RunAgent(RAG_NAME), ctx, clock, request, run, run.rag)


def _rag_response(
    agent: RunAgent,
    ctx: OrgContext,
    clock: Clock,
    request: Request,
    run: PreparedRun,
    rag: RagRun,
) -> EventSourceResponse:
    end = _StreamEnd()
    response: RunStream

    async def write_end() -> None:
        try:
            if not response.done_delivered:
                engine: AsyncEngine = request.app.state.engine
                async with organization_transaction(
                    engine, ctx.principal, ctx.organization_id
                ) as tx:
                    await conversations.mark_discarded(tx, run.thread_id, [rag.answer_id])
        finally:
            usage = end.rag or _rag_scope(rag)
            await _record_run(
                ctx,
                request,
                clock,
                agent,
                run,
                "stream",
                end.result,
                end.category,
                usage,
                reason=end.reason,
            )

    response = RunStream(_rag_events(agent, ctx, clock, request, run, rag, end), write_end)
    return response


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
    end: _StreamEnd,
) -> AsyncGenerator[dict[str, str]]:
    """The events of a streamed RAG run (module docstring; plan « Événements SSE »). The graph,
    built inside the error handling, streams its steps (`custom`), the fragments of its model
    (`messages`, node `generate` only) and its state (`values`: the
    last one is the final state). Once it is over, the exchange is appended to the conversation's
    memory, then `final` gives the verified answer. `end` is told how the run ended.

    A person who stops between the two sees no answer, though it is saved: they know its id from
    `metadata`, and their next questions leave it out (spec 025, `conversations.history`)."""
    yield sse("metadata", {**_metadata(run), "answer_id": str(rag.answer_id)})
    if rag.files.not_ready:  # spec 017, FR-13: they are not read for this question
        yield sse("notice", AttachmentsNotReady(count=rag.files.not_ready).model_dump())
    if rag.partial_access is not None:
        yield sse("notice", {"code": "partial_access", **rag.partial_access.model_dump()})
    warned = False

    def drive_warning() -> list[dict[str, str]]:
        """The notice of the Drive side, once: known before the graph, or found by the search when
        the access was withdrawn at Google (spec 006, T077)."""
        nonlocal warned
        if warned or rag.drive is None or rag.drive.notice is None:
            return []
        warned = True
        return [sse("notice", {"code": "drive_excluded", "reason": rag.drive.notice})]

    for warning in drive_warning():
        yield warning
    try:
        state: dict[str, Any] = {}
        async with paying(run.account):
            graph = _registry(request).get(agent.name, run.entry, run.account)
            chunks = graph.astream(
                _rag_input(rag),
                config=run.config,
                context=_rag_context(request, ctx, rag, run),
                stream_mode=["messages", "custom", "values"],
            )
            async with aclosing(chunks):
                async for stream_mode, chunk in chunks:
                    for warning in drive_warning():
                        yield warning
                    if stream_mode == "values":
                        state = chunk
                    elif stream_mode == "custom":
                        if chunk.get("event") == "step":
                            yield sse("step", chunk["data"])
                    elif text := _generation_text(*chunk):
                        yield sse("token", {"text": text})
        for partly in rag.partly_read:
            yield sse("notice", partly.model_dump())
        if (failed := _calculation_failed(state)) is not None:
            yield sse("notice", failed.model_dump())
        message_id, sources, blocks = await _append_exchange(ctx, request, clock, run, rag, state)
        end.rag, end.result = _rag_usage(rag, state), "completed"
        final = RagFinal(
            text=state["answer"],
            outcome=state["outcome"],
            citations=sources,
            message_id=message_id,
            searched_question=state.get("query"),
            truncated=state.get("truncated", False),
            blocks=blocks,
            calculations=refs_of(_kept_calculations(state)),
            elsewhere=await _elsewhere(ctx, request, rag, state),
        )
        if rag.copilot is not None:
            final = CopilotFinal(**dict(final), page_excerpts=list(state.get("page_excerpts", ())))
        yield sse("final", final.model_dump(mode="json"))
    except RunClosed as closed:
        end.result = "stopped"
        yield sse("error", {"code": closed.code, "message": closed.message})
    except Exception as exc:
        over = await _run_over(ctx, request, run.thread_id, exc)
        if over is not None:
            end.result, end.reason = "stopped", over.code
            yield sse("error", {"code": over.code, "message": over.message})
            yield sse("done", {})
            return
        end.category = report_failure(ctx, agent, "stream", run.entry, exc)
        end.result = _failure_result(end.category)
        code = "agent_error" if end.category is None else "model_unavailable"
        message_text = AGENT_ERROR_MESSAGE if end.category is None else MODEL_UNAVAILABLE_MESSAGE
        yield sse("error", {"code": code, "message": message_text})
    yield sse("done", {})
