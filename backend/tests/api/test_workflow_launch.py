"""The launch of a workflow (spec 018, T012 and T013; plan « Contrat API », « Ordre au lancement »):
what the screen announces, for nothing, and what the launch checks again before anything runs.

Eve, a Member of Acme, reads « Contrats »; her workflows are her own.
"""

import asyncio
import re
import uuid
from datetime import timedelta
from typing import Any

import httpx
from fastapi.testclient import TestClient

from app.agents.blocks.limits import Limits
from app.agents.workflow.cost import maximum_micros
from app.db.context import organization_transaction
from app.services import person_runs, spending, workflow_runs
from tests.api.analyst import CLAUDE, GEMINI, GEMINI_REF, allow, leave, rows
from tests.api.test_rag_confidentiality import add_kb_member
from tests.api.test_workflows import WORKFLOWS, body, entries
from tests.api.workflow import Office, careful, dollars
from tests.conftest import create_test_engine, settings_for_tests
from tests.db.conftest import insert, org_row, set_context
from tests.factories import Workflow, World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels
from tests.services.test_drive_access import principal_of
from tests.services.test_person_runs import wait_for_a_blocked_transaction
from tests.test_workflow_schemas import CONTRACTS, LETTER, NEWS, write

NO_BASE = "no_readable_knowledge_base"


def launch_path(workflow: Workflow) -> str:
    return f"{WORKFLOWS}/{workflow.id}/launch"


def preview(client: TestClient, workflow: Workflow, model_id: str | None = None) -> dict[str, Any]:
    params = {} if model_id is None else {"model_id": model_id}
    response = client.get(launch_path(workflow), params=params)
    assert response.status_code == 200, response.text
    shown: dict[str, Any] = response.json()
    return shown


def maximum(model_id: str, steps: list[dict[str, Any]]) -> float:
    """In dollars; the formula itself: `tests/agents/test_workflow_maximum.py`."""
    limits = Limits.from_settings(settings_for_tests())
    accepted = workflow_runs.STEPS.validate_python(steps)
    return maximum_micros(TEST_CATALOG.require(model_id), accepted, limits) / 1_000_000


def refused(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


def test_preview_tells_everything_and_costs_nothing(drive_world: World) -> None:
    """AC-5 (FR-9, FR-10): the steps by name, the questions, the base, how many documents at most,
    who receives the texts, the most it can cost and the Drive notice; said too when the documents
    are read without an approval before. No call, no search, no reservation, no entry."""
    world = drive_world
    allow(world, GEMINI)
    world.mount(world.contrats, world.drive.shared_folder, world.carole)
    models = FakeModels(default="jamais")
    stopped = FakeEmbedder(available=False)  # a search would fail
    eve = world.client_as(world.eve, world.acme, models=models, embedder=stopped)
    before = entries(world)
    for steps, documents, unapproved in (
        (CONTRACTS, 12, False),
        (NEWS, 20, True),
        (LETTER, 12, False),  # « Lire » is not one of its steps
    ):
        workflow = world.workflow(world.eve, [world.contrats], name="Suivi", steps=steps)
        shown = preview(eve, workflow)
        assert re.fullmatch(r"[0-9a-f]{64}", shown.pop("fingerprint"))
        questions = steps[0].get("questions", [])
        assert [q["text"] for q in shown.pop("questions")] == [q["text"] for q in questions]
        assert shown == {
            "workflow_id": str(workflow.id),
            "name": "Suivi",
            "steps": [{"block": step["block"], "name": step["name"]} for step in steps],
            "knowledge_bases": [{"id": str(world.contrats.id), "name": "Contrats"}],
            "total_knowledge_bases": 1,
            "mail": None,
            "calendar": None,
            "max_documents": documents,
            "model": GEMINI_REF,
            "max_cost_usd": maximum(GEMINI, steps),
            "reads_without_approval": unapproved,
            "drive_notice": "drive_not_connected",
        }
    assert models.received == []
    assert rows(world, "spending_reservations", world.eve) == []
    assert rows(world, "workflow_runs", world.eve) == []
    assert entries(world) == before


def test_model_choice_recomputes_the_maximum(kb_world: World) -> None:
    """AC-8 (FR-11, FR-13): the model of the workflow, else that of the organization, else the one
    chosen, each with its own maximum and its own fingerprint. One that is not permitted, or whose
    price is not known, is refused, and no other takes its place."""
    world = kb_world
    allow(world, CLAUDE, GEMINI, "ollama:local-test")
    eve = world.client_as(world.eve, world.acme)
    own = world.workflow(world.eve, [world.contrats], steps=LETTER, default_model_id=GEMINI)
    plain = world.workflow(world.eve, [world.contrats], steps=LETTER)

    shown = [
        preview(eve, own),
        preview(eve, plain),
        preview(eve, plain, GEMINI),
        preview(eve, own, CLAUDE),
    ]
    assert [s["model"]["id"] for s in shown] == [GEMINI, CLAUDE, GEMINI, CLAUDE]
    assert [s["max_cost_usd"] for s in shown] == [
        maximum(model, LETTER) for model in (GEMINI, CLAUDE, GEMINI, CLAUDE)
    ]
    assert shown[0]["max_cost_usd"] != shown[1]["max_cost_usd"]
    prints = [s["fingerprint"] for s in shown]
    assert preview(eve, own, GEMINI)["fingerprint"] == prints[0] != prints[3]
    assert preview(eve, plain, CLAUDE)["fingerprint"] == prints[1] != prints[2]

    for model_id in ("openai:gpt-test", "ollama:local-test", "openai:gpt-unpriced-test"):
        answer = eve.get(launch_path(own), params={"model_id": model_id})
        assert refused(answer) == (403, "model_not_allowed"), model_id
    allow(world, CLAUDE)
    assert refused(eve.get(launch_path(own))) == (409, "agent_default_model_unavailable")


def test_missing_bases_are_counted_never_named(kb_world: World) -> None:
    """AC-18, AC-21 (FR-7, FR-27, FR-30): Eve can no longer read some of the bases: she is told how
    many, never which ones. A confidential base she lost restricts the model no more; one she reads
    does. None left: nothing to launch."""
    world = kb_world
    allow(world, GEMINI, CLAUDE, confidential=[CLAUDE])
    archives = world.kb("Archives", world.acme, members={world.carole: "owner"})
    add_kb_member(world, archives, world.eve, "reader")
    add_kb_member(world, world.rh, world.eve, "reader")
    workflow = world.workflow(world.eve, [archives, world.contrats, world.rh])
    eve = world.client_as(world.eve, world.acme)
    assert refused(eve.get(launch_path(workflow), params={"model_id": GEMINI})) == (
        403,
        "model_not_confidential",
    )
    whole = preview(eve, workflow, CLAUDE)
    assert (len(whole["knowledge_bases"]), whole["total_knowledge_bases"]) == (3, 3)

    leave(world, archives, world.eve)
    leave(world, world.rh, world.eve)
    answer = eve.get(launch_path(workflow))
    left = answer.json()
    assert left["knowledge_bases"] == [{"id": str(world.contrats.id), "name": "Contrats"}]
    assert (left["total_knowledge_bases"], left["model"]["id"]) == (3, GEMINI)
    for secret in ("Archives", "RH", str(archives.id), str(world.rh.id)):
        assert secret not in answer.text
    assert preview(eve, workflow, CLAUDE)["fingerprint"] != whole["fingerprint"]

    leave(world, world.contrats, world.eve)
    answer = eve.get(launch_path(workflow))
    assert refused(answer) == (409, NO_BASE)
    assert "Contrats" not in answer.text
    missing = eve.get(f"{WORKFLOWS}/{uuid.uuid4()}/launch")
    assert refused(missing) == (404, "not_found")


# --- T013: the launch ---


def not_launched(
    office: Office, workflow: Workflow, reason: str, model: str = GEMINI, **more: Any
) -> dict[str, Any]:
    """The whole entry of a refused launch: neither an amount nor a text."""
    return {
        "outcome": "denied",
        "target_id": str(workflow.id),
        "user_id": str(office.person.id),
        "model_id": model,
        "provider": TEST_CATALOG.require(model).provider,
        "result": "not_launched",
        "reason": reason,
        **more,
    }


def nothing_started(office: Office, models: FakeModels) -> bool:
    return (office.runs(), office.reservations(), models.received) == ([], [], [])


def test_changed_launch_is_refused(kb_world: World) -> None:
    """AC-8 (FR-12): a step, a base, its level, the model or the cost changed since the screen was
    shown: nothing starts, and the new screen says what changed. So does an answer that is missing
    or too long, which the fingerprint does not hold."""
    world, office, models = kb_world, Office(kb_world), careful()
    allow(world, GEMINI, CLAUDE, confidential=[GEMINI, CLAUDE])
    other = world.kb("Achats", world.acme, members={world.eve: "owner"})
    workflow = office.workflow(LETTER, world.contrats, other)
    eve, path = office.client(models), f"{WORKFLOWS}/{workflow.id}"
    answers = ["Acme", "Une longue lettre"]
    changed = [*LETTER[:2], write(instructions="Autrement."), *LETTER[3:]]

    def level(name: str) -> None:
        world.execute(
            world.acme,
            "UPDATE knowledge_bases SET level = %s WHERE organization_id = %s AND id = %s",
            name,
            world.acme,
            other.id,
        )

    refusals = 0
    for change in (
        lambda: eve.put(path, json=body(world.contrats, other, steps=changed)),
        lambda: level("confidential"),
        lambda: leave(world, other, world.eve),
    ):
        agreed = office.agreed(eve, workflow, answers)
        change()
        assert refused(eve.post(f"{path}/runs", json=agreed)) == (409, "launch_changed")
        refusals += 1
    agreed = office.agreed(eve, workflow, answers)
    answer = eve.post(f"{path}/runs", json=agreed | {"model_id": CLAUDE})
    assert refused(answer) == (409, "launch_changed")
    dearer = office.client(models, settings={"analyst_max_cost_usd": 0.05})  # another maximum
    assert refused(dearer.post(f"{path}/runs", json=agreed)) == (409, "launch_changed")

    for wrong in ([], ["Acme"], ["Acme", "b", "c"], ["", "b"], ["x" * 201, "b"]):
        answer = eve.post(f"{path}/runs", json=agreed | {"answers": wrong})
        assert refused(answer) == (422, "invalid_answers"), wrong
    assert nothing_started(office, models)
    expected = [not_launched(office, workflow, "launch_changed")] * refusals
    expected += [not_launched(office, workflow, "launch_changed", CLAUDE)]
    expected += [not_launched(office, workflow, "launch_changed")]
    expected += [not_launched(office, workflow, "invalid_answers")] * 5
    assert office.journal() == expected


def test_missing_budget_starts_nothing(kb_world: World) -> None:
    """AC-7 (FR-11): the whole maximum must be left. The refusal says what the 013 says of an
    analysis: the limit, when it renews, and the amounts of the person's own limit only."""
    world, office, models = kb_world, Office(kb_world), careful()
    workflow = office.workflow(NEWS)
    eve = office.client(models)
    needed = maximum(GEMINI, NEWS)
    for limits, told in (
        ({"member": 10_000}, {"limit": "person", "available_usd": dollars(10_000)}),
        ({"member": 10**7, "organization": 10_000}, {"limit": "organization"}),
    ):
        world.set_spending_limits(world.acme, **limits)
        answer = office.launch(eve, workflow)
        assert refused(answer) == (409, "spending_limit_reached")
        assert answer.json()["spending"] == {
            "renews_on": spending.renewal_date(spending.spending_month(world.now)).isoformat(),
            "free_model_available": False,
            "needed_usd": needed,
            **told,
        }
        assert office.journal()[-1] == not_launched(
            office, workflow, "spending_limit_reached", spending_limit=told["limit"]
        )
    assert nothing_started(office, models)
    assert office.used == 0


def test_one_run_at_work_three_waiting(kb_world: World) -> None:
    """AC-8 (FR-14): another run at work, then three that wait: the launch is refused, and leaves
    nothing behind, neither a run nor a reservation."""
    world, office, models = kb_world, Office(kb_world), careful()
    workflow = office.workflow(NEWS)
    eve = office.client(models)

    def insert_run(**fields: Any) -> uuid.UUID:
        row = org_row("workflow_runs", world.acme, world.eve.id, workflow_id=workflow.id, **fields)
        set_context(world.conn, org=world.acme, user=world.eve.id)
        insert(world.conn, "workflow_runs", row)
        world.conn.commit()
        run_id: uuid.UUID = row["id"]
        return run_id

    at_work = {"status": "running", "pending": None, "deadline": None}
    insert_run(**at_work, lease_expires_at=world.now + timedelta(minutes=6))
    assert refused(office.launch(eve, workflow)) == (409, "run_in_progress")

    world.clock.advance(minutes=6)  # that one is dead
    for _ in range(3):
        insert_run(deadline=world.now + timedelta(hours=1))
    assert refused(office.launch(eve, workflow)) == (409, "too_many_waiting_runs")
    assert [entry["reason"] for entry in office.journal()] == [
        "run_in_progress",
        "too_many_waiting_runs",
    ]
    assert (len(office.runs()), office.reservations(), models.received) == (4, [], [])


async def test_role_lost_while_waiting_for_the_lock(kb_world: World) -> None:
    """R3: Eve becomes a Guest while her launch waits for its turn: her permission is read again
    once it comes, and nothing starts."""
    world, office, models = kb_world, Office(kb_world), careful()
    page = office.page(office.app(models), office.workflow(NEWS))
    engine = create_test_engine()
    try:
        async with page.app.router.lifespan_context(page.app):
            async with organization_transaction(engine, principal_of(world.eve), world.acme) as db:
                await person_runs.lock(db)
                launch = asyncio.create_task(page.read())
                await wait_for_a_blocked_transaction()
                world.execute(
                    world.acme,
                    "UPDATE memberships SET role = 'guest'"
                    " WHERE organization_id = %s AND user_id = %s",
                    world.acme,
                    world.eve.id,
                )
            await launch
    finally:
        await engine.dispose()
    assert (page.status, "permission_denied" in page.text) == (403, True)
    assert nothing_started(office, models)
    assert office.journal() == []
    (refusal,) = office.journal("permission.denied")
    assert (refusal["outcome"], refusal["permission"]) == ("denied", "workflows:use")
