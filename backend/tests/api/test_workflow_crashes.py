"""The runs that the server left without an end, and the approvals it could not show (spec 020,
FR-21, FR-22; AC-20, AC-21; plan « Terminer ce que la 018 a laissé »).

Eve, a Member of Acme, reads « Contrats ». A crash is simulated by a stream that writes no end: its
row stays as the last call to the model left it. The time is that of the injected clock.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.messages import BaseMessage
from sqlalchemy.pool import NullPool

from app.api import workflow_streams
from app.ingestion.workflow_expiry import expire_one
from app.schemas.workflows import WorkflowRun
from app.services.document_access import DocumentAccess
from app.services.person_runs import LEASE
from tests.agents.test_workflow_graph import writer
from tests.api.analyst import data_of, events_of
from tests.api.spending import COST, USAGE
from tests.api.test_analyst_runs import Blocked
from tests.api.test_workflow_departures import depart
from tests.api.workflow import RUNS, WORKFLOWS, Office, careful, entry
from tests.conftest import create_test_worker_engine
from tests.factories import Workflow, World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeModels
from tests.fakes.reader import FakeReader
from tests.ingestion.conftest import wait_until, worker_in_background
from tests.test_workflow_schemas import CONTRACTS, LETTER, search, write

UNKNOWN = dict.fromkeys(("model_calls", "input_tokens", "output_tokens"))
AN_HOUR = timedelta(hours=1)


class Crash:
    """A run of Eve that the server left at work after its first call, or just stopped by her."""

    def __init__(self, world: World, patch: pytest.MonkeyPatch, state: str) -> None:
        self.world, self.office, self.state = world, Office(world), state
        world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
        self.workflow: Workflow = self.office.workflow([search(), write()])

        def reply(_: list[BaseMessage]) -> str:
            if state == "stopped":
                path = f"{RUNS}/{self.office.run()['id']}/stop"
                assert self.office.client().post(path).status_code == 204
            raise RuntimeError("the server goes away")

        async def lost(_: Any) -> str:
            return "agent_error"

        with patch.context() as cut:
            cut.setattr(workflow_streams._Stream, "_end", lost)
            models = FakeModels(default=reply, usage=USAGE)
            launched = self.office.launch(self.office.client(models), self.workflow)
        self.run_id: str = data_of(events_of(launched), "metadata")["run_id"]
        self.row = self.office.run()
        self.reserved: int = self.row["max_cost_micros"]
        # What is known of its use, and all that was set aside.
        result = "interrupted" if state == "at work" else "stopped"
        costs = {**UNKNOWN, "cost_micros": self.reserved}
        self.logged = entry(self.office, self.workflow, self.run_id, result, **costs)
        assert self.row["status"] == ("running" if state == "at work" else "stopped")
        assert (self.row["finished_at"], self.office.journal()) == (None, [])
        assert self.row["lease_expires_at"] == world.now + LEASE

    def entries(self) -> list[dict[str, Any]]:
        return self.office.journal()

    def authors(self) -> list[Any]:
        events = self.world.audit(self.world.acme)
        return [e["actor_user_id"] for e in events if e["action"] == "workflow.run"]


def by_the_worker(crash: Crash) -> dict[str, Any]:
    """Nobody comes back: the worker, whose passes are five minutes apart."""
    world = crash.world
    begun = world.now
    world.clock.advance(minutes=6)  # the lease is over, not the margin
    with worker_in_background(world, reader=FakeReader({})):
        while not crash.entries():
            assert world.now - begun <= AN_HOUR
            before = world.now
            world.clock.advance(minutes=5)
            if world.now - begun >= LEASE + timedelta(minutes=10):
                wait_until(lambda: crash.entries() != [])
            assert world.now > before
    assert crash.authors() == [None]
    return {}


def by_her_list(crash: Crash) -> dict[str, Any]:
    """She opens her list: too early, nothing changes; once the lease is over, it ends there."""
    world, eve = crash.world, crash.office.client()
    before = crash.office.run()
    world.clock.advance(minutes=5, seconds=59)
    assert eve.get(WORKFLOWS).status_code == 200
    assert (crash.office.run(), crash.entries()) == (before, [])
    world.clock.advance(seconds=1)
    assert eve.get(WORKFLOWS).status_code == 200
    assert crash.authors() == [world.eve.id]
    world.clock.advance(minutes=20)
    crash.office.nothing_left_to_end()
    return {}


def by_a_deletion(crash: Crash) -> dict[str, Any]:
    """She deletes the workflow at once: the run is over for her, and shown nowhere. Its row stays,
    without its answers, until the worker writes its end."""
    office, eve = crash.office, crash.office.client()
    path = f"{WORKFLOWS}/{crash.workflow.id}"
    assert eve.delete(path).status_code == 204
    left = office.run()
    assert (left["workflow_id"], left["deleted_workflow_id"]) == (None, crash.workflow.id)
    assert (left["status"], left["answers"], left["finished_at"]) == ("stopped", None, None)
    assert left["lease_expires_at"] == crash.row["lease_expires_at"]
    run = f"{RUNS}/{crash.run_id}"
    shown = [eve.get(run), eve.get(f"{run}/sources/1"), eve.post(f"{run}/stop")]
    assert [response.status_code for response in shown] == [404] * 3
    assert (eve.get(WORKFLOWS).json(), crash.entries()) == ([], [])
    by_the_worker(crash)
    office.nothing_left_to_end()
    assert office.runs() == []
    # A run that she had stopped herself was not ended by the deletion.
    ended_by_it = {"outcome": "denied", "result": "stopped", "reason": "access_lost"}
    return ended_by_it if crash.state == "at work" else {}


def by_a_departure(crash: Crash) -> dict[str, Any]:
    """She is removed from the organization at once: nobody comes back to her runs."""
    office = crash.office
    assert depart(crash.world, "remove").status_code == 204
    left = office.run()
    assert (left["status"], left["answers"], left["finished_at"]) == ("stopped", None, None)
    assert left["lease_expires_at"] == crash.row["lease_expires_at"]
    assert crash.entries() == []
    by_the_worker(crash)
    ended_by_it = {"result": "stopped", "outcome": "error", "reason": "member_left"}
    return ended_by_it if crash.state == "at work" else {}


# What the person does next: what the entry of the end then says besides.
SEQUELS: dict[str, Callable[[Crash], dict[str, Any]]] = {
    "does not come back": by_the_worker,
    "opens the list": by_her_list,
    "deletes the workflow": by_a_deletion,
    "leaves the organization": by_a_departure,
}


@pytest.mark.parametrize("state", ["at work", "stopped"])
@pytest.mark.parametrize("sequel", SEQUELS)
def test_cut_run_ends_once(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, sequel: str, state: str
) -> None:
    """AC-20 (FR-21): the server stopped during a step. Whatever the person does next, the run ends
    within the hour that follows: its answers are gone, its end is logged once with what is known
    of its use, and what it had set aside stays counted."""
    crash = Crash(kb_world, monkeypatch, state)
    logged = crash.logged | SEQUELS[sequel](crash)
    office = crash.office
    for run in office.runs():  # none any more if the workflow was deleted
        assert (run["status"], run["finished_at"] is None) == (logged["result"], False)
        assert (run["answers"], run["pending"], run["lease_expires_at"]) == (None, None, None)
    assert crash.entries() == [logged]
    assert office.reservations() == [(crash.reserved, None)]
    assert office.used == crash.reserved


def test_live_run_is_never_touched(kb_world: World) -> None:
    """AC-20 (FR-21): a step that lasts longer than the lease and the margin together, call after
    call, while the worker makes its passes and Eve opens her list: nothing changes for it. Then a
    call so slow that the lease is over: the worker leaves it the margin."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    writings = [write(name=f"Texte {n}") for n in range(1, 5)]
    workflow = office.workflow([search(), *writings])
    begun, seen = world.now, []

    def slow(messages: list[BaseMessage]) -> Any:
        last = len(seen) == 3
        world.clock.advance(minutes=15 if last else 5, seconds=59)
        office.nothing_left_to_end()
        if not last:
            assert office.client().get(WORKFLOWS).status_code == 200
        seen.append((office.run()["status"], office.journal()))
        return writer(messages)

    launched = office.launch(office.client(FakeModels(default=slow, usage=USAGE)), workflow)
    assert data_of(events_of(launched), "final")["incomplete"] is False
    assert world.now - begun > 2 * (LEASE + timedelta(minutes=10))
    assert seen == [("running", [])] * 4
    assert [logged["result"] for logged in office.journal()] == ["completed"]
    assert office.used == 4 * COST


@pytest.mark.parametrize("workflow", ["kept", "deleted"])
async def test_stream_that_wakes_too_late_adds_no_entry(kb_world: World, workflow: str) -> None:
    """FR-21: a server so slow that the worker took its run for a dead one. Its end is logged, and
    its row even erased if the workflow was deleted: the stream makes no other call, writes nothing
    more, and gives back what it did not use."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    launched = office.workflow([search(), write(), write(name="Reprise")])
    blocked = Blocked(lambda _: "Trois mois.")
    models = FakeModels(default=blocked, usage=USAGE)
    app = office.app(models)
    worker = create_test_worker_engine(poolclass=NullPool)
    async with app.router.lifespan_context(app):
        page = office.page(app, launched)
        reading = asyncio.create_task(page.read())
        try:
            await blocked.reached()
            if workflow == "deleted":
                path = f"{WORKFLOWS}/{launched.id}"
                assert office.client().delete(path).status_code == 204
            world.clock.advance(minutes=16)
            assert await expire_one(worker, catalog=TEST_CATALOG, now=world.now) == world.acme
            assert await expire_one(worker, catalog=TEST_CATALOG, now=world.now) is None
        finally:
            await worker.dispose()
            blocked.release.set()
        await reading
    assert data_of(page.events, "error")["code"] == "run_stopped"
    assert len(models.received) == 1
    results = {"kept": ["interrupted"], "deleted": []}[workflow]
    assert [run["status"] for run in office.runs()] == results
    (logged,) = office.journal()
    assert logged["result"] == {"kept": "interrupted", "deleted": "stopped"}[workflow]
    assert [spent for _, spent in office.reservations()] == [COST]
    assert office.used == COST


@pytest.mark.parametrize("material", ["documents", "text"])
def test_unreadable_approval_is_still_an_approval(
    kb_world: World,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    material: str,
) -> None:
    """AC-21 (FR-22): the wait of a run is written, then what it holds cannot be read. The page is
    told of an approval all the same, without a list nor a text, never of a failure that would make
    Eve pay again. The next reading shows everything. The technical log says that it failed, with
    nothing of the error."""
    caplog.set_level(logging.DEBUG)
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")
    workflow = office.workflow(CONTRACTS if material == "documents" else LETTER)
    name = "list_documents" if material == "documents" else "passages"
    read = getattr(DocumentAccess, name)

    async def broken(self: DocumentAccess, *args: Any) -> Any:
        if office.run()["status"] == "waiting":
            raise RuntimeError("connection lost near Ornithorynque")
        return await read(self, *args)

    eve = office.client(careful())
    with monkeypatch.context() as patch:
        patch.setattr(DocumentAccess, name, broken)
        events = events_of(office.launch(eve, workflow, ["contrat Acme", "Une lettre"]))
    assert [event for event, _ in events][-2:] == ["approval", "done"]
    shown = data_of(events, "approval")
    WorkflowRun.model_validate(shown)
    approval = shown["approval"]
    assert (shown["status"], approval["kind"]) == ("waiting", material)
    assert (approval["documents"], approval["text"], approval["citations"]) == ([], None, [])
    assert (office.run()["status"], office.journal()) == ("waiting", [])

    again = eve.get(f"{RUNS}/{shown['run_id']}").json()
    held = again["approval"]
    assert len(held["documents"]) == 1 if material == "documents" else held["text"]
    hidden = {key: held[key] for key in ("documents", "text", "citations", "may_stop_early")}
    assert again == shown | {"approval": approval | hidden}

    (failure,) = [r for r in caplog.records if r.getMessage().startswith("approval_not_shown")]
    assert "exception=RuntimeError" in failure.getMessage()
    assert "Ornithorynque" not in caplog.text
