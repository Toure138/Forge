"""What a method leaves in the logs, and what its owner is told of its launches (spec 039, FR-15,
FR-16; AC-9; constitution VIII)."""

import logging
from datetime import timedelta
from typing import Any

import pytest

from app.agents.blocks import limits
from tests.agents.missions import called
from tests.api.analyst import GEMINI, allow, runs
from tests.api.methods import METHODS, WITNESSES, a_mission, launch, launched, stored, texts
from tests.api.missions import approve, code, desk_of, working
from tests.api.test_analyst_logs import assert_no_content
from tests.api.test_mission_runs import draft as silent
from tests.factories import World

WORKFLOWS = "/api/workflows"
# One invented word per text of a method.
WORDS = {
    "name": "Xylophone",
    "description": "Bandonion",
    "goal": "Numbat",
    "task": "Quokka",
    "instructions": "Ocelot",
    "item": "Salamandre",
    "variable": "Pangolin",
    "question": "Cormoran",
    "answer": "Tamanoir",
    "secret": "Zibeline",
}


@pytest.fixture
def desk(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    allow(kb_world, GEMINI)
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    return kb_world


def test_no_text_of_a_method_is_logged(desk: World, caplog: pytest.LogCaptureFixture) -> None:
    """AC-9: the whole life of a method, refusals and a failure of its help included."""
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")

    def helping(_: Any) -> Any:
        if len(asked) == 1:
            raise RuntimeError(" ".join(WORDS.values()))
        asked.append(True)
        return called(
            "ProposeVariables",
            variables=[{"value": "mars", "name": "x", "question": WORDS["question"]}],
        )

    asked: list[bool] = []
    carole, mission = a_mission(desk, variables=helping)
    for status in (200, 500):
        response = carole.post(f"{METHODS}/variables", json={"mission_id": mission})
        assert response.status_code == status
    body = texts(carole.get(f"{METHODS}/draft", params={"mission_id": mission}).json(), month=False)
    place = f"{{{{{WORDS['variable']}}}}}"
    first, second, third = body["tasks"]
    body |= {
        "name": WORDS["name"],
        "description": WORDS["description"],
        "goal": f"{WORDS['goal']} {place}",
        "tasks": [
            first,
            second,
            third | {"name": WORDS["task"], "expected": WORDS["instructions"]},
        ],
        "expected_items": [{"text": WORDS["item"], "form": "text"}],
        "variables": [{"name": WORDS["variable"], "question": WORDS["question"]}],
    }
    wrong = body | {"variables": [], "mission_id": mission, "confirmed": True}
    assert code(carole.post(METHODS, json=wrong)) == (422, "invalid_method")
    made = carole.post(METHODS, json=wrong | {"variables": body["variables"]}).json()
    path = f"{METHODS}/{made['id']}"
    assert carole.put(path, json=body | {"description": "autre"}).status_code == 200
    share = {"email": desk.eve.email}
    assert carole.post(f"{WORKFLOWS}/{made['id']}/shares", json=share).status_code == 201
    answered = carole.post(f"{path}/launch", json={"answers": [WORDS["answer"]]}).json()
    shown = carole.get(f"/api/missions/{answered['mission_id']}").json()
    assert WORDS["answer"] in shown["understanding"]["goal"]
    assert approve(carole, shown).status_code == 200
    assert carole.post(f"{path}/launch", json={"answers": ["x" * 201]}).status_code == 422
    assert carole.delete(f"{WORKFLOWS}/{made['id']}").status_code == 204

    assert_no_content(desk, caplog, WORDS)
    assert_no_content(desk, caplog, dict(enumerate_words(WITNESSES)))
    entries = [e for e in desk.audit(desk.acme) if e["action"].startswith("workflow.")]
    assert [e["action"] for e in entries] == [
        "workflow.created",
        "workflow.updated",
        "workflow.shared",
        "workflow.deleted",
    ]
    last = [entry for entry in runs(desk) if entry.get("method_id")]
    assert [(e["stage"], e["method_id"], e["ending"]) for e in last] == [
        ("mission", made["id"], "complete")
    ]


def enumerate_words(words: tuple[str, ...]) -> list[tuple[str, str]]:
    return [(f"witness {n}", word) for n, word in enumerate(words)]


def test_the_owner_sees_only_their_own_launches(desk: World) -> None:
    """AC-9, FR-15: their number, those that were complete, their mean cost; whoever received it
    is told nothing, and nothing says to Carole that Eve launched it."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    method = stored(desk, desk.carole, desk.contrats, shared_with=[desk.eve])

    def used(client: Any) -> Any:
        (one,) = client.get(WORKFLOWS).json()
        return one["method"]["use"]

    carole, eve = desk_of(desk, working()), desk_of(desk, working(), desk.eve)
    assert used(carole) == {"launches": 0, "complete": 0, "average_cost_usd": None}
    assert used(eve) is None
    approve(eve, launched(eve, method))
    assert launch(carole, method).status_code == 201  # never approved: no launch
    assert used(carole)["launches"] == 0
    approve(carole, launched(carole, method))
    failing = desk_of(desk, working(write=silent))
    approve(failing, launched(failing, method))
    mine = [e["cost_micros"] for e in runs(desk) if e["by"] == desk.carole.id and "ending" in e]
    assert len(mine) == 2
    use = used(carole)
    assert (use["launches"], use["complete"]) == (2, 1)
    assert use["average_cost_usd"] == pytest.approx(sum(mine) / 2 / 1_000_000)
    assert used(eve) is None
