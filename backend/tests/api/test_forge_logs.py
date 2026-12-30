"""What « Forge » leaves in the logs (spec 040, FR-21; AC-11, constitution VIII and X): modes,
actions and identifiers, never a request, a name, a description nor an answer."""

import logging

import pytest

from tests.agents.test_choice_reader import recorded
from tests.agents.test_choice_rules import facts
from tests.api.choices import FAST, chooser, ranked
from tests.api.forge import ForgeWorker, chosen, said
from tests.api.methods import stored
from tests.api.test_analyst_logs import assert_no_content, failure
from tests.api.test_forge_actions import opened, prefill
from tests.factories import World
from tests.fakes.models import FakeModels

WORDS = {
    "request": "Xylophone",
    "workflow": "Pangolin",
    "description": "Tamanoir",
    "answer": "Marabout",
    "secret": "Zibeline",
}
MESSAGE = f"Lance le {WORDS['workflow']} pour {WORDS['request']}"


def test_an_action_is_journaled_by_its_kind_and_its_target(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    ranked(kb_world)
    method = stored(
        kb_world,
        kb_world.carole,
        kb_world.contrats,
        name=f"Relances {WORDS['workflow']}",
        description=WORDS["description"],
    )
    found = recorded(facts(action="launch").model_dump())
    filled = recorded({"answers": [WORDS["request"]]}, name="RecordAnswers")
    models = FakeModels(
        by_model={FAST: [found, filled]},
        default=ForgeWorker(direct=lambda messages: WORDS["answer"]),
        usage=(1_000, 100),
    )
    carole = chooser(kb_world, models)
    target = {"target": "method", "target_id": str(method.id)}
    with caplog.at_level(logging.DEBUG):
        thread, _ = said(carole, "direct", f"Bonjour {WORDS['request']}")
        action = chosen(carole, MESSAGE, thread_id=thread).json()["action"]
        assert action["candidates"][0]["detail"] == WORDS["description"]
        assert prefill(carole, method, MESSAGE).json() == {"answers": [WORDS["request"]]}
        assert opened(carole, MESSAGE, kind="launch", thread_id=thread, **target).is_success
        assert opened(carole, MESSAGE, kind="open_screen", screen="models").status_code == 403

    events = {e["action"]: e for e in kb_world.audit(kb_world.acme)}
    choice, kept = events["agent.mode_chosen"], events["agent.action_opened"]
    assert (choice["details"]["asked_action"], choice["details"]["action_allowed"]) == (
        "launch",
        True,
    )
    assert (kept["target_id"], kept["actor_user_id"]) == ("forge", kb_world.carole.id)
    assert kept["details"] == {
        "asked_action": "launch",
        "opened": "method",
        "opened_id": str(method.id),
    }
    assert events["permission.denied"]["details"] == {"permission": "models:manage"}
    assert_no_content(kb_world, caplog, WORDS)
    assert kb_world.audit(kb_world.globex) == []


def test_a_failure_says_nothing_of_the_request(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    ranked(kb_world)
    method = stored(kb_world, kb_world.carole, kb_world.contrats, name=WORDS["workflow"])
    broken = failure(RuntimeError, " / ".join(WORDS.values()))
    carole = chooser(kb_world, FakeModels(by_model={FAST: broken}))
    with caplog.at_level(logging.DEBUG):
        assert chosen(carole, MESSAGE).json()["rule"] == "fallback"
        assert prefill(carole, method, MESSAGE).json() == {"answers": [None]}
    assert_no_content(kb_world, caplog, WORDS)
