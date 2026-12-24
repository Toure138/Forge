"""What nobody but its owner sees of a workflow, and what its owner no longer sees of its bases
(spec 018, T005; FR-2, FR-6, FR-27; AC-3; plan « Droits et confidentialité »).

The workflow is Eve's, a Member of Acme and a Reader of « Contrats ».
"""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest

from app.core.authz import OrgContext, Role, permissions_for
from app.schemas.workflows import WorkflowInput
from app.services import workflows
from tests.api.test_require_kb import KB_NOT_FOUND, snapshot
from tests.api.test_workflows import WORKFLOWS, body, entries, names_of
from tests.conftest import create_test_engine, settings_for_tests
from tests.factories import World
from tests.fakes.catalog import TEST_CATALOG
from tests.services.test_analyses import Desk, refusal
from tests.services.test_drive_access import principal_of

NOT_FOUND = {"code": "not_found", "message": "Not found."}


def test_unreadable_bases_and_others_workflows_answer_the_same(kb_world: World) -> None:
    """AC-3 (FR-2, FR-6). Eve plugs « RH », a base of Globex or one that does not exist: one same
    answer, and nothing is plugged. Alice (Owner), Bob (Admin), Carole (Member, Owner of the very
    base) and Gina (Globex) see, change or delete the workflow of Eve, and so does Eve from another
    organization: the answer of a workflow that does not exist, and nothing changes."""
    world = kb_world
    world.add_member(world.globex, world.eve, "member")
    workflow = world.workflow(world.eve, [world.contrats])
    saved = world.workflow_row(workflow)
    eve = world.client_as(world.eve, world.acme)
    path = f"{WORKFLOWS}/{workflow.id}"

    for send in (
        lambda sent: eve.post(WORKFLOWS, json=sent),
        lambda sent: eve.put(path, json=sent),
    ):
        answers = [
            send(body(world.contrats, base)) for base in (world.rh, world.ventes, uuid.uuid4())
        ]
        assert (answers[0].status_code, answers[0].json()) == (404, KB_NOT_FOUND)
        assert snapshot(answers[0]) == snapshot(answers[1]) == snapshot(answers[2])
    assert names_of(world, world.eve) == [workflow.name]
    assert world.workflow_row(workflow) == saved

    for person, org in (
        (world.alice, world.acme),
        (world.bob, world.acme),
        (world.carole, world.acme),
        (world.gina, world.globex),
        (world.eve, world.globex),
    ):
        client = world.client_as(person, org)
        for method, sent in (
            ("GET", None),
            ("PUT", body(world.contrats)),
            ("PUT", body(world.contrats, steps=[])),
            ("DELETE", None),
        ):
            theirs = client.request(method, path, json=sent)
            missing = client.request(method, f"{WORKFLOWS}/{uuid.uuid4()}", json=sent)
            assert (theirs.status_code, theirs.json()) == (404, NOT_FOUND), (person.key, method)
            assert snapshot(theirs) == snapshot(missing)
        assert client.get(WORKFLOWS).json() == []
    assert world.workflow_row(workflow) == saved
    assert entries(world) == []
    assert eve.get(path).status_code == 200


@pytest.fixture
async def desk(kb_world: World) -> AsyncIterator[Desk]:
    engine = create_test_engine()
    try:
        yield Desk(kb_world, engine)
    finally:
        await engine.dispose()


async def test_every_query_names_the_person(desk: Desk) -> None:
    """FR-6, constitution X: Postgres would show Eve's rows (her context is set), but the queries
    ask for Alice, Owner of the organization: nothing is found, nothing changes. RLS is a second
    barrier, never the only one."""
    world = desk.world
    workflow = world.workflow(world.eve, [world.contrats])
    saved = world.workflow_row(workflow)
    ctx = OrgContext(
        principal_of(world.alice), world.acme, "Acme", Role.OWNER, permissions_for(Role.OWNER)
    )
    new = WorkflowInput.model_validate(body(world.contrats))
    checks: dict[str, Any] = {
        "catalog": TEST_CATALOG,
        "settings": settings_for_tests(),
        "now": world.now,
    }
    async with desk.as_person(world.eve) as db:
        db.user_id = world.alice.id
        assert await workflows.list_mine(db) == []
        for attempt in (
            workflows.get(db, ctx, workflow.id),
            workflows.change(db, ctx, workflow.id, new, **checks),
            workflows.delete_workflow(db, workflow.id, now=world.now),
        ):
            assert await refusal(attempt) == (404, "not_found")
    assert world.workflow_row(workflow) == saved


def test_lost_base_is_not_named_and_can_be_unplugged(kb_world: World) -> None:
    """FR-27: Eve no longer reads one of the bases: the editor shows it without its name, after the
    others. She may keep it, or unplug it; plugging it again is refused like any other."""
    world = kb_world
    lost = world.kb("Archives", world.acme, members={world.carole: "owner", world.eve: "reader"})
    workflow = world.workflow(world.eve, [lost, world.contrats])
    eve, path = world.client_as(world.eve, world.acme), f"{WORKFLOWS}/{workflow.id}"
    carole = world.client_as(world.carole, world.acme)
    removed = carole.delete(f"/api/knowledge-bases/{lost.id}/members/{world.eve.id}")
    assert removed.status_code == 204

    shown = eve.get(path)
    assert "Archives" not in shown.text
    kept = [
        {"id": str(world.contrats.id), "name": "Contrats"},
        {"id": str(lost.id), "name": None},
    ]
    assert shown.json()["knowledge_bases"] == kept
    renamed = eve.put(path, json=body(lost, world.contrats, name="Suivi"))
    assert (renamed.status_code, renamed.json()["knowledge_bases"]) == (200, kept)
    assert "Archives" not in renamed.text

    unplugged = eve.put(path, json=body(world.contrats, name="Suivi"))
    assert (unplugged.status_code, unplugged.json()["knowledge_bases"]) == (200, kept[:1])
    again = eve.put(path, json=body(lost, world.contrats, name="Suivi"))
    assert (again.status_code, again.json()) == (404, KB_NOT_FOUND)
    row = world.workflow_row(workflow)
    assert row is not None and row["bases"] == {world.contrats.id}
