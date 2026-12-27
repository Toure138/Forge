"""Managing one's workflows through the API (spec 018, T005; plan « Contrat API »; FR-1, FR-2,
FR-3, FR-5, FR-35). Who may see one, and the bases out of reach: `test_workflow_rights.py`.
"""

import json
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest

from tests.api.test_require_kb import PERMISSION_DENIED
from tests.db.conftest import DEFAULT_MODEL_ID, insert, org_row, set_context
from tests.factories import KnowledgeBase, Person, World
from tests.test_workflow_schemas import (
    CONTRACTS,
    LETTER,
    NEWS,
    approve,
    ask,
    read,
    search,
    write,
)

WORKFLOWS = "/api/workflows"
LAUNCH = {"model_id": DEFAULT_MODEL_ID, "fingerprint": "0" * 64, "answers": []}


def body(*bases: KnowledgeBase | uuid.UUID, **fields: Any) -> dict[str, Any]:
    """A valid workflow on `bases`, the comparison of contracts by default, with `fields`."""
    ids = [str(base.id if isinstance(base, KnowledgeBase) else base) for base in bases]
    return {"name": "Comparer", "knowledge_base_ids": ids, "steps": CONTRACTS, **fields}


def entries(world: World) -> list[tuple[Any, ...]]:
    """(author, action, outcome, type and id of the target, details) in Acme, oldest first."""
    keys = ("actor_user_id", "action", "outcome", "target_type", "target_id", "details")
    return [tuple(entry[key] for key in keys) for entry in world.audit(world.acme)]


def names_of(world: World, person: Person) -> list[str]:
    """The names of the workflows `person` owns, in the database."""
    set_context(world.conn, org=world.acme, user=person.id)
    mine = "SELECT name FROM workflows WHERE owner_user_id = %s ORDER BY name"
    rows = world.conn.execute(mine, (person.id,)).fetchall()
    world.conn.commit()
    return [name for (name,) in rows]


def test_the_three_examples_are_created_and_private(kb_world: World) -> None:
    """AC-1 (FR-1, FR-2, FR-3, FR-6): Carole saves each example; she reads it as she wrote it, and
    she alone has it in her list, with the runs that wait for her. The journal says how many steps
    and bases, and no text."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    examples = {"Contrats": CONTRACTS, "Lettre": LETTER, "Nouveautés": NEWS}
    ids = {}
    for name, steps in examples.items():
        sent = body(world.contrats, name=f"  {name} ", description="Pour moi", steps=steps)
        created = carole.post(WORKFLOWS, json=sent)
        assert created.status_code == 201, created.text
        detail = created.json()
        ids[name] = detail["id"]
        assert detail["knowledge_bases"] == [{"id": str(world.contrats.id), "name": "Contrats"}]
        assert (detail["name"], detail["description"], detail["default_model_id"]) == (
            name,
            "Pour moi",
            None,
        )
        assert len(detail["steps"]) == len(steps)
        for shown, written in zip(detail["steps"], steps, strict=True):
            assert shown == shown | {k: v for k, v in written.items() if k != "questions"}
        assert carole.get(f"{WORKFLOWS}/{detail['id']}").json() == detail
        assert entries(world)[-1] == (
            world.carole.id,
            "workflow.created",
            "success",
            "workflow",
            detail["id"],
            {"step_count": len(steps), "knowledge_base_count": 1},
        )

    waits = {}
    for hours in (5, 2):
        run = org_row(
            "workflow_runs",
            world.acme,
            world.carole.id,
            workflow_id=uuid.UUID(ids["Lettre"]),
            deadline=world.now + timedelta(hours=hours),
        )
        set_context(world.conn, org=world.acme, user=world.carole.id)
        insert(world.conn, "workflow_runs", run)
        world.conn.commit()
        waits[hours] = {"run_id": str(run["id"]), "step_index": 1}
    listed = carole.get(WORKFLOWS).json()
    assert [(w["name"], w["id"], w["description"]) for w in listed] == [
        (name, ids[name], "Pour moi") for name in sorted(examples)
    ]
    waiting = {w["name"]: w["waiting_runs"] for w in listed}
    assert (waiting["Contrats"], waiting["Nouveautés"]) == ([], [])
    assert [{k: w[k] for k in ("run_id", "step_index")} for w in waiting["Lettre"]] == [
        waits[2],
        waits[5],
    ]
    detail = carole.get(f"{WORKFLOWS}/{ids['Lettre']}").json()
    assert detail["waiting_runs"] == waiting["Lettre"]
    for person in (world.alice, world.bob, world.eve):
        assert world.client_as(person, world.acme).get(WORKFLOWS).json() == []


def test_guest_is_refused_and_logged(kb_world: World) -> None:
    """AC-1 (FR-1): Dave, a Guest, can neither list, see, create, change, delete, share nor launch a
    workflow, even on a base he reads; each refusal is logged."""
    world = kb_world
    world.add_kb_member(world.contrats, world.dave, "reader")
    dave = world.client_as(world.dave, world.acme)
    path = f"{WORKFLOWS}/{uuid.uuid4()}"
    sent = body(world.contrats)
    responses = [
        dave.get(WORKFLOWS),
        dave.post(WORKFLOWS, json=sent),
        dave.get(path),
        dave.put(path, json=sent),
        dave.delete(path),
        dave.put(f"{path}/sharing", json={"shared_with_organization": True}),
        dave.post(f"{path}/shares", json={"email": world.eve.email}),
        dave.delete(f"{path}/shares/{world.eve.id}"),
        dave.get(f"{path}/launch"),
        dave.post(f"{path}/runs", json=LAUNCH),
    ]
    assert [(r.status_code, r.json()) for r in responses] == [(403, PERMISSION_DENIED)] * 10
    assert names_of(world, world.dave) == []
    refused = (world.dave.id, "permission.denied", "denied", "organization", str(world.acme))
    assert entries(world) == [(*refused, {"permission": "workflows:use"})] * 10


TOOL = {"block": "tool", "name": "Envoyer un message", "instructions": "Envoyez."}


@pytest.mark.parametrize(
    "wrong",
    [
        {"steps": [search(), TOOL, write()]},
        {"steps": [search(), write(tools=["mail"])]},
        {"steps": [search(max_documents=21), write()]},
        {"steps": [search(), write(instructions="x" * 4_001)]},
        {"steps": [search(), write(instructions="")]},
        {"name": "x" * 81},
        {"code": "print()"},
        {"knowledge_base_ids": []},
        {"knowledge_base_ids": [str(uuid.uuid4()) for _ in range(11)]},
    ],
    ids=["block", "setting", "documents", "long", "blank", "name", "code", "no-base", "11-bases"],
)
def test_unknown_block_setting_or_size_creates_nothing(
    kb_world: World, wrong: dict[str, Any]
) -> None:
    """AC-1 (FR-2, FR-3): refused by the schema, before anything is read or written."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    refused = carole.post(WORKFLOWS, json=body(world.contrats) | wrong)
    assert refused.status_code == 422
    assert names_of(world, world.carole) == []
    assert entries(world) == []


def test_mail_workflow_contract(kb_world: World) -> None:
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    mail = search(mode="mail", recent_days=7)
    steps = [mail, approve(), read(), write()]
    mixed = carole.post(WORKFLOWS, json=body(world.contrats, steps=steps))
    assert mixed.status_code == 422
    assert mixed.json()["workflow"] == {"rule": "mail_alone", "step_index": 0}
    for broken, index in (([mail, read(), write()], 1), ([mail, approve(), write()], 2)):
        refused = carole.post(WORKFLOWS, json=body(steps=broken))
        assert refused.status_code == 422
        assert refused.json()["workflow"] == {"rule": "mail_approval", "step_index": index}
    for invalid in (search(mode="mail"), search(mode="mail", recent_days=7, max_documents=21)):
        assert carole.post(WORKFLOWS, json=body(steps=[invalid, *steps[1:]])).status_code == 422
    assert names_of(world, world.carole) == []
    created = carole.post(WORKFLOWS, json=body(steps=steps))
    assert created.status_code == 201, created.text
    detail = created.json()
    assert detail["knowledge_bases"] == []
    assert detail["steps"][0]["mode"] == "mail"
    path = f"{WORKFLOWS}/{detail['id']}"
    refused = carole.put(path, json=body(steps=[mail, read(), write()]))
    assert refused.status_code == 422
    assert carole.get(path).json() == detail


BROKEN: dict[str, tuple[list[dict[str, Any]], int | None]] = {
    "step_count": ([search()], None),
    "ask_first": ([search(), ask("short"), write()], 1),
    "search_once": ([read(), write()], 0),
    "read_after_search": ([search(), write(), read(), write()], 2),
    "approve_before_step": ([search(), write(), approve()], 2),
    "write_last": ([search(), read()], 1),
}


def test_refused_change_keeps_the_saved_workflow(kb_world: World) -> None:
    """AC-2 (FR-5): for each rule, creation and change are refused with the rule and the step, and
    what was saved stays. So does a model that the organization does not allow, which is logged;
    and at the limit of 50 workflows, one more is refused while a change is not."""
    world = kb_world
    workflow = world.workflow(world.carole, [world.contrats])
    saved = world.workflow_row(workflow)
    carole = world.client_as(world.carole, world.acme)
    path = f"{WORKFLOWS}/{workflow.id}"
    save: dict[str, Callable[[dict[str, Any]], Any]] = {
        "workflow.updated": lambda sent: carole.put(path, json=sent),
        "workflow.created": lambda sent: carole.post(WORKFLOWS, json=sent),
    }

    for rule, (steps, index) in BROKEN.items():
        expected = {"rule": rule} | ({} if index is None else {"step_index": index})
        for send in save.values():
            refused = send(body(world.contrats, name="Autre", steps=steps))
            assert (refused.status_code, refused.json()["code"]) == (422, "invalid_workflow")
            assert refused.json()["workflow"] == expected
    assert entries(world) == []
    for action, send in save.items():
        refused = send(body(world.contrats, default_model_id="openai:gpt-test"))
        assert (refused.status_code, refused.json()["code"]) == (403, "model_not_allowed")
        target = str(workflow.id) if action == "workflow.updated" else None
        details = {"reason": "model_not_allowed", "model_id": "openai:gpt-test"}
        assert entries(world)[-1] == (
            world.carole.id,
            action,
            "denied",
            "workflow",
            target,
            details,
        )
    assert world.workflow_row(workflow) == saved

    for _ in range(49):
        world.workflow(world.carole, [world.contrats])
    full = save["workflow.created"](body(world.contrats))
    assert (full.status_code, full.json()["code"]) == (409, "too_many_workflows")
    assert len(names_of(world, world.carole)) == 50
    assert save["workflow.updated"](body(world.contrats)).status_code == 200
    # Hers only, in this organization.
    eve = world.client_as(world.eve, world.acme)
    assert eve.post(WORKFLOWS, json=body(world.contrats)).status_code == 201


def test_default_model_has_a_known_price(kb_world: World) -> None:
    """FR-13, FR-22: a local model, allowed by the organization, cannot be the default of a
    workflow, whose maximum cost is announced; a paid one can."""
    world, local = kb_world, "ollama:local-test"
    world.execute(
        world.acme,
        "UPDATE organizations SET allowed_model_ids = %s WHERE id = %s",
        [DEFAULT_MODEL_ID, local],
        world.acme,
    )
    carole = world.client_as(world.carole, world.acme)
    refused = carole.post(WORKFLOWS, json=body(world.contrats, default_model_id=local))
    assert (refused.status_code, refused.json()["code"]) == (403, "model_not_allowed")
    paid = carole.post(WORKFLOWS, json=body(world.contrats, default_model_id=DEFAULT_MODEL_ID))
    assert paid.status_code == 201


def test_change_and_deletion_are_logged_without_any_text(kb_world: World) -> None:
    """FR-35, AC-24: a change names the fields that changed, never their values; without a
    difference, nothing is written. A deletion leaves nothing of the workflow."""
    world = kb_world
    projects = world.kb("Projets Cachalot", world.acme, members={world.carole: "owner"})
    carole = world.client_as(world.carole, world.acme)
    texts = {"name": "Agent Zorglub", "description": "Aide sur le Wombat"}
    first = body(world.contrats, **texts, steps=[search(text="Quetzal"), write()])
    created = carole.post(WORKFLOWS, json=first).json()
    path = f"{WORKFLOWS}/{created['id']}"

    def last() -> tuple[Any, ...]:
        _, action, outcome, _, target, details = entries(world)[-1]
        assert target == created["id"]
        return action, outcome, details

    before = entries(world)
    assert carole.put(path, json=first).json() == created
    assert entries(world) == before

    renamed = carole.put(path, json=first | {"name": "Agent Ocelot"})
    assert renamed.status_code == 200, renamed.text
    size = {"step_count": 2, "knowledge_base_count": 1}
    assert last() == ("workflow.updated", "success", {"fields": "name"} | size)

    changed = {
        "name": "Agent Tapir",
        "description": "",
        "default_model_id": DEFAULT_MODEL_ID,
        "knowledge_base_ids": [str(projects.id), str(world.contrats.id)],
        "steps": [search(text="Quetzal"), read(instructions="Kraken"), write(name="Yack")],
    }
    saved = carole.put(path, json=changed).json()
    assert (saved["name"], saved["description"]) == ("Agent Tapir", "")
    assert saved["default_model_id"] == DEFAULT_MODEL_ID
    assert [base["name"] for base in saved["knowledge_bases"]] == ["Contrats", "Projets Cachalot"]
    assert [step["block"] for step in saved["steps"]] == ["search", "read", "write"]
    assert carole.get(path).json() == saved
    size = {"step_count": 3, "knowledge_base_count": 2}
    assert last() == ("workflow.updated", "success", {"fields": ",".join(sorted(changed))} | size)

    assert carole.delete(path).status_code == 204
    assert last() == ("workflow.deleted", "success", size | {"by_administrator": False})
    assert carole.get(path).status_code == carole.delete(path).status_code == 404
    assert carole.get(WORKFLOWS).json() == []
    journal = json.dumps([e["details"] for e in world.audit(world.acme)])
    for word in ("Zorglub", "Wombat", "Quetzal", "Ocelot", "Tapir", "Kraken", "Yack", "Cachalot"):
        assert word not in journal
