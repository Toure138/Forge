"""Ten needs with a REAL model, once each (spec 021, T019, AC-18). PAID.

Never run without a message of the user, given just before: ten requests on Gemini 3.8 Flash,
needs written for the trial sent to Google, 3 $ at most. Two variables, so that `pytest -m live`
alone never starts it:

    $env:RUN_LIVE=1; $env:RUN_PROPOSAL_TRIAL=1
    uv run pytest -s tests/live/test_workflow_proposals_live.py

Without `GOOGLE_API_KEY`, it is skipped: the trial is then NOT done. What was proposed is written in
`data/workflow-proposals/`; a need that already has a file there is not sent again. What bounds the
cost: `proposal_trial.py`. The key is never printed. The database is `forge_test`, emptied at the
end.
"""

import os

import pytest

from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG
from tests.factories import World
from tests.live.proposal_trial import NEEDS, RESULTS, TRIAL_CAP_MICROS, run_trial
from tests.live.test_models_live import live_settings, require_configured
from tests.live.test_workflow_examples_live import browser
from tests.live.workflow_trial import dollars
from tests.test_workflow_examples import TRIAL_MODEL

VARIABLE = "RUN_PROPOSAL_TRIAL"

pytestmark = [
    pytest.mark.live,
    # Before any fixture: neither the settings nor the database are read.
    pytest.mark.skipif(
        os.getenv(VARIABLE) != "1",
        reason=f"paid trial of the proposals: needs {VARIABLE}=1, and the user's agreement",
    ),
]


@pytest.fixture(scope="module")
def configured() -> Settings:
    """The developer's settings; skipped, before the database, without the key of the provider."""
    settings = Settings()
    require_configured(PLATFORM_CATALOG.require(TRIAL_MODEL), settings)
    return settings


def test_ten_needs(configured: Settings, kb_world: World) -> None:
    """Each answer is of the kind expected, and each proposal passed the checks of Forge. Whether
    they are useful, the user says. Stopped by its limit, the trial tells what was not sent."""
    with browser(kb_world, live_settings(configured)) as client:
        outcomes = run_trial(kb_world, client, PLATFORM_CATALOG.require(TRIAL_MODEL))
    if not outcomes:
        pytest.skip(f"nothing to send: each need already has its file in {RESULTS}")
    for outcome in outcomes:
        print(outcome)
    total = sum(outcome.cost_micros for outcome in outcomes)
    print(f"total: {dollars(total)}, {len(outcomes)} of {len(NEEDS)} needs")
    assert total <= TRIAL_CAP_MICROS
    assert [outcome for outcome in outcomes if outcome.result != outcome.expected] == []
