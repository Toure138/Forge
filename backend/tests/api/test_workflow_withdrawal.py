"""A person loses a workflow while one of its runs works or waits (spec 020, FR-12, FR-13; plan
« Une exécution terminée par FR-12 »): the run ends at once, without a result, and answers like one
that does not exist; its budget goes back to whoever launched it. What had ended before stays
theirs.

Carole owns the workflow; Eve, a Member, received it. LETTER waits after its first « Rédiger ».
The race between a withdrawal and a launch is in `services/test_workflow_concurrency.py`.
"""

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.agents.test_workflow_graph import writer
from tests.api.analyst import data_of, events_of, leave
from tests.api.spending import COST, USAGE
from tests.api.test_analyst_runs import Blocked
from tests.api.test_rag_confidentiality import add_kb_member
from tests.api.test_require_kb import snapshot
from tests.api.test_workflow_approval import ANSWERS, RUN, approve, paused
from tests.api.test_workflows import WORKFLOWS
from tests.api.workflow import RUNS, Office, careful, entry, usage
from tests.factories import Person, Workflow, World
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import LETTER, search, write

CAUSES = ("named", "organization", "deleted")


def given(
    world: World, *people: Person, organization: bool = False, steps: Any = LETTER
) -> Workflow:
    """A workflow of Carole, on « Contrats », shared by name with `people`."""
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    return world.workflow(
        world.carole,
        [world.contrats],
        steps=steps,
        shared_with=list(people),
        shared_with_organization=organization,
    )


def withdraw(owner: TestClient, workflow: Workflow, cause: str, person: Person) -> None:
    """The owner is told that it is done, and nothing else (FR-9)."""
    path = f"{WORKFLOWS}/{workflow.id}"
    if cause == "named":
        answer = owner.delete(f"{path}/shares/{person.id}")
    elif cause == "organization":
        answer = owner.put(f"{path}/sharing", json={"shared_with_organization": False})
    else:
        answer = owner.delete(path)
    assert (answer.status_code, answer.content) == (204, b"")


def asked(client: TestClient, run_id: str) -> list[httpx.Response]:
    """Everything that a person can ask of a run."""
    path = f"{RUNS}/{run_id}"
    return [
        client.get(path),
        client.post(f"{path}/approve", json={"step_index": 3}),
        client.post(f"{path}/refuse"),
        client.post(f"{path}/stop"),
        client.get(f"{path}/sources/1"),
    ]


@pytest.mark.parametrize("state", ["at work", "waiting"])
@pytest.mark.parametrize("cause", CAUSES)
async def test_lost_access_ends_the_runs(kb_world: World, cause: str, state: str) -> None:
    """AC-11 (FR-12, FR-20): whatever takes the workflow away, no other call is made, no result nor
    text is kept, without waiting for Eve to come back; the rest is given back to her, once, and
    the journal says it in her name, by nobody. She gets one message, then the answer of a run that
    does not exist."""
    world, office = kb_world, Office(kb_world)
    named = [] if cause == "organization" else [world.eve]
    workflow = given(world, *named, organization=cause == "organization")
    blocked = Blocked(writer)
    models = careful() if state == "waiting" else FakeModels(default=blocked, usage=USAGE)
    app = office.app(models)
    owner, eve = world.client_as(world.carole, world.acme), office.client()
    async with app.router.lifespan_context(app):
        page = office.page(app, workflow, ANSWERS)
        reading = asyncio.create_task(page.read())
        try:
            await (page.over.wait() if state == "waiting" else blocked.reached())
            run = office.run()
            assert run["status"] == ("waiting" if state == "waiting" else "running")
            logged = entry(office, workflow, run["id"], "stopped", **usage(1))
            withdraw(owner, workflow, cause, world.eve)
            if state == "waiting":
                assert office.used == COST  # before anyone comes back, the worker included
                assert len(office.journal()) == 1
            if cause != "deleted":
                left = office.run()
                assert (left["status"], left["ended_reason"]) == ("stopped", "access_lost")
                assert (left["pending"], left["answers"], left["citations"]) == (None, None, [])
            missing = [snapshot(answer) for answer in asked(eve, str(uuid.uuid4()))]
            assert [a[0] for a in missing] == [404] * 5
            assert [snapshot(answer) for answer in asked(eve, str(run["id"]))] == missing
        finally:
            blocked.release.set()
        await reading
    if state == "at work":
        assert [name for name, _ in page.events if name in ("approval", "final")] == []
        assert data_of(page.events, "error") == {
            "code": "run_stopped",
            "message": "The run was stopped.",
            "step_index": 2,
        }
    assert len(models.received) == 1
    assert eve.get(f"{WORKFLOWS}/{workflow.id}/launch").status_code == 404
    assert [snapshot(answer) for answer in asked(eve, str(run["id"]))] == missing
    office.nothing_left_to_end()
    assert [r["status"] for r in office.runs()] == ([] if cause == "deleted" else ["stopped"])
    assert office.used == COST
    assert None not in [spent for _, spent in office.reservations()]
    assert office.journal() == [logged | {"outcome": "denied", "reason": "access_lost"}]
    (author,) = [e["actor_user_id"] for e in world.audit(world.acme) if e["action"] == RUN]
    assert author is None


@pytest.mark.parametrize("first", ["named", "organization"])
def test_access_by_another_way_keeps_the_run(kb_world: World, first: str) -> None:
    """AC-11 (FR-12): Eve has the workflow by name AND with the organization. One of them taken
    back, her runs go on; then the other, the one that still waits ends. Those of Bob, who has it
    by name, and of Carole, its owner, are never touched."""
    world, eves = kb_world, Office(kb_world)
    add_kb_member(world, world.contrats, world.bob, "reader")
    workflow = given(world, world.eve, world.bob, organization=True)
    others = [Office(world, person) for person in (world.bob, world.carole)]
    waits = [(o, c := o.client(careful()), paused(o, c, workflow)) for o in others]
    owner, eve = waits[1][1], eves.client(careful())
    going_on, ending = paused(eves, eve, workflow), paused(eves, eve, workflow)

    withdraw(owner, workflow, first, world.eve)
    assert {run["status"] for run in eves.runs()} == {"waiting"}
    assert events_of(approve(eve, going_on))[-2][0] == "final"

    withdraw(owner, workflow, "organization" if first == "named" else "named", world.eve)
    assert sorted(run["status"] for run in eves.runs()) == ["completed", "stopped"]
    assert eve.get(f"{RUNS}/{ending['run_id']}").status_code == 404
    for other, client, shown in waits:
        assert other.run()["status"] == "waiting"
        assert events_of(approve(client, shown))[-2][0] == "final"


def test_sources_after_a_withdrawal_and_a_deletion(kb_world: World) -> None:
    """AC-13 (FR-13): the result of Eve was shown before Carole took the workflow back: its sources
    still open, as long as she can read their base; once the workflow is deleted, none does."""
    world, office = kb_world, Office(kb_world)
    workflow = given(world, world.eve, steps=[search(), write()])
    owner, eve = world.client_as(world.carole, world.acme), office.client(careful())
    run_id = data_of(events_of(office.launch(eve, workflow)), "metadata")["run_id"]
    path = f"{RUNS}/{run_id}"

    withdraw(owner, workflow, "named", world.eve)
    assert eve.get(path).json()["status"] == "completed"
    opened: dict[str, Any] = eve.get(f"{path}/sources/1").json()
    assert (opened["status"], opened["citation"]["document_name"]) == ("available", "Acme.pdf")
    leave(world, world.contrats, world.eve)
    removed = {"status": "access_removed", "citation": None}
    assert eve.get(f"{path}/sources/1").json() == removed
    add_kb_member(world, world.contrats, world.eve, "reader")
    assert eve.get(f"{path}/sources/1").json() == opened

    withdraw(owner, workflow, "deleted", world.eve)
    assert [answer.status_code for answer in asked(eve, run_id)] == [404] * 5
