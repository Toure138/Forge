"""Sharing a workflow inside its organization (spec 020; plan « Droits », « Contrat API »): who sees
it in their list, reads it and changes it, and what the list tells to whoever received it.

Then how its owner shares it and takes it back (T010), and what a person who received it launches,
with their own rights and budget (T011), without ever getting the texts of its owner, who is told
nothing of the runs (T017). What its owner alone sees of a workflow that is not
shared is in `test_workflow_rights.py`.
"""

import asyncio
import logging
import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.exceptions import ModelAPIError
from langchain_core.messages import BaseMessage

from app.agents.blocks import limits
from app.agents.blocks.limits import Limits
from app.agents.workflow import prompts
from app.schemas.models import UsableModels
from app.services import workflow_runs
from tests.agents.bench import sent
from tests.agents.test_workflow_graph import writer
from tests.api.analyst import CLAUDE, GEMINI, allow, data_of, events_of, leave
from tests.api.spending import USAGE
from tests.api.test_analyst_logs import failure, words_in
from tests.api.test_analyst_runs import Blocked
from tests.api.test_configured_agents import depart, race
from tests.api.test_rag_confidentiality import add_kb_member
from tests.api.test_require_kb import PERMISSION_DENIED, security_events, snapshot
from tests.api.test_workflow_approval import approve as approve_run
from tests.api.test_workflow_launch import NO_BASE, nothing_started, preview, refused
from tests.api.test_workflow_rights import (
    DRAWN,
    NOT_FOUND,
    RUN_REQUESTS,
    WHOLE,
    by_size,
    told,
)
from tests.api.test_workflows import LAUNCH, WORKFLOWS, body
from tests.api.workflow import RUNS, Office, careful
from tests.conftest import settings_for_tests
from tests.db.conftest import insert, org_row, set_context
from tests.factories import Person, SeededFile, Workflow, World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.drive import FakeDrive
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import approve, read, search, write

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
    """AC-1, AC-3 (FR-1, FR-2, FR-4 to FR-6): the list, the launch, then reading, changing and
    sharing. Who received
    the workflow gets its name, its description, whose it is, the names of its steps, its questions
    and two numbers of bases: none of the owner's other texts, nor who else has it. Reading it,
    changing it or sharing it is refused: 403, logged in the organization, for whoever may launch
    it; for anyone else, administrators included, the answer of a workflow that does not exist, on
    the log of the platform only."""
    world = office
    workflow = shared(world, scope)
    saved = world.workflow_row(workflow)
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
            "source": "bases",
            "waiting_runs": [],
            "scope": SCOPE.get(scope, "organization") if owns else None,
            "method": None,
        }
        assert (answer.status_code, answer.json()) == (200, [item] if listed else [])

    launches = [
        [client.get(f"{target}/launch"), client.post(f"{target}/runs", json=LAUNCH)]
        for target in (path, f"{WORKFLOWS}/{uuid.uuid4()}")
    ]
    if guest:
        assert [refused(a) for a in launches[0]] == [(403, "permission_denied")] * 2
    elif not listed:
        assert [(a.status_code, a.json()) for a in launches[0]] == [(404, NOT_FOUND)] * 2
        assert [snapshot(a) for a in launches[0]] == [snapshot(a) for a in launches[1]]
    elif key in ("carole", "eve"):
        assert launches[0][0].status_code == 200
        assert refused(launches[0][1]) == (409, "launch_changed")
    elif key == "alice":  # she reads « RH » alone, confidential, and no model may receive it
        codes = [(409, "no_confidential_model"), (403, "model_not_confidential")]
        assert [refused(a) for a in launches[0]] == codes
    else:
        assert [refused(a) for a in launches[0]] == [(409, NO_BASE)] * 2
    usable = client.get(f"{path}/models").status_code
    reads = key in ("carole", "eve", "alice")  # one of the bases
    assert usable == (403 if guest else 404 if not listed else 200 if reads else 409)
    before = len(world.audit(world.acme))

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
        manages(world, workflow, key, listed)
        return

    assert world.workflow_row(workflow) == saved
    assert not [s for s in SECRETS for a in [answer, *launches[0], *answers] if s in a.text]
    if guest or listed:
        assert [(a.status_code, a.json()) for a in answers] == [(403, PERMISSION_DENIED)] * 5
    else:
        assert [(a.status_code, a.json()) for a in answers] == [(404, NOT_FOUND)] * 5
        assert [snapshot(a) for a in answers] == [snapshot(a) for a in missing]
    denial = ("permission.denied", "workflow", str(workflow.id), {"permission": "workflow:manage"})
    assert denials == ([denial] * 5 if listed else [])
    # The missing ones, and this one if it must look missing too.
    assert looked_for == ["workflow_access_denied"] * (0 if guest else 5 if listed else 10)
    manages(world, workflow, key, listed)


def manages(world: World, workflow: Workflow, key: str, listed: bool) -> None:
    """FR-6, FR-14, FR-15: the management view, the designation of an owner (Carole again, which
    changes nothing), then the deletion, whatever the scope: for the administrators, received or
    not; the deletion for Carole too; for the others, as for any other action."""
    client = world.client_as(world.people[key], world.acme)
    path, saved = f"{WORKFLOWS}/{workflow.id}", world.workflow_row(workflow)
    codes = [
        client.get(f"{WORKFLOWS}/administration").status_code,
        client.put(f"{path}/owner", json={"user_id": str(world.carole.id)}).status_code,
        client.delete(path).status_code,
    ]
    if key in ("alice", "bob"):
        assert codes == [200, 200, 204]
    elif key == "carole":
        assert codes == [403, 403, 204]
    else:
        assert codes == [403] * 3 if listed or key == "dave" else codes == [403, 404, 404]
    assert world.workflow_row(workflow) == (None if codes[-1] == 204 else saved)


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
        if e["action"] in ("workflow.shared", "workflow.unshared", "workflow.ownerless")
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
    received by name there, with one entry each. The shares of the others, her own workflow, left
    without an owner, and what she received in Globex stay."""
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
    ] + [(author, "workflow.ownerless", str(hers.id), {"user_id": str(world.eve.id)})]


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


# --- launching what one received (T011) ---


def spent(world: World) -> dict[str, int]:
    """What each person used, set aside included, by key."""
    used = world.spending(world.acme)
    return {key: used[p.id] for key, p in world.people.items() if used.get(p.id)}


def test_unreadable_base_reaches_nothing(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-5 (FR-3, FR-7): « Paie », which Eve does not read, and a Drive document of « Contrats »
    that Google opens for Carole only, answer best. In the run of Carole, the owner, both are
    there. In the run of Eve, nothing tells them: the model, the approvals, the result, the cost,
    what is set aside and the journal are, byte for byte, those of a workflow without « Paie ». The
    screen says « 1 of 2 bases »."""
    world, office, models = drive_world, Office(drive_world), by_size()
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    file = fake_drive.add_file("Avenant-Wombat.pdf", parent=mount.folder_id)
    fake_drive.share(file.id, user=world.carole.email)
    seeded = SeededFile("Avenant-Wombat.pdf", blocks=("contrat WOMBAT",), file=file)
    world.seed_drive_documents(mount, seeded)
    for person in (world.carole, world.eve):
        world.connect_drive(person)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    payroll = world.kb("Paie", world.acme, members={world.carole: "owner"})
    world.indexed_document(payroll, ["contrat NARVAL"], name="Fiche-Narval.pdf")
    steps = [search(), *WHOLE]
    both, alone = (
        world.workflow(world.carole, bases, steps=steps, shared_with=[world.eve])
        for bases in ([world.contrats, payroll], [world.contrats])
    )
    owner = Office(world, world.carole)
    whole = told(owner, owner.client(models), models, both)
    for part in ("sent", "shown"):
        assert all(name in repr(whole[part]) for name in ("Fiche-Narval.pdf", "Avenant-Wombat.pdf"))
    assert spent(world) == {"carole": whole["row"]["spent_micros"]}

    eve = office.client(models)
    received, never = told(office, eve, models, both), told(office, eve, models, alone)
    totals = [run["preview"].pop("total_knowledge_bases") for run in (received, never)]
    assert (totals, len(received["preview"]["knowledge_bases"])) == ([2, 1], 1)
    assert received == never
    for secret in ("narval", "wombat", "fiche", "paie", str(payroll.id)):
        assert secret not in repr(received).casefold(), secret
    assert spent(world) == {
        "carole": whole["row"]["spent_micros"],
        "eve": 2 * received["row"]["spent_micros"],
    }


def test_no_readable_base_refuses_the_launch(office: World) -> None:
    """AC-5 (FR-8): Hugo reads none of the bases: the workflow stays in his list, and neither the
    screen nor the launch says more. No call, no budget set aside; the refusal is logged."""
    world, models = office, careful()
    workflow = shared(world, "organization")
    hugo = Office(world, world.people["hugo"])
    client = hugo.client(models)
    (listed,) = client.get(WORKFLOWS).json()
    assert (listed["readable_knowledge_bases"], listed["total_knowledge_bases"]) == (0, 2)

    path = f"{WORKFLOWS}/{workflow.id}"
    agreed = LAUNCH | {"model_id": GEMINI}
    for answer in (client.get(f"{path}/launch"), client.post(f"{path}/runs", json=agreed)):
        assert refused(answer) == (409, NO_BASE)
        assert not [name for name in ("Contrats", "RH", *SECRETS) if name in answer.text]
    assert nothing_started(hugo, models)
    assert spent(world) == {}
    (logged,) = hugo.journal()
    assert (logged["user_id"], logged["result"]) == (str(hugo.person.id), "not_launched")


def test_launcher_pays(office: World) -> None:
    """AC-7 (FR-7): Eve has not enough left, Alice, the owner, has: refused, and nothing is set
    aside for either. Then Eve has enough and Alice nothing: Eve launches, pays alone, and the
    journal names her."""
    world, eves, models = office, Office(office), careful()
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    steps = [search(), write()]
    workflow = world.workflow(world.alice, [world.contrats], steps=steps, shared_with=[world.eve])
    eve = eves.client(models)

    world.set_spending_limit(world.acme, world.eve, 10_000)
    answer = eves.launch(eve, workflow)
    assert refused(answer) == (409, "spending_limit_reached")
    told = answer.json()["spending"]
    assert (told["limit"], told["available_usd"]) == ("person", 0.01)
    assert nothing_started(eves, models)
    assert spent(world) == {}

    world.set_spending_limit(world.acme, world.eve, None)
    world.set_spending_limit(world.acme, world.alice, 0)
    assert events_of(eves.launch(eve, workflow))[-2][0] == "final"
    run = eves.run()
    assert spent(world) == {"eve": run["spent_micros"]} and run["spent_micros"] > 0
    assert Office(world, world.alice).reservations() == []
    assert eves.journal()[-1]["user_id"] == str(world.eve.id)


def test_owner_change_waits_for_the_next_launch(office: World) -> None:
    """AC-10 (FR-11): Carole changes an instruction while the screen of Eve is open: her agreement
    is refused. She changes it again, and unplugs a base, while the run of Eve waits: it goes on
    with the old instruction, without anything more of that base. The next launch has the new
    one."""
    world, eves, models = office, Office(office), careful()
    projects = world.kb("Projets", world.acme, members={world.carole: "owner", world.eve: "reader"})
    world.indexed_document(world.contrats, ["contrat KIWI"], name="Garde.pdf")
    world.indexed_document(projects, ["contrat WOMBAT"], name="Perdu.pdf")

    def steps(order: str) -> list[dict[str, Any]]:
        return [search(), approve(), read(), write(instructions=order)]

    workflow = world.workflow(
        world.carole, [world.contrats, projects], steps=steps("PREMIER"), shared_with=[world.eve]
    )
    carole, eve = world.client_as(world.carole, world.acme), eves.client(models)
    path = f"{WORKFLOWS}/{workflow.id}"

    def change(order: str, *bases: Any) -> None:
        saved = carole.put(path, json=body(*bases, steps=steps(order)))
        assert saved.status_code == 200, saved.text

    agreed = eves.agreed(eve, workflow)
    change("ANCIEN", world.contrats, projects)
    assert refused(eve.post(f"{path}/runs", json=agreed)) == (409, "launch_changed")
    assert nothing_started(eves, models)

    shown = data_of(events_of(eves.launch(eve, workflow)), "approval")
    assert len(shown["approval"]["documents"]) == 2
    change("NOUVEAU", world.contrats)
    final = data_of(events_of(approve_run(eve, shown)), "final")
    assert [reading["name"] for reading in final["readings"]] == ["Garde.pdf"]
    told_model = [sent(messages) for messages in models.received]
    assert "ANCIEN" in told_model[-1]
    assert not [word for word in ("NOUVEAU", "WOMBAT") for text in told_model if word in text]

    again = data_of(events_of(eves.launch(eve, workflow)), "approval")
    assert approve_run(eve, again).status_code == 200
    assert "NOUVEAU" in sent(models.received[-1])


def test_fingerprint_says_nothing_of_the_steps(office: World) -> None:
    """FR-5 (plan, P6): what the screen sends back cannot confirm a guess about an instruction. Two
    offers that differ by their texts only have the same fingerprint, and a workflow of Eve with
    the very texts of Carole another one. It changes with the steps, never with the name nor with a
    base that Eve does not read, and nobody is told what it comes from."""
    world, eves = office, Office(office)
    workflow = shared(world, "people")
    carole, eve = world.client_as(world.carole, world.acme), eves.client()
    path = f"{WORKFLOWS}/{workflow.id}"

    def offer(steps: list[dict[str, Any]], revision: uuid.UUID) -> str:
        accepted = workflow_runs.STEPS.validate_python(steps)
        maximum = Limits.from_settings(settings_for_tests())
        entry = TEST_CATALOG.require(GEMINI)
        return workflow_runs.offer(revision, accepted, [], entry, maximum).fingerprint

    revision = uuid.uuid4()
    other_texts = [step | {"name": "Autre"} for step in STEPS]
    other_texts[-1] = other_texts[-1] | {"instructions": "Autre"}
    assert offer(STEPS, revision) == offer(other_texts, revision) != offer(STEPS, uuid.uuid4())

    bases = (world.contrats, world.rh)
    assert carole.put(path, json=body(*bases, steps=STEPS)).status_code == 200

    first = preview(eve, workflow)["fingerprint"]
    copied = eve.post(WORKFLOWS, json=body(world.contrats, steps=STEPS))
    assert copied.status_code == 201
    guess = eve.get(f"{WORKFLOWS}/{copied.json()['id']}/launch").json()
    assert guess["fingerprint"] != first

    seen = {first}
    for fields, renewed in (
        ({"name": "Repris", "steps": STEPS}, False),
        ({"name": "Repris", "steps": other_texts}, True),
        ({"name": "Repris", "steps": STEPS}, True),  # not the first one again
    ):
        assert carole.put(path, json=body(*bases, **fields)).status_code == 200
        shown = preview(eve, workflow)["fingerprint"]
        assert (shown not in seen) == renewed
        seen.add(shown)
    assert carole.put(path, json=body(world.contrats, steps=STEPS)).status_code == 200
    assert preview(eve, workflow)["fingerprint"] in seen
    row = world.workflow_row(workflow)
    assert row is not None
    for answer in (eve.get(WORKFLOWS), eve.get(f"{path}/launch"), carole.get(path)):
        assert str(row["revision"]) not in answer.text


def test_receiver_chooses_among_their_models(office: World) -> None:
    """R7, AC-5 (FR-5, FR-7): the model of the workflow is no longer permitted: Eve is offered those
    permitted on the bases SHE reads, with a known price, and launches with one of them. No model
    is preselected, and the one of the workflow is not named; nor is a base, nor a text of Carole.
    Alice, who reads the other base, gets those of a confidential base. Hugo reads no base; Bob did
    not receive the workflow: for him it does not exist."""
    world, eves, models = office, Office(office), careful()
    hugo = world.people["hugo"]
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    owner_and_alice = {world.carole: "owner", world.alice: "reader"}
    secret = world.kb("Zibeline", world.acme, "confidential", members=owner_and_alice)
    steps = [search(text="contrat Quokka"), write(instructions="Narval")]
    workflow = world.workflow(
        world.carole,
        [world.contrats, secret],
        steps=steps,
        default_model_id=CLAUDE,
        shared_with=[world.eve, world.alice, hugo],
    )
    gpt = "openai:gpt-test"
    allow(world, GEMINI, gpt, "openai:gpt-unpriced-test", confidential=[gpt])

    def usable(person: Person, target: uuid.UUID = workflow.id) -> httpx.Response:
        client = world.client_as(person, world.acme, models=models)
        return client.get(f"{WORKFLOWS}/{target}/models")

    def listed(answer: httpx.Response) -> tuple[Any, ...]:
        assert answer.status_code == 200, answer.text
        found = answer.json()
        assert set(found) == set(UsableModels.model_fields)
        for word in (CLAUDE, "Contrats", "Zibeline", "Quokka", "Narval", workflow.name):
            assert word not in answer.text
        return (
            [model["id"] for model in found["models"]],
            found["default_model_id"],
            found["confidential_scope"],
            [model["id"] for model in found["not_permitted_for_confidential"]],
        )

    assert listed(usable(world.eve)) == ([GEMINI, gpt], None, False, [])
    assert (
        listed(usable(world.alice)) == listed(usable(world.carole)) == ([gpt], None, True, [GEMINI])
    )
    nobody = usable(hugo)
    assert refused(nobody) == (409, NO_BASE)
    hidden = usable(world.bob)
    assert (hidden.status_code, hidden.json()) == (404, NOT_FOUND)
    assert snapshot(hidden) == snapshot(usable(world.bob, uuid.uuid4()))
    assert models.received == []

    eve = eves.client(models)
    path = f"{WORKFLOWS}/{workflow.id}"
    assert refused(eve.get(f"{path}/launch")) == (409, "agent_default_model_unavailable")
    agreed = eves.agreed(eve, workflow, model_id=GEMINI)
    launched = eve.post(f"{path}/runs", json=agreed)
    assert data_of(events_of(launched), "final")["outcome"] == "answered"
    assert set(models.calls) == {GEMINI}

    allow(world, GEMINI, CLAUDE)  # permitted again: preselected
    assert usable(world.eve).json()["default_model_id"] == CLAUDE


# --- nothing of the owner reaches the launcher, nor the other way round (T017) ---

OWNERS = {
    "search": "Quokka",
    "message": "Tarsier",
    "reading": "Okapi",
    "writing": "Narval",
    "base": "Zibeline",
    "document": "Pangolin",
    "passage": "Cormoran",
}


def test_receiver_never_gets_the_owners_texts(
    office: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-3 (FR-4, FR-5, FR-6): Carole wrote words that can be recognized in each of her texts, in
    the name of a base that Eve does not read and in its document; Bob and Hugo have the workflow
    too. The model repeats none of it. Whatever Eve asks (list, launch, runs that succeed, fail or
    are refused, their sources) and whatever refuses her, none of these words nor of these people
    comes, but the message of the approval, when it is hers to give, and only then."""
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    world, eves = office, Office(office)
    hugo = world.people["hugo"]
    hidden = world.kb(OWNERS["base"], world.acme, members={world.carole: "owner"})
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    world.indexed_document(
        hidden, [f"contrat {OWNERS['passage']}"], name=f"{OWNERS['document']}.pdf"
    )
    steps = [
        search(text=f"contrat {OWNERS['search']}"),
        approve(message=f"Voyez le {OWNERS['message']}"),
        read(instructions=f"Relever {OWNERS['reading']}."),
        write(instructions=f"Un tableau {OWNERS['writing']}."),
    ]
    workflow = world.workflow(
        world.carole,
        [world.contrats, hidden],
        steps=steps,
        shared_with=[world.eve, world.bob, hugo],
    )
    words = OWNERS | {f"{p.key} {n}": v for p in (world.bob, hugo) for n, v in told_of(p).items()}
    words |= {"id of the base": str(hidden.id)}
    failing: list[type[Exception]] = []

    def reply(messages: list[BaseMessage]) -> str:
        if failing and messages[0].content == prompts.WRITE_PROMPT:  # it quotes all it was sent
            raise failure(failing.pop(), sent(messages) + " ".join(OWNERS.values()))
        return writer(messages)

    models = FakeModels(default=reply, usage=USAGE)
    eve, nobody = eves.client(models), world.client_as(hugo, world.acme, models=models)
    path = f"{WORKFLOWS}/{workflow.id}"
    heard: list[tuple[str, str]] = []

    def hears(label: str, answer: httpx.Response, status: int) -> httpx.Response:
        assert answer.status_code == status, (label, answer.text)
        heard.append((label, f"{answer.headers} {answer.text}"))
        return answer

    def waits() -> dict[str, Any]:
        """A new run, that waits for Eve: the only two places of the message."""
        launched = eves.launch(eve, workflow)
        shown: dict[str, Any] = data_of(events_of(launched), "approval")
        again = eve.get(f"{RUNS}/{shown['run_id']}")
        for text in (launched.text, again.text):
            assert words_in(text, words) == {"message"}
        assert shown == again.json()
        assert shown["approval"]["message"] == steps[1]["message"]
        shown["approval"].pop("message")
        rest = [data for name, data in events_of(launched) if name != "approval"]
        heard.append(("waiting", repr([shown, rest])))
        return shown

    hears("list", eve.get(WORKFLOWS), 200)
    hears("launch", eve.get(f"{path}/launch"), 200)
    changes: list[tuple[str, str, Any]] = [
        ("GET", "", None),
        ("PUT", "", body(world.contrats)),
        ("DELETE", "", None),
        ("PUT", "/sharing", {"shared_with_organization": True}),
        ("POST", "/shares", {"email": world.bob.email}),
        ("DELETE", f"/shares/{world.carole.id}", None),
        ("PUT", "/owner", {"user_id": str(world.eve.id)}),
    ]
    for method, end, given in changes:
        hears(f"{method} {end}", eve.request(method, path + end, json=given), 403)
    hears("administration", eve.get(f"{WORKFLOWS}/administration"), 403)
    hears("no base", nobody.get(f"{path}/launch"), 409)
    agreed = eves.agreed(eve, workflow)
    hears("changed", eve.post(f"{path}/runs", json=agreed | {"fingerprint": "0" * 64}), 409)
    hears("answers", eve.post(f"{path}/runs", json=agreed | {"answers": ["x"]}), 422)
    hears("model", eve.post(f"{path}/runs", json=agreed | {"model_id": CLAUDE}), 403)
    world.set_spending_limit(world.acme, world.eve, 0)
    hears("budget", eve.post(f"{path}/runs", json=agreed), 409)
    world.set_spending_limit(world.acme, world.eve, None)

    shown = waits()
    run = f"{RUNS}/{shown['run_id']}"
    kept = [d["document_id"] for d in shown["approval"]["documents"]]
    wrong = {"step_index": 0, "document_ids": kept}
    hears("wrong step", eve.post(f"{run}/approve", json=wrong), 409)
    foreign = {"step_index": 1, "document_ids": [str(uuid.uuid4())]}
    hears("wrong document", eve.post(f"{run}/approve", json=foreign), 422)
    final = hears("approved", approve_run(eve, shown), 200)
    assert data_of(events_of(final), "final")["outcome"] == "answered"
    hears("over", eve.get(run), 200)
    hears("source", eve.get(f"{run}/sources/1"), 200)
    hears("approved twice", approve_run(eve, shown), 409)

    for error, code in ((RuntimeError, "agent_error"), (ModelAPIError, "model_unavailable")):
        shown = waits()
        failing[:] = [error] * 2  # a call that fails is made again
        answer = hears(code, approve_run(eve, shown), 200)
        assert data_of(events_of(answer), "error")["code"] == code
        failing.clear()
        hears(f"after {code}", eve.get(f"{RUNS}/{shown['run_id']}"), 200)

    shown = waits()
    hears("refused", eve.post(f"{RUNS}/{shown['run_id']}/refuse"), 204)
    shown = waits()
    allow(world, CLAUDE)
    hears("model lost", approve_run(eve, shown), 409)
    allow(world, GEMINI)
    shown = waits()
    leave(world, world.contrats, world.eve)
    hears("base lost", approve_run(eve, shown), 409)

    told_model = "".join(map(sent, models.received))
    assert words_in(told_model, OWNERS) == {"reading", "writing"}  # these went through Forge
    assert [(label, found) for label, text in heard if (found := words_in(text, words))] == []


def told_of(person: Person) -> dict[str, str]:
    return {"id": str(person.id), "name": person.name, "email": person.email}


@pytest.mark.parametrize("trouble", ["refused", "silent"])
def test_drive_document_of_the_owner_changes_nothing(
    drive_world: World, fake_drive: FakeDrive, trouble: str
) -> None:
    """AC-6 (FR-7): in « Contrats », a Drive document that Carole, the owner, may open, and that
    answers best. Eve may not, or Google does not answer about it: what her run tells, to her, to
    the model and to the journal, its cost and what is set aside are, byte for byte, what they were
    before this document existed. For Carole, it is there."""
    world, eves, models = drive_world, Office(drive_world), by_size()
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    for person in (world.carole, world.eve):
        world.connect_drive(person)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    workflow = world.workflow(
        world.carole, [world.contrats], steps=[search(), *WHOLE], shared_with=[world.eve]
    )
    eve = eves.client(models)
    without = told(eves, eve, models, workflow)
    assert "Acme.pdf" in repr(without)

    world.clock.advance(minutes=1)
    file = fake_drive.add_file("Avenant-Wombat.pdf", parent=mount.folder_id)
    fake_drive.share(file.id, user=world.carole.email)
    seeded = SeededFile("Avenant-Wombat.pdf", blocks=("contrat",), file=file)
    world.seed_drive_documents(mount, seeded)
    owner = Office(world, world.carole)
    whole = told(owner, owner.client(models), models, workflow)
    assert all("Avenant-Wombat.pdf" in repr(whole[part]) for part in ("sent", "shown"))

    if trouble == "silent":  # she could open it, if Google said so
        fake_drive.share(file.id, user=world.eve.email)
        fake_drive.fail("timeout", operation="files.get", file_id=file.id, seconds=4)
    fake_drive.clear_requests()
    assert told(eves, eve, models, workflow) == without
    assert fake_drive.requests_for(file.id) != []  # Google was asked


@pytest.mark.parametrize("state", ["at work", "waiting", "completed"])
async def test_run_of_another_person_does_not_exist(kb_world: World, state: str) -> None:
    """AC-8 (FR-9): Carole, who owns the workflow, Alice and Bob, who administer Acme, Bob having
    received it too, and Gina, of Globex, see, open a source of, stop, refuse or approve the run of
    Eve: the answer of a run that does not exist. It changes nothing of it."""
    world, eves = kb_world, Office(kb_world)
    add_kb_member(world, world.contrats, world.bob, "reader")
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    steps = [search(), write(), *([approve(), write()] if state == "waiting" else [])]
    workflow = world.workflow(
        world.carole, [world.contrats], steps=steps, shared_with=[world.eve, world.bob]
    )
    blocked = Blocked(writer)
    models = FakeModels(default=blocked if state == "at work" else writer, usage=USAGE)
    app = eves.app(models)
    async with app.router.lifespan_context(app):
        page = eves.page(app, workflow)
        reading = asyncio.create_task(page.read())
        try:
            await (blocked.reached() if state == "at work" else page.over.wait())
            before = eves.run()
            assert before["status"] == ("running" if state == "at work" else state)
            for person, org in (
                (world.carole, world.acme),
                (world.alice, world.acme),
                (world.bob, world.acme),
                (world.gina, world.globex),
            ):
                client = world.client_as(person, org)
                for method, end, given in RUN_REQUESTS:
                    theirs = client.request(method, f"{RUNS}/{before['id']}{end}", json=given)
                    missing = client.request(method, f"{RUNS}/{uuid.uuid4()}{end}", json=given)
                    assert (theirs.status_code, theirs.json()) == (404, NOT_FOUND), person.key
                    assert snapshot(theirs) == snapshot(missing)
            assert eves.run() == before
        finally:
            blocked.release.set()
        await reading
    assert page.events[-2][0] == ("approval" if state == "waiting" else "final")


def test_owner_sees_the_same_with_and_without_runs(kb_world: World) -> None:
    """AC-8 (FR-9): everything Carole is told of her workflow, read, changed, shared, taken back and
    deleted, and of her own spending, is the same whether Eve launched it (one run over, one that
    waits) or not. So is what Bob, an administrator, is told of it."""
    world, eves, models = kb_world, Office(kb_world), careful()
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    carole = world.client_as(world.carole, world.acme)
    bob = world.client_as(world.bob, world.acme)
    steps = [search(), write(), approve(), write()]

    def everything(launched: bool) -> list[tuple[str, str]]:
        workflow = world.workflow(
            world.carole, [world.contrats], steps=steps, shared_with=[world.eve]
        )
        if launched:
            eve = eves.client(models)
            for _ in range(2):
                shown = data_of(events_of(eves.launch(eve, workflow)), "approval")
            assert events_of(approve_run(eve, shown))[-2][0] == "final"
            assert sorted(run["status"] for run in eves.runs()) == ["completed", "waiting"]
        path = f"{WORKFLOWS}/{workflow.id}"
        changed = body(world.contrats, steps=steps)
        answers = [
            carole.get(WORKFLOWS),
            carole.get(path),
            carole.get(f"{path}/launch"),
            carole.put(path, json=changed),
            carole.put(f"{path}/sharing", json={"shared_with_organization": True}),
            carole.put(f"{path}/sharing", json={"shared_with_organization": False}),
            carole.post(f"{path}/shares", json={"email": world.bob.email}),
            carole.delete(f"{path}/shares/{world.eve.id}"),
            bob.get(f"{WORKFLOWS}/administration"),
            carole.get(WORKFLOWS),
            carole.get("/api/organization/spending/me"),
            carole.delete(path),
            carole.get(path),
        ]
        codes = [200, 200, 200, 200, 204, 204, 201, 204, 200, 200, 200, 204, 404]
        assert [answer.status_code for answer in answers] == codes
        return [
            (str(a.headers), DRAWN.sub(r'"\1": "-"', a.text).replace(str(workflow.id), "-"))
            for a in answers
        ]

    without, launched = everything(launched=False), everything(launched=True)
    assert launched == without
    assert eves.runs() == []
