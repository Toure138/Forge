"""« Faire valider »: a run that waits for its person, and their answers (spec 018, T014 and T015;
plan « Ce qui est gardé pendant une validation », « Budget pendant l'attente », « Contrat API »).

Eve, a Member of Acme, reads « Contrats ». CONTRACTS waits after « Chercher », LETTER after its
first « Rédiger ».
"""

import asyncio
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import BaseMessage

from app.schemas.workflows import WorkflowRun
from tests.agents.bench import sent
from tests.agents.test_workflow_graph import writer
from tests.api.analyst import CLAUDE, allow, data_of, events_of, leave
from tests.api.spending import COST, USAGE, unavailable_account
from tests.api.test_analyst_logs import words_in
from tests.api.test_analyst_runs import Blocked
from tests.api.test_rag_confidentiality import add_kb_member
from tests.api.test_workflows import WORKFLOWS
from tests.api.workflow import RUNS, Office, careful, dollars, entry, usage
from tests.conftest import read_every_context
from tests.factories import SeededFile, Workflow, World
from tests.fakes.drive import FakeDrive
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import CONTRACTS, LETTER, NEWS

RUN = "workflow.run"
ANSWERS = ["contrat Acme", "Une longue lettre"]
WORDS = {
    "name": "Pangolin",
    "passage": "Cormoran",
    "answer": "Xylophone",
    "text": "Marabout",
}


def paused(office: Office, client: TestClient, workflow: Workflow) -> dict[str, Any]:
    """`workflow`, launched up to its first approval: what the page then shows."""
    events = events_of(office.launch(client, workflow, ANSWERS))
    assert [name for name, _ in events][-2:] == ["approval", "done"]
    shown = data_of(events, "approval")
    WorkflowRun.model_validate(shown)
    return shown


def seen(client: TestClient, run_id: str) -> dict[str, Any]:
    response = client.get(f"{RUNS}/{run_id}")
    assert response.status_code == 200, response.text
    shown: dict[str, Any] = response.json()
    return shown


def tables_with(office: Office) -> dict[str, set[str]]:
    """The tables that hold each of WORDS, whoever writes them."""
    eve = office.person
    found = read_every_context([(eve.id, eve.email, office.world.acme)])
    held: dict[str, set[str]] = {kind: set() for kind in WORDS}
    for table, texts in found.items():
        for kind in words_in("\n".join(texts.values()), WORDS):
            held[kind].add(table)
    return held


@pytest.mark.parametrize("after", ["search", "write"])
def test_nothing_of_a_document_is_kept(kb_world: World, after: str) -> None:
    """AC-11 (FR-18, FR-34): while the run waits, neither the name nor a passage of a document is
    written anywhere but in the document itself: identifiers and sizes after « Chercher », the
    verified text after « Rédiger »."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Cormoran"], name="Pangolin.pdf")

    def reply(messages: list[BaseMessage]) -> str:
        return writer(messages).replace("Voici", "Marabout")

    eve = office.client(FakeModels(default=reply, usage=USAGE))
    workflow = office.workflow(CONTRACTS if after == "search" else LETTER)
    events = events_of(office.launch(eve, workflow, ["Xylophone", "Lettre"]))
    assert data_of(events, "approval")["status"] == "waiting"

    own = {"name": {"documents", "chunks"}, "passage": {"chunks"}, "answer": {"workflow_runs"}}
    assert tables_with(office) == own | {"text": {"workflow_runs"} if after == "write" else set()}


def test_waiting_run_is_shown_with_what_is_set_aside(kb_world: World) -> None:
    """AC-10, AC-12 (FR-16, FR-18, FR-19, FR-33): the list or the text to approve, until when, what
    was spent and what stays set aside; the same when Eve comes back, from the page of the
    workflow. She is warned when the documents may cost more than what is left. After the deadline,
    her return ends the wait: the text is erased, the rest given back, one entry."""
    world, office = kb_world, Office(kb_world)
    small = world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    eve = office.client(careful(), settings={"analyst_max_cost_usd": 0.4})
    listed, written = office.workflow(CONTRACTS), office.workflow(LETTER)

    shown = paused(office, eve, listed)
    deadline = "2026-11-25T12:00:00Z"
    assert shown == {
        "run_id": shown["run_id"],
        "workflow_id": str(listed.id),
        "status": "waiting",
        "ended_reason": None,
        "steps": [{"block": step["block"], "name": step["name"]} for step in CONTRACTS],
        "step_index": 2,
        "model": shown["model"],
        "approval": {
            "kind": "documents",
            "emails": [],
            "events": [],
            "message": "Retirez les contrats inutiles.",
            "deadline": deadline,
            "documents": [{"document_id": str(small.id), "name": "Acme.pdf", "pages": 1}],
            "text": None,
            "citations": [],
            "spent_usd": 0.0,
            "reserved_usd": 0.4,
            "may_stop_early": False,
            "blocks": [],  # spec 027
        },
    }
    assert seen(eve, shown["run_id"]) == shown
    assert office.reservations() == [(400_000, 0), (400_000, None)]
    waits = [{"run_id": shown["run_id"], "step_index": 2, "deadline": deadline}]
    assert eve.get(f"{WORKFLOWS}/{listed.id}").json()["waiting_runs"] == waits

    text = paused(office, eve, written)
    assert (text["step_index"], text["approval"]["kind"]) == (3, "text")
    assert text["approval"]["text"] == "Voici. Trois mois [1]"
    assert [c["document_name"] for c in text["approval"]["citations"]] == ["Acme.pdf"]
    assert (text["approval"]["spent_usd"], text["approval"]["reserved_usd"]) == (
        dollars(COST),
        dollars(400_000 - COST),
    )
    source = eve.get(f"{RUNS}/{text['run_id']}/sources/1")
    assert source.json() == {
        "status": "available",
        "citation": text["approval"]["citations"][0] | {"text": "contrat Acme : préavis"},
        "preview": None,  # none in a workflow (spec 028, FR-16)
    }
    assert eve.get(f"{RUNS}/{text['run_id']}/sources/2").status_code == 404

    world.indexed_document(world.contrats, ["contrat " + "x" * 1_990] * 100, name="Gros.pdf")
    long = paused(office, eve, listed)
    assert {d["name"]: d["pages"] for d in long["approval"]["documents"]} == {
        "Acme.pdf": 1,
        "Gros.pdf": 67,
    }
    assert long["approval"]["may_stop_early"]
    assert office.journal() == []
    assert office.used == 3 * 400_000

    world.clock.advance(hours=24)
    world.renew_sessions()
    eve = office.client(careful())
    assert [w["waiting_runs"] for w in eve.get(WORKFLOWS).json()] == [[], []]
    ended = seen(eve, text["run_id"])
    assert (ended["status"], ended["approval"]) == ("expired", None)
    assert {run["status"] for run in office.runs()} == {"expired"}
    assert all(run["pending"] is None and run["answers"] is None for run in office.runs())
    assert office.used == COST
    kept = [(r["run_id"], r["result"], r["cost_micros"]) for r in office.journal()]
    assert sorted(kept) == sorted(
        [
            (shown["run_id"], "expired", 0),
            (text["run_id"], "expired", COST),
            (long["run_id"], "expired", 0),
        ]
    )
    assert entry(office, written, text["run_id"], "expired", **usage(1)) in office.journal()


def test_doubt_hides_the_text_and_stops_nothing(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-20 (FR-28): the text was written from two documents and cites only one. Eve loses the
    base, or Google does not answer about the other one: the text and its sources are not shown,
    nor is any reason; the run still waits, and she sees it again once the doubt is lifted. A list
    leaves out what she cannot read, without a word."""
    world, office = drive_world, Office(drive_world)
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    world.connect_drive(world.eve)
    file = fake_drive.add_file("Pangolin.pdf", parent=mount.folder_id)
    fake_drive.share(file.id, user=world.eve.email)
    seeded = SeededFile("Pangolin.pdf", blocks=("contrat Acme : préavis Drive",), file=file)
    world.seed_drive_documents(mount, seeded)
    uploaded = world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")

    def reply(messages: list[BaseMessage]) -> str:
        return f"Trois mois [{uploaded.chunks[0].hex[:8]}]"

    eve = office.client(FakeModels(default=reply, usage=USAGE))
    text = paused(office, eve, office.workflow(LETTER))
    listed = paused(office, eve, office.workflow(CONTRACTS))
    assert text["approval"]["text"] == "Trois mois [1]"
    assert len(listed["approval"]["documents"]) == 2

    def hidden() -> None:
        answer = eve.get(f"{RUNS}/{text['run_id']}")
        shown = answer.json()
        assert shown == text | {"approval": text["approval"] | {"text": None, "citations": []}}
        assert "Pangolin" not in answer.text

    world.clock.advance(minutes=6)  # the answers of Google are kept five minutes
    fake_drive.fail("timeout", operation="files.get", file_id=file.id, seconds=4)
    hidden()
    names = [d["name"] for d in seen(eve, listed["run_id"])["approval"]["documents"]]
    assert names == ["Acme.pdf"]
    fake_drive.clear_faults()
    assert seen(eve, text["run_id"]) == text

    leave(world, world.contrats, world.eve)
    hidden()
    removed = {"status": "access_removed", "citation": None, "preview": None}
    assert eve.get(f"{RUNS}/{text['run_id']}/sources/1").json() == removed
    assert seen(eve, listed["run_id"])["approval"]["documents"] == []
    add_kb_member(world, world.contrats, world.eve, "reader")
    assert seen(eve, text["run_id"]) == text
    assert {run["status"] for run in office.runs()} == {"waiting"}
    assert office.journal() == []


def test_wait_that_cannot_be_paid_ends_the_run(kb_world: World) -> None:
    """T014 (FR-19): the budget cannot be split: the run does not wait on a budget that nobody
    holds; it fails, says so, and what was set aside stays counted."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"])
    workflow = office.workflow(LETTER)

    with pytest.MonkeyPatch.context() as patch:
        locks: list[Any] = []

        def reply(messages: list[BaseMessage]) -> str:
            locks.append(unavailable_account(world, patch))
            locks[-1].__enter__()
            return writer(messages)

        eve = office.client(FakeModels(default=reply, usage=USAGE))
        try:
            events = events_of(office.launch(eve, workflow, ANSWERS))
        finally:
            locks[-1].__exit__(None, None, None)
    assert data_of(events, "error")["code"] == "agent_error"
    run = office.run()
    assert (run["status"], run["pending"], run["answers"]) == ("failed", None, None)
    ((reserved, spent),) = office.reservations()
    assert (spent, office.used) == (None, reserved)
    (logged,) = office.journal()
    assert (logged["result"], logged["reason"], logged["cost_micros"]) == (
        "failed",
        "agent_error",
        reserved,
    )


# --- T015: the answers ---


def approve(
    client: TestClient, shown: dict[str, Any], *without: str, **fields: Any
) -> httpx.Response:
    """The person approves what `shown` shows, some documents (by name) removed."""
    body: dict[str, Any] = {"step_index": shown["step_index"]}
    if shown["approval"]["kind"] == "documents":
        documents = shown["approval"]["documents"]
        body["document_ids"] = [d["document_id"] for d in documents if d["name"] not in without]
    return client.post(f"{RUNS}/{shown['run_id']}/approve", json=body | fields)


def refused(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


CLOSED, NOT_IN_LIST = (409, "approval_closed"), (422, "documents_not_in_list")


def test_approval_serves_once_for_what_was_shown(kb_world: World) -> None:
    """AC-10 (FR-16, FR-17, FR-33): the approval is worth what Eve was shown, once: another step, a
    document added, an empty list, or the approval of Alice or Bob change nothing, and the run
    still waits. After it, or after a refusal, the same run cannot be approved again; the refusal
    erases the text and gives the rest back, in one entry."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    stranger = world.indexed_document(world.contrats, ["Cantine"], name="Cantine.pdf")
    models = careful()
    eve = office.client(models)
    listed = office.workflow(CONTRACTS)
    shown = paused(office, eve, listed)
    ids = [d["document_id"] for d in shown["approval"]["documents"]]
    if str(stranger.id) in ids:  # the search by sense gives it as well: another one is unknown
        stranger = world.indexed_document(world.contrats, ["Parking"], name="Parking.pdf")

    for wrong, answer in (
        ({"step_index": 3}, CLOSED),
        ({"document_ids": [*ids, str(stranger.id)]}, NOT_IN_LIST),
        ({"document_ids": None}, NOT_IN_LIST),
    ):
        assert refused(approve(eve, shown, **wrong)) == answer, wrong
    assert approve(eve, shown, document_ids=[]).status_code == 422
    for person in (world.alice, world.bob):
        theirs = approve(world.client_as(person, world.acme), shown)
        assert refused(theirs) == (404, "not_found")
    assert seen(eve, shown["run_id"]) == shown
    assert (models.received, office.journal()) == ([], [])

    events = events_of(approve(eve, shown))
    assert [name for name, _ in events][0 :: len(events) - 1] == ["metadata", "done"]
    assert data_of(events, "metadata")["run_id"] == shown["run_id"]
    final = data_of(events, "final")
    calls = len(ids) + 1
    assert (final["outcome"], final["cost_usd"]) == ("answered", dollars(calls * COST))
    assert refused(approve(eve, shown)) == CLOSED
    for end in ("refuse", "stop"):
        assert refused(eve.post(f"{RUNS}/{shown['run_id']}/{end}")) == CLOSED
    assert office.journal() == [
        entry(office, listed, shown["run_id"], "completed", approvals=1, **usage(calls))
    ]
    maximum = office.run()["max_cost_micros"]
    assert office.reservations() == [(maximum, 0), (maximum, 0), (maximum, calls * COST)]

    written = office.workflow(LETTER)
    text = paused(office, eve, written)
    received = len(models.received)
    assert refused(approve(eve, text, document_ids=ids)) == NOT_IN_LIST
    assert eve.post(f"{RUNS}/{text['run_id']}/refuse").status_code == 204
    assert refused(approve(eve, text)) == CLOSED
    (run,) = [r for r in office.runs() if str(r["id"]) == text["run_id"]]
    assert (run["status"], run["pending"], run["answers"]) == ("refused", None, None)
    assert office.used == (calls + 1) * COST
    assert len(models.received) == received
    assert office.journal()[1:] == [entry(office, written, text["run_id"], "refused", **usage(1))]


def test_removed_document_reaches_no_call(kb_world: World) -> None:
    """AC-10 (FR-16): Eve removes a document from the list: neither its text nor its name is sent
    to the model, and the result does not know it; the others are read in the order shown."""
    world, office = kb_world, Office(kb_world)
    for name in ("Acme", "Globex", "Pangolin"):
        world.indexed_document(world.contrats, [f"contrat Acme {name}"], name=f"{name}.pdf")
    models = careful()
    eve = office.client(models)
    shown = paused(office, eve, office.workflow(CONTRACTS))
    kept = [d["name"] for d in shown["approval"]["documents"] if d["name"] != "Pangolin.pdf"]
    assert len(kept) == 2

    response = approve(eve, shown, "Pangolin.pdf")
    final = data_of(events_of(response), "final")
    assert [document["name"] for document in final["readings"]] == kept
    given = [sent(messages) for messages in models.received]
    assert len(given) == 3
    assert [name in text for name, text in zip(kept, given, strict=False)] == [True, True]
    assert "Pangolin" not in "".join(given) + response.text


def test_waiting_survives_a_restart_then_expires(kb_world: World) -> None:
    """AC-11 (FR-18, FR-19): the server restarted: a new application takes the approval, 23 h 59
    after the wait began, and the time waited is not in that of the work. At 24 h 01, the approval
    is refused, and the run ends: its text is erased, its budget given back, in one entry."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    workflow = office.workflow(LETTER)
    first = office.client(careful())
    in_time, late = paused(office, first, workflow), paused(office, first, workflow)

    world.clock.advance(hours=23, minutes=59)
    world.renew_sessions()
    models = careful()
    eve = office.client(models)
    final = data_of(events_of(approve(eve, in_time)), "final")
    assert (final["outcome"], final["cost_usd"]) == ("answered", dollars(2 * COST))
    assert len(models.received) == 1  # not searched nor written again: taken up
    assert ANSWERS[1] in sent(models.received[0])

    world.clock.advance(minutes=2)
    world.renew_sessions()
    eve = office.client(models)
    assert refused(approve(eve, late)) == (409, "approval_expired")
    (run,) = [r for r in office.runs() if str(r["id"]) == late["run_id"]]
    assert (run["status"], run["pending"], run["answers"]) == ("expired", None, None)
    assert run["finished_at"] == world.now
    assert refused(approve(eve, late)) == CLOSED
    assert len(models.received) == 1
    assert office.used == 3 * COST
    assert office.journal() == [
        entry(office, workflow, in_time["run_id"], "completed", approvals=1, **usage(2)),
        entry(office, workflow, late["run_id"], "expired", **usage(1)),
    ]


async def test_approval_waits_while_another_run_works(kb_world: World) -> None:
    """AC-8 (FR-14): another run is at work: the approval is refused, the run still waits, and can
    be approved once the other is over."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    shown = paused(office, office.client(careful()), office.workflow(LETTER))
    blocked = Blocked(writer)
    app = office.app(FakeModels(default=blocked, usage=USAGE))
    path, body = f"{RUNS}/{shown['run_id']}/approve", {"step_index": shown["step_index"]}
    async with app.router.lifespan_context(app):
        reading = asyncio.create_task(office.page(app, office.workflow(NEWS)).read())
        try:
            await blocked.reached()
            busy = await office.post(app, path, body).read()
            assert (busy.status, "run_in_progress" in busy.text) == (409, True)
            waiting = [run["status"] for run in office.runs()]
            assert sorted(waiting) == ["running", "waiting"]
        finally:
            blocked.release.set()
        await reading
        approved = await office.post(app, path, body).read()
    assert approved.events[-2][0] == "final"


@pytest.mark.parametrize("lost", ["base", "model"])
def test_right_lost_at_the_approval_ends_the_run(kb_world: World, lost: str) -> None:
    """R5, AC-20 (FR-28, FR-30, FR-32): Eve can read no base of the run any more, or its model may
    no longer receive them: the approval is refused, and the run ends too, without a call."""
    world, office, models = kb_world, Office(kb_world), careful()
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    eve, workflow = office.client(models), office.workflow(LETTER)
    shown = paused(office, eve, workflow)
    if lost == "base":
        leave(world, world.contrats, world.eve)
    else:
        allow(world, CLAUDE)
    code = {"base": "access_lost", "model": "model_not_allowed"}[lost]
    assert refused(approve(eve, shown)) == (409, code)
    assert len(models.received) == 1
    assert (office.run()["status"], office.run()["ended_reason"]) == ("failed", code)
    assert office.used == COST
    logged = entry(office, workflow, shown["run_id"], "failed", reason=code, **usage(1))
    assert office.journal() == [logged | {"outcome": "denied"}]


@pytest.mark.parametrize("state", ["waiting", "at work", "stopping"])
async def test_deleted_workflow_gives_the_rest_back(kb_world: World, state: str) -> None:
    """FR-6, FR-19, FR-35 (spec 020, FR-12, FR-21): Eve deletes a workflow while one of its runs
    waits, works, or was just stopped at work. Its budget is given back and its end is logged, once,
    in its own entry: the one of the deletion names no run. A run that waited goes with the
    workflow; the end of the others is written by their stream, then the worker erases them."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    workflow = office.workflow(LETTER)
    path = f"{WORKFLOWS}/{workflow.id}"
    blocked = Blocked(writer)
    models = careful() if state == "waiting" else FakeModels(default=blocked, usage=USAGE)
    app = office.app(models)
    async with app.router.lifespan_context(app):
        page = office.page(app, workflow, ANSWERS)
        reading = asyncio.create_task(page.read())
        try:
            if state == "waiting":
                await page.over.wait()
            else:
                await blocked.reached()
            assert office.run()["status"] == ("waiting" if state == "waiting" else "running")
            run_id = office.run()["id"]
            logged = entry(office, workflow, run_id, "stopped", **usage(1))
            if state != "stopping":  # by nobody, like an expiration
                logged |= {"outcome": "denied", "reason": "access_lost"}
            if state == "stopping":
                assert office.client().post(f"{RUNS}/{run_id}/stop").status_code == 204
            assert office.client().delete(path).status_code == 204
        finally:
            blocked.release.set()
        await reading
    if state != "waiting":
        assert data_of(page.events, "error")["code"] == "run_stopped"
    office.nothing_left_to_end()
    assert office.runs() == []
    assert office.used == COST
    assert [spent for _, spent in office.reservations()][-1] in (0, COST)
    assert office.journal() == [logged]
    (author,) = [e["actor_user_id"] for e in world.audit(world.acme) if e["action"] == RUN]
    assert author == (world.eve.id if state == "stopping" else None)
    (deleted,) = office.journal("workflow.deleted")
    size = {"step_count": 5, "knowledge_base_count": 1, "by_administrator": False}
    assert deleted == {"outcome": "success", "target_id": str(workflow.id)} | size


def test_stop_while_waiting_and_account_out_of_use(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-15, FR-19: the account cannot be used: the approval starts nothing, and the run still
    waits. Stopped while it waits, it is over: its text is erased, its budget given back."""
    world, office, models = kb_world, Office(kb_world), careful()
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    eve, workflow = office.client(models), office.workflow(LETTER)
    shown = paused(office, eve, workflow)
    before = office.run()
    with unavailable_account(world, monkeypatch):
        assert refused(approve(eve, shown)) == (500, "agent_error")
    assert (office.run(), len(models.received), office.journal()) == (before, 1, [])

    assert eve.post(f"{RUNS}/{shown['run_id']}/stop").status_code == 204
    run = office.run()
    assert (run["status"], run["pending"], run["answers"]) == ("stopped", None, None)
    assert refused(approve(eve, shown)) == CLOSED
    assert (office.used, len(models.received)) == (COST, 1)
    assert office.journal() == [entry(office, workflow, shown["run_id"], "stopped", **usage(1))]
