"""Sharing a workflow inside its organization (spec 020; plan « Droits », « Contrat API »): who sees
it in their list, reads it and changes it, and what the list tells to whoever received it.

Then how its owner shares it and takes it back (T010). What its owner alone sees of a workflow that
is not shared is in `test_workflow_rights.py`.
"""

import logging
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.api.test_configured_agents import depart, race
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
NOT_ELIGIBLE = {
    "code": "person_not_eligible",
    "message": "This person is not eligible for this workflow.",
}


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
    """AC-1, AC-3 (FR-1, FR-2, FR-4 to FR-6): the list, reading, changing and sharing. Who received
    the workflow gets its name, its description, whose it is, the names of its steps, its questions
    and two numbers of bases: none of the owner's other texts, nor who else has it. Reading it,
    changing it or sharing it is refused: 403, logged in the organization, for whoever may launch
    it; for anyone else, administrators included, the answer of a workflow that does not exist, on
    the log of the platform only."""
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
        requests: list[tuple[str, str, Any]] = [("GET", "", None)]
        if not owns:
            requests += [
                ("PUT", "", body(world.contrats, name="Pris")),
                ("PUT", "/sharing", {"shared_with_organization": scope == "private"}),
                ("POST", "/shares", {"email": world.bob.email}),
                ("DELETE", f"/shares/{world.eve.id}", None),
            ]
        answers = [client.request(method, path + end, json=sent) for method, end, sent in requests]
        missing = [
            client.request(method, f"{WORKFLOWS}/{uuid.uuid4()}{end}", json=sent)
            for method, end, sent in requests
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
        renamed_row = world.workflow_row(workflow) or {}
        sharing = {"shared_with_organization": not detail["shared_with_organization"]}
        assert client.put(f"{path}/sharing", json=sharing).status_code == 204
        assert client.post(f"{path}/shares", json={"email": world.bob.email}).status_code == 201
        assert client.delete(f"{path}/shares/{world.bob.id}").status_code == 204
        assert world.workflow_row(workflow) == renamed_row | sharing
        return

    assert world.workflow_row(workflow) == saved
    assert not [s for s in SECRETS for a in [answer, *answers] if s in a.text]
    if guest or listed:
        assert [(a.status_code, a.json()) for a in answers] == [(403, PERMISSION_DENIED)] * 5
    else:
        assert [(a.status_code, a.json()) for a in answers] == [(404, NOT_FOUND)] * 5
        assert [snapshot(a) for a in answers] == [snapshot(a) for a in missing]
    refused = ("permission.denied", "workflow", str(workflow.id), {"permission": "workflow:manage"})
    assert denials == ([refused] * 5 if listed else [])
    # The missing ones, and this one if it must look missing too.
    assert looked_for == ["workflow_access_denied"] * (0 if guest else 5 if listed else 10)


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


# --- sharing (T010) ---


def sharing_entries(world: World) -> list[tuple[Any, ...]]:
    """(author, action, workflow, details) of the entries about the sharing, oldest first."""
    return [
        (e["actor_user_id"], e["action"], e["target_id"], e["details"])
        for e in world.audit(world.acme)
        if e["action"] in ("workflow.shared", "workflow.unshared")
    ]


def test_ineligible_people_get_one_answer(office: World, caplog: pytest.LogCaptureFixture) -> None:
    """AC-2 (FR-2, C1): Gina, of another organization, an unknown address, then Dave, a Guest: the
    same answer to the byte. Nothing is shared nor audited, and no address goes to a log."""
    world = office
    workflow = shared(world, "private")
    carole = world.client_as(world.carole, world.acme)
    saved, before = world.workflow_row(workflow), world.audit(world.acme)
    addresses = (world.gina.email, "personne@inconnu.example", world.dave.email)

    with caplog.at_level(logging.DEBUG):
        answers = [
            carole.post(f"{WORKFLOWS}/{workflow.id}/shares", json={"email": email})
            for email in addresses
        ]

    assert (answers[0].status_code, answers[0].json()) == (422, NOT_ELIGIBLE)
    assert [snapshot(answer) for answer in answers] == [snapshot(answers[0])] * 3
    assert (world.workflow_row(workflow), world.audit(world.acme)) == (saved, before)
    assert not [address for address in addresses if address in caplog.text]


def test_shares_come_and_go(office: World) -> None:
    """FR-1, FR-3, FR-20: Carole shares with Eve by her address, then with the organization, then
    takes both back. A share by name stays under the one of the organization, a second one or the
    owner's own is refused, and none gives a right on a base. Each fact is audited once, with
    identifiers only."""
    world = office
    workflow = shared(world, "private")
    carole, eve, hugo = (
        world.client_as(person, world.acme)
        for person in (world.carole, world.eve, world.people["hugo"])
    )
    path = f"{WORKFLOWS}/{workflow.id}"
    readers = "SELECT * FROM knowledge_base_members ORDER BY knowledge_base_id, user_id"
    members = world.query(world.acme, readers)

    def found(client: TestClient) -> bool:
        return [item["id"] for item in client.get(WORKFLOWS).json()] == [str(workflow.id)]

    def with_organization(shared: bool) -> None:
        for _ in range(2):  # the second one changes nothing
            answer = carole.put(f"{path}/sharing", json={"shared_with_organization": shared})
            assert (answer.status_code, answer.content) == (204, b"")

    made = carole.post(f"{path}/shares", json={"email": world.eve.email.upper()})
    share = {"user_id": str(world.eve.id), "name": world.eve.name, "email": world.eve.email}
    assert (made.status_code, made.json()) == (201, share)
    assert (found(eve), found(hugo)) == (True, False)
    for person in (world.eve, world.carole):
        again = carole.post(f"{path}/shares", json={"email": person.email})
        assert (again.status_code, again.json()["code"]) == (409, "workflow_already_shared")

    with_organization(True)
    detail = carole.get(path).json()
    assert (detail["shared_with_organization"], detail["shares"]) == (True, [share])
    assert (found(eve), found(hugo)) == (True, True)
    with_organization(False)
    assert (found(eve), found(hugo)) == (True, False)

    gone = carole.delete(f"{path}/shares/{world.eve.id}")
    assert (gone.status_code, gone.content, found(eve)) == (204, b"", False)
    missing = [
        carole.delete(f"{path}/shares/{user}")
        for user in (world.eve.id, world.gina.id, world.dave.id, uuid.uuid4())
    ]
    assert (missing[0].status_code, missing[0].json()["code"]) == (404, "share_not_found")
    assert [snapshot(answer) for answer in missing] == [snapshot(missing[0])] * 4

    by_name, all_members = {"scope": "person", "user_id": str(world.eve.id)}, "organization"
    assert sharing_entries(world) == [
        (world.carole.id, action, str(workflow.id), details)
        for action, details in (
            ("workflow.shared", by_name),
            ("workflow.shared", {"scope": all_members}),
            ("workflow.unshared", {"scope": all_members}),
            ("workflow.unshared", by_name),
        )
    ]
    assert world.query(world.acme, readers) == members


@pytest.mark.parametrize("way", ["leave", "remove", "demote"])
def test_departure_takes_received_shares_away(office: World, way: str) -> None:
    """FR-17, FR-20: Eve leaves Acme, is removed or becomes a Guest: she loses each workflow she
    received by name there, with one entry each. The shares of the others, her own workflow and
    what she received in Globex stay."""
    world = office
    world.add_member(world.globex, world.eve, "member")
    received = [shared(world, "people"), shared(world, "organization")]
    hers = world.workflow(world.eve, [world.contrats], shared_with=[world.bob])
    elsewhere = world.workflow(world.gina, [world.ventes], shared_with=[world.eve])
    kept = [world.workflow_row(workflow) for workflow in (hers, elsewhere)]

    assert depart(world, way).is_success

    for workflow in received:
        row = world.workflow_row(workflow)
        assert row is not None and row["shares"] == {world.dave.id}
    assert [world.workflow_row(workflow) for workflow in (hers, elsewhere)] == kept
    reason = "role_changed" if way == "demote" else "left_organization"
    details = {"scope": "person", "user_id": str(world.eve.id), "reason": reason}
    author = world.eve.id if way == "leave" else world.alice.id
    assert sharing_entries(world) == [
        (author, "workflow.unshared", workflow_id, details)
        for workflow_id in sorted(str(workflow.id) for workflow in received)
    ]


@pytest.mark.parametrize("moment", ["before", "after"])
def test_share_during_departure(
    office: World, monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    """Plan « Verrous et courses »: Eve is removed while Carole shares with her. Removed first, she
    is not eligible; removed afterwards, her removal waits for the share, then takes it away."""
    world = office
    workflow = shared(world, "private")
    carole, alice = (world.client_as(person, world.acme) for person in (world.carole, world.alice))
    removal = f"/api/organization/members/{world.eve.id}"
    finish = race(monkeypatch, moment, lambda: alice.delete(removal))

    made = carole.post(f"{WORKFLOWS}/{workflow.id}/shares", json={"email": world.eve.email})

    assert finish().status_code == 204
    if moment == "before":
        assert (made.status_code, made.json()) == (422, NOT_ELIGIBLE)
    else:
        assert made.status_code == 201
    row = world.workflow_row(workflow)
    assert row is not None and row["shares"] == set()
