import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from functools import partial

import anyio
import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agents.capabilities import actions
from app.agents.capabilities import registry as capabilities
from app.agents.registry import AgentRegistry
from app.api.following import RunsAtWork
from app.api.regular_runs import RegularRuns
from app.api.routes import (
    activity,
    agent_guide,
    agents,
    analyses,
    applications,
    attachments,
    audit,
    auth,
    choices,
    configured_agents,
    conversations,
    copilot,
    copilot_actions,
    data_sources,
    documents,
    drive,
    drive_mounts,
    email_rules,
    forge,
    health,
    invitations,
    knowledge_bases,
    members,
    methods,
    mission_emails,
    missions,
    organizations,
    photo_readings,
    previews,
    public_data,
    regular_tasks,
    search,
    spending,
    support,
    tool_servers,
    workflow_proposals,
    workflow_runs,
    workflows,
)
from app.api.routes import models as model_rules  # `models` is create_app's model factory
from app.auth.google import GoogleOIDCProvider
from app.calculation.process import Calculator, CalculatorProcess
from app.core.aio import ensure_selector_event_loop
from app.core.clock import Clock, SystemClock
from app.core.config import Settings, get_settings
from app.core.errors import add_error_handlers
from app.core.llm import PLATFORM_CATALOG, Catalog, get_chat_model
from app.core.llm.factory import ModelFactory
from app.core.security_log import (
    RedactQueryFilter,
    hide_contents,
    hide_request_addresses,
    install_secret_redaction,
)
from app.data_sources.client import DataReader
from app.db.engine import create_engine
from app.drive.calendar import CalendarClient
from app.drive.export import GoogleExport
from app.drive.gmail import GmailClient
from app.drive.gmail_send import GmailSend
from app.drive.log import warn_if_drive_unavailable
from app.drive.transport import GoogleOnlyTransport
from app.ingestion.embedder import Embedder
from app.ingestion.embedding_service import EmbeddingClient
from app.ingestion.rerank_service import RerankClient
from app.public_data.client import PublicData
from app.services.calculations import Calculations
from app.services.calendar_connections import CalendarConnections
from app.services.data_sources import DataSourceService
from app.services.drive_connections import DriveConnections
from app.services.drive_export_connections import DriveExportConnections
from app.services.immediate_reading import ImmediateReading, Reads, child
from app.services.mail_connections import MailConnections
from app.services.mail_sending_connections import MailSendingConnections
from app.services.rerank import Reranker
from app.services.storage import OriginalStore
from app.services.tool_servers import ToolServers
from app.tool_servers.limits import ToolLimits
from app.tool_servers.network import Resolver, resolve_host
from app.tool_servers.secrets import DatabasePasswordCipher, SecretCipher
from app.web.engine import BraveEngine, Engine
from app.web.fetch import Fetcher

GOOGLE_TIMEOUT = httpx.Timeout(10.0)


def install_access_log_redaction() -> None:
    """uvicorn's access log would print `/api/auth/callback?code=…&state=…`: hide the query string
    of `/api/auth/*` (FR-41) and `/api/drive/*` (spec 006). Idempotent; done at startup, after
    uvicorn configured its loggers."""
    access_logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactQueryFilter) for f in access_logger.filters):
        access_logger.addFilter(RedactQueryFilter())


def validate_platform_default_model(catalog: Catalog, settings: Settings) -> None:
    """R7, FR-9: `LLM_MODEL` must name an entry of the catalog that is not retired."""
    usable = ", ".join(entry.id for entry in catalog.entries if not entry.retired)
    entry = catalog.get(settings.llm_model)
    if entry is None:
        raise RuntimeError(
            f"LLM_MODEL={settings.llm_model!r} is not in the model catalog "
            f"(app/core/llm/catalog.py). Valid ids: {usable}."
        )
    if entry.retired:
        raise RuntimeError(
            f"LLM_MODEL={settings.llm_model!r} is a retired model. Valid ids: {usable}."
        )


def create_app(
    models: ModelFactory | None = None,
    *,
    settings: Settings | None = None,
    catalog: Catalog | None = None,
    http_transport: httpx.AsyncBaseTransport | None = None,
    clock: Clock | None = None,
    store: OriginalStore | None = None,
    embedder: Embedder | None = None,
    reranker: Reranker | None = None,
    mcp_resolver: Resolver = resolve_host,
    mcp_transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
    mcp_limits: ToolLimits | None = None,
    calculator: Calculator | None = None,
    immediate_reader: Reads | None = None,
    web_engine: Engine | None = None,
    web_fetcher: Callable[[], Fetcher] | None = None,
    public_data_source: PublicData | None = None,
) -> FastAPI:
    """App factory. Tests pass fake `models` (a factory `ModelEntry -> BaseChatModel`), a test
    `catalog`, test `settings`, a fake `clock`, an `http_transport` that simulates Google, a
    `store` of the originals in a temporary directory, a fake `embedder`, a `reranker`, a
    `calculator` and an `immediate_reader` that work in this process (specs 035 and 047), and a
    `web_engine` and a `web_fetcher` for sites that do not exist (spec 037), and a
    `public_data_source` that is not the real one (spec 051).
    Production builds
    everything from the environment (`get_chat_model`, `PLATFORM_CATALOG`, `ORIGINALS_DIR` and
    `STAGING_DIR`, and `EmbeddingClient`: the client of the embedding service, which loads no
    model and connects to the service only when a question is asked, plan P20).

    `app.state` holds `settings`, `catalog`, `clock`, `http_transport`, `store` and `embedder` from
    creation,
    and `engine`, `identity_provider` (Google, through an `httpx.AsyncClient` on `http_transport`),
    `drive` (everyone's Drive connection, spec 006, through its own client limited to Google's
    hosts), `drive_export` (everyone's authorization to send a result, spec 022, on the same
    client), `google_export` (the creations of a sending, spec 022, on that client too) and
    `registry` while the lifespan runs. No model is built at startup: the registry
    builds each one on first use; the lifespan purges the old staging files of the store (plan P3).
    """
    settings = settings or get_settings()
    catalog = catalog or PLATFORM_CATALOG
    if settings.context_cache:
        catalog = catalog.cached()
    model_factory: ModelFactory = models or partial(get_chat_model, settings=settings)
    docs = settings.environment == "dev"  # outside dev, no exposed function beyond the API (R9)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ensure_selector_event_loop()
        # At startup, not at import: `app = create_app()` must import with any `.env`.
        capabilities.check(capabilities.CAPABILITIES)  # spec 033, FR-1
        actions.check_actions(actions.ACTIONS, actions.SCREENS)  # spec 040, FR-12
        validate_platform_default_model(catalog, settings)
        install_access_log_redaction()
        hide_request_addresses()
        hide_contents()
        install_secret_redaction(settings)  # spec 003, FR-27: no key in our logs
        warn_if_drive_unavailable(settings)  # spec 006, FR-6: never fails the startup
        # Spec 004 (plan P3): the staging files of uploads cut short by a stop, older than an hour.
        await anyio.to_thread.run_sync(app.state.store.purge_staging, app.state.clock.now())
        app.state.engine = create_engine(settings)
        google_http = httpx.AsyncClient(transport=http_transport, timeout=GOOGLE_TIMEOUT)
        drive_http = httpx.AsyncClient(
            transport=GoogleOnlyTransport(http_transport),
            timeout=httpx.Timeout(settings.drive_request_timeout_seconds),
        )
        try:
            app.state.drive = DriveConnections(
                app.state.engine, settings, drive_http, app.state.clock
            )
            app.state.drive_export = DriveExportConnections(
                app.state.engine, settings, app.state.drive.oauth, app.state.clock
            )
            app.state.mail = MailConnections(
                app.state.engine, settings, app.state.drive.oauth, app.state.clock
            )
            app.state.calendar = CalendarConnections(
                app.state.engine, settings, app.state.drive.oauth, app.state.clock
            )
            app.state.mail_sending = MailSendingConnections(  # spec 041
                app.state.engine, settings, app.state.drive.oauth, app.state.clock
            )
            # Spec 022 (plan P5): the creations of the sending of a result, on the same client.
            app.state.gmail = GmailClient(drive_http)
            app.state.calendar_client = CalendarClient(drive_http)  # spec 029
            app.state.google_export = GoogleExport(drive_http)
            app.state.gmail_send = GmailSend(drive_http)  # spec 041
            app.state.identity_provider = GoogleOIDCProvider(settings, google_http, app.state.clock)
            app.state.tool_servers = ToolServers(
                app.state.engine,
                settings,
                app.state.clock,
                cipher=app.state.tool_secret_cipher,
                limits=app.state.tool_limits,
                resolver=mcp_resolver,
                transport_factory=mcp_transport_factory,
            )
            app.state.data_sources = DataSourceService(  # spec 052
                app.state.engine,
                settings,
                app.state.clock,
                cipher=DatabasePasswordCipher.from_settings(settings),
                reader=DataReader(settings),
            )
            app.state.registry = AgentRegistry(
                model_factory,
                missions=settings.missions_enabled,
                summary_tokens=settings.context_summary_tokens,
            )
            if settings.missions_enabled and settings.regular_tasks_every_seconds > 0:
                app.state.regular_runs.start(settings.regular_tasks_every_seconds)
            yield
        finally:
            await app.state.regular_runs.close()  # before the Missions that it starts
            await app.state.runs_at_work.close()  # their end is written: before the engine
            await app.state.immediate_reading.close()
            await drive_http.aclose()
            await google_http.aclose()
            await app.state.engine.dispose()

    app = FastAPI(
        title=settings.app_name,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.settings = settings
    app.state.runs_at_work = RunsAtWork()  # spec 059
    app.state.regular_runs = RegularRuns(app)  # spec 063
    app.state.tool_limits = mcp_limits if mcp_limits is not None else ToolLimits()
    app.state.tool_secret_cipher = SecretCipher.from_settings(settings)
    app.state.catalog = catalog
    app.state.clock = clock or SystemClock()
    app.state.http_transport = http_transport  # None = httpx's default (real network)
    # Nothing is read or written on disk before the lifespan (construction resolves the paths).
    app.state.store = store or OriginalStore.from_settings(settings)
    app.state.embedder = embedder if embedder is not None else EmbeddingClient(settings)
    # One child at a time, started when something is calculated (spec 035).
    app.state.calculations = Calculations(calculator or CalculatorProcess(), settings)
    # One child too, for the files read during their upload (spec 047).
    app.state.immediate_reading = ImmediateReading(
        immediate_reader or child(settings, app.state.clock), settings
    )
    # Without the key of a search engine, the web is not available (spec 037, FR-16).
    key = settings.web_search_api_key
    app.state.web_engine = web_engine or (BraveEngine(key) if key is not None else None)
    app.state.web_fetcher = web_fetcher or Fetcher
    app.state.public_data = public_data_source or PublicData(app.state.clock)  # spec 051
    app.state.reranker = reranker
    if reranker is None and settings.rerank_enabled:
        app.state.reranker = RerankClient(settings)
    add_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(organizations.router, prefix="/api")
    app.include_router(members.router, prefix="/api")
    app.include_router(invitations.router, prefix="/api")
    app.include_router(audit.router, prefix="/api")
    app.include_router(support.router, prefix="/api")
    app.include_router(spending.router, prefix="/api")
    app.include_router(tool_servers.router, prefix="/api")
    app.include_router(model_rules.router, prefix="/api")
    app.include_router(agents.router, prefix="/api")
    app.include_router(agents.confirmation_router, prefix="/api")
    app.include_router(choices.router, prefix="/api")
    app.include_router(forge.router, prefix="/api")
    app.include_router(analyses.router, prefix="/api")
    app.include_router(missions.router, prefix="/api")
    app.include_router(regular_tasks.router, prefix="/api")
    app.include_router(mission_emails.router, prefix="/api")
    app.include_router(email_rules.router, prefix="/api")
    app.include_router(configured_agents.router, prefix="/api")
    app.include_router(agents.configured_router, prefix="/api")
    app.include_router(methods.router, prefix="/api")
    app.include_router(workflows.router, prefix="/api")
    app.include_router(workflow_runs.router, prefix="/api")
    app.include_router(workflow_proposals.router, prefix="/api")
    app.include_router(conversations.router, prefix="/api")
    app.include_router(copilot.router, prefix="/api")
    app.include_router(copilot_actions.router, prefix="/api")
    app.include_router(attachments.router, prefix="/api")
    app.include_router(photo_readings.router, prefix="/api")
    app.include_router(public_data.router, prefix="/api")
    app.include_router(data_sources.router, prefix="/api")
    app.include_router(activity.router, prefix="/api")
    app.include_router(applications.router, prefix="/api")
    app.include_router(agent_guide.router, prefix="/api")
    app.include_router(previews.router, prefix="/api")
    # `/knowledge-bases/search` before `/knowledge-bases/{kb_id}` (plan « Contrat API », RP20).
    app.include_router(search.router, prefix="/api")
    app.include_router(drive_mounts.router, prefix="/api")
    app.include_router(knowledge_bases.router, prefix="/api")
    app.include_router(documents.router, prefix="/api")
    app.include_router(drive.router, prefix="/api")
    return app


app = create_app()
