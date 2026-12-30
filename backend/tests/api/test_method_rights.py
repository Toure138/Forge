"""Who may do what with a method, and with whose rights it runs (spec 039, FR-9, FR-12; AC-6, AC-8;
constitution X, XI). Those of a workflow in general are in `test_workflow_rights.py`."""

from datetime import timedelta
from typing import Any

import pytest

from app.agents.blocks import limits
from tests.agents.bench import sent
from tests.api.analyst import GEMINI, allow, data_of, events_of, leave, rows, runs
from tests.api.methods import METHODS, launch, launched, stored, texts
from tests.api.missions import approve, code, desk_of, open_the_web, working
from tests.factories import Workflow, World
from tests.fakes.models import FakeModels
from tests.web.sites import FakeEngine, Sites

WORKFLOWS = "/api/workflows"
NOT_FOUND = (404, "not_found")
UNAVAILABLE = (409, "method_unavailable")
# The texts of the owner, that nobody else ever gets.
SECRETS = ("consigne-1", "consigne-2", "rendu-1", "rendu-2")


@pytest.fixture
def desk(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    allow(kb_world, GEMINI)
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    kb_world.indexed_document(kb_world.contrats, ["Préavis de trois mois en mars"])
    return kb_world


@pytest.fixture
def shared(desk: World) -> Workflow:
    return stored(desk, desk.carole, desk.contrats, shared_with=[desk.eve])


def test_the_words_that_leave_for_the_web_are_shown_to_who_agrees(desk: World) -> None:
    """Spec 037, FR-5, stands before the FR-12 of this one: these words, and nothing else."""
    tasks = [("web_search", ()), ("web_read", (0,)), ("write", (1,))]
    method = stored(desk, desk.carole, desk.contrats, tasks=tasks, shared_with=[desk.eve])
    eve = desk_of(desk, working(), desk.eve)
    open_the_web(desk, eve.app, FakeEngine(), Sites({}))
    shown = launched(eve, method)["tasks"]
    assert [task["instructions"] for task in shown] == ["préavis mars", "", ""]


def take_back(world: World, method: Workflow) -> None:
    world.execute(world.acme, "DELETE FROM workflow_shares WHERE workflow_id = %s", method.id)


def test_who_received_it_launches_with_their_own_rights(desk: World, shared: Workflow) -> None:
    """AC-6: the bases, the budget and the journal are Eve's; the instructions stay Carole's,
    wherever the Mission is shown, though the model follows them."""
    models = working()
    eve = desk_of(desk, models, desk.eve)
    path = f"{METHODS}/{shared.id}"
    whole = eve.get(WORKFLOWS).text + eve.get(f"{path}/launch").text
    assert code(eve.get(path)) == (403, "permission_denied")
    mission = launched(eve, shared)
    assert mission["from_method"] == "received"
    assert {(t["instructions"], t["expected"]) for t in mission["tasks"]} == {("", "")}
    events = events_of(approve(eve, mission))
    assert data_of(events, "final")["ending"] == "complete"
    assert any("consigne-1" in sent(messages) for messages in models.received)
    whole += str(mission) + str([event for event in events if event[0] != "final"])
    whole += eve.get(f"/api/missions/{mission['mission_id']}").text
    (conversation,) = rows(desk, "conversations", desk.eve)
    past = eve.get(f"/api/conversations/{conversation['id']}").json()
    whole += str([one["mission"] for one in past["exchanges"]])
    assert [secret for secret in SECRETS if secret in whole] == []
    assert desk.spending(desk.acme)[desk.eve.id] > 0
    assert desk.carole.id not in desk.spending(desk.acme)
    assert {entry["by"] for entry in runs(desk)} == {desk.eve.id}


def test_what_was_received_cannot_be_kept_as_ones_own(desk: World, shared: Workflow) -> None:
    """FR-12: the draft of a method would show the instructions."""
    eve = desk_of(desk, working(), desk.eve)
    mission = launched(eve, shared)
    approve(eve, mission)
    body = {"mission_id": mission["mission_id"]}
    refused = eve.get(f"{METHODS}/draft", params=body)
    assert code(refused) == (409, "mission_not_reusable")
    assert code(eve.post(f"{METHODS}/variables", json=body)) == (409, "mission_not_reusable")


def test_someone_without_the_base_launches_nothing(desk: World) -> None:
    """AC-6: neither its name nor its identifier is told."""
    method = stored(desk, desk.carole, desk.contrats, shared_with_organization=True)
    person = desk.add_person("hugo", "Hugo Faure", "hugo@acme.example")
    desk.add_member(desk.acme, person, "member")
    hugo = desk_of(desk, working(), person)
    stands = hugo.get(f"{METHODS}/{method.id}/launch")
    assert (stands.json()["knowledge_bases"], stands.json()["total_knowledge_bases"]) == ([], 1)
    refused = launch(hugo, method)
    assert code(refused) == (409, "method_bases_missing")
    for text in (stands.text, refused.text, hugo.get(WORKFLOWS).text):
        assert "Contrats" not in text and str(desk.contrats.id) not in text


def test_nobody_else_finds_it(desk: World) -> None:
    """AC-8: private, for a colleague, an administrator, a Guest and another organization."""
    method = stored(desk, desk.carole, desk.contrats)
    body = texts(desk_of(desk, FakeModels()).get(f"{METHODS}/{method.id}").json(), month=False)
    for person, org in (
        (desk.eve, desk.acme),
        (desk.alice, desk.acme),
        (desk.gina, desk.globex),
        (desk.dave, desk.acme),
    ):
        client = desk.client_as(
            person, org, models=FakeModels(), settings={"missions_enabled": True}
        )
        expected = (403, "permission_denied") if person is desk.dave else NOT_FOUND
        path = f"{METHODS}/{method.id}"
        for response in (
            client.get(path),
            client.put(path, json=body),
            client.get(f"{path}/launch"),
            client.post(f"{path}/launch", json={"answers": ["mars"]}),
        ):
            assert code(response) == expected, person.name


@pytest.mark.parametrize("how", ["share", "deleted", "base"])
def test_a_plan_that_waits_cannot_be_approved_without_its_method(
    desk: World, shared: Workflow, how: str
) -> None:
    """FR-9, FR-12: the share taken back, the method deleted, or the base out of reach."""
    models = working()
    eve = desk_of(desk, models, desk.eve)
    mission = launched(eve, shared)
    if how == "share":
        take_back(desk, shared)
    elif how == "deleted":
        carole = desk_of(desk, FakeModels())
        assert carole.delete(f"{WORKFLOWS}/{shared.id}").status_code == 204
    else:
        leave(desk, desk.contrats, desk.eve)
    path = f"/api/missions/{mission['mission_id']}"
    assert eve.get(path).json()["offer"] is None
    refused = code(approve(eve, mission))
    assert refused == ((409, "no_readable_knowledge_base") if how == "base" else UNAVAILABLE)
    assert models.calls == []


def test_a_share_taken_back_stops_the_mission(desk: World, shared: Workflow) -> None:
    """FR-12: before the next call to the model."""
    models = working()
    read = models.default.steps["read"]  # type: ignore[union-attr]

    def reading(messages: Any) -> Any:
        take_back(desk, shared)
        return read(messages)

    models.default.steps["read"] = reading  # type: ignore[union-attr]
    eve = desk_of(desk, models, desk.eve)
    events = events_of(approve(eve, launched(eve, shared)))
    assert data_of(events, "error")["code"] == "mission_access_lost"
    assert models.default.stages == ["read"]  # type: ignore[union-attr]


def test_without_the_missions_there_is_no_method(desk: World, shared: Workflow) -> None:
    carole = desk.client_as(desk.carole, desk.acme, models=FakeModels())
    assert code(carole.get(f"{METHODS}/{shared.id}/launch")) == (404, "agent_not_found")
