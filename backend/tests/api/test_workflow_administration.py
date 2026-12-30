"""The administrators and the workflows of their organization (spec 020, FR-14 to FR-17; plan
« Droits », « Trois lecteurs, trois schémas »): five facts of each, one deleted, one given to an
owner; never read, changed nor launched.

Carole, a Member, owns the workflows; Alice is Owner of Acme, Bob Admin, Eve a Member, Dave a Guest.
The runs that end with a deletion or a new owner are in `test_workflow_withdrawal.py`.
"""

import logging
import uuid
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.api.test_configured_agents import depart
from tests.api.test_require_kb import PERMISSION_DENIED, security_events, snapshot
from tests.api.test_workflow_rights import NOT_FOUND
from tests.api.test_workflow_sharing import NOT_ELIGIBLE, SECRETS, STEPS
from tests.api.test_workflows import LAUNCH, WORKFLOWS, body
from tests.factories import Person, Workflow, World

VIEW = f"{WORKFLOWS}/administration"
DESCRIPTION = "Wombat, tous les mois"
NOBODY = uuid.uuid4()


def item(world: World, workflow: Workflow, owner: Person | None, scope: str) -> dict[str, Any]:
    """The five facts, the type being that of the view, and the identifier to act on it."""
    return {
        "id": str(workflow.id),
        "name": workflow.name,
        "owner": owner and {"user_id": str(owner.id), "name": owner.name},
        "scope": scope,
        "created_at": world.now.isoformat().replace("+00:00", "Z"),
        "is_method": False,
    }


def designate(client: TestClient, workflow: Workflow, user_id: uuid.UUID) -> httpx.Response:
    return client.put(f"{WORKFLOWS}/{workflow.id}/owner", json={"user_id": str(user_id)})


def journal(world: World) -> list[tuple[Any, ...]]:
    """(author, action, outcome, target, details) of the entries of Acme."""
    return [
        (e["actor_user_id"], e["action"], e["outcome"], e["target_id"], e["details"])
        for e in world.audit(world.acme)
    ]


# What only its owner does, or whoever may launch it: (method, path after the workflow, body).
OWNERS_ONLY: tuple[tuple[str, str, Any], ...] = (
    ("GET", "", None),
    ("PUT", "/sharing", {"shared_with_organization": True}),
    ("POST", "/shares", {"email": "bob@acme.example"}),
    ("GET", "/launch", None),
    ("GET", "/models", None),
    ("POST", "/runs", LAUNCH),
)
NEVER_READ = ("description", "steps", "default_model_id", "knowledge_base", "workflow_runs")
# What an administrator does: (method, path after the workflow, body, action).
MANAGING: tuple[tuple[str, str, Any, str], ...] = (
    ("PUT", "/owner", {"user_id": str(uuid.uuid4())}, "workflow:assign_owner"),
    ("DELETE", "", None, "workflow:delete"),
)


def test_administrators_see_five_facts_and_manage(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-14 (FR-14, FR-15, FR-20): Bob, with whom nothing is shared by name, sees every workflow
    of Acme, private ones included, with exactly the planned fields: no text of their owners, no
    base nor run. He may neither read, change, share nor launch one, as if it did not exist, and
    deletes one, whoever owns it. He designates Eve, not Dave (a Guest), nor Gina (Globex), nor
    someone who does not exist: one same refusal, and nothing is written. Then himself: the texts
    open to him, and the journal says so."""
    world = kb_world
    texts: dict[str, Any] = {"description": DESCRIPTION, "steps": STEPS}
    private = world.workflow(world.carole, [world.contrats, world.rh], **texts)
    named = world.workflow(
        world.eve, [world.contrats], name="Paie", shared_with=[world.carole], **texts
    )
    everyone = world.workflow(
        world.alice, [world.rh], name="Suivi", shared_with_organization=True, **texts
    )
    world.workflow(world.gina, [world.ventes])
    caplog.set_level(logging.INFO, logger="sqlalchemy")  # before the application starts
    alice, bob = (world.client_as(person, world.acme) for person in (world.alice, world.bob))
    listed = [
        item(world, private, world.carole, "private"),
        item(world, named, world.eve, "people"),
        item(world, everyone, world.alice, "organization"),
    ]
    for administrator in (alice, bob):
        caplog.clear()
        view = administrator.get(VIEW)
        (query,) = [r.getMessage() for r in caplog.records if "FROM workflows" in r.getMessage()]
        assert not [name for name in NEVER_READ if name in query]  # not even read, then left out
        assert (view.status_code, view.json()) == (200, listed)
        assert not [word for word in (*SECRETS, "Wombat", "RH") if word in view.text]
    assert [found["id"] for found in bob.get(WORKFLOWS).json()] == [str(everyone.id)]

    path = f"{WORKFLOWS}/{private.id}"
    for method, end, sent in OWNERS_ONLY:
        theirs = bob.request(method, path + end, json=sent)
        missing = bob.request(method, f"{WORKFLOWS}/{uuid.uuid4()}{end}", json=sent)
        assert (theirs.status_code, theirs.json()) == (404, NOT_FOUND), end
        assert snapshot(theirs) == snapshot(missing)
    refused = [designate(bob, private, user) for user in (world.dave.id, world.gina.id, NOBODY)]
    assert (refused[0].status_code, refused[0].json()) == (422, NOT_ELIGIBLE)
    assert [snapshot(answer) for answer in refused] == [snapshot(refused[0])] * 3
    assert journal(world) == []

    for _ in range(2):  # the second time, she already owns it: nothing is written
        given = designate(bob, private, world.eve.id)
        assert (given.status_code, given.json()) == (
            200,
            item(world, private, world.eve, "private"),
        )
    assert bob.get(path).status_code == 404
    assert designate(bob, private, world.bob.id).json() == item(
        world, private, world.bob, "private"
    )
    detail = bob.get(path).json()
    assert (detail["description"], detail["steps"][1]["text"]) == (DESCRIPTION, "Quokka")
    carole, eve, himself = (str(p.id) for p in (world.carole, world.eve, world.bob))
    designations = [
        (world.bob.id, action, "success", str(private.id), details)
        for action, details in (
            ("workflow.owner_changed", {"from_user_id": carole, "user_id": eve}),
            ("workflow.owner_changed", {"from_user_id": eve, "user_id": himself}),
            ("workflow.admin_access", {"user_id": himself}),
        )
    ]
    assert journal(world) == designations
    assert designate(bob, private, world.carole.id).is_success  # so that he deletes hers
    designations = journal(world)
    assert len(designations) == 4

    for client, workflow in ((bob, private), (alice, everyone)):
        gone = client.delete(f"{WORKFLOWS}/{workflow.id}")
        assert (gone.status_code, gone.content) == (204, b"")
        assert world.workflow_row(workflow) is None
    size = {"step_count": 5, "knowledge_base_count": 2, "by_administrator": True}
    own = {"step_count": 5, "knowledge_base_count": 1, "by_administrator": False}
    assert journal(world) == [
        *designations,
        (world.bob.id, "workflow.deleted", "success", str(private.id), size),
        (world.alice.id, "workflow.deleted", "success", str(everyone.id), own),
    ]
    assert bob.get(VIEW).json() == [listed[1]]


@pytest.mark.parametrize("key", ["eve", "dave"])
def test_member_cannot_administer(
    kb_world: World, caplog: pytest.LogCaptureFixture, key: str
) -> None:
    """AC-14 (FR-6, FR-15, FR-20): the view is refused to a Member and to a Guest: 403, logged in
    the organization. So is an action on a workflow that the Member received; on any other one, the
    answer of a workflow that does not exist, on the log of the platform. A Guest is refused before
    anything is read. Nothing changes."""
    world, person = kb_world, kb_world.people[key]
    received = world.workflow(world.carole, [world.contrats], shared_with=[world.eve, world.dave])
    hidden = world.workflow(world.carole, [world.contrats], name="Paie")
    saved = [world.workflow_row(workflow) for workflow in (received, hidden)]
    client = world.client_as(person, world.acme)

    def denied(permission: str, target: str) -> tuple[Any, ...]:
        details = {"permission": permission}
        return (person.id, "permission.denied", "denied", target, details)

    answer = client.get(VIEW)
    assert (answer.status_code, answer.json()) == (403, PERMISSION_DENIED)
    acme = str(world.acme)
    assert journal(world) == [denied("workflows:administer", acme)]

    logged = journal(world)
    for method, end, sent, action in MANAGING:
        answer = client.request(method, f"{WORKFLOWS}/{received.id}{end}", json=sent)
        assert (answer.status_code, answer.json()) == (403, PERMISSION_DENIED)
        logged.append(
            denied(action, str(received.id)) if key == "eve" else denied("workflows:use", acme)
        )
        assert journal(world) == logged
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="forge.security"):
            other = client.request(method, f"{WORKFLOWS}/{hidden.id}{end}", json=sent)
            missing = client.request(method, f"{WORKFLOWS}/{uuid.uuid4()}{end}", json=sent)
        assert snapshot(other) == snapshot(missing)
        if key == "eve":
            assert (other.status_code, other.json()) == (404, NOT_FOUND)
            told = [event["name"] for event in security_events(caplog)]
            assert told == ["workflow_access_denied"] * 2
        else:
            assert (other.status_code, other.json()) == (403, PERMISSION_DENIED)
            logged += [denied("workflows:use", acme)] * 2
        assert journal(world) == logged
    assert [world.workflow_row(workflow) for workflow in (received, hidden)] == saved


@pytest.mark.parametrize("way", ["leave", "remove", "demote"])
def test_former_orphans_have_no_owner(kb_world: World, way: str) -> None:
    """AC-16 (FR-17): Eve left Acme, was removed or became a Guest: her workflows, the private one
    included, have no owner any more, and her name is not told. The view says it from what is
    there now: the workflow of someone who left before this spec is the same case. An administrator
    may delete one, or give it to someone: the journal then names no former owner."""
    world = kb_world
    private = world.workflow(world.eve, [world.contrats], name="Notes")
    shared = world.workflow(world.eve, [world.contrats], name="Paie", shared_with=[world.carole])
    others = world.workflow(world.carole, [world.contrats], name="Suivi")
    assert depart(world, way).is_success
    row = world.workflow_row(private)
    assert row is not None and row["owner_user_id"] == world.eve.id  # only the view changes
    bob = world.client_as(world.bob, world.acme)

    view = bob.get(VIEW)
    assert view.json() == [
        item(world, private, None, "private"),
        item(world, shared, None, "people"),
        item(world, others, world.carole, "private"),
    ]
    assert world.eve.name not in view.text and str(world.eve.id) not in view.text
    assert bob.delete(f"{WORKFLOWS}/{private.id}").status_code == 204
    assert world.workflow_row(private) is None
    given = designate(bob, shared, world.carole.id)
    assert given.json() == item(world, shared, world.carole, "private")
    changed = {"from_user_id": None, "user_id": str(world.carole.id)}
    entry = (world.bob.id, "workflow.owner_changed", "success", str(shared.id), changed)
    assert entry in journal(world)


def test_new_owner_takes_over(kb_world: World) -> None:
    """AC-15 (FR-15, FR-16): Bob gives to Eve a workflow of Carole that was shared with her and
    with Alice. Eve changes it, sees « RH », that she cannot read, as a base without a name, and
    may unplug it but not plug it again; no right on it comes with the workflow. Her share by name
    ended, that of Alice stays. Carole has nothing left of it."""
    world = kb_world
    workflow = world.workflow(
        world.carole,
        [world.contrats, world.rh],
        steps=STEPS,
        shared_with=[world.eve, world.alice],
    )
    members = "SELECT * FROM knowledge_base_members ORDER BY knowledge_base_id, user_id"
    rights = world.query(world.acme, members)
    bob, carole, eve = (
        world.client_as(person, world.acme) for person in (world.bob, world.carole, world.eve)
    )
    path = f"{WORKFLOWS}/{workflow.id}"
    before = world.workflow_row(workflow)
    assert before is not None

    assert designate(bob, workflow, world.eve.id).json() == item(
        world, workflow, world.eve, "people"
    )
    assert world.workflow_row(workflow) == before | {
        "owner_user_id": world.eve.id,
        "updated_at": world.now,
        "shares": {world.alice.id},
    }
    assert world.query(world.acme, members) == rights
    came, share = {"user_id": str(world.eve.id)}, {"scope": "person", "reason": "became_owner"}
    assert journal(world) == [
        (world.bob.id, action, "success", str(workflow.id), details)
        for action, details in (
            ("workflow.owner_changed", {"from_user_id": str(world.carole.id)} | came),
            ("workflow.unshared", share | came),
        )
    ]
    for method, end, sent in OWNERS_ONLY:
        gone = carole.request(method, path + end, json=sent)
        assert (gone.status_code, gone.json()) == (404, NOT_FOUND)
    assert carole.get(WORKFLOWS).json() == []

    detail = eve.get(path).json()
    assert [share["user_id"] for share in detail["shares"]] == [str(world.alice.id)]
    bases = [(base["id"], base["name"]) for base in detail["knowledge_bases"]]
    assert bases == [(str(world.contrats.id), "Contrats"), (str(world.rh.id), None)]
    kept = eve.put(path, json=body(world.contrats, world.rh, name="Renommé"))
    assert (kept.status_code, kept.json()["name"]) == (200, "Renommé")
    unplugged = eve.put(path, json=body(world.contrats))
    assert [base["id"] for base in unplugged.json()["knowledge_bases"]] == [str(world.contrats.id)]
    assert eve.put(path, json=body(world.contrats, world.rh)).status_code == 404


def test_owner_of_fifty_can_be_designated(kb_world: World) -> None:
    """AC-15 (FR-15): Eve already owns 50 workflows: she is given the 51st, and cannot create one
    any more."""
    world = kb_world
    for _ in range(50):
        world.workflow(world.eve, [world.contrats])
    workflow = world.workflow(world.carole, [world.contrats], name="Paie")
    bob, eve = (world.client_as(person, world.acme) for person in (world.bob, world.eve))
    assert designate(bob, workflow, world.eve.id).status_code == 200
    assert len(eve.get(WORKFLOWS).json()) == 51
    full = eve.post(WORKFLOWS, json=body(world.contrats))
    assert (full.status_code, full.json()["code"]) == (409, "too_many_workflows")
