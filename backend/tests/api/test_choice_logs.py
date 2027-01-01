"""What the automatic choice leaves behind it (spec 038, FR-9, FR-15; AC-6, AC-10; constitution
VIII): one entry of the audit log, without any text."""

import logging

import pytest

from tests.agents.test_choice_rules import facts
from tests.api.analyst import CLAUDE, GEMINI
from tests.api.choices import FAST, choose, chooser, ranked, reading
from tests.api.test_analyst_logs import assert_no_content, failure
from tests.factories import World
from tests.fakes.models import FakeModels

WORDS = {"request": "Xylophone", "secret": "Zibeline"}
MESSAGE = f"Compare les délais du {WORDS['request']}"


def test_the_choice_is_journaled_without_the_request(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    ranked(kb_world)
    client = chooser(kb_world, reading(facts(many_documents=True, synthesis=True)))
    with caplog.at_level(logging.DEBUG):
        assert choose(client, kb_world.contrats, message=MESSAGE).status_code == 200
        assert choose(client, mode="direct", model_id=CLAUDE, message=MESSAGE).status_code == 200

    automatic, person = (
        event for event in kb_world.audit(kb_world.acme) if event["action"] == "agent.mode_chosen"
    )
    chosen = {
        "mode": "analysis",
        "rule": "several_documents",
        "rules_version": "choice-v5",
        "strength": "balanced",
        "mode_by": "automatic",
        "model_by": "automatic",
        "model_id": GEMINI,
        "provider": "google_genai",
    }
    # 1 000 tokens read and 100 written, at 0.1 and 0.4 $ for a million.
    assert automatic["details"] == chosen | {"facts_model_id": FAST, "cost_micros": 140}
    assert (automatic["target_id"], automatic["actor_user_id"]) == ("analyst", kb_world.carole.id)
    assert person["details"] == chosen | {
        "mode": "direct",
        "rule": "person",
        "mode_by": "person",
        "model_by": "person",
        "model_id": CLAUDE,
        "provider": "anthropic",
    }
    assert_no_content(kb_world, caplog, WORDS)


def test_a_failure_of_the_provider_says_nothing_of_the_request(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    ranked(kb_world)
    broken = failure(RuntimeError, " / ".join(WORDS.values()))
    client = chooser(kb_world, FakeModels(by_model={FAST: broken}))
    with caplog.at_level(logging.DEBUG):
        response = choose(client, kb_world.contrats, message=MESSAGE)

    assert response.json()["rule"] == "fallback"
    assert "choice_facts_failed" in caplog.text
    assert_no_content(kb_world, caplog, WORDS)
