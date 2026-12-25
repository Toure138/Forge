"""Leaving an organization, or losing `workflows:use`, ends the runs of the person and keeps their
workflows (spec 018, T017; FR-8, AC-4; plan « Qui termine quoi », « Verrous »), which go on without
them for whoever received them, until they come back (spec 020, FR-17, FR-18; AC-16, AC-17).

Eve, a Member of Acme, reads « Contrats »; Alice is the only Owner of Acme, Bob an Admin.
"""

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any

import httpx
import pytest
from sqlalchemy.exc import OperationalError

from app.db.context import organization_transaction
from app.services import person_runs, spending, workflow_runs
from tests.agents.test_workflow_graph import writer
from tests.api.analyst import GEMINI, data_of, events_of
from tests.api.spending import COST, USAGE, unavailable_account
from tests.api.test_analyst_runs import Blocked
from tests.api.test_rag_confidentiality import add_kb_member
from tests.api.test_workflow_approval import ANSWERS, CLOSED, approve, paused, refused
from tests.api.test_workflows import WORKFLOWS, body
from tests.api.workflow import RUNS, Office, careful, entry, usage
from tests.conftest import create_test_engine
from tests.db.test_db_roles import add_run, run_state, used_by
from tests.factories import Person, World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeModels
from tests.services.test_drive_access import principal_of
from tests.services.test_person_runs import CAPS, wait_for_a_blocked_transaction
from tests.test_workflow_schemas import LETTER, NEWS

MEMBERS = "/api/organization/members"
WAYS = ["leave", "remove", "guest"]


def depart(world: World, way: str, person: Person | None = None) -> httpx.Response:
    """The person (Eve) leaves Acme, or Alice removes them, or makes them a Guest."""
    person = person or world.eve
    if way == "leave":
        return world.client_as(person, world.acme).post("/api/organization/leave")
    alice, path = world.client_as(world.alice, world.acme), f"{MEMBERS}/{person.id}"
    return alice.delete(path) if way == "remove" else alice.patch(path, json={"role": "guest"})


@pytest.mark.parametrize("way", WAYS)
async def test_leaving_ends_runs_and_keeps_workflows(kb_world: World, way: str) -> None:
    """AC-4 (FR-8, FR-19, FR-35): one run waits, another is at work. The first ends with the
    departure: its text is erased, its budget given back, one entry, whose author is the one who
    acted. The second is stopped at once, makes no other call, and gives the rest back itself.
    The workflows stay, out of reach of Eve; the administrators may delete them (spec 020, FR-15),
    never read, change nor launch them. Back, Eve finds them again: nothing goes on, and nothing
    can be launched without a base."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    letter, news = office.workflow(LETTER), office.workflow(NEWS)
    shown = paused(office, office.client(careful()), letter)
    blocked = Blocked(writer)
    models = FakeModels(default=blocked, usage=USAGE)
    app = office.app(models)
    async with app.router.lifespan_context(app):
        page = office.page(app, news)
        reading = asyncio.create_task(page.read())
        try:
            await blocked.reached()
            assert depart(world, way).status_code in (200, 204)
            for run in office.runs():
                ended = (run["status"], run["ended_reason"], run["pending"], run["answers"])
                assert ended == ("stopped", "member_left", None, None)
                assert (run["finished_at"] is None) == (str(run["id"]) != shown["run_id"])
        finally:
            blocked.release.set()
        await reading
    assert data_of(page.events, "error")["code"] == "run_stopped"
    assert len(models.received) == 1
    at_work = data_of(page.events, "metadata")["run_id"]
    ends = {"reason": "member_left", **usage(1)}
    assert office.journal() == [
        entry(office, letter, shown["run_id"], "stopped", **ends),
        entry(office, news, at_work, "stopped", **ends),
    ]
    authors = [e["actor_user_id"] for e in world.audit(world.acme) if e["action"] == "workflow.run"]
    assert authors == [world.eve.id if way == "leave" else world.alice.id, world.eve.id]
    assert office.used == 2 * COST
    assert None not in [spent for _, spent in office.reservations()]

    for workflow in (letter, news):
        assert world.workflow_row(workflow) is not None
        path = f"{WORKFLOWS}/{workflow.id}"
        assert office.client().get(path).status_code in (403, 404)
        for administrator in (world.alice, world.bob):
            client = world.client_as(administrator, world.acme)
            assert client.get(path).status_code == 404
            assert client.put(path, json=body(world.contrats)).status_code == 404
            assert client.get(f"{path}/launch").status_code == 404

    if way == "guest":
        alice = world.client_as(world.alice, world.acme)
        back = alice.patch(f"{MEMBERS}/{world.eve.id}", json={"role": "member"})
        assert back.status_code == 200
    else:
        world.add_member(world.acme, world.eve, "member")
    eve = office.client(careful())
    mine = eve.get(WORKFLOWS).json()
    assert {w["id"]: w["waiting_runs"] for w in mine} == {str(letter.id): [], str(news.id): []}
    assert refused(approve(eve, shown)) == CLOSED
    launch = eve.get(f"{WORKFLOWS}/{letter.id}/launch")
    assert refused(launch) == (409, "no_readable_knowledge_base")


def workflow_entries(world: World) -> list[tuple[Any, ...]]:
    """(author, action, workflow, details), but for the runs."""
    return [
        (e["actor_user_id"], e["action"], e["target_id"], e["details"])
        for e in world.audit(world.acme)
        if e["target_type"] == "workflow" and e["action"] != "workflow.run"
    ]


@pytest.mark.parametrize("way", WAYS)
def test_received_workflow_survives_its_owner(kb_world: World, way: str) -> None:
    """AC-16 (FR-17, FR-20): Carole leaves Acme, is removed or becomes a Guest while a run of Eve on
    her workflow waits. Eve approves it, then launches again; the workflow has no owner any more,
    nobody reads nor changes it. So for the private one, that only the administrators see. No
    workflow is modified. Carole reaches neither hers nor the one she had received. One
    `workflow.ownerless` each, and no other when a Guest leaves for good."""
    world, eves = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    letter = world.workflow(
        world.carole, [world.contrats], name="Lettre", steps=LETTER, shared_with=[world.eve]
    )
    private = world.workflow(world.carole, [world.contrats], name="Notes")
    received = world.workflow(
        world.eve, [world.contrats], name="Suivi", shared_with=[world.carole, world.bob]
    )
    hers = [world.workflow_row(workflow) for workflow in (letter, private)]
    given = world.workflow_row(received)
    assert given is not None
    eve = eves.client(careful())
    shown = paused(eves, eve, letter)

    assert depart(world, way, world.carole).is_success

    assert [world.workflow_row(workflow) for workflow in (letter, private)] == hers
    assert world.workflow_row(received) == given | {"shares": {world.bob.id}}
    assert (eves.run()["status"], eves.journal()) == ("waiting", [])
    author = world.carole.id if way == "leave" else world.alice.id
    who = {"user_id": str(world.carole.id)}
    reason = "role_changed" if way == "guest" else "left_organization"
    lost = {"scope": "person", "reason": reason} | who
    left = [(author, "workflow.unshared", str(received.id), lost)] + [
        (author, "workflow.ownerless", workflow_id, who)
        for workflow_id in sorted(str(workflow.id) for workflow in (letter, private))
    ]
    assert workflow_entries(world) == left

    assert events_of(approve(eve, shown))[-2][0] == "final"
    (listed,) = [w for w in eve.get(WORKFLOWS).json() if w["id"] == str(letter.id)]
    assert (listed["is_owner"], listed["owner_name"]) == (False, None)
    assert events_of(eves.launch(eve, letter, ANSWERS))[-2][0] == "approval"
    carole = world.client_as(world.carole, world.acme)
    for workflow in (letter, private, received):
        path = f"{WORKFLOWS}/{workflow.id}"
        assert {carole.get(path + end).status_code for end in ("", "/launch")} <= {403, 404}
    bob, sent = world.client_as(world.bob, world.acme), body(world.contrats)
    for workflow in (letter, private):
        path = f"{WORKFLOWS}/{workflow.id}"
        for person in (world.alice, world.bob, world.eve):
            client = world.client_as(person, world.acme)
            answers = [client.get(path), client.put(path, json=sent)]
            code = 403 if (person, workflow) == (world.eve, letter) else 404
            assert [answer.status_code for answer in answers] == [code] * 2
    owners = {w["name"]: w["owner"] for w in bob.get(f"{WORKFLOWS}/administration").json()}
    present = {"user_id": str(world.eve.id), "name": world.eve.name}
    assert owners == {"Lettre": None, "Notes": None, "Suivi": present}
    if way == "guest":
        before = workflow_entries(world)
        assert depart(world, "remove", world.carole).is_success
        assert [e for e in workflow_entries(world) if e not in before] == []
        assert len(workflow_entries(world)) == len(before)


@pytest.mark.parametrize("way", ["remove", "guest"])
def test_return_gives_back_what_nobody_took(kb_world: World, way: str) -> None:
    """AC-17 (FR-18): Carole left two workflows; Bob gives the first one to Eve. Back as a Member,
    she finds the second one again, with its shares, not the first. Neither the workflow she had
    received nor any right on the bases comes back."""
    world = kb_world
    first, second = (
        world.workflow(world.carole, [world.contrats], name=name, shared_with=[world.eve])
        for name in ("Premier", "Second")
    )
    received = world.workflow(world.eve, [world.contrats], name="Suivi", shared_with=[world.carole])
    saved = world.workflow_row(second)
    bob = world.client_as(world.bob, world.acme)
    assert depart(world, way, world.carole).is_success
    given = bob.put(f"{WORKFLOWS}/{first.id}/owner", json={"user_id": str(world.eve.id)})
    assert given.status_code == 200

    if way == "guest":
        alice = world.client_as(world.alice, world.acme)
        back = alice.patch(f"{MEMBERS}/{world.carole.id}", json={"role": "member"})
        assert back.status_code == 200
    else:
        world.add_member(world.acme, world.carole, "member")
    carole = world.client_as(world.carole, world.acme)
    (listed,) = carole.get(WORKFLOWS).json()
    assert (listed["id"], listed["is_owner"], listed["scope"]) == (str(second.id), True, "people")
    assert (listed["readable_knowledge_bases"], listed["total_knowledge_bases"]) == (0, 1)
    detail = carole.get(f"{WORKFLOWS}/{second.id}").json()
    assert [share["user_id"] for share in detail["shares"]] == [str(world.eve.id)]
    assert detail["knowledge_bases"] == [{"id": str(world.contrats.id), "name": None}]
    assert world.workflow_row(second) == saved
    for workflow in (first, received):
        for end in ("", "/launch"):
            assert carole.get(f"{WORKFLOWS}/{workflow.id}{end}").status_code == 404


def test_refused_departure_ends_nothing(kb_world: World) -> None:
    """FR-8, FR-28 (001): Alice is the last Owner: she cannot leave, nor become a Guest, and Bob
    may not remove her. Her run still waits, and nothing is logged of it."""
    world = kb_world
    add_kb_member(world, world.contrats, world.alice, "reader")
    office = Office(world, world.alice)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    alice = office.client(careful())
    shown = paused(office, alice, office.workflow(LETTER))
    before, path = office.run(), f"{MEMBERS}/{world.alice.id}"

    bob = world.client_as(world.bob, world.acme)
    for attempt, answer in (
        (alice.post("/api/organization/leave"), (409, "last_owner")),
        (alice.patch(path, json={"role": "guest"}), (409, "last_owner")),
        (alice.delete(path), (409, "last_owner")),
        (bob.delete(path), (403, "permission_denied")),
    ):
        assert refused(attempt) == answer
        assert (office.run(), office.journal()) == (before, [])
    assert alice.get(f"{RUNS}/{shown['run_id']}").json() == shown


def test_departure_does_not_wait_for_ever(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Plan « Verrous »: the turn of the platform does not come: the departure gives up after a few
    seconds, and undoes everything: Eve is still a Member, and her run still waits."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    paused(office, office.client(careful()), office.workflow(LETTER))
    before = office.run()
    with ThreadPoolExecutor(1) as beside:
        with unavailable_account(world, monkeypatch):
            departure = beside.submit(depart, world, "remove")
            wait([departure], timeout=10)  # not for ever either, if it does not give up
        with pytest.raises(OperationalError):
            departure.result()
    assert world.role_of(world.acme, world.eve) == "member"
    assert (office.run(), office.journal()) == (before, [])
    assert depart(world, "remove").status_code == 204
    assert office.run()["status"] == "stopped"


@pytest.mark.parametrize("way", WAYS)
def test_other_organization_is_untouched(kb_world: World, way: str) -> None:
    """FR-8, constitution X: Eve leaves Acme: neither her run in Globex, nor that of Carole in
    Acme, changes, nor what is set aside for them."""
    world = kb_world
    world.add_member(world.globex, world.eve, "member")
    mine, theirs, elsewhere = (
        (org, person.id, add_run(world.conn, org, person.id, model_id=GEMINI))
        for org, person in (
            (world.acme, world.eve),
            (world.acme, world.carole),
            (world.globex, world.eve),
        )
    )

    def others() -> list[Any]:
        return [
            (run_state(world.conn, *run), used_by(world.conn, *run[:2]))
            for run in (theirs, elsewhere)
        ]

    before = others()
    assert depart(world, way).status_code in (200, 204)
    assert run_state(world.conn, *mine)[:3] == ("stopped", "member_left", False)
    assert set(used_by(world.conn, *mine[:2]).values()) == {0}
    assert others() == before
    assert all(state[0] == "waiting" for state, _ in before)
    logged = [e for e in world.audit(world.acme) if e["action"] == "workflow.run"]
    assert [entry["details"]["run_id"] for entry in logged] == [str(mine[2])]
    assert world.audit(world.globex) == []


@pytest.mark.parametrize("way", WAYS)
async def test_departure_waits_for_a_launch_of_the_person(kb_world: World, way: str) -> None:
    """Plan « Verrous »: a launch of Eve holds HER lock. Her departure, whoever asks for it, waits
    for it before it takes anything else, then ends the run that was launched meanwhile."""
    world, office = kb_world, Office(kb_world)
    workflow = office.workflow(NEWS)
    engine = create_test_engine()
    try:
        async with organization_transaction(engine, principal_of(world.eve), world.acme) as db:
            await person_runs.lock(db)
            departure = asyncio.create_task(asyncio.to_thread(depart, world, way))
            await wait_for_a_blocked_transaction()
            free = "SELECT user_id FROM memberships WHERE organization_id = %s FOR UPDATE NOWAIT"
            assert len(world.query(world.acme, free, world.acme)) == len(world.roles(world.acme))
            new = workflow_runs.NewRun(
                workflow_id=workflow.id,
                model_id=GEMINI,
                steps=workflow_runs.STEPS.validate_python(NEWS),
                answers=[],
                knowledge_base_ids=[uuid.uuid4()],
                max_cost_micros=5_000,
            )
            run = await workflow_runs.create(db, new, catalog=TEST_CATALOG, now=world.now)
            await spending.reserve(
                db,
                run.reservation_id,
                run.max_cost_micros,
                caps=CAPS,
                now=world.now,
                lifetime=spending.LAUNCH_LIFETIME,
            )
        assert (await departure).status_code in (200, 204)
    finally:
        await engine.dispose()
    ended = office.run()
    assert (ended["id"], ended["status"], ended["ended_reason"]) == (
        run.id,
        "stopped",
        "member_left",
    )
    assert office.journal() == []  # left to its stream
