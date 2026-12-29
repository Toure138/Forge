"""What nobody but its owner sees of a workflow, and what its owner no longer sees of its bases
(spec 018, T005, T024; FR-2, FR-6, FR-26 to FR-30, FR-32; AC-3, AC-18 to AC-21; plan « Droits et
confidentialité »).

The workflow is Eve's, a Member of Acme and a Reader of « Contrats ».
"""

import asyncio
import json
import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import BaseMessage
from psycopg.types.json import Jsonb

from app.agents.workflow import graph as workflow_graph
from app.agents.workflow import prompts
from app.agents.workflow.context import Found
from app.agents.workflow.search import find
from app.core.authz import (
    OrgContext,
    Role,
    WorkflowAction,
    WorkflowContext,
    permissions_for,
)
from app.schemas.workflows import ApprovalRequest, WorkflowInput
from app.services import workflow_runs, workflows
from tests.agents.bench import sent as told_to_model
from tests.agents.test_workflow_graph import writer
from tests.api.analyst import CLAUDE, GEMINI, allow, data_of, events_of, leave
from tests.api.spending import COST, USAGE
from tests.api.test_analyst_rights import quoting
from tests.api.test_require_kb import KB_NOT_FOUND, snapshot
from tests.api.test_workflow_approval import approve as approve_run
from tests.api.test_workflow_approval import refused
from tests.api.test_workflows import LAUNCH, WORKFLOWS, body, entries, names_of
from tests.api.workflow import RUNS, Office, careful
from tests.conftest import create_test_engine, settings_for_tests
from tests.db.conftest import insert, org_row, set_context
from tests.factories import WORKFLOW_STEPS, Person, SeededFile, Workflow, World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.drive import FakeDrive
from tests.fakes.models import FakeModels
from tests.services.test_analyses import Desk, refusal
from tests.services.test_drive_access import principal_of
from tests.test_workflow_schemas import LETTER, approve, read, search, write

# What a person may ask of a run: method, end of the path, body.
RUN_REQUESTS: list[tuple[str, str, Any]] = [
    ("GET", "", None),
    ("GET", "/sources/1", None),
    ("POST", "/stop", None),
    ("POST", "/refuse", None),
    ("POST", "/approve", {"step_index": 3}),
]
NOT_FOUND = {"code": "not_found", "message": "Not found."}


def test_unreadable_bases_and_others_workflows_answer_the_same(kb_world: World) -> None:
    """AC-3 (FR-2, FR-6). Eve plugs « RH », a base of Globex or one that does not exist: one same
    answer, and nothing is plugged. Alice (Owner), Bob (Admin), Carole (Member, Owner of the very
    base) and Gina (Globex) see, change or launch the workflow of Eve, and so does Eve from another
    organization: the answer of a workflow that does not exist, and nothing changes. The same for a
    deletion, except by Alice and Bob, who may (spec 020, FR-15)."""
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
        for method, end, sent in (
            ("GET", "", None),
            ("PUT", "", body(world.contrats)),
            ("PUT", "", body(world.contrats, steps=[])),
            ("DELETE", "", None),
            ("GET", "/launch", None),
            ("GET", "/models", None),
            ("POST", "/runs", LAUNCH),
        ):
            if method == "DELETE" and person in (world.alice, world.bob):
                continue  # `test_workflow_administration.py`
            theirs = client.request(method, path + end, json=sent)
            missing = client.request(method, f"{WORKFLOWS}/{uuid.uuid4()}{end}", json=sent)
            assert (theirs.status_code, theirs.json()) == (404, NOT_FOUND), (person.key, end)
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
    """FR-6, constitution X. Since spec 020 Postgres shows the workflows of the organization to all
    of its members: `workflow_actions` decides who may do what, and every query names the
    organization. Alice, Owner of the organization, finds nothing of Eve's private workflow; nor
    does Eve herself, asking for Globex while Postgres shows her the rows of Acme. Nothing
    changes. RLS is a second barrier, never the only one."""
    world = desk.world
    workflow = world.workflow(world.eve, [world.contrats])
    saved = world.workflow_row(workflow)

    def context(person: Person, organization_id: uuid.UUID) -> OrgContext:
        role = Role.OWNER
        return OrgContext(principal_of(person), organization_id, "?", role, permissions_for(role))

    new = WorkflowInput.model_validate(body(world.contrats))
    logged: dict[str, Any] = {"catalog": TEST_CATALOG, "now": world.now}
    checks = logged | {"settings": settings_for_tests()}
    here = context(world.eve, world.acme)
    forged: frozenset[WorkflowAction] = frozenset({"workflow:manage", "workflow:delete"})
    async with desk.as_person(world.eve) as db:
        assert [item.id for item in await workflows.list_mine(db, here)] == [workflow.id]
        for person, organization_id in (
            (world.alice, world.acme),
            (world.eve, world.globex),
        ):
            ctx = context(person, organization_id)
            db.user_id, db.organization_id = person.id, organization_id
            assert await workflows.list_mine(db, ctx) == []
            held = WorkflowContext(ctx, workflow.id, True, forged)
            attempts = [
                workflows.authorize(db, ctx, workflow.id, "workflow:manage", now=world.now),
                workflows.set_sharing(db, held, with_organization=False, **logged),
                workflows.unshare(db, held, user_id=world.eve.id, **logged),
                workflows.get(db, ctx, workflow.id),
                workflows.change(db, ctx, workflow.id, new, **checks),
                workflows.to_launch(db, ctx, workflow.id, now=world.now),
            ]
            if person is world.eve:  # Alice administers Acme: she may delete it (FR-15)
                attempts.append(workflows.delete_workflow(db, held, **logged))
            for attempt in attempts:
                assert await refusal(attempt) == (404, "not_found")
    assert world.workflow_row(workflow) == saved


def test_a_run_exists_only_for_its_person(kb_world: World) -> None:
    """AC-23 (FR-33): Alice (Owner), Bob (Admin), Gina (Globex), and Eve from another organization,
    see, stop, refuse, approve or open a source of the run that waits for Eve: the answer of a run
    that does not exist, and it still waits."""
    world, office = kb_world, Office(kb_world)
    world.add_member(world.globex, world.eve, "member")
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    eve = office.client(careful())
    events = events_of(office.launch(eve, office.workflow(LETTER), ["contrat", "Lettre"]))
    run_id = data_of(events, "approval")["run_id"]
    before = office.run()

    for person, org in (
        (world.alice, world.acme),
        (world.bob, world.acme),
        (world.gina, world.globex),
        (world.eve, world.globex),
    ):
        client = world.client_as(person, org)
        for method, end, sent in RUN_REQUESTS:
            theirs = client.request(method, f"{RUNS}/{run_id}{end}", json=sent)
            missing = client.request(method, f"{RUNS}/{uuid.uuid4()}{end}", json=sent)
            assert (theirs.status_code, theirs.json()) == (404, NOT_FOUND), (person.key, end)
            assert snapshot(theirs) == snapshot(missing)
    assert office.run() == before
    assert eve.get(f"{RUNS}/{run_id}/sources/1").json()["status"] == "available"


async def test_every_query_of_a_run_names_the_person(desk: Desk) -> None:
    """FR-33, constitution X: as for the workflows, the queries ask for Alice while Postgres would
    show the run of Eve."""

    async def may_go_on(run: workflow_runs.Run) -> bool:
        raise AssertionError("asked for the run of someone else")

    world = desk.world
    workflow = world.workflow(world.eve, [world.contrats])
    text = {"text": "Trois mois", "sources": [str(uuid.uuid4())], "supports": []}
    row = org_row(
        "workflow_runs",
        world.acme,
        world.eve.id,
        workflow_id=workflow.id,
        steps=Jsonb(list(WORKFLOW_STEPS)),
        pending=Jsonb({"material": text}),
    )
    set_context(world.conn, org=world.acme, user=world.eve.id)
    insert(world.conn, "workflow_runs", row)
    world.conn.commit()
    async with desk.as_person(world.eve) as db:
        db.user_id = world.alice.id
        for attempt in (
            workflow_runs.find(db, row["id"]),
            workflow_runs.source(db, row["id"], 1),
            workflow_runs.stop(db, row["id"], catalog=TEST_CATALOG, now=world.now),
            workflow_runs.refuse(db, row["id"], catalog=TEST_CATALOG, now=world.now),
            workflow_runs.approve(
                db,
                row["id"],
                ApprovalRequest(step_index=1),
                may_go_on=may_go_on,
                catalog=TEST_CATALOG,
                now=world.now,
            ),
        ):
            assert await refusal(attempt) == (404, "not_found")
    async with desk.as_person(world.eve) as db:
        assert (await workflow_runs.source(db, row["id"], 1))[0].id == row["id"]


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


# --- T024: what is lost, excluded or confidential, whatever the moment ---

# Every kind of step after the search: a list to approve, notes, a text to approve, a text taken up.
WHOLE = (approve(), read(), write(), approve(name="Relire"), write(name="Reprise"))
SMALL = {"analyst_max_documents": 2, "analyst_max_characters": 1_500}
# Drawn at random, or read on the clock: nothing else may differ between two runs.
# The seal (spec 022) is a MAC over the identifier of the run too: it differs from run to run.
DRAWN = re.compile(r'"(run_id|workflow_id|deadline|fingerprint|seal)": ?"[^"]+"')


def by_size() -> FakeModels:
    """A model that notes and cites everything, and whose cost tells the size of what it is sent."""
    return FakeModels(default=writer, usage=lambda m: (len(told_to_model(m).encode()), 100))


def told(office: Office, eve: TestClient, models: FakeModels, workflow: Workflow) -> dict[str, Any]:
    """All that a run of `workflow`, each approval given at once, tells: to the model, to Eve and
    to the journal; with what it cost, set aside included."""
    office.world.clock.advance(minutes=1)
    received, reserved = len(models.received), len(office.reservations())
    preview = eve.get(f"{WORKFLOWS}/{workflow.id}/launch")
    answers = [office.launch(eve, workflow)]
    run_id = data_of(events_of(answers[0]), "metadata")["run_id"]
    while events_of(answers[-1])[-2][0] == "approval":
        shown = data_of(events_of(answers[-1]), "approval")
        answers.append(eve.get(f"{RUNS}/{run_id}"))
        answers.append(approve_run(eve, shown))
    assert [name for name, _ in events_of(answers[-1])][-2:] == ["final", "done"]
    answers.append(eve.get(f"{RUNS}/{run_id}/sources/1"))
    (row,) = [run for run in office.runs() if str(run["id"]) == run_id]
    logged = office.journal()[-1]
    assert (logged.pop("run_id"), logged.pop("target_id")) == (run_id, str(workflow.id))
    # `worked_seconds` is not there: nobody is shown it, and Google that is silent takes time.
    kept = ("status", "citations", "knowledge_base_ids", "max_cost_micros", "spent_micros")
    return {
        "preview": json.loads(DRAWN.sub(r'"\1": "-"', preview.text)),
        "sent": [[(m.type, m.content) for m in call] for call in models.received[received:]],
        "shown": [DRAWN.sub(r'"\1": "-"', answer.text) for answer in answers],
        "row": {name: row[name] for name in kept},
        "reservations": sorted(office.reservations()[reserved:]),
        "journal": logged,
    }


def test_lost_base_is_counted_never_named(kb_world: World) -> None:
    """AC-18 (FR-26, FR-27): Eve loses « Offres », whose document answers best. The launch says
    « 1 of 2 bases »; for all the rest (what the model is sent, both approvals, the steps, the
    result, the cost, what is set aside, the journal), the run is, byte for byte, the one of a
    workflow that never had this base. Without any base left, nothing starts."""
    world, office, models = kb_world, Office(kb_world), by_size()
    offers = world.kb("Offres", world.acme, members={world.carole: "owner", world.eve: "reader"})
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    world.indexed_document(offers, ["contrat WOMBAT"], name="Offre-Wombat.pdf")
    steps = [search(), *WHOLE]
    both, alone = office.workflow(steps, world.contrats, offers), office.workflow(steps)
    eve = office.client(models)
    whole = told(office, eve, models, both)
    assert "WOMBAT" in repr(whole["sent"]) and "Offre-Wombat.pdf" in repr(whole["shown"])

    agreed = office.agreed(eve, both)
    leave(world, offers, world.eve)
    path = f"{WORKFLOWS}/{both.id}/runs"
    # What she agreed to had both bases: it is refused, without a word about them.
    changed = eve.post(path, json=agreed)
    assert refused(changed) == (409, "launch_changed")
    left, never = told(office, eve, models, both), told(office, eve, models, alone)
    totals = [run["preview"].pop("total_knowledge_bases") for run in (left, never)]
    assert (totals, len(left["preview"]["knowledge_bases"])) == ([2, 1], 1)
    assert left == never
    for secret in ("wombat", "offre", str(offers.id)):
        assert secret not in (repr(left) + changed.text).casefold()

    agreed, calls, runs = office.agreed(eve, both), len(models.received), len(office.runs())
    set_aside = office.reservations()
    leave(world, world.contrats, world.eve)
    nothing = eve.post(path, json=agreed)
    assert refused(nothing) == (409, "no_readable_knowledge_base")
    assert "Contrats" not in nothing.text and "Offres" not in nothing.text
    assert (len(models.received), len(office.runs())) == (calls, runs)
    assert office.reservations() == set_aside
    refusal = office.journal()[-1]
    assert (refusal["result"], refusal["reason"]) == ("not_launched", "no_readable_knowledge_base")


@pytest.mark.parametrize("trouble", ["refused", "silent"])
@pytest.mark.parametrize("mode", ["topic", "recent"])
def test_excluded_drive_document_changes_nothing(
    drive_world: World, fake_drive: FakeDrive, mode: str, trouble: str
) -> None:
    """AC-19 (FR-29): a Drive document that Alice may open comes first, by topic and by date. Eve
    may not open it, or Google does not answer about it: the lists, the numbers, the cost, what is
    set aside, the messages, the result, the journal and all that the model is sent are, byte for
    byte, what they were before it existed. Once she may open it, they do tell it."""
    world, office, models = drive_world, Office(drive_world), by_size()
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    world.connect_drive(world.eve)

    def in_drive(name: str, text: str, *, shared: bool) -> str:
        file = fake_drive.add_file(name, parent=mount.folder_id)
        fake_drive.share(file.id, user=world.alice.email)
        if shared:
            fake_drive.share(file.id, user=world.eve.email)
        world.seed_drive_documents(mount, SeededFile(name, blocks=(text,), file=file))
        return file.id

    # The two documents allowed, of which one is too long: one document more would show everywhere.
    pages = [f"contrat {n} " + "x" * 700 for n in range(4)]
    world.indexed_document(world.contrats, pages, name="Bail.pdf")
    in_drive("Cadre.pdf", "contrat cadre", shared=True)
    recently: dict[str, Any] = {"mode": "recent", "text": "", "recent_days": 30}
    workflow = office.workflow([search(**(recently if mode == "recent" else {})), *WHOLE])
    eve = office.client(models, settings=SMALL)

    without = told(office, eve, models, workflow)
    assert "Cadre.pdf" in repr(without) and "Bail.pdf" in repr(without)
    assert without["journal"]["limits"] == "volume"

    world.clock.advance(minutes=1)  # the last one added
    hidden = in_drive("Avenant-Wombat.pdf", "contrat", shared=trouble == "silent")
    if trouble == "silent":
        fake_drive.fail("timeout", operation="files.get", file_id=hidden, seconds=4)
    fake_drive.clear_requests()
    assert told(office, eve, models, workflow) == without
    assert fake_drive.requests_for(hidden) != []  # Google was asked

    fake_drive.clear_faults()
    fake_drive.share(hidden, user=world.eve.email)
    world.clock.advance(minutes=6)  # its answers are kept five minutes
    known = told(office, eve, models, workflow)
    assert all("Avenant-Wombat.pdf" in repr(known[part]) for part in ("sent", "shown"))


MOMENTS = ("before reading", "between two documents", "at the approval", "before the last writing")
NEW_ORDER = "Consigne ZANZIBAR"


@pytest.mark.parametrize(
    ("what", "when"),
    [
        *((what, when) for what in ("base lost", "base unplugged") for when in MOMENTS),
        # While the run waits: `test_deleted_workflow_gives_the_rest_back`.
        *(("workflow deleted", when) for when in MOMENTS if when != "at the approval"),
        # While it reads: `test_saved_change_waits_for_the_next_launch`.
        *(("instructions changed", when) for when in MOMENTS[2:]),
    ],
)
def test_lost_right_acts_at_each_moment(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, what: str, when: str
) -> None:
    """AC-20 (FR-26, FR-28, FR-32): of three documents read in turn, the first and the last are in
    « Projets ». From the moment Eve loses this base, or unplugs it, nothing of it is sent any more,
    neither its texts nor its notes, and nothing of it is shown; a text that relies on it is neither
    taken up nor shown. The workflow deleted: no other call. Its instructions changed: the run keeps
    the old ones. In every case, only the calls made are paid."""
    world, office = kb_world, Office(kb_world)
    other = world.kb("Projets", world.acme, members={world.carole: "owner", world.eve: "reader"})
    for base, name, text in (  # the last one added is read first
        (other, "C-Perdu.pdf", "Préavis WOMBAT deux"),
        (world.contrats, "B-Garde.pdf", "Préavis KIWI"),
        (other, "A-Perdu.pdf", "Préavis WOMBAT un"),
    ):
        world.indexed_document(base, [text], name=name)
        world.clock.advance(minutes=1)
    recently = search(mode="recent", text="", recent_days=30)
    waits = [approve()] if when == "at the approval" else []
    steps = [recently, *waits, read(), write(), write(name="Reprise")]
    workflow = office.workflow(steps, world.contrats, other)
    path = f"{WORKFLOWS}/{workflow.id}"
    acted: list[int] = []  # how many calls were made by then

    def act() -> None:
        if what == "base lost":
            leave(world, other, world.eve)
        elif what == "base unplugged":
            left = body(world.contrats, steps=steps)
            assert office.client().put(path, json=left).status_code == 200
        elif what == "workflow deleted":
            assert office.client().delete(path).status_code == 204
        else:
            changed = [*steps[:-2], write(instructions=NEW_ORDER), write(instructions=NEW_ORDER)]
            sent_now = body(world.contrats, other, steps=changed)
            assert office.client().put(path, json=sent_now).status_code == 200
        acted.append(len(models.received))

    def reply(messages: list[BaseMessage]) -> str:
        if messages[0].content == prompts.READ_PROMPT:
            if when == "between two documents" and "B-Garde.pdf" in told_to_model(messages):
                act()
            return quoting(messages)
        first = not str(messages[1].content).startswith("<previous_text>")
        if when == "before the last writing" and first:
            act()
        return writer(messages)

    async def found_then_acted(*args: Any, **options: Any) -> Found:
        found = await find(*args, **options)
        await asyncio.to_thread(act)
        return found

    if when == "before reading":
        monkeypatch.setattr(workflow_graph, "find", found_then_acted)
    models = FakeModels(default=reply, usage=USAGE)
    eve = office.client(models)
    response = office.launch(eve, workflow)
    if when == "at the approval":
        shown = data_of(events_of(response), "approval")
        assert len(shown["approval"]["documents"]) == 3
        act()
        if what != "instructions changed":
            again = eve.get(f"{RUNS}/{shown['run_id']}").json()["approval"]["documents"]
            assert [document["name"] for document in again] == ["B-Garde.pdf"]
        response = approve_run(eve, shown)  # with the three documents she was shown
    name, last = events_of(response)[-2]
    (before,) = acted
    after = [told_to_model(messages) for messages in models.received[before:]]
    (logged,) = office.journal()
    assert office.used == logged["cost_micros"] == len(models.received) * COST
    assert None not in [spent for _, spent in office.reservations()]

    if what == "workflow deleted":
        office.nothing_left_to_end()
        assert (name, last["code"], after, office.runs()) == ("error", "run_stopped", [], [])
        assert (logged["result"], logged["reason"]) == ("stopped", "access_lost")
        return
    if what == "instructions changed":
        assert len(after) == {"at the approval": 5, "before the last writing": 1}[when]
        assert all("ZANZIBAR" not in text for text in after)
        assert all("Un tableau." in text for text in after[-2:])
        assert (name, len(last["readings"]), last["incomplete"]) == ("final", 3, False)
        return
    for text in (*after, repr(last)):
        assert "WOMBAT" not in text and "Perdu" not in text
    if when == "before the last writing":
        assert (name, last["code"], after) == ("error", "access_lost", [])
        assert "Trois mois" not in repr(last)
        assert (logged["result"], logged["reason"]) == ("failed", "access_lost")
        return
    assert len(after) == (2 if when == "between two documents" else 3)
    assert "KIWI" in after[0]
    assert (name, last["outcome"], last["incomplete"]) == ("final", "answered", True)
    assert [reading["name"] for reading in last["readings"]] == ["B-Garde.pdf"]
    assert [citation["document_name"] for citation in last["citations"]] == ["B-Garde.pdf"]


@pytest.mark.parametrize("when", ["launch", "while reading", "while writing", "at the approval"])
def test_confidential_base_blocks_every_step(kb_world: World, when: str) -> None:
    """AC-21 (FR-30): « Contrats » becomes confidential, and the model of the run may not receive
    such a base: nothing starts, or no other call is made, not even for « Rédiger », which is only
    sent a text already written. The other model, which is permitted, never takes over."""
    world, office = kb_world, Office(kb_world)
    allow(world, GEMINI, CLAUDE, confidential=[CLAUDE])
    for n in range(2):
        world.indexed_document(world.contrats, [f"contrat {n}"], name=f"{n}.pdf")

    def turn() -> None:
        statement = "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s"
        world.execute(world.acme, statement, world.contrats.id)

    def reply(messages: list[BaseMessage]) -> str:
        if when in ("while reading", "while writing"):
            turn()
        return writer(messages)

    between = {"while reading": [read()], "at the approval": [write(), approve()]}
    steps = [search(), *between.get(when, [write()]), write(name="Reprise")]
    workflow = office.workflow(steps)
    models = FakeModels(default=reply, usage=USAGE)
    eve = office.client(models)
    if when == "launch":
        agreed = office.agreed(eve, workflow)
        turn()
        refusal = eve.post(f"{WORKFLOWS}/{workflow.id}/runs", json=agreed)
        assert refused(refusal) == (403, "model_not_confidential")
        assert (models.built, office.runs(), office.reservations()) == ([], [], [])
        (logged,) = office.journal()
        assert (logged["result"], logged["reason"]) == ("not_launched", "model_not_confidential")
        return

    name, last = events_of(office.launch(eve, workflow))[-2]
    if when == "at the approval":
        assert name == "approval"
        turn()
        assert refused(approve_run(eve, last)) == (409, "model_not_allowed")
    else:
        assert (name, last["code"]) == ("error", "model_not_allowed")
        assert "Trois mois" not in repr(last)
    assert (models.calls, models.built) == ([GEMINI], [GEMINI])
    run = office.run()
    assert (run["status"], run["ended_reason"], run["pending"]) == (
        "failed",
        "model_not_allowed",
        None,
    )
    assert office.used == COST
    (logged,) = office.journal()
    assert (logged["outcome"], logged["reason"]) == ("denied", "model_not_allowed")
