"""What is shown beside a discussion (spec 064, T001; AC-1, AC-2; constitution X, XI)."""

import uuid
from datetime import timedelta
from typing import Any

import pytest

from tests.api.analyst import GEMINI, allow, data_of, events_of, leave
from tests.api.missions import desk_of, plan_of, working
from tests.api.test_mission_rights import NOTHING
from tests.api.test_regular_tasks import approve_regular, each_monday
from tests.db.conftest import insert, org_row, set_context
from tests.factories import Person, Workflow, World
from tests.fakes.models import FakeModels

PATH = "/api/activity"


@pytest.fixture
def desk(kb_world: World) -> World:
    allow(kb_world, GEMINI)
    kb_world.indexed_document(kb_world.contrats, ["Préavis de trois mois"], name="Bail.pdf")
    return kb_world


def shown(world: World, person: Person | None = None, **settings: Any) -> dict[str, Any]:
    client = desk_of(world, FakeModels(), person, **settings)
    response = client.get(PATH)
    assert response.status_code == 200
    found: dict[str, Any] = response.json()
    return found


def run_that_waits(world: World, person: Person, workflow: Workflow, hours: int) -> str:
    set_context(world.conn, org=world.acme, user=person.id)
    deadline = world.now + timedelta(hours=hours)
    row = org_row(
        "workflow_runs", world.acme, person.id, workflow_id=workflow.id, deadline=deadline
    )
    insert(world.conn, "workflow_runs", row)
    world.conn.commit()
    return str(row["id"])


def test_a_plan_waits_until_it_is_answered_or_expires(desk: World) -> None:
    """AC-1: questions say so; what is approved, or too old, is there no more."""
    carole = desk_of(desk, working(prepare=each_monday))
    assert carole.get(PATH).json() == NOTHING
    mission = plan_of(carole, desk.contrats, message="Chaque lundi, compare")
    (waiting,) = carole.get(PATH).json()["waiting"]
    assert (waiting["mission_id"], waiting["request"]) == (
        mission["mission_id"],
        "Chaque lundi, compare",
    )
    assert waiting["conversation_id"] and not waiting["asks_questions"]

    data_of(events_of(approve_regular(carole, mission)), "final")
    found = carole.get(PATH).json()
    assert found["waiting"] == [] and [one["request"] for one in found["regular"]] == [
        "Chaque lundi, compare"
    ]
    plan_of(carole, desk.contrats, message="Et les loyers")
    assert len(carole.get(PATH).json()["waiting"]) == 1
    desk.clock.advance(hours=25)
    desk.renew_sessions()
    assert shown(desk)["waiting"] == []


def test_runs_of_the_workflows_that_i_can_still_open(desk: World) -> None:
    """AC-1, AC-2: the first to expire first, by the name of their workflow; neither one that is
    over, nor of a workflow that is no longer shared with me."""
    own = desk.workflow(desk.carole, [desk.contrats], name="Veille")
    late, soon = (run_that_waits(desk, desk.carole, own, hours) for hours in (5, 2))
    runs = shown(desk)["runs"]
    assert [(one["run_id"], one["name"]) for one in runs] == [(soon, "Veille"), (late, "Veille")]
    assert {one["workflow_id"] for one in runs} == {str(own.id)}
    desk.clock.advance(hours=3)
    assert [one["run_id"] for one in shown(desk)["runs"]] == [late]

    others = desk.workflow(desk.bob, [desk.contrats], name="Secret de Bob")
    run_that_waits(desk, desk.carole, others, 20)
    assert [one["name"] for one in shown(desk)["runs"]] == ["Veille"]
    # Without the Missions, they are still there.
    without = desk.client_as(desk.carole, desk.acme, models=FakeModels())
    assert [one["name"] for one in without.get(PATH).json()["runs"]] == ["Veille"]


def test_nobody_else_sees_any_of_it(desk: World) -> None:
    """AC-2, FR-8: neither an Owner nor a colleague; a Guest has no such thing."""
    carole = desk_of(desk, working(prepare=each_monday))
    mission = plan_of(carole, desk.contrats)
    data_of(events_of(approve_regular(carole, mission)), "final")
    plan_of(carole, desk.contrats)
    own = desk.workflow(desk.carole, [desk.contrats], name="Veille")
    run_that_waits(desk, desk.carole, own, 5)
    found = carole.get(PATH).json()
    assert [len(found[part]) for part in ("waiting", "runs", "regular")] == [1, 1, 1]
    for person in (desk.alice, desk.bob):
        assert shown(desk, person) == NOTHING
    guest = desk_of(desk, FakeModels(), desk.dave)
    assert guest.get(PATH).status_code == 403


def test_a_conversation_that_is_gone_says_nothing_more(desk: World) -> None:
    """AC-2: deleted, or older than what the history keeps."""
    carole = desk_of(desk, working())
    plan_of(carole, desk.contrats)
    (waiting,) = carole.get(PATH).json()["waiting"]
    assert carole.delete(f"/api/conversations/{waiting['conversation_id']}").status_code == 204
    assert carole.get(PATH).json() == NOTHING


def test_a_lost_base_changes_nothing_here(desk: World) -> None:
    """Only what the person wrote is told, never the name of a base."""
    carole = desk_of(desk, working())
    mission = plan_of(carole, desk.contrats)
    leave(desk, desk.contrats, desk.carole)
    response = carole.get(PATH)
    assert desk.contrats.name not in response.text
    assert response.json()["waiting"][0]["mission_id"] == mission["mission_id"]
    assert uuid.UUID(mission["mission_id"])
