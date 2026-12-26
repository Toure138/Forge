"""Describe a need, receive a workflow to correct (spec 021, T009 to T011 and T013; plan « Contrat
API », P5 to P7; AC-1, AC-2, AC-5, AC-6, AC-7)."""

import dataclasses
from typing import Any

import pytest

from app.agents.blocks.limits import OUTPUT_TOKENS
from app.agents.proposal.agent import max_cost_micros
from app.agents.proposal.prompts import proposal_messages
from app.api.proposal_stream import MESSAGES
from app.core.llm import Catalog, bounded
from app.schemas.workflow_proposals import ProposalOptions
from tests.agents.test_proposal import ASK, PROPOSAL, READ, SEARCH, WRITE, answered, with_steps
from tests.api.analyst import CLAUDE, GEMINI, GEMINI_REF, allow, data_of, events_of, rows
from tests.api.proposals import (
    BAD,
    GOOD,
    MAXIMUM,
    NEED,
    OPTIONS,
    OUTCOMES,
    Counter,
    answering,
    logged,
    names,
)
from tests.api.test_workflow_examples import saved
from tests.api.workflow import WORKFLOWS, careful
from tests.factories import World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeModels

NO_TOOLS = "openai:gpt-test"


def test_options_give_the_maximum_of_each_model(kb_world: World) -> None:
    """AC-1 (FR-3, FR-4): the models of the organization that take tools and have a price, each with
    the most one request can cost. A default that cannot be used leaves nothing chosen. Nothing is
    asked of any model, nor set aside."""
    world, models = kb_world, answering()
    gpt = TEST_CATALOG.require(NO_TOOLS)
    without_tools = dataclasses.replace(gpt, capabilities=gpt.capabilities - {"tools"})
    catalog = Catalog(
        tuple(without_tools if entry.id == NO_TOOLS else entry for entry in TEST_CATALOG.entries)
    )
    counter = Counter(world)
    carole = counter.client(models, catalog=catalog)
    allow(world, CLAUDE, GEMINI, NO_TOOLS, "ollama:local-test")
    shown = ProposalOptions.model_validate(carole.get(OPTIONS).json())
    expected = {
        model_id: max_cost_micros(bounded(TEST_CATALOG.require(model_id), OUTPUT_TOKENS))
        for model_id in (CLAUDE, GEMINI)
    }
    found = {offer.model.id: round(offer.max_cost_usd * 1_000_000) for offer in shown.models}
    assert found == expected
    assert shown.default_model_id == CLAUDE

    for default in (NO_TOOLS, "ollama:local-test"):
        allow(world, default, GEMINI)
        told = carole.get(OPTIONS).json()
        assert [offer["model"] for offer in told["models"]] == [GEMINI_REF]
        assert told["default_model_id"] is None
    counter.nothing_was_paid(models)


@pytest.mark.parametrize("need", ["", " \n\t", "x" * 4_001, "a\x00b", None, 3])
def test_empty_or_long_need_calls_nothing(kb_world: World, need: Any) -> None:
    """AC-1 (FR-2): refused before anything, without giving the text back. This is not a request:
    it is not in the journal."""
    counter, models = Counter(kb_world), answering(GOOD)
    refused = counter.ask(counter.client(models), need=need)
    assert refused.status_code == 422
    # The format of FastAPI, without the value received (`architecture.md`, « Erreurs »).
    assert all("input" not in error for error in refused.json()["detail"])
    if isinstance(need, str) and need.strip():
        assert need not in refused.text
    counter.nothing_was_paid(models)
    assert counter.journal() == []


@pytest.mark.parametrize("outcome", list(OUTCOMES))
def test_each_outcome(kb_world: World, outcome: str) -> None:
    """AC-5 (FR-10, FR-28): the model, then one of the three outcomes, whole, and nothing before.
    One call is enough; it is logged, paid at its cost, and no workflow is created."""
    counter, models = Counter(kb_world), answering(OUTCOMES[outcome], GOOD)
    events = events_of(counter.ask(counter.client(models), need=f"  {NEED}\n"))
    assert names(events) == ["metadata", "final", "done"]
    assert data_of(events, "metadata") == {"model": GEMINI_REF}
    final = data_of(events, "final")
    (args,) = [call["args"] for call in OUTCOMES[outcome].tool_calls]
    assert final["outcome"] == outcome
    for field in set(args) - {"steps"}:
        assert final[field] == args[field]
    assert set(final) == set(args) | ({"why"} if outcome == "proposal" else set())
    assert models.received == [proposal_messages(NEED)]
    expected = logged(counter.person, outcome, "success", 1)
    assert counter.journal() == [expected]
    assert counter.reservations() == [(MAXIMUM, expected["cost_micros"])]
    assert counter.used == expected["cost_micros"]
    assert rows(kb_world, "workflows", counter.person) == []


def test_proposal_creates_nothing_until_saved(kb_world: World) -> None:
    """AC-2 (FR-5): what is proposed names neither base nor model. Saved by its person, as it is
    and with a base they chose, it becomes an ordinary workflow."""
    counter = Counter(kb_world)
    carole = counter.client(answering(GOOD))
    final = data_of(events_of(counter.ask(carole)), "final")
    assert not {"knowledge_base_ids", "default_model_id"} & set(final)
    assert carole.get(WORKFLOWS).json() == []

    content = {name: final[name] for name in ("name", "description", "steps")}
    without_base = carole.post(WORKFLOWS, json=content)
    assert without_base.status_code == 422
    made = carole.post(WORKFLOWS, json=content | {"knowledge_base_ids": [kb_id(kb_world)]})
    assert made.status_code == 201, made.text
    assert {name: made.json()[name] for name in content} == content
    assert made.json()["default_model_id"] is None


def kb_id(world: World) -> str:
    return str(world.contrats.id)


UNREADABLE = "Je propose de chercher, puis d'écrire."


def test_two_wrong_answers_then_nothing(kb_world: World) -> None:
    """AC-6 (FR-14, FR-15): two calls, then a closed code, without the answers nor why they were
    refused. Both are paid."""
    counter, models = Counter(kb_world), answering(BAD, UNREADABLE, GOOD)
    response = counter.ask(counter.client(models))
    events = events_of(response)
    assert names(events) == ["metadata", "error", "done"]
    code = "proposal_rejected"
    assert data_of(events, "error") == {"code": code, "message": MESSAGES["proposal_rejected"]}
    for text in (PROPOSAL["name"], WRITE["why"], "knowledge_base", "extra", UNREADABLE):
        assert text not in response.text
    assert models.calls == [GEMINI] * 2
    expected = logged(counter.person, "rejected", "error", 2)
    assert counter.journal() == [expected]
    assert counter.reservations() == [(MAXIMUM, expected["cost_micros"])]


def test_second_answer_is_shown(kb_world: World) -> None:
    """AC-6 (FR-15): only the second one, whole; the model got the same request twice."""
    counter, models = Counter(kb_world), answering(BAD, GOOD)
    events = events_of(counter.ask(counter.client(models)))
    assert data_of(events, "final")["name"] == PROPOSAL["name"]
    assert models.received == [proposal_messages(NEED)] * 2
    assert counter.journal() == [logged(counter.person, "proposal", "success", 2)]


def test_saved_proposal_still_asks_for_agreement(kb_world: World) -> None:
    """AC-7 (FR-16, FR-17): « Lire » without « Faire valider » gets one. Launched, the workflow
    tells its cost and its bases, needs the agreement to them, and stops at the list."""
    world, counter = kb_world, Counter(kb_world)
    world.indexed_document(world.contrats, ["contrats Acme : durée d'un an"], name="Acme.pdf")
    forgotten = answered(with_steps(ASK, SEARCH, READ, WRITE))
    final = data_of(events_of(counter.ask(counter.client(answering(forgotten)))), "final")
    assert [step["block"] for step in final["steps"]] == [
        *("ask", "search", "approve", "read", "write"),
    ]
    assert [index for index, why in enumerate(final["why"]) if why is None] == [2]

    models: FakeModels = careful()
    carole = counter.client(models)
    content = {name: final[name] for name in ("name", "description", "steps")}
    made = carole.post(WORKFLOWS, json=content | {"knowledge_base_ids": [kb_id(world)]})
    path = f"{WORKFLOWS}/{saved(world, world.carole, made).id}"
    shown = carole.get(f"{path}/launch").json()
    assert shown["max_cost_usd"] > 0 and not shown["reads_without_approval"]
    launch = {"model_id": GEMINI, "answers": ["contrat Acme", ""]}
    for agreement in ({}, {"fingerprint": "0" * 64}):
        refused = carole.post(f"{path}/runs", json=launch | agreement)
        assert refused.status_code in (409, 422), refused.text
    assert models.calls == []
    events = events_of(
        carole.post(f"{path}/runs", json=launch | {"fingerprint": shown["fingerprint"]})
    )
    assert data_of(events, "approval")["approval"]["kind"] == "documents"
    assert models.calls == []  # nothing is read before the list is approved
