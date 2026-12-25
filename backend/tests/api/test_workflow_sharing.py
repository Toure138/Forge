"""Sharing a workflow inside its organization (spec 020; plan « Droits », « Contrat API »): who sees
it in their list, reads it and changes it, and what the list tells to whoever received it.

The shares are written by the test world. What its owner alone sees of a workflow that is not
shared is in `test_workflow_rights.py`.
"""

import logging
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.api.test_require_kb import PERMISSION_DENIED, security_events, snapshot
from tests.api.test_workflow_rights import NOT_FOUND
from tests.api.test_workflows import WORKFLOWS, body
from tests.db.conftest import insert, org_row, set_context
from tests.factories import Workflow, World

# The texts of the owner, that nobody else ever gets (FR-5), and what the list shows of the steps.
SECRETS = ("Quokka", "Tarsier", "Okapi", "Narval")
STEPS: list[dict[str, Any]] = [
    {
        "block": "ask",
        "name": "Que comparer ?",
        "questions": [{"text": "Quel sujet ?", "kind": "short", "required": True}],
    },
    {"block": "search", "name": "Trouver", "mode": "topic", "text": "Quokka", "max_documents": 3},
    {"block": "approve", "name": "Choisir", "message": "Tarsier"},
    {"block": "read", "name": "Lire", "instructions": "Okapi"},
    {"block": "write", "name": "Comparer", "instructions": "Narval"},
]
SHOWN_STEPS = [{"block": step["block"], "name": step["name"]} for step in STEPS]

PEOPLE = ("carole", "eve", "hugo", "bob", "alice", "dave")
# FR-1, FR-2, FR-4, written out: scope -> who finds the workflow of Carole in their list. Eve and
# Dave are named in « people » and « organization ». Dave is a Guest: he never has a workflow.
LISTED = {
    "private": {"carole"},
    "people": {"carole", "eve"},
    "organization": {"carole", "eve", "hugo", "bob", "alice"},
    "organization_only": {"carole", "eve", "hugo", "bob", "alice"},
}
# What Carole reads of the scope of her own workflow; nobody else is told it.
SCOPE = {"private": "private", "people": "people"}


def shared(world: World, scope: str) -> Workflow:
    named = scope in ("people", "organization")
    return world.workflow(
        world.carole,
        [world.contrats, world.rh],
        description="Tous les mois",
        steps=STEPS,
        shared_with=[world.eve, world.dave] if named else [],
        shared_with_organization=scope.startswith("organization"),
    )


@pytest.fixture
def office(kb_world: World) -> World:
    """The reference world, with Hugo, a Member who reads no base."""
    hugo = kb_world.add_person("hugo", "Hugo Faure", "hugo@acme.example")
    kb_world.add_member(kb_world.acme, hugo, "member")
    return kb_world


@pytest.mark.parametrize("key", PEOPLE)
@pytest.mark.parametrize("scope", LISTED)
def test_each_person_does_only_what_the_scope_allows(
    office: World, caplog: pytest.LogCaptureFixture, scope: str, key: str
) -> None:
    """AC-1, AC-3 (FR-1, FR-2, FR-4 to FR-6): the list, then reading and changing. Whoever received
    the workflow gets its name, its description, whose it is, the names of its steps, its questions
    and two numbers of bases: none of the owner's other texts, nor who else has it. Reading or
    changing it is refused: 403, logged in the organization, for whoever may launch it; for anyone
    else, administrators included, the answer of a workflow that does not exist, on the log of the
    platform only."""
    world = office
    workflow = shared(world, scope)
    saved, before = world.workflow_row(workflow), len(world.audit(world.acme))
    person = world.people[key]
    client = world.client_as(person, world.acme)
    path = f"{WORKFLOWS}/{workflow.id}"
    listed, owns, guest = key in LISTED[scope], key == "carole", key == "dave"

    answer = client.get(WORKFLOWS)
    if guest:
        assert (answer.status_code, answer.json()) == (403, PERMISSION_DENIED)
    else:
        item = {
            "id": str(workflow.id),
            "name": workflow.name,
            "description": "Tous les mois",
            "is_owner": owns,
            "owner_name": world.carole.name,
            "steps": SHOWN_STEPS,
            "questions": STEPS[0]["questions"],
            "readable_knowledge_bases": 1 if key in ("carole", "eve", "alice") else 0,
            "total_knowledge_bases": 2,
            "waiting_runs": [],
            "scope": SCOPE.get(scope, "organization") if owns else None,
        }
        assert (answer.status_code, answer.json()) == (200, [item] if listed else [])

    caplog.clear()
    with caplog.at_level(logging.INFO, logger="forge.security"):
        requests: list[tuple[str, Any]] = [("GET", None)]
        requests += [] if owns else [("PUT", body(world.contrats, name="Pris"))]
        answers = [client.request(method, path, json=sent) for method, sent in requests]
        missing = [
            client.request(method, f"{WORKFLOWS}/{uuid.uuid4()}", json=sent)
            for method, sent in requests
        ]
    denials = [
        (e["action"], e["target_type"], e["target_id"], e["details"])
        for e in world.audit(world.acme)[before:]
        if e["target_type"] == "workflow"
    ]
    looked_for = [event["name"] for event in security_events(caplog)]
    if owns:
        assert answers[0].status_code == 200
        detail = answers[0].json()
        assert all(secret in answers[0].text for secret in SECRETS)
        assert detail["shared_with_organization"] is scope.startswith("organization")
        named = [("Eve", world.eve), ("Dave", world.dave)] if scope != "private" else []
        named = [] if scope == "organization_only" else named
        assert {share["email"] for share in detail["shares"]} == {p.email for _, p in named}
        renamed = client.put(path, json=body(world.contrats, name="Repris"))
        assert (renamed.status_code, renamed.json()["shares"]) == (200, detail["shares"])
        return

    assert world.workflow_row(workflow) == saved
    assert not [s for s in SECRETS for a in [answer, *answers] if s in a.text]
    if guest or listed:
        assert [(a.status_code, a.json()) for a in answers] == [(403, PERMISSION_DENIED)] * 2
    else:
        assert [(a.status_code, a.json()) for a in answers] == [(404, NOT_FOUND)] * 2
        assert [snapshot(a) for a in answers] == [snapshot(a) for a in missing]
    refused = ("permission.denied", "workflow", str(workflow.id), {"permission": "workflow:manage"})
    assert denials == ([refused] * 2 if listed else [])
    # The missing ones, and this one if it must look missing too.
    assert looked_for == ["workflow_access_denied"] * (0 if guest else 2 if listed else 4)


def test_former_owner_has_no_name(office: World) -> None:
    """FR-17: once Eve is a Guest, or gone, her workflow has no owner for those it is shared with,
    and nothing they receive says whose it was."""
    world = office
    workflow = world.workflow(
        world.eve, [world.contrats], shared_with=[world.carole], shared_with_organization=True
    )
    alice = world.client_as(world.alice, world.acme)
    carole = world.client_as(world.carole, world.acme)

    def owner_in(client: TestClient) -> tuple[Any, bool]:
        answer = client.get(WORKFLOWS)
        (item,) = answer.json()
        assert (item["id"], item["is_owner"]) == (str(workflow.id), False)
        return item["owner_name"], world.eve.name in answer.text

    member = f"/api/organization/members/{world.eve.id}"
    assert owner_in(carole) == owner_in(alice) == (world.eve.name, True)
    assert alice.patch(member, json={"role": "guest"}).status_code == 200
    assert owner_in(carole) == owner_in(alice) == (None, False)
    assert alice.delete(member).status_code == 204
    assert owner_in(carole) == owner_in(alice) == (None, False)


def test_waiting_runs_of_the_list_are_mine(office: World) -> None:
    """FR-9: Carole and Eve each have a run that waits on the same workflow: neither list says
    anything of the other's."""
    world = office
    workflow = shared(world, "people")
    waiting = {}
    for person in (world.carole, world.eve):
        run = org_row("workflow_runs", world.acme, person.id, workflow_id=workflow.id)
        set_context(world.conn, org=world.acme, user=person.id)
        insert(world.conn, "workflow_runs", run)
        world.conn.commit()
        waiting[person.key] = str(run["id"])
    for person in (world.carole, world.eve, world.bob):
        listed = world.client_as(person, world.acme).get(WORKFLOWS).json()
        runs = [run["run_id"] for item in listed for run in item["waiting_runs"]]
        assert runs == ([waiting[person.key]] if person.key in waiting else [])
