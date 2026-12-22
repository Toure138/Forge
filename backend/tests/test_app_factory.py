"""`create_app(models, *, settings, catalog, http_transport, clock, store, embedder)`: lifespan,
docs, errors, event loop, model factory, catalog, store of the originals and embedder."""

import asyncio
import os
import re
import sys
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.dependencies import CatalogDep, EmbedderDep, StoreDep
from app.core.config import DATA_DIR, Settings
from app.core.errors import ApiError
from app.core.llm import PLATFORM_CATALOG, get_chat_model
from app.ingestion.embedder import expected_model_id
from app.ingestion.embedding_service import EmbeddingClient
from app.main import create_app
from app.services.storage import OriginalStore
from tests.conftest import client_for, settings_for_tests
from tests.fakes.catalog import TEST_CATALOG, TEST_CATALOG_V2
from tests.fakes.clock import FakeClock
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels, fake_models

DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


def test_docs_and_openapi_not_served_outside_dev() -> None:
    """FR-25 / R9: outside dev, the docs are not functions exposed beside the exemption list."""
    for environment in ("test", "prod"):
        app = create_app(fake_models(), settings=settings_for_tests(environment=environment))
        with client_for(app) as client:
            for path in DOC_PATHS:
                assert client.get(path).status_code == 404, (environment, path)


def test_docs_served_in_dev() -> None:
    app = create_app(fake_models(), settings=settings_for_tests(environment="dev"))
    with client_for(app) as client:
        for path in DOC_PATHS:
            assert client.get(path).status_code == 200, path


def test_proactor_loop_is_refused_with_explicit_message(monkeypatch: pytest.MonkeyPatch) -> None:
    """psycopg async cannot run on Windows' Proactor loop: refuse it at startup, with the fix."""
    if sys.platform == "win32":
        proactor = asyncio.ProactorEventLoop
    else:  # no Proactor loop outside Windows: stand one in, the guard only checks the type

        class proactor(asyncio.SelectorEventLoop):  # type: ignore[no-redef]
            pass

        monkeypatch.setattr(asyncio, "ProactorEventLoop", proactor, raising=False)

    app = create_app(fake_models(), settings=settings_for_tests())
    client = TestClient(app, backend_options={"loop_factory": proactor})
    with pytest.raises(RuntimeError, match=re.escape("--loop app.core.aio:selector_loop_factory")):
        client.__enter__()


def test_engine_disposed_on_shutdown() -> None:
    app = create_app(fake_models(), settings=settings_for_tests())
    with client_for(app) as client:
        engine: AsyncEngine = app.state.engine

        async def use_connection() -> int:
            async with engine.connect() as conn:
                return (await conn.execute(text("SELECT 1"))).scalar_one()

        assert client.portal.call(use_connection) == 1
        pool = engine.sync_engine.pool
        assert pool.checkedin() == 1  # the connection went back to the pool, still open

    assert pool.checkedin() == 0  # closed by dispose()
    assert engine.sync_engine.pool is not pool  # dispose() replaced the pool


def test_missing_database_url_fails_at_startup_with_clear_message() -> None:
    app = create_app(fake_models(), settings=Settings(_env_file=None, environment="test"))
    with pytest.raises(RuntimeError, match="DATABASE_URL is not set"), client_for(app):
        pass


def test_api_error_handler_registered() -> None:
    app = create_app(fake_models(), settings=settings_for_tests())

    async def boom() -> None:
        raise ApiError(409, "last_owner", "The organization must keep an owner.")

    app.add_api_route("/api/boom", boom)
    with client_for(app) as client:
        res = client.get("/api/boom")
    assert res.status_code == 409
    assert res.json() == {"code": "last_owner", "message": "The organization must keep an owner."}


def test_settings_and_clock_are_injected() -> None:
    settings, clock = settings_for_tests(), FakeClock()
    app = create_app(fake_models(), settings=settings, clock=clock)
    assert app.state.settings is settings
    assert app.state.clock is clock


def test_health_route_is_named_health() -> None:
    """`health` is the operation name listed in `authz.PUBLIC_ROUTES`."""
    app = create_app(fake_models(), settings=settings_for_tests())
    # FastAPI 0.165 includes routers lazily: `app.routes` holds `_IncludedRouter` objects, and
    # `iter_route_contexts` yields the effective routes.
    assert "health" in {route.name for route in iter_route_contexts(app.routes)}
    with client_for(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}


# --- spec 003 (T009): model factory, catalog, platform default model ---


@pytest.mark.parametrize(
    "llm_model",
    ["anthropic:no-such-model", "anthropic:claude-retired-test"],
    ids=["unknown", "retired"],
)
def test_startup_refuses_unknown_or_retired_llm_model(llm_model: str) -> None:
    """R7, FR-9: `LLM_MODEL` must be an available-or-configurable entry of the catalog. Checked in
    the lifespan, not at import (`app = create_app()` must keep importing)."""
    app = create_app(
        fake_models(), settings=settings_for_tests(llm_model=llm_model), catalog=TEST_CATALOG
    )
    with pytest.raises(RuntimeError) as raised, client_for(app):
        pass
    message = str(raised.value)
    assert "LLM_MODEL" in message and llm_model in message
    for entry in TEST_CATALOG.entries:
        if not entry.retired:
            assert entry.id in message


def test_injected_catalog_and_models_are_used(world: Any) -> None:
    models = FakeModels(default=["Bonjour"])
    client = world.client_as(world.carole, world.acme, models=models, catalog=TEST_CATALOG_V2)
    assert client.app.state.catalog is TEST_CATALOG_V2
    assert client.app.state.registry.models is models
    res = client.post("/api/agents/assistant/invoke", json={"message": "Salut"})
    assert res.status_code == 200, res.text
    assert res.json()["output"] == "Bonjour"
    assert models.calls == ["anthropic:claude-opus-5-5"]  # the platform default (AC-35)
    assert models.built == ["anthropic:claude-opus-5-5"]


def test_production_factory_is_get_chat_model() -> None:
    settings = settings_for_tests()
    app = create_app(settings=settings)
    assert app.state.catalog is PLATFORM_CATALOG
    with client_for(app):
        factory = app.state.registry.models
        assert isinstance(factory, partial)
        assert factory.func is get_chat_model
        assert factory.args == () and factory.keywords == {"settings": settings}
        assert app.state.registry.built_model_ids == []  # nothing built at startup


def test_catalog_dep_returns_app_catalog() -> None:
    app = create_app(fake_models(), settings=settings_for_tests(), catalog=TEST_CATALOG_V2)

    async def catalog_ids(catalog: CatalogDep) -> list[str]:
        return list(catalog.ids)

    app.add_api_route("/api/catalog-ids", catalog_ids)
    with client_for(app) as client:
        assert client.get("/api/catalog-ids").json() == list(TEST_CATALOG_V2.ids)


# --- spec 004 (T024): the store of the originals ---


def test_injected_store_is_used(tmp_path: Path) -> None:
    """`create_app(…, store=)`: the routes get the store given (`StoreDep`); without one, the
    application builds it from the settings (`ORIGINALS_DIR`, `STAGING_DIR`)."""
    store = OriginalStore(tmp_path / "originals", tmp_path / "staging")
    app = create_app(fake_models(), settings=settings_for_tests(), store=store)

    async def store_root(injected: StoreDep) -> str:
        return str(injected.root) if injected is store else "another store"

    app.add_api_route("/api/store-root", store_root)
    assert app.state.store is store
    with client_for(app) as client:
        assert client.get("/api/store-root").json() == str(store.root)

    settings = settings_for_tests(originals_dir=tmp_path / "o", staging_dir=tmp_path / "s")
    default = create_app(fake_models(), settings=settings).state.store
    assert isinstance(default, OriginalStore)
    assert (default.root, default.staging) == (
        (tmp_path / "o").resolve(),
        (tmp_path / "s").resolve(),
    )


def test_staging_purged_at_startup(tmp_path: Path) -> None:
    """Plan P3: an upload cut short by a stop leaves its staging file; at startup, the files
    older than an hour (by the injected clock) are removed, the recent ones kept."""
    clock = FakeClock()
    store = OriginalStore(tmp_path / "originals", tmp_path / "staging")
    old, recent = store.new_staging_path(), store.new_staging_path()
    for path, age in ((old, timedelta(hours=1, seconds=1)), (recent, timedelta(minutes=5))):
        path.write_bytes(b"partial upload")
        stamp = (clock.now() - age).timestamp()
        os.utime(path, (stamp, stamp))
    app = create_app(fake_models(), settings=settings_for_tests(), clock=clock, store=store)

    assert old.exists()  # nothing happens before the startup
    with client_for(app):
        assert not old.exists()
        assert recent.exists()


def test_test_settings_keep_the_data_directory_out_of_reach() -> None:
    """The tests never touch the developer's `data/` (originals, staging): the test settings
    point elsewhere, and the default store of a test application with them."""
    settings = settings_for_tests()
    for directory in (settings.originals_dir, settings.staging_dir):
        assert not directory.resolve().is_relative_to(DATA_DIR.resolve()), directory
    store = create_app(fake_models(), settings=settings).state.store
    assert not store.staging.is_relative_to(DATA_DIR.resolve())


# --- spec 004 (T040): the embedder of the questions ---


def test_injected_embedder_is_used_and_production_is_embedding_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`create_app(…, embedder=)`: the routes get the embedder given (`EmbedderDep`). Without one
    (amended after T001), the application builds an `EmbeddingClient` on the settings, the client
    of the embedding service: no model is loaded (not even the tokenizer: the API never counts
    tokens), and nothing reaches the service at startup. That importing `app.main` (whose module
    builds `create_app()`) loads neither PyTorch nor sentence-transformers is checked in a fresh
    interpreter by `tests/test_single_model_path.py::test_api_and_worker_never_import_torch`."""
    injected = FakeEmbedder("fake-embedder@7")
    app = create_app(fake_models(), settings=settings_for_tests(), embedder=injected)

    async def embedder_model(embedder: EmbedderDep) -> str:
        return embedder.model_id if embedder is injected else "another embedder"

    app.add_api_route("/api/embedder-model", embedder_model)
    assert app.state.embedder is injected
    with client_for(app) as client:
        assert client.get("/api/embedder-model").json() == "fake-embedder@7"

    def no_call(self: EmbeddingClient, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("nothing reaches the embedding service at startup")

    monkeypatch.setattr(EmbeddingClient, "_call", no_call)
    settings = settings_for_tests(embedding_service_key="k" * 32)
    default = create_app(fake_models(), settings=settings)
    client_embedder = default.state.embedder
    assert isinstance(client_embedder, EmbeddingClient)
    assert client_embedder.model_id == expected_model_id(settings)
    assert client_embedder.dimension == 1024
    with client_for(default) as client:
        assert client.get("/api/health").status_code == 200
    assert client_embedder._token_counter is None
