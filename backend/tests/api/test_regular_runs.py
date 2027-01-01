"""What starts the regular tasks when their date comes (spec 063, T005; AC-3 to AC-6, AC-8;
ADR-0048), without any page."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Any

import anyio
import pytest
from fastapi import FastAPI

from app.api.regular_runs import RegularRuns
from tests.api.analyst import CLAUDE, GEMINI, Page, allow, data_of, leave, rows
from tests.api.missions import SETTINGS, MissionWorker
from tests.api.test_analyst_runs import Blocked
from tests.api.test_mission_away import until
from tests.api.test_regular_tasks import ASKED, MONDAY, each_monday, regular_entries
from tests.conftest import create_test_app
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes.models import FakeModels

RUN = ["read", "write", "opinion"]


@pytest.fixture
def desk(kb_world: World) -> World:
    allow(kb_world, GEMINI)
    kb_world.indexed_document(kb_world.contrats, ["Préavis de trois mois"], name="Bail.pdf")
    return kb_world


class Forge:
    """A server, whose regular tasks are started by the test, and the pages of Carole."""

    def __init__(self, world: World, **settings: Any) -> None:
        self.world, self.worker = world, MissionWorker(prepare=each_monday)
        self.app: FastAPI = create_test_app(
            world.clock,
            world.fake_google,
            models=FakeModels(default=self.worker, usage=(1_000, 100)),
            embedder=world.embedder,
            **SETTINGS,
            **settings,
        )

    @asynccontextmanager
    async def on(self) -> AsyncIterator["Forge"]:
        async with self.app.router.lifespan_context(self.app):
            yield self

    async def page(self, path: str, body: Any = None, method: str = "GET") -> Page:
        return await Page(self.app, self.world, path, body, method=method).read()

    async def ask(self, **schedule: Any) -> None:
        """Carole asks for a plan and approves it, to be done again."""
        bases = {"knowledge_base_ids": [str(self.world.contrats.id)]}
        asked = await self.page("/api/agents/mission/stream", {"message": ASKED} | bases, "POST")
        mission = data_of(asked.events, "mission")
        body = {"offer": mission["offer"]["fingerprint"], "regular": MONDAY | schedule}
        done = await self.page(f"/api/missions/{mission['mission_id']}/approve", body, "POST")
        data_of(done.events, "final")
        self.worker.stages.clear()

    def task(self) -> dict[str, Any]:
        (row,) = rows(self.world, "regular_tasks")
        return row

    async def wait_for_its_date(self, **more: float) -> None:
        left = self.task()["next_at"] - self.world.clock.now()
        self.world.clock.advance(seconds=left.total_seconds())
        self.world.clock.advance(**more)
        await asyncio.to_thread(self.world.renew_sessions)  # Carole signs in again

    async def turn(self) -> int:
        """One turn of the loop, and the end of what it started; how many tasks it looked at."""
        runs: RegularRuns = self.app.state.regular_runs
        count = 0
        while await runs.run_one():
            count += 1
        await until(self.is_idle)
        return count

    async def is_idle(self) -> bool:
        return not self.app.state.runs_at_work._runs

    def missions(self) -> list[dict[str, Any]]:
        return sorted(rows(self.world, "missions"), key=lambda row: row["created_at"])


async def test_its_date_comes_without_any_page(desk: World) -> None:
    """AC-3, FR-4, FR-10: the plan that was approved, in the same conversation, told like any
    Mission that ended without its person; then the next date. No plan is made again."""
    forge = Forge(desk)
    async with forge.on():
        await forge.ask()
        assert await forge.turn() == 0  # not before
        await forge.wait_for_its_date()
        due = forge.task()["next_at"]
        assert await forge.turn() == 1
        first, second = forge.missions()
        assert forge.worker.stages == RUN
        assert second["plan"] == first["plan"]
        assert second["conversation_id"] == first["conversation_id"]
        assert (second["status"], second["unseen"]) == ("completed", True)
        task = forge.task()
        assert (second["regular_task_id"], task["last_at"]) == (task["id"], due)
        assert task["next_at"] == due + timedelta(days=7)
        mine = json.loads((await forge.page("/api/missions/mine")).text)
        assert [one["mission_id"] for one in mine["unseen"]] == [str(second["id"])]
        asked = [row for row in rows(desk, "conversation_messages") if row["role"] == "user"]
        assert [row["content"] for row in asked] == [ASKED, ASKED]
        assert await forge.turn() == 0
    decided = [
        entry["details"]["decision"]
        for entry in rows(desk, "audit_events", desk.alice)
        if entry["action"] == "agent.plan_decided"
    ]
    assert decided == ["approved", "approved"]


async def test_the_loop_runs_by_itself_and_stops_with_the_server(desk: World) -> None:
    forge = Forge(desk)
    async with forge.on():
        await forge.ask()
        await forge.wait_for_its_date()
    again = Forge(desk, regular_tasks_every_seconds=1)
    async with again.on():

        async def both_are_over() -> bool:
            return [row["status"] for row in again.missions()] == ["completed"] * 2

        await until(both_are_over)
        loop = again.app.state.regular_runs._task
    assert loop.done()


async def test_a_failure_says_nothing_of_the_request(
    desk: World, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Constitution XI: nor anything that the run reads; the loop goes on."""
    forge = Forge(desk, regular_tasks_every_seconds=1)
    failures: list[int] = []

    async def broken(_: RegularRuns) -> bool:
        failures.append(1)
        raise RuntimeError(ASKED)

    monkeypatch.setattr(RegularRuns, "run_one", broken)
    with caplog.at_level(logging.DEBUG):
        async with forge.on():

            async def twice() -> bool:
                return len(failures) >= 2

            await until(twice)
    assert "regular_tasks_error exception=RuntimeError" in caplog.text
    assert "préavis" not in caplog.text


async def test_dates_missed_are_made_up_for_once(desk: World) -> None:
    """AC-4, FR-9: three weeks without any server give one result."""
    forge = Forge(desk)
    async with forge.on():
        await forge.ask()
        await forge.wait_for_its_date(days=21, hours=3)
        assert await forge.turn() == 1
        assert await forge.turn() == 0
        assert len(forge.missions()) == 2
        assert forge.task()["next_at"] - desk.clock.now() < timedelta(days=7)


async def test_two_servers_start_it_once(desk: World) -> None:
    """AC-4."""
    one, two = Forge(desk), Forge(desk)
    async with one.on(), two.on():
        await one.ask()
        await one.wait_for_its_date()
        counts: list[int] = []

        async def turn(forge: Forge) -> None:
            counts.append(await forge.turn())

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(turn, one)
            tasks.start_soon(turn, two)
        assert sorted(counts) == [0, 1]
        assert len(one.missions()) == 2


def another_model(world: World) -> None:
    allow(world, CLAUDE)


def a_lost_base(world: World) -> None:
    leave(world, world.contrats, world.carole)


def another_level(world: World) -> None:
    allow(world, GEMINI, confidential=[GEMINI])
    world.execute(
        world.acme,
        "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s",
        world.contrats.id,
    )


def a_guest(world: World) -> None:
    world.execute(
        world.acme,
        "UPDATE memberships SET role = 'guest' WHERE organization_id = %s AND user_id = %s",
        world.acme,
        world.carole.id,
    )


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (a_lost_base, "bases"),
        (another_model, "model"),
        (another_level, "changed"),
        (a_guest, "rights"),
    ],
)
async def test_what_is_not_what_was_agreed_pauses_it(
    desk: World, change: Callable[[World], None], reason: str
) -> None:
    """AC-5, FR-6: before anything is read, asked of a model, or paid."""
    forge = Forge(desk)
    async with forge.on():
        await forge.ask()
        paid = spent(desk)
        change(desk)
        await forge.wait_for_its_date()
        assert await forge.turn() == 1
        task = forge.task()
        assert (task["status"], task["reason"]) == ("paused", reason)
        assert forge.worker.stages == [] and spent(desk) == paid
        assert len(forge.missions()) == 1
        assert await forge.turn() == 0
    details = {"regular_task_id": str(task["id"]), "reason": reason}
    assert regular_entries(desk)[-1] == ("agent.regular_paused", details)


def spent(world: World) -> int:
    return sum(row["used_micros"] for row in rows(world, "person_spending"))


async def test_a_dearer_plan_pauses_it(desk: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-5: more than the maximum that was agreed to."""
    forge = Forge(desk)
    async with forge.on():
        await forge.ask()
        agreed = forge.task()["max_cost_micros"]
        monkeypatch.setattr("app.services.regular_tasks.micros_of", lambda offer: agreed + 1)
        await forge.wait_for_its_date()
        assert await forge.turn() == 1
        assert forge.task()["reason"] == "changed" and forge.worker.stages == []


async def test_a_limit_of_spending_passes_this_date_over(desk: World) -> None:
    """AC-6, FR-7."""
    forge = Forge(desk)
    async with forge.on():
        await forge.ask()
        desk.set_spending_limits(desk.acme, member=1)
        await forge.wait_for_its_date()
        due = forge.task()["next_at"]
        assert await forge.turn() == 1
        task = forge.task()
        assert (task["status"], task["next_at"]) == ("active", due + timedelta(days=7))
        assert len(forge.missions()) == 1 and forge.worker.stages == []
        assert task["last_at"] is None


async def test_it_waits_for_its_turn(desk: World) -> None:
    """AC-6, FR-7: another Mission at work, then a plan that waits in its conversation: it is looked
    at again ten minutes later, and abandons nothing."""
    forge = Forge(desk)
    async with forge.on():
        await forge.ask()
        await forge.wait_for_its_date()
        blocked = forge.worker.steps["read"] = Blocked(forge.worker.steps["read"])
        conversation = str(forge.task()["conversation_id"])
        body = {"message": "Et pour les loyers ?", "thread_id": conversation}
        asked = await forge.page("/api/agents/mission/stream", body, "POST")
        waiting = data_of(asked.events, "mission")
        assert await forge.turn() == 1  # a plan waits there
        assert [row["status"] for row in forge.missions()] == ["completed", "pending"]

        approve = f"/api/missions/{waiting['mission_id']}/approve"
        agreed = {"offer": waiting["offer"]["fingerprint"]}
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(forge.page, approve, agreed, "POST")
            try:
                await blocked.reached()
                desk.clock.advance(minutes=5)
                assert not await forge.app.state.regular_runs.run_one()  # still claimed
                desk.clock.advance(seconds=301)
                # The lease of the one at work is extended by each of its calls.
                extend(desk, desk.clock.now() + timedelta(minutes=6))
                assert await forge.app.state.regular_runs.run_one()
                assert len(forge.missions()) == 2
            finally:
                blocked.release.set()
        await until(forge.is_idle)
        desk.clock.advance(minutes=11)
        assert await forge.turn() == 1
        assert len(forge.missions()) == 3
        assert forge.task()["status"] == "active"


def extend(world: World, until_: datetime) -> None:
    set_context(world.conn, org=world.acme, user=world.carole.id)
    world.conn.execute(
        "UPDATE missions SET lease_expires_at = %s WHERE status = 'running'", (until_,)
    )
    world.conn.commit()


async def test_results_that_nobody_opens_pause_it(desk: World) -> None:
    """AC-6, FR-8; to start it again counts from there."""
    forge = Forge(desk)
    async with forge.on():
        await forge.ask(cadence="daily", weekday=None)
        for _ in range(5):
            await forge.wait_for_its_date()
            assert await forge.turn() == 1
        assert len(forge.missions()) == 6 and forge.task()["status"] == "active"
        await forge.wait_for_its_date()
        await forge.turn()
        task = forge.task()
        assert (task["reason"], len(forge.missions())) == ("unread", 6)
        again = await forge.page(f"/api/regular-tasks/{task['id']}", {"status": "active"}, "PATCH")
        assert again.status == 204
        await forge.wait_for_its_date()
        assert await forge.turn() == 1
        assert len(forge.missions()) == 7


async def test_a_conversation_that_is_gone_is_made_again(desk: World) -> None:
    """FR-10."""
    forge = Forge(desk)
    async with forge.on():
        await forge.ask()
        first = str(forge.task()["conversation_id"])
        gone = await forge.page(f"/api/conversations/{first}", method="DELETE")
        assert gone.status == 204
        (shown,) = json.loads((await forge.page("/api/regular-tasks")).text)
        assert shown["conversation_id"] is None and shown["status"] == "active"
        for _ in range(2):
            await forge.wait_for_its_date()
            assert await forge.turn() == 1
        missions = forge.missions()
        assert [row["status"] for row in missions] == ["completed"] * 2
        assert len({row["conversation_id"] for row in missions} | {first}) == 2


async def test_who_left_has_nothing_done_any_more(desk: World) -> None:
    """AC-8, FR-12."""
    forge = Forge(desk)
    async with forge.on():
        await forge.ask()
        await forge.wait_for_its_date()
        member = f"/api/organization/members/{desk.carole.id}"
        removed = Page(forge.app, desk, member, person=desk.alice, method="DELETE")
        assert (await removed.read()).status == 204
        assert await forge.turn() == 0
        assert forge.worker.stages == [] and rows(desk, "regular_tasks") == []


async def test_an_organization_about_to_go_does_nothing(desk: World) -> None:
    """FR-6: its deletion is asked; the task is still there if that is cancelled."""
    forge = Forge(desk)
    async with forge.on():
        await forge.ask()
        await forge.wait_for_its_date()
        now = desk.clock.now()
        desk.execute(
            desk.acme,
            "UPDATE organizations SET deletion_requested_at = %s, deletion_requested_by = %s,"
            " deletion_due_at = %s WHERE id = %s",
            now,
            desk.alice.id,
            now + timedelta(days=7),
            desk.acme,
        )
        assert await forge.turn() == 1
        assert len(forge.missions()) == 1 and forge.task()["status"] == "active"
