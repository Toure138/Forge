"""POST /api/choices (spec 038, plan P3; FR-1 to FR-6, FR-9, FR-14; AC-1, AC-2, AC-4, AC-6)."""

from typing import Any

import pytest

from app.agents.mission.cost import preparation_micros
from app.core.llm import bounded
from tests.agents.test_choice_rules import facts
from tests.api.analyst import CLAUDE, GEMINI
from tests.api.choices import CATALOG, FAST, choose, chooser, rank, ranked, reading
from tests.factories import World
from tests.fakes.catalog import TEST_KEYS
from tests.fakes.models import FakeModels

COMPARE = facts(many_documents=True, synthesis=True)


@pytest.mark.parametrize(
    ("found", "expected", "model_id"),
    [
        (facts(needs_documents=False), ("direct", "assistant", "no_document", "call"), GEMINI),
        (facts(), ("question", "rag", "one_answer", "answer"), GEMINI),
        (COMPARE, ("analysis", "analyst", "several_documents", "preparation"), GEMINI),
        (
            facts(many_documents=True, synthesis=True, several_criteria=True),
            ("analysis", "analyst", "several_documents", "preparation"),
            CLAUDE,
        ),
        (facts(deliverables=2), ("mission", "mission", "several_steps", "preparation"), GEMINI),
        (None, ("question", "rag", "fallback", "answer"), GEMINI),
    ],
    ids=["direct", "question", "analysis", "strong_analysis", "mission", "no_fact"],
)
def test_the_mode_its_model_and_its_cost(
    kb_world: World, found: Any, expected: tuple[str, ...], model_id: str
) -> None:
    """AC-1, AC-2: one call to the model « rapide », and nothing else is started."""
    ranked(kb_world)
    models = reading(found)

    response = choose(chooser(kb_world, models), kb_world.contrats)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["mode"], body["agent"], body["rule"], body["cost_of"]) == expected
    assert (body["mode_by"], body["model_by"]) == ("automatic", "automatic")
    assert body["model"]["id"] == model_id
    assert body["max_cost_usd"] > 0
    assert body["needs_bases"] is False
    assert models.calls == [FAST]
    counted = "SELECT count(*) AS n FROM conversations"
    assert kb_world.query(kb_world.acme, counted) == [{"n": 0}]


def test_the_strong_model_pays_for_the_preparation_of_a_mission(kb_world: World) -> None:
    ranked(kb_world)
    client = chooser(kb_world, reading(facts(deliverables=2)))

    cost = choose(client, kb_world.contrats).json()["max_cost_usd"]

    assert cost == preparation_micros(CATALOG.require(CLAUDE)) / 1_000_000
    assert cost > preparation_micros(bounded(CATALOG.require(GEMINI), 1_000)) / 1_000_000


def test_a_mode_chosen_by_the_person_asks_nothing_of_a_model(kb_world: World) -> None:
    """AC-2: « Changer », and a model with it."""
    ranked(kb_world)
    models = FakeModels()

    body = choose(
        chooser(kb_world, models), kb_world.contrats, mode="question", model_id=CLAUDE
    ).json()

    assert (body["mode"], body["rule"], body["mode_by"]) == ("question", "person", "person")
    assert (body["model"]["id"], body["model_by"]) == (CLAUDE, "person")
    assert models.calls == []


def test_an_unclear_request_only_suggests_what_goes_further(kb_world: World) -> None:
    ranked(kb_world)
    unclear = facts(many_documents=True, synthesis=True, clear=False)

    body = choose(chooser(kb_world, reading(unclear)), kb_world.contrats).json()

    assert (body["mode"], body["rule"], body["suggested"]) == ("question", "unclear", "analysis")


def test_bases_are_asked_for_when_the_mode_reads(kb_world: World) -> None:
    ranked(kb_world)

    body = choose(chooser(kb_world, reading(facts()))).json()

    assert (body["mode"], body["needs_bases"]) == ("question", True)


def test_a_greeting_without_facts_asks_for_no_file(kb_world: World) -> None:
    """Spec 058, FR-8: the model « rapide » gave nothing, and there is nothing to read."""
    ranked(kb_world)

    body = choose(chooser(kb_world, reading(None))).json()

    assert (body["mode"], body["rule"], body["needs_bases"]) == ("direct", "fallback", False)


def test_without_missions_a_cheaper_mode_takes_its_place(kb_world: World) -> None:
    ranked(kb_world)
    models = reading(facts(many_documents=True, synthesis=True, deliverables=2))
    client = chooser(kb_world, models, missions_enabled=False)

    body = choose(client, kb_world.contrats).json()

    assert (body["mode"], body["rule"]) == ("analysis", "mission_not_offered")
    refused = choose(client, kb_world.contrats, mode="mission")
    assert (refused.status_code, refused.json()["code"]) == (404, "agent_not_found")


def test_without_ranks_the_default_model_does_everything(kb_world: World) -> None:
    """AC-4: too expensive to record facts, it is not asked."""
    ranked(kb_world)
    rank(kb_world, fast=None, balanced=None, strong=None)
    models = FakeModels()

    body = choose(chooser(kb_world, models), kb_world.contrats).json()

    assert (body["mode"], body["rule"], body["model"]["id"]) == ("question", "fallback", GEMINI)
    assert models.calls == []


def test_a_rank_that_cannot_be_used_is_refused_not_replaced(kb_world: World) -> None:
    """AC-4, AC-6: the provider of « équilibré » is not configured."""
    ranked(kb_world)
    rank(kb_world, balanced=CLAUDE)
    client = chooser(kb_world, reading(COMPARE), anthropic_api_key=None)

    response = choose(client, kb_world.contrats)

    assert (response.status_code, response.json()["code"]) == (403, "model_not_allowed")
    assert not any(key in response.text for key in TEST_KEYS.values())
    [event] = [e for e in kb_world.audit(kb_world.acme) if e["action"] == "agent.mode_chosen"]
    assert (event["outcome"], event["details"]["reason"]) == ("denied", "model_not_allowed")


def test_a_confidential_base_reaches_only_permitted_models(kb_world: World) -> None:
    """AC-6: the model « rapide » is not permitted, so it is not even asked for the facts."""
    ranked(kb_world, confidential=(GEMINI,))
    models = FakeModels()
    client = chooser(kb_world, models, kb_world.alice)

    body = choose(client, kb_world.rh).json()

    assert (body["rule"], body["model"]["id"]) == ("fallback", GEMINI)
    assert models.calls == []
    refused = choose(client, kb_world.rh, mode="question", model_id=CLAUDE)
    assert (refused.status_code, refused.json()["code"]) == (403, "model_not_confidential")
    # Nothing of the base goes to the assistant.
    assert choose(client, kb_world.rh, mode="direct", model_id=CLAUDE).status_code == 200


def test_a_base_out_of_reach_is_refused_before_any_call(kb_world: World) -> None:
    """AC-6: the bases come first, as for any request."""
    ranked(kb_world)
    models = reading(COMPARE)
    client = chooser(kb_world, models)

    for base in (kb_world.rh, kb_world.ventes):  # of others, of another organization
        refused = choose(client, base)
        assert (refused.status_code, refused.json()["code"]) == (404, "knowledge_base_not_found")
    assert models.calls == []


def test_a_limit_already_reached_gives_no_fact(kb_world: World) -> None:
    """The request itself is then refused, with its own answer."""
    ranked(kb_world)
    kb_world.set_spending_limits(kb_world.acme, member=1)
    models = reading(COMPARE)

    body = choose(chooser(kb_world, models), kb_world.contrats).json()

    assert (body["mode"], body["rule"]) == ("question", "fallback")
    assert models.calls == []


def test_a_guest_has_no_automatic_choice(kb_world: World) -> None:
    ranked(kb_world)

    response = choose(chooser(kb_world, FakeModels(), kb_world.dave))

    assert (response.status_code, response.json()["code"]) == (403, "permission_denied")
