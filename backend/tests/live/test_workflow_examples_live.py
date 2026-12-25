"""Each example of workflow with a REAL model, once (spec 019, T007, Q5). PAID.

Never run without a message of the user, given just before: five launches on Gemini 3.8 Flash,
texts written for the trial sent to Google, about 1 $ estimated, 8.14 $ at most. Two variables, so
that `pytest -m live` alone never starts it:

    $env:RUN_LIVE=1; $env:RUN_EXAMPLES_TRIAL=1
    uv run pytest -s tests/live/test_workflow_examples_live.py

Without `GOOGLE_API_KEY`, it is skipped: the trial is then NOT done. The five texts are written in
`data/workflow-examples/`; an example that already has a file there is not played again. What
bounds the cost: `workflow_trial.py`. The key is never printed.

The database is `forge_test`, emptied at the end. The search uses the fake embedder: so few
documents are all found. The trial judges the instructions, not the search.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG
from app.main import create_app
from tests.conftest import client_for
from tests.factories import CSRF_HEADER, ORG_HEADER, SESSION_COOKIE, World
from tests.live.test_models_live import live_settings, require_configured
from tests.live.workflow_trial import RESULTS, dollars, run_trial
from tests.test_workflow_examples import TRIAL_MODEL

VARIABLE = "RUN_EXAMPLES_TRIAL"

pytestmark = [
    pytest.mark.live,
    # Before any fixture: neither the settings nor the database are read.
    pytest.mark.skipif(
        os.getenv(VARIABLE) != "1",
        reason=f"paid trial of the examples: needs {VARIABLE}=1, and the user's agreement",
    ),
]


@pytest.fixture(scope="module")
def configured() -> Settings:
    """The developer's settings; skipped, before the database, without the key of the provider."""
    settings = Settings()
    require_configured(PLATFORM_CATALOG.require(TRIAL_MODEL), settings)
    return settings


@contextmanager
def browser(world: World, settings: Settings) -> Iterator[TestClient]:
    """Carole in Acme, on an application whose models are those of production."""
    app = create_app(
        settings=settings,
        catalog=PLATFORM_CATALOG,
        http_transport=httpx.MockTransport(world.fake_google.handler),
        clock=world.clock,
        store=world.store,
        embedder=world.embedder,
    )
    with client_for(app) as client:
        client.cookies.set(SESSION_COOKIE, world.carole.session_token)
        client.headers[CSRF_HEADER] = world.carole.csrf_token
        client.headers[ORG_HEADER] = str(world.acme)
        yield client


def test_each_example_with_a_real_model(configured: Settings, kb_world: World) -> None:
    """Q5: every example ends with a complete text that has a source, below the maximum announced.
    The first one that is not complete stops the trial; whether they are any good, the user says."""
    with browser(kb_world, live_settings(configured)) as client:
        outcomes = run_trial(kb_world, client, PLATFORM_CATALOG.require(TRIAL_MODEL))
    if not outcomes:
        pytest.skip(f"nothing to play: each example already has its file in {RESULTS}")
    for outcome in outcomes:
        print(outcome)
    print(f"total: {dollars(sum(outcome.cost_micros for outcome in outcomes))}")
    assert [o for o in outcomes if not (o.complete and o.sources)] == []
    assert [o for o in outcomes if not 0 < o.cost_micros <= o.maximum_micros] == []
