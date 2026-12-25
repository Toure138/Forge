"""Sharing a workflow inside its organization (spec 020; plan « Droits », « Contrat API »): who sees
it in their list, reads it and changes it, and what the list tells to whoever received it.

Then how its owner shares it and takes it back (T010), and what a person who received it launches,
with their own rights and budget (T011). What its owner alone sees of a workflow that is not
shared is in `test_workflow_rights.py`.
"""

import logging
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.agents.blocks.limits import Limits
from app.services import workflow_runs
from tests.agents.bench import sent
from tests.api.analyst import GEMINI, data_of, events_of
from tests.api.test_configured_agents import depart, race
from tests.api.test_require_kb import PERMISSION_DENIED, security_events, snapshot
from tests.api.test_workflow_approval import approve as approve_run
from tests.api.test_workflow_launch import NO_BASE, nothing_started, preview, refused
from tests.api.test_workflow_rights import NOT_FOUND, WHOLE, by_size, told
from tests.api.test_workflows import LAUNCH, WORKFLOWS, body
from tests.api.workflow import Office, careful
from tests.conftest import settings_for_tests
from tests.db.conftest import insert, org_row, set_context
from tests.factories import SeededFile, Workflow, World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.drive import FakeDrive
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
            "waiting_runs": [],
            "scope": SCOPE.get(scope, "organization") if owns else None,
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
        limits = Limits.from_settings(settings_for_tests())
        entry = TEST_CATALOG.require(GEMINI)
        return workflow_runs.offer(revision, accepted, [], entry, limits).fingerprint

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
