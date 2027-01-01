"""Shared fixtures. Tests NEVER call a real LLM: use `fake_models()` / `FakeModels`
(`tests/fakes/models.py`), the test catalog (`tests/fakes/catalog.py`) and, to see the request a
real client sends, `FakeProviderServer` (`tests/fakes/provider_server.py`).

Database tests run against the `forge_test` database of the Docker `db` service. They never
skip: if Postgres is unreachable they fail and tell you to start it.

Windows: psycopg's async API refuses the default Proactor loop. Async tests run on a selector loop
(`pytest_asyncio_loop_factories` below) and `client_for` gives `TestClient` a selector loop.
"""

import asyncio
import os
import socket
import sys
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import psycopg
import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.language_models import LanguageModelInput
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import Runnable
from langchain_core.utils.function_calling import convert_to_openai_tool
from psycopg import sql
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from app.agents.choice import reader
from app.calculation.process import InPlace
from app.core.aio import selector_loop_factory
from app.core.config import Settings
from app.core.llm import Catalog
from app.db import tables
from app.db.context import RequestDb, request_transaction
from app.db.engine import create_engine
from app.ingestion.embedder import Embedder
from app.main import create_app
from app.services import immediate_reading
from app.services.rerank import Reranker
from app.services.storage import OriginalStore
from tests.fakes.catalog import TEST_CATALOG, TEST_KEYS
from tests.fakes.clock import FakeClock
from tests.fakes.drive import FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.google import CLIENT_ID, CLIENT_SECRET, GMAIL_ACCOUNT, FakeGoogle, GoogleAccount
from tests.fakes.models import FakeModels, fake_models
from tests.fakes.public_data import FakePublicData, source_of

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent

if sys.platform == "win32":
    # pytest-asyncio 1.5 hook (spec 001 T001): every async test and fixture runs on a selector
    # loop. Defined on Windows only, because the hook must never return None.
    def pytest_asyncio_loop_factories(
        config: pytest.Config, item: pytest.Item
    ) -> dict[str, Callable[[], asyncio.AbstractEventLoop]]:
        return {"selector": selector_loop_factory}


class NetworkBlockedError(RuntimeError):
    """Raised when a test tries to open a connection outside the loopback (AC-58)."""


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def _refuse_non_loopback(address: Any) -> None:
    # AF_INET (host, port) and AF_INET6 (host, port, flowinfo, scope_id). Other families (e.g.
    # AF_UNIX paths) are local by nature.
    if isinstance(address, tuple) and address and isinstance(address[0], str):
        host = address[0]
        if host not in LOOPBACK_HOSTS:
            raise NetworkBlockedError(
                f"Outbound network access is blocked in tests: connection to {host!r} refused "
                f"(allowed: {', '.join(sorted(LOOPBACK_HOSTS))}). Fake Google with "
                "httpx.MockTransport, the models with fake_models() / FakeModels, and a provider "
                "with FakeProviderServer (127.0.0.1)."
            )


@pytest.fixture(autouse=True)
def _block_outbound_network(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No test reaches Google, the LLM or anything else outside the machine (AC-58).

    libpq (psycopg) opens its sockets in C, and `TestClient` uses none: both stay unaffected. The
    selector loop's self-pipe uses a loopback socket pair on Windows: allowed. Only `live` tests
    (opt-in with RUN_LIVE=1, they call the real LLM on purpose) are left unguarded.
    """
    if request.node.get_closest_marker("live") is not None:
        return
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def connect(self: socket.socket, address: Any) -> None:
        _refuse_non_loopback(address)
        real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        _refuse_non_loopback(address)
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)


@pytest.fixture(autouse=True)
def _patient_choice(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """A loaded computer may need more than the 2 s of the choice for a fake model, and the rule
    would fall back. The real limit is held by `tests/agents/test_choice_reader.py`."""
    if request.node.get_closest_marker("live") is None:
        monkeypatch.setattr(reader, "MAX_SECONDS", 60.0)


TEST_BASE_URL = "https://testserver"


def client_for(app: FastAPI) -> TestClient:
    """`TestClient` over https (`Secure` cookies are sent, as in production), on a selector loop
    under Windows. Use it as a context manager to run the lifespan."""
    options = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    return TestClient(app, base_url=TEST_BASE_URL, backend_options=options)


class DatabaseTestSettings(BaseSettings):
    """`TEST_*` URLs, read from the environment or the repo-root `.env` (tests only)."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    test_database_url: str | None = None
    test_database_owner_url: str | None = None
    test_database_worker_url: str | None = None  # forge_worker (spec 004)


def libpq_url(sqlalchemy_url: str) -> str:
    """`postgresql+psycopg://…` (SQLAlchemy) → `postgresql://…` (psycopg / libpq)."""
    url = make_url(sqlalchemy_url).set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


@lru_cache(maxsize=1)
def _database_test_settings(_state: tuple[object, ...]) -> DatabaseTestSettings:
    return DatabaseTestSettings()


def database_url_from_env(var: str) -> str:
    """Return the SQLAlchemy URL in `var`, or fail the test with an explicit message. `.env` is read
    again only when it or the environment changed: several reads per test cost 10% of the suite."""
    env_file = REPO_ROOT / ".env"
    written = env_file.stat().st_mtime_ns if env_file.exists() else None
    given = (os.environ.get(name.upper()) for name in DatabaseTestSettings.model_fields)
    value = getattr(_database_test_settings((written, *given)), var.lower())
    if not value:
        pytest.fail(
            f"{var} is not set: add it to the repo-root .env (see .env.example).", pytrace=False
        )
    return str(value)


def connect_test_database(var: str) -> psycopg.Connection:
    """Synchronous psycopg connection to `forge_test`; fails (never skips) if unreachable."""
    url = database_url_from_env(var)
    try:
        return psycopg.connect(libpq_url(url), connect_timeout=30)
    except psycopg.OperationalError as exc:
        cause = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    pytest.fail(
        "Test database unreachable: lancez `docker compose up -d db` "
        f"(from the repo root, Docker Desktop running). Cause: {cause}",
        pytrace=False,
    )


@pytest.fixture
def pg_owner() -> Iterator[psycopg.Connection]:
    """Connection to `forge_test` as `forge_owner` (schema owner, used by migrations)."""
    conn = connect_test_database("TEST_DATABASE_OWNER_URL")
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def pg_app() -> Iterator[psycopg.Connection]:
    """Connection to `forge_test` as `forge_app` (the API role: subject to RLS)."""
    conn = connect_test_database("TEST_DATABASE_URL")
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def pg_worker() -> Iterator[psycopg.Connection]:
    """Connection to `forge_test` as `forge_worker` (the ingestion worker, spec 004: subject to
    RLS, reserves jobs through `app_claim_ingestion_job` only)."""
    conn = connect_test_database("TEST_DATABASE_WORKER_URL")
    try:
        yield conn
    finally:
        conn.close()


def alembic_config() -> AlembicConfig:
    """Alembic config that migrates `forge_test` as `forge_owner` (not the dev database)."""
    url = database_url_from_env("TEST_DATABASE_OWNER_URL")
    connect_test_database("TEST_DATABASE_OWNER_URL").close()  # explicit failure if unreachable
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))  # configparser escaping
    cfg.attributes["configure_logger"] = False  # keep pytest's logging (caplog) untouched
    return cfg


@pytest.fixture(scope="session")
def migrated_db() -> AlembicConfig:
    """`forge_test` migrated to `head` once per session; returns the Alembic config."""
    cfg = alembic_config()
    alembic_command.upgrade(cfg, "head")
    return cfg


@pytest.fixture
def clean_db(migrated_db: AlembicConfig) -> Iterator[None]:
    """Empty every table before the test, as owner (RLS does not apply to TRUNCATE)."""
    names = sql.SQL(", ").join(sql.Identifier(t.name) for t in tables.metadata.sorted_tables)
    with connect_test_database("TEST_DATABASE_OWNER_URL") as conn:
        conn.execute(sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(names))
    yield


def create_test_engine(**options: Any) -> AsyncEngine:
    """Async engine on `forge_test` as `forge_app` (the API role), built like the API's."""
    url = database_url_from_env("TEST_DATABASE_URL")
    return create_engine(Settings(_env_file=None, database_url=url), **options)


def create_test_worker_engine(**options: Any) -> AsyncEngine:
    """Async engine on `forge_test` as `forge_worker` (the ingestion worker, spec 004: subject to
    RLS, every query under the organization of its job), built like the API's."""
    url = database_url_from_env("TEST_DATABASE_WORKER_URL")
    return create_engine(Settings(_env_file=None, database_url=url), **options)


# --- Every row of the database, without any role that bypasses RLS (spec 006, AC-2, RP1) ---

# Alembic's own table (one row, the schema's revision): neither forge_app nor forge_worker may read
# it. It has no RLS: its owner, `forge_owner`, reads it whole (`read_migration_tool_tables`).
MIGRATION_TOOL_TABLES = frozenset({"alembic_version"})
# The total of the platform (spec 013, ADR-0015) and the proofs of erasure (spec 030): neither the
# API nor the worker reads them.
OWNER_ONLY_TABLES = frozenset({"platform_spending", "erased_organizations"})

Context = tuple[uuid.UUID | None, str | None, uuid.UUID | None]  # user id, email, organization
RowsByTable = dict[str, dict[str, str]]  # table -> {position of the row (ctid): its text}


def read_every_context(contexts: Iterable[Context]) -> RowsByTable:
    """The rows that `forge_app`, then `forge_worker`, see without any filter under each of
    `contexts`, put together by position. A `bytea` value is in hexadecimal in the text of a row.
    `OWNER_ONLY_TABLES` are read by their owner. Any other table that neither role may read is
    absent from the result."""
    contexts = list(contexts)
    found = _read_as_owner(OWNER_ONLY_TABLES)
    for variable in ("TEST_DATABASE_URL", "TEST_DATABASE_WORKER_URL"):
        with connect_test_database(variable) as conn:
            names = conn.execute(
                "SELECT c.relname FROM pg_class c WHERE c.relkind IN ('r', 'p')"
                " AND c.relnamespace = 'public'::regnamespace"
                " AND has_table_privilege(c.oid, 'SELECT') ORDER BY c.relname"
            ).fetchall()
            conn.commit()
            for user_id, email, organization_id in contexts:
                for setting, value in (
                    ("app.user_id", user_id),
                    ("app.user_email", email),
                    ("app.organization_id", organization_id),
                ):
                    if value is not None:
                        conn.execute("SELECT set_config(%s, %s, true)", (setting, str(value)))
                for (name,) in names:
                    query = sql.SQL("SELECT t.ctid::text, t::text FROM {} t")
                    rows = conn.execute(query.format(sql.Identifier(name))).fetchall()
                    found.setdefault(name, {}).update(dict(rows))
                conn.commit()
    return found


def read_migration_tool_tables() -> RowsByTable:
    """The rows of `MIGRATION_TOOL_TABLES`, as their owner `forge_owner`."""
    return _read_as_owner(MIGRATION_TOOL_TABLES)


def _read_as_owner(tables: Iterable[str]) -> RowsByTable:
    with connect_test_database("TEST_DATABASE_OWNER_URL") as conn:
        return {
            name: dict(
                conn.execute(
                    sql.SQL("SELECT t.ctid::text, t::text FROM {} t").format(sql.Identifier(name))
                ).fetchall()
            )
            for name in tables
        }


def live_row_counts(*open_connections: psycopg.Connection) -> dict[str, int]:
    """The live rows of each table, seen by anybody or not, as Postgres counts them: ANALYZE as
    `forge_owner` (it reads every page of tables this small, so the count is exact), then
    `pg_stat_user_tables.n_live_tup`. Another session may still hold counts of its past writes,
    which would be added after the ANALYZE: the test's `open_connections` hand theirs over first,
    and every other session of the platform's roles must be closed (checked, 30 s at most)."""
    for connection in open_connections:
        connection.execute("SELECT pg_stat_force_next_flush()")
        connection.commit()
    kept = [connection.info.backend_pid for connection in open_connections]
    with connect_test_database("TEST_DATABASE_OWNER_URL") as conn:
        conn.autocommit = True
        deadline = time.monotonic() + 30
        while others := conn.execute(
            "SELECT count(*) FROM pg_stat_activity a JOIN pg_roles r ON r.oid = a.usesysid"
            " WHERE a.datname = current_database() AND r.rolname LIKE 'forge%%'"
            " AND a.pid <> pg_backend_pid() AND a.pid <> ALL (%s)",
            (kept,),
        ).fetchone():
            if others[0] == 0:
                break
            if time.monotonic() > deadline:
                pytest.fail(f"{others[0]} other session(s) on forge_test: counts not exact")
            time.sleep(0.05)
        names = conn.execute(
            "SELECT relname FROM pg_stat_user_tables WHERE schemaname = 'public'"
        ).fetchall()
        for (name,) in names:
            conn.execute(sql.SQL("ANALYZE {}").format(sql.Identifier(name)))
        counts = conn.execute(
            "SELECT relname, n_live_tup FROM pg_stat_user_tables WHERE schemaname = 'public'"
        ).fetchall()
    return {name: count for name, count in counts}


def unseen_rows(found: RowsByTable, live: Mapping[str, int]) -> dict[str, tuple[int, int]]:
    """{table: (rows read, live rows)} wherever both differ: what a reading did not see."""
    return {
        name: (len(found.get(name, {})), count)
        for name, count in live.items()
        if len(found.get(name, {})) != count
    }


RequestDbFactory = Callable[[], AbstractAsyncContextManager[RequestDb]]


@pytest.fixture
async def request_db_factory(clean_db: None) -> AsyncIterator[RequestDbFactory]:
    """`async with request_db_factory() as db:` = one request transaction on an empty `forge_test`
    (commit at the end, rollback on exception), exactly like the `request_db` dependency."""
    engine = create_test_engine()
    try:
        yield lambda: request_transaction(engine)
    finally:
        await engine.dispose()


class FakeToolModel(GenericFakeChatModel):
    """Scripted chat model that accepts `bind_tools`: base of the special-purpose fakes (a model
    that fails, or that probes the pool), given to `create_app` as `lambda _entry: model`. For
    scripted replies, use `fake_models(*replies)` / `FakeModels`."""

    def bind_tools(
        self, tools: Sequence[Any], **kwargs: Any
    ) -> Runnable[LanguageModelInput, AIMessage]:
        return self.bind(tools=[convert_to_openai_tool(tool) for tool in tools])


# The local model's URL in tests: on the loopback (nothing listens there; no test reaches it).
TEST_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
# Spec 004: where an application built with the test settings would keep its originals when no
# store is given; never the developer's `data/`. The tests that store files give their own store
# (`OriginalStore(tmp_path)`: fixture `world`, `create_test_app(…, store=)`).
UNUSED_STORE_DIR = Path(tempfile.gettempdir()) / "forge-tests-unused-store"


# Spec 006 (T018): the Drive configuration of the test applications (`create_test_app`): a key
# generated for this test session (never the operator's), and the redirect URI of the Drive
# callback on the test origin. `settings_for_tests()` alone keeps Drive unconfigured (AC-73).
DRIVE_TEST_KEY = Fernet.generate_key().decode()
DRIVE_TEST_SETTINGS: dict[str, Any] = {
    "drive_token_encryption_key": DRIVE_TEST_KEY,
    "drive_oauth_redirect_uri": f"{TEST_BASE_URL}/api/drive/callback",
}


def settings_for_tests(**overrides: Any) -> Settings:
    """Application settings for tests: never read from `.env`; `forge_test` database; `Secure`
    cookies as in production (the test client talks https); the four model providers configured
    with recognizable fake keys (`TEST_KEYS`) and a loopback `OLLAMA_BASE_URL` (spec 003)."""
    values: dict[str, Any] = {
        **TEST_KEYS,
        "ollama_base_url": TEST_OLLAMA_BASE_URL,
        "environment": "test",
        "rerank_enabled": False,
        "embedding_input_policy": "raw-v1",
        "regular_tasks_every_seconds": 0,  # spec 063: a test starts them itself
        "database_url": database_url_from_env("TEST_DATABASE_URL"),
        "cookie_secure": True,
        # Google sign-in against the fake Google (`tests/fakes/google.py`).
        "google_client_id": CLIENT_ID,
        "google_client_secret": CLIENT_SECRET,
        "oidc_redirect_uri": f"{TEST_BASE_URL}/api/auth/callback",
        "app_base_url": TEST_BASE_URL,
        "originals_dir": UNUSED_STORE_DIR / "originals",
        "staging_dir": UNUSED_STORE_DIR / "staging",
        # Spec 013: never reached; a test of the limits sets its own.
        "organization_monthly_cap_usd": 1_000_000,
        "platform_monthly_cap_usd": 1_000_000,
    }
    return Settings(_env_file=None, **(values | overrides))


def drive_test_settings(**overrides: Any) -> Settings:
    """The settings of a test application (`create_test_app`): `settings_for_tests()` with Drive
    available (`DRIVE_TEST_SETTINGS`)."""
    return settings_for_tests(**(DRIVE_TEST_SETTINGS | overrides))


@pytest.fixture
def make_client() -> Iterator[Any]:
    clients: list[TestClient] = []

    def _make(*replies: AIMessage | str) -> TestClient:
        app = create_app(
            fake_models(*replies),
            settings=settings_for_tests(),
            catalog=TEST_CATALOG,
            embedder=FakeEmbedder(),
        )
        client = client_for(app)
        client.__enter__()  # runs the lifespan
        clients.append(client)
        return client

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


# --- Sign-in against the fake Google ---


@pytest.fixture
def clock() -> FakeClock:
    """The application's clock in API tests (`clock.advance(...)` moves time forward)."""
    return FakeClock()


@pytest.fixture
def fake_google(clock: FakeClock) -> FakeGoogle:
    """The fake Google the application talks to (through `httpx.MockTransport`)."""
    return FakeGoogle(clock)


@pytest.fixture
def fake_drive(fake_google: FakeGoogle) -> FakeDrive:
    """Spec 006: the fake Drive v3 (`tests/fakes/drive.py`), on the same transport as the fake
    Google (its access tokens, its clock); empty until a test or `drive_world` fills it."""
    return FakeDrive(fake_google)


def create_test_app(
    clock: FakeClock,
    fake_google: FakeGoogle,
    *replies: AIMessage | str,
    models: FakeModels | None = None,
    catalog: Catalog | None = None,
    store: OriginalStore | None = None,
    embedder: Embedder | None = None,
    drive: FakeDrive | None = None,
    reranker: Reranker | None = None,
    **settings: Any,
) -> FastAPI:
    """Application on `forge_test`, with the fake Google, the fake clock, fake models (`models`,
    or every model answering `replies`), the test catalog (`TEST_CATALOG` by default), the
    store of the originals `store` (default: the test settings' directories, outside `data/`;
    the `world` gives each test its own, in `tmp_path`) and the embedder of the questions
    (spec 004, T040; default: a `FakeEmbedder()`, never the client of the real service).
    Spec 006: Drive is available (`DRIVE_TEST_SETTINGS`, overridable through `settings`), and
    the fake Drive `drive`, when given, answers the Drive API on the same transport."""
    if models is not None and replies:
        raise ValueError("give either `replies` or `models`, not both")
    handler = drive.handler if drive is not None else fake_google.handler
    return create_app(
        models if models is not None else fake_models(*replies),
        settings=drive_test_settings(**settings),
        catalog=catalog or TEST_CATALOG,
        http_transport=httpx.MockTransport(handler),
        clock=clock,
        store=store,
        embedder=embedder if embedder is not None else FakeEmbedder(),
        reranker=reranker,
        calculator=InPlace(),
        immediate_reader=immediate_reading.InPlace(),
        public_data_source=source_of(FakePublicData(), clock),  # never the real data.gouv.fr
    )


@pytest.fixture
def client(clean_db: None, clock: FakeClock, fake_google: FakeGoogle) -> Iterator[TestClient]:
    """Test client (lifespan running) on an empty `forge_test`, with the fake Google and clock.

    One client = one browser (one cookie jar). Do not open a second `TestClient` on the same app:
    each one runs the lifespan, which replaces `app.state.engine`."""
    with client_for(create_test_app(clock, fake_google)) as test_client:
        yield test_client


@pytest.fixture
def world(
    clean_db: None, clock: FakeClock, fake_google: FakeGoogle, tmp_path: Path
) -> Iterator[Any]:
    """Acme / Globex world of `tests/factories.py` (people with valid sessions, memberships), on
    an empty `forge_test`. `world.client_as(world.bob, world.acme)` is Bob's browser in Acme.
    Spec 004: the applications of the world share `world.store`, an `OriginalStore` in this
    test's `tmp_path` (never `data/`)."""
    from tests.factories import build_world  # imports tests.db.conftest, which imports this module

    store = OriginalStore(tmp_path / "originals", tmp_path / "staging")
    with connect_test_database("TEST_DATABASE_URL") as conn:
        yield from build_world(clock, fake_google, conn, store=store)


@pytest.fixture
def kb_world(world: Any) -> Any:
    """Spec 004: the `world` above, plus Eve (Member of Acme) and the reference knowledge bases
    « Contrats » (Acme: Carole owner, Eve reader), « RH » (Acme, confidential: Alice owner) and
    « Ventes » (Globex: Gina owner). `world.kb(…)`, `world.document(…)`,
    `world.indexed_document(…)`, `world.worker_query(…)` / `world.worker_execute(…)`: see
    `tests/factories.py`. The default `world` is unchanged (RP7)."""
    return world.populate_knowledge_bases()


@pytest.fixture
def drive_world(kb_world: Any, fake_drive: FakeDrive) -> Any:
    """Spec 006 (T018): the `kb_world` above, plus Frank (Member of Acme, Reader of « Contrats »,
    nothing shared with him in Drive) and the fake Drive of the spec's « Critères d'acceptation »
    (`world.drive`: Carole's « Contrats partagés » and « Privé », Eve's « Notes Eve »), served to
    every application of the world. Nobody is connected: `world.connect_drive(person)`.
    `world` and `kb_world` are unchanged (RP7)."""
    return kb_world.populate_drive(fake_drive)


@pytest.fixture
def member_client(world: Any) -> Callable[..., TestClient]:
    """`member_client(*replies)`: Carole, Member of Acme, signed in with Acme active, on an
    application whose fake model answers with `replies` (agent routes need `agents:use`)."""

    def _make(*replies: AIMessage | str) -> TestClient:
        client: TestClient = world.client_as(world.carole, world.acme, replies=replies)
        return client

    return _make


def start_login(client: TestClient) -> tuple[httpx.Response, dict[str, str]]:
    """`GET /api/auth/login` (no redirect followed); returns the response and the parameters of
    the authorization URL the browser is sent to."""
    response = client.get("/api/auth/login", follow_redirects=False)
    assert response.status_code == 302, response.text
    query = urlsplit(response.headers["location"]).query
    return response, {k: v[0] for k, v in parse_qs(query).items()}


def login(
    client: TestClient, fake_google: FakeGoogle, account: GoogleAccount = GMAIL_ACCOUNT
) -> httpx.Response:
    """The whole sign-in, as a browser does it: `/login`, consent at Google, `/callback`.
    Returns the callback response (redirect not followed); the client keeps the cookies."""
    response, params = start_login(client)
    code = fake_google.authorize(response.headers["location"], account)
    return client.get(
        "/api/auth/callback",
        params={"code": code, "state": params["state"]},
        follow_redirects=False,
    )


# Opt-in markers: skipped unless their variable is "1" (AC-86). A test with two of them (`live` and
# `models`, AC-89 and AC-90) needs both variables (`tests/test_markers.py`).
OPT_IN_MARKERS = {
    "live": ("RUN_LIVE", "live test: set RUN_LIVE=1 to call the real model"),
    "infra": (
        "RUN_INFRA",
        "infra test: set RUN_INFRA=1 to drive Docker and the scripts (forge-smoke project)",
    ),
    "models": (
        "RUN_MODELS",
        "models test: set RUN_MODELS=1 to run the real local models of data/models "
        "(Docling, OCR, bge-m3; several minutes, GBs of memory)",
    ),
}


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    import os

    for marker, (variable, reason) in OPT_IN_MARKERS.items():
        if os.getenv(variable) == "1":
            continue
        skip = pytest.mark.skip(reason=reason)
        for item in items:
            # The marker itself, not a keyword: a parametrize id or a folder named `models` or
            # `live` is a keyword too, and must not skip (nor stand for) the marker.
            if item.get_closest_marker(marker) is not None:
                item.add_marker(skip)
