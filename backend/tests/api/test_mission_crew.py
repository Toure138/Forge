"""An automatic conversation through the API (spec 038, plan P4 to P6; FR-7 to FR-10, FR-15; AC-4 to
AC-6, AC-10): the model of each task before the approval, what the run asks of each, and the log."""

from typing import Any

import pytest
from langchain_core.exceptions import ModelAPIError
from langchain_core.messages import AIMessage, BaseMessage

from tests.agents.missions import THREE, answer, prepared
from tests.api.analyst import CLAUDE, GEMINI, allow, data_of, events_of, runs
from tests.api.choices import CATALOG, FAST, rank, ranked
from tests.api.missions import SETTINGS, MissionWorker, approve, ask, code, plan_of
from tests.api.test_rag_agent import follow_up, last_run_entry, rag_run
from tests.factories import Person, World
from tests.fakes.models import FakeModels

ITEMS = [{"text": "Le préavis"}, {"text": "La durée"}, {"text": "Le prix"}]


def comparison(messages: list[BaseMessage]) -> AIMessage:
    """Search, read, write, with three things expected."""
    tasks = [THREE[0] | {"instructions": "préavis"}, *THREE[1:]]
    return prepared(answer(tasks=tasks, expected_items=ITEMS))


def three(**steps: Any) -> FakeModels:
    return FakeModels(default=MissionWorker(prepare=comparison, **steps), usage=(1_000, 100))


@pytest.fixture
def desk(kb_world: World) -> World:
    ranked(kb_world)
    kb_world.indexed_document(kb_world.contrats, ["Le préavis est de trois mois."], name="A.pdf")
    kb_world.indexed_document(kb_world.contrats, ["Le préavis est d'un mois."], name="B.pdf")
    return kb_world


def browser(world: World, models: FakeModels, person: Person | None = None, **more: Any) -> Any:
    return world.client_as(
        person or world.carole,
        world.acme,
        models=models,
        catalog=CATALOG,
        settings=SETTINGS | more,
    )


def test_each_task_is_shown_with_its_model_then_done_by_it(desk: World) -> None:
    """AC-4, AC-10."""
    models = three()
    carole = browser(desk, models)

    mission = plan_of(carole, desk.contrats, automatic=True, model_id=GEMINI)

    assert models.calls == [CLAUDE]  # the plan is the work of the strong one
    shown = [None if t["model"] is None else t["model"]["id"] for t in mission["tasks"]]
    assert shown == [None, GEMINI, CLAUDE]
    assert mission["offer"]["model"]["id"] == GEMINI
    assert [one["id"] for one in mission["offer"]["models"]] == [GEMINI, CLAUDE]

    models.calls.clear()
    final = data_of(events_of(approve(carole, mission)), "final")

    assert final["outcome"] == "answered"
    assert models.calls == [GEMINI, GEMINI, CLAUDE, GEMINI]  # two readings, the text, the opinion
    rank(desk, strong=None)  # the history does not depend on the ranks of the day
    kept = carole.get(f"/api/missions/{mission['mission_id']}").json()
    assert [t["model"] for t in kept["tasks"]] == [t["model"] for t in mission["tasks"]]
    assert [t["redone"] for t in kept["tasks"]] == [False] * 3
    preparation, *_, run = runs(desk)
    assert (preparation["automatic"], preparation["models"]) == (True, CLAUDE)
    assert set(run["models"].split(",")) == {GEMINI, CLAUDE}
    assert (run["automatic"], run["tasks_redone"]) == (True, 0)
    assert run["cost_micros"] <= mission["offer"]["max_cost_usd"] * 1_000_000


def test_the_cost_of_a_preparation_is_that_of_the_strong_model(desk: World) -> None:
    """FR-9: the same before the first request, and when the conversation is opened again."""
    carole = browser(desk, three())
    chosen = carole.post("/api/choices", json={"message": "?", "mode": "mission"}).json()
    costs = carole.get("/api/missions/preparation-costs").json()

    [strong] = [cost for cost in costs if cost["automatic"]]
    assert strong["model_id"] == CLAUDE
    assert chosen["max_cost_usd"] == strong["max_cost_usd"]
    for automatic in (True, False):
        thread = data_of(events_of(ask(carole, desk.contrats, automatic=automatic)), "metadata")[
            "thread_id"
        ]
        assert carole.get(f"/api/conversations/{thread}").json()["automatic"] is automatic


def test_a_chosen_model_does_everything(desk: World) -> None:
    """AC-2, AC-4: neither without « Automatique », nor without ranks."""
    models = three()
    carole = browser(desk, models)
    chosen = plan_of(carole, desk.contrats, model_id=GEMINI)
    rank(desk, strong=None)
    without = plan_of(carole, desk.contrats, automatic=True)

    for mission in (chosen, without):
        assert [task["model"] for task in mission["tasks"]] == [None] * 3
        assert len(mission["offer"]["models"]) == 1
    assert set(models.calls) == {GEMINI}
    assert ["automatic" in run for run in runs(desk)] == [False, True]


def test_a_task_done_again_is_told_and_kept(desk: World) -> None:
    """AC-5: a writing without a word from the balanced model."""

    def plan(messages: list[BaseMessage]) -> AIMessage:
        tasks = [THREE[0] | {"instructions": "préavis"}, *THREE[1:]]
        return prepared(answer(tasks=tasks))

    models = FakeModels(
        by_model={
            CLAUDE: MissionWorker(prepare=plan),
            GEMINI: MissionWorker(write=lambda _: ""),
        },
        usage=(1_000, 100),
    )
    carole = browser(desk, models)
    mission = plan_of(carole, desk.contrats, automatic=True)
    events = events_of(approve(carole, mission))

    assert data_of(events, "final")["outcome"] == "answered"
    again = [data for name, data in events if name == "step" and data.get("redone")]
    assert again == [{"task": 2, "state": "running", "redone": True}]
    kept = carole.get(f"/api/missions/{mission['mission_id']}").json()
    assert [task["redone"] for task in kept["tasks"]] == [False, False, True]
    assert runs(desk)[-1]["tasks_redone"] == 1


def test_a_failure_of_the_provider_changes_no_model(desk: World) -> None:
    """AC-6."""

    def broken(_: list[BaseMessage]) -> str:
        raise ModelAPIError("panne")

    models = FakeModels(
        by_model={
            CLAUDE: MissionWorker(prepare=comparison, write=broken),
            GEMINI: MissionWorker(),
        }
    )
    carole = browser(desk, models)
    mission = plan_of(carole, desk.contrats, automatic=True)
    models.calls.clear()
    error = data_of(events_of(approve(carole, mission)), "error")

    assert error["code"] == "model_unavailable"
    assert models.calls.count(CLAUDE) == 2 and models.calls[-1] == CLAUDE


@pytest.mark.parametrize("case", ["not_confidential", "unavailable", "removed"])
def test_a_strong_model_that_may_not_be_used_is_refused(desk: World, case: str) -> None:
    """AC-6: neither replaced by the balanced one, nor told more than for any model."""
    base = desk.contrats
    more: dict[str, Any] = {}
    if case == "not_confidential":
        ranked(desk, confidential=(GEMINI,))
        base = desk.rh
    elif case == "unavailable":
        more = {"anthropic_api_key": None}
    models = three()
    person = desk.alice if case == "not_confidential" else desk.carole
    client = browser(desk, models, person, **more)
    if case == "removed":
        mission = plan_of(client, base, automatic=True)
        models.calls.clear()
        rank(desk, strong=None)
        allow(desk, GEMINI, FAST)
        changed = approve(client, mission)
        assert code(changed) == (409, "mission_changed")
    else:
        refused = ask(client, base, automatic=True)
        assert code(refused) == (
            403,
            "model_not_confidential" if case == "not_confidential" else "model_not_allowed",
        )
    assert models.calls == []


def test_the_fast_model_words_the_searches_of_a_question(desk: World) -> None:
    """FR-7: the follow-up question is put in words by it, the answer stays with the other."""
    models = FakeModels(
        by_model={FAST: ["Quel est le préavis du contrat B ?"], GEMINI: ["Rien [NOT_FOUND]"] * 3}
    )
    carole = browser(desk, models, rag_robust_steps=True)
    first = rag_run(carole, [desk.contrats], model_id=GEMINI, automatic=True)
    assert first.status_code == 200, first.text
    models.calls.clear()

    response = follow_up(carole, first.json()["thread_id"], "Et pour B ?")

    assert response.status_code == 200, response.text
    assert models.calls[:2] == [FAST, GEMINI]
    details = last_run_entry(desk)["details"]
    assert details["model_id"] == GEMINI
    assert set(details["models"].split(",")) == {GEMINI, FAST}


def test_a_fast_model_that_may_not_read_these_bases_is_left_aside(desk: World) -> None:
    """AC-6: the model shown does this work as well."""
    ranked(desk, confidential=(GEMINI,))
    models = FakeModels(by_model={GEMINI: ["Rien [NOT_FOUND]"] * 6})
    alice = browser(desk, models, desk.alice, rag_robust_steps=True)
    first = rag_run(alice, [desk.rh], model_id=GEMINI, automatic=True)
    follow_up(alice, first.json()["thread_id"], "Et pour B ?")

    assert set(models.calls) == {GEMINI}
    assert last_run_entry(desk)["details"]["models"] == GEMINI
