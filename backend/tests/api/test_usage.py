"""GET /api/organization/usage (spec 038, plan P6; FR-15; AC-10): the totals of the month, by mode
and by models, for those who manage the spending."""

import json

import pytest

from tests.agents.test_choice_rules import facts
from tests.api.analyst import GEMINI
from tests.api.choices import CATALOG, FAST, choose, chooser, ranked, reading
from tests.api.test_members import PERMISSION_DENIED
from tests.api.test_rag_agent import rag_run
from tests.factories import World

QUESTION = "Quel est le préavis du Xylophone ?"
PATH = "/api/organization/usage"


@pytest.fixture
def used(kb_world: World) -> World:
    """Carole: a choice then the question it gave, and one that she chose herself."""
    ranked(kb_world)
    kb_world.indexed_document(kb_world.contrats, ["Le préavis est de trois mois."])
    models = reading(facts(), **{GEMINI: ["Rien [NOT_FOUND]"] * 4})
    carole = chooser(kb_world, models, rag_robust_steps=False)
    assert choose(carole, kb_world.contrats, message=QUESTION).json()["mode"] == "question"
    for automatic in (True, False):
        asked = rag_run(carole, [kb_world.contrats], QUESTION, automatic=automatic)
        assert asked.status_code == 200, asked.text
    return kb_world


def test_totals_by_mode_and_by_models(used: World) -> None:
    body = used.client_as(used.bob, used.acme, catalog=CATALOG).get(PATH).json()

    question, choice = body["by_mode"]
    assert (question["mode"], question["runs"], question["automatic"]) == ("question", 2, 1)
    assert (choice["mode"], choice["runs"], choice["cost_usd"]) == ("choice", 1, 0.00014)
    assert question["cost_usd"] > choice["cost_usd"]
    by_models = {tuple(one["models"]): one["runs"] for one in body["by_models"]}
    assert by_models == {("Gemini (test)",): 2, ("Gemini rapide (test)",): 1}
    told = json.dumps(body)
    for secret in ("Xylophone", str(used.carole.id), used.carole.name, FAST):
        assert secret not in told


def test_only_this_month_and_this_organization(used: World) -> None:
    elsewhere = used.client_as(used.gina, used.globex, catalog=CATALOG).get(PATH)
    assert elsewhere.json()["by_mode"] == []
    used.clock.advance(days=8)
    used.renew_sessions()
    later = used.client_as(used.bob, used.acme, catalog=CATALOG).get(PATH)
    assert later.json()["by_models"] == []


@pytest.mark.parametrize("who", ["carole", "dave"])
def test_those_who_do_not_manage_the_spending_see_nothing(used: World, who: str) -> None:
    response = used.client_as(getattr(used, who), used.acme).get(PATH)
    assert (response.status_code, response.json()) == (403, PERMISSION_DENIED)
