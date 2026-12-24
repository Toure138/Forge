"""The worker ends the runs that waited for more than 24 hours (spec 018, T018; FR-18, FR-19,
FR-34, FR-35; AC-11, AC-12, AC-24), beside its loop, when it starts then every five minutes.

Eve, a Member of Acme, launched a run and does not come back. The worker is the real one
(`tests/ingestion/conftest.py`), on the clock of the world.
"""

import logging
import re
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import date, timedelta
from typing import Any

import psycopg
import pytest

from app.ingestion import workflow_expiry
from app.services import audit
from tests.api.analyst import GEMINI
from tests.api.spending import COST, spend, unavailable_account
from tests.api.test_workflow_approval import approve, paused, refused
from tests.api.test_workflows import WORKFLOWS
from tests.api.workflow import Office, careful, entry, usage
from tests.db.conftest import set_context
from tests.db.test_db_roles import add_run, run_state, used_by, used_on_platform
from tests.factories import Workflow, World
from tests.fakes.reader import FakeReader, blocked, simple_document
from tests.ingestion.conftest import wait_until, worker_in_background
from tests.ingestion.test_worker import Script, records, status_of
from tests.test_workflow_schemas import LETTER

NOVEMBER, DECEMBER = date(2026, 11, 1), date(2026, 12, 1)
ERROR = re.compile(r"^workflow_expiry_error error_class=\w+ stack=[\w.:<>,]+$")


def waiting(office: Office) -> tuple[Workflow, dict[str, Any]]:
    """A run of Eve that waits with a text to approve, after one call to the model."""
    office.world.indexed_document(
        office.world.contrats, ["contrat Acme : préavis"], name="Acme.pdf"
    )
    workflow = office.workflow(LETTER)
    return workflow, paused(office, office.client(careful()), workflow)


def damaged(world: World, ago: timedelta) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """A run of Gina, in Globex, overdue since `ago` before that of Eve, which can never be ended:
    her account does not hold what was set aside for it."""
    org, gina = world.globex, world.gina.id
    deadline = world.now + timedelta(hours=24) - ago
    run = add_run(world.conn, org, gina, model_id=GEMINI, deadline=deadline)
    set_context(world.conn, org=org, user=gina)
    world.conn.execute("UPDATE person_spending SET used_micros = 0 WHERE user_id = %s", (gina,))
    world.conn.commit()
    return org, gina, run


def errors(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The classes of the errors of the task, whose lines hold nothing else."""
    found = [record.getMessage() for record in records(caplog, "workflow_expiry_error")]
    assert all(ERROR.match(line) for line in found), found
    return [line.split(" ")[1].removeprefix("error_class=") for line in found]


def is_over(office: Office) -> bool:
    return bool(office.run()["status"] == "expired")


@pytest.mark.parametrize("month", ["same", "next"])
def test_reserve_is_split_then_given_back(
    kb_world: World, pg_owner: psycopg.Connection, month: str
) -> None:
    """AC-11, AC-12, AC-24 (FR-18, FR-19): what the run spent is settled, the rest waits in the
    month of the launch. Nobody signs in for 25 hours: the worker gives the rest back to THAT
    month, once, erases the text and the answers, and logs a whole entry without an author."""
    world, office = kb_world, Office(kb_world)
    if month == "next":
        world.clock.advance(days=6)  # November 30: the time is over in December
        world.renew_sessions()
    workflow, shown = waiting(office)
    maximum = office.run()["max_cost_micros"]
    assert office.reservations() == [(maximum, COST), (maximum - COST, None)]
    assert world.spending(world.acme, NOVEMBER) == {world.eve.id: maximum}
    spend(world, world.acme, world.eve, 7, month=DECEMBER)
    platform = used_on_platform(pg_owner)

    world.clock.advance(hours=25)
    with worker_in_background(world, reader=FakeReader({})):
        wait_until(lambda: is_over(office))

    run = office.run()
    assert (run["pending"], run["answers"], run["deadline"]) == (None, None, None)
    assert run["finished_at"] == world.now
    assert office.reservations() == [(maximum, COST), (maximum - COST, 0)]
    assert world.spending(world.acme, NOVEMBER) == {world.eve.id: COST}
    assert world.spending(world.acme, DECEMBER) == {world.eve.id: 7}
    assert used_on_platform(pg_owner) == platform | {
        NOVEMBER: platform[NOVEMBER] - (maximum - COST)
    }
    (logged,) = [e for e in world.audit(world.acme) if e["action"] == "workflow.run"]
    assert logged["actor_user_id"] is None
    assert office.journal() == [entry(office, workflow, shown["run_id"], "expired", **usage(1))]


def test_expiry_runs_beside_a_long_reading(kb_world: World) -> None:
    """FR-19: the time of the run is over while the worker reads a long document: it ends within
    the five minutes, and the reading goes on."""
    world, office = kb_world, Office(kb_world)
    waiting(office)
    world.clock.advance(hours=23, minutes=56)
    script, release = Script(world), threading.Event()
    answer = blocked(release, simple_document("Texte fictif."))
    document = script.add(answer)
    with worker_in_background(world, reader=script.reader()):
        assert answer.started.wait(20)
        assert not is_over(office)
        world.clock.advance(minutes=6)
        wait_until(lambda: is_over(office))
        assert status_of(world, document) == ("processing", None)
        release.set()
        wait_until(lambda: status_of(world, document) == ("indexed", None))


@contextmanager
def broken_journal(world: World, patch: pytest.MonkeyPatch) -> Iterator[None]:
    async def fails(*_: Any, **__: Any) -> None:
        raise RuntimeError("Xylophage: contrat Acme")

    real = audit.record_without_id
    patch.setattr(audit, "record_without_id", fails)
    yield
    patch.setattr(audit, "record_without_id", real)


@pytest.mark.parametrize(
    ("trouble", "first_pass"),
    [
        (unavailable_account, ["OperationalError"]),  # of everyone: the pass is over
        (broken_journal, ["IntegrityError", "RuntimeError"]),  # of each run: the next one is tried
    ],
)
def test_one_failure_does_not_stop_the_task(
    kb_world: World,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    trouble: Callable[[World, pytest.MonkeyPatch], AbstractContextManager[None]],
    first_pass: list[str],
) -> None:
    """FR-19, FR-34, FR-35: the accounts cannot be used, or the entries cannot be written: the run
    waits as before, budget included (one transaction for all). The worker goes on, logs its errors
    without any content, and does not insist. The next pass, five minutes later, ends the run of
    Eve, although an older one, damaged, fails again before it."""
    caplog.set_level(logging.INFO)
    world, office = kb_world, Office(kb_world)
    workflow, shown = waiting(office)
    oldest = damaged(world, timedelta(hours=1))
    before, used = office.run(), office.used
    world.clock.advance(hours=25)
    script = Script(world)
    document = script.add(simple_document("Texte fictif."))

    broken = trouble(world, monkeypatch)
    broken.__enter__()
    with worker_in_background(world, reader=script.reader()) as worker:
        try:
            wait_until(lambda: errors(caplog) == first_pass)
            wait_until(lambda: status_of(world, document) == ("indexed", None))
            time.sleep(10 * worker.poll_seconds)  # many turns, none of which tries again
            assert errors(caplog) == first_pass
            assert (office.run(), office.used, office.journal()) == (before, used, [])
        finally:
            broken.__exit__(None, None, None)
        world.clock.advance(minutes=5)
        wait_until(lambda: is_over(office))
    assert errors(caplog) == [*first_pass, "IntegrityError"]
    assert run_state(world.conn, *oldest)[0] == "waiting"
    for secret in ("Xylophage", "Acme.pdf"):
        assert secret not in caplog.text
    assert office.used == COST
    assert office.journal() == [entry(office, workflow, shown["run_id"], "expired", **usage(1))]


def test_failures_of_a_pass_are_bounded(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Three runs can never be ended, and a pass gives up after two: it does not go through all of
    them, and the next pass starts again from the first."""
    monkeypatch.setattr(workflow_expiry, "MAX_FAILURES", 2)
    world = kb_world
    for hours in range(3):
        damaged(world, timedelta(hours=hours))
    world.clock.advance(hours=25)
    with worker_in_background(world, reader=FakeReader({})) as worker:
        wait_until(lambda: len(errors(caplog)) == 2)
        time.sleep(10 * worker.poll_seconds)
        assert len(errors(caplog)) == 2
        world.clock.advance(minutes=5)
        wait_until(lambda: len(errors(caplog)) == 4)


def test_restart_catches_up(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-18, FR-19: the worker was stopped. Eve comes back after two days: her run cannot be ended
    then, since the account does not answer, nor approved for all that. The worker starts: it ends
    at once all that is overdue, in every organization, each entry in its own; a run whose time is
    not over still waits."""
    world, office = kb_world, Office(kb_world)
    workflow, shown = waiting(office)
    theirs, later = (
        (org, person.id, add_run(world.conn, org, person.id, model_id=GEMINI, deadline=deadline))
        for org, person, deadline in (
            (world.globex, world.gina, world.now + timedelta(hours=24)),
            (world.acme, world.carole, world.now + timedelta(days=3)),
        )
    )
    world.clock.advance(days=2)
    world.renew_sessions()
    eve = office.client(careful())
    with unavailable_account(world, monkeypatch):
        assert eve.get(WORKFLOWS).status_code == 200
        assert refused(approve(eve, shown)) == (409, "approval_expired")
    assert office.run()["status"] == "waiting"

    with worker_in_background(world, reader=FakeReader({})):
        wait_until(lambda: is_over(office))
        wait_until(lambda: run_state(world.conn, *theirs)[0] == "expired")
    assert run_state(world.conn, *later)[0] == "waiting"
    assert set(used_by(world.conn, *theirs[:2]).values()) == {0}
    assert office.journal() == [entry(office, workflow, shown["run_id"], "expired", **usage(1))]
    (elsewhere,) = [e for e in world.audit(world.globex) if e["action"] == "workflow.run"]
    assert (elsewhere["details"]["run_id"], elsewhere["details"]["user_id"]) == (
        str(theirs[2]),
        str(world.gina.id),
    )
