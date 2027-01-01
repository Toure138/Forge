"""A Mission goes on without its page, and its person finds it again (spec 059, T003 to T005; AC-1,
AC-3 to AC-5, AC-7, AC-8; ADR-0046), through the API."""

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import anyio
import pytest
from fastapi import FastAPI

from app.api import mission_runs
from tests.api.analyst import GEMINI, Page, allow, data_of, rows
from tests.api.missions import SETTINGS, MissionWorker, open_the_web
from tests.api.test_analyst_runs import Blocked
from tests.api.test_mission_runs import approval_page, mission_run, spent
from tests.api.test_mission_sending import WITNESS, Stage
from tests.conftest import create_test_app
from tests.factories import World
from tests.fakes.models import FakeModels

NOTHING: dict[str, Any] = {"running": None, "unseen": []}


async def until(ready: Callable[[], Awaitable[bool]]) -> None:
    with anyio.fail_after(20):
        while not await ready():  # noqa: ASYNC110 (no event to wait for)
            await anyio.sleep(0.01)


@pytest.fixture
def desk(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    allow(kb_world, GEMINI)
    monkeypatch.setattr(mission_runs, "SENDING_POLL", 0.02)
    kb_world.indexed_document(kb_world.contrats, [f"Préavis {WITNESS}"], name="Bail.pdf")
    return kb_world


class Away:
    """A Mission whose model works until it is released, and the pages of its person."""

    def __init__(self, world: World, stage: str = "read") -> None:
        self.world, self.worker = world, MissionWorker()
        self.blocked = self.worker.steps[stage] = Blocked(self.worker.steps[stage])
        models = FakeModels(default=self.worker, usage=(1_000, 100))
        self.app: FastAPI = create_test_app(
            world.clock, world.fake_google, models=models, embedder=world.embedder, **SETTINGS
        )

    @asynccontextmanager
    async def left(self) -> AsyncIterator[Page]:
        """The page that approved it, closed while the model works."""
        self.path, page = await approval_page(self.app, self.world)
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(page.read)
            try:
                await self.blocked.reached()
                page.closed.set()
                await page.over.wait()
                yield page
            finally:
                self.blocked.release.set()

    async def get(self, path: str) -> Page:
        return await Page(self.app, self.world, path, method="GET").read()

    async def mine(self) -> dict[str, Any]:
        found: dict[str, Any] = json.loads((await self.get("/api/activity")).text)
        return {part: found[part] for part in NOTHING}

    async def is_over(self) -> bool:
        return (await self.mine())["running"] is None


@pytest.mark.parametrize("stage", ["read", "write"])
async def test_a_closed_page_ends_nothing(desk: World, stage: str) -> None:
    """AC-1, AC-5: the result is in the conversation, logged once and paid as usual; its person is
    told, until they know."""
    away = Away(desk, stage)
    async with away.app.router.lifespan_context(away.app):
        async with away.left() as page:
            at_work = (await away.mine())["running"]
            assert not at_work["asks"] and at_work["mission_id"] in away.path
        await until(away.is_over)
        assert "event: final" not in page.text
        (row,) = rows(desk, "missions")
        assert (row["status"], row["unseen"]) == ("completed", True)
        assert [one["role"] for one in rows(desk, "conversation_messages")] == ["user", "assistant"]
        assert mission_run(desk)["result"] == "completed"
        assert spent(desk) > 0 and away.worker.stages == ["prepare", "read", "write", "opinion"]

        told = await away.mine()
        assert told["running"] is None
        assert [(one["mission_id"], one["completed"]) for one in told["unseen"]] == [
            (str(row["id"]), True)
        ]
        follow = await away.get(f"{away.path}/follow")
        assert (follow.status, json.loads(follow.text)["code"]) == (409, "mission_not_running")
        for _ in range(2):
            seen = await Page(away.app, desk, f"{away.path}/seen").read()
            assert seen.status == 204
        assert await away.mine() == NOTHING


async def test_a_page_that_comes_back_gets_the_whole_story(desk: World) -> None:
    """AC-3, AC-5: two pages get the same events, from the first one; nothing is asked of the model
    again, and what ends before its person is not told a second time."""
    away = Away(desk)
    async with away.app.router.lifespan_context(away.app):
        pages: list[Page] = []

        async def all_follow() -> bool:
            return all("event: step" in page.text for page in pages)

        async with anyio.create_task_group() as tasks, away.left() as first:
            pages += [Page(away.app, desk, f"{away.path}/follow", method="GET") for _ in range(2)]
            for page in pages:
                tasks.start_soon(page.read)
            await until(all_follow)
        one, two = (page.events for page in pages)
        assert one == two
        assert one[: len(first.events)] == first.events
        assert [name for name, _ in one[-2:]] == ["final", "done"]
        assert await away.mine() == NOTHING
    assert away.worker.stages == ["prepare", "read", "write", "opinion"]


async def test_what_waits_for_an_agreement_comes_back(desk: World) -> None:
    """AC-4 (FR-4, FR-5): the same exact text, on another page; what was answered is not shown
    again, and is in no row."""
    stage = Stage(desk)
    async with stage.app.router.lifespan_context(stage.app):
        open_the_web(desk, stage.app, stage.engine, stage.sites)
        stage.path, page = await approval_page(stage.app, desk)
        back = Page(stage.app, desk, f"{stage.path}/follow", method="GET")
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(page.read)
            asked = await stage.question(page, 0)
            page.closed.set()
            await page.over.wait()
            mine = await Page(stage.app, desk, "/api/activity", method="GET").read()
            assert json.loads(mine.text)["running"]["asks"] is True
            assert WITNESS not in mine.text

            tasks.start_soon(back.read)
            assert await stage.question(back, 0) == asked and asked["texts"] == [WITNESS]
            await stage.give(back, asked, {"agreed": True})
            await stage.question(back, 1)
            last = Page(stage.app, desk, f"{stage.path}/follow", method="GET")
            tasks.start_soon(last.read)
            pages = await stage.question(last, 0)
            assert pages["kind"] == "pages"
            await stage.give(last, pages, {"agreed": False})
    assert data_of(stage.events(back), "final")["web"]["not_sent"] == 1
    assert stage.engine.asked[-1] == WITNESS


async def test_a_person_taken_out_ends_their_mission(desk: World) -> None:
    """AC-7 (FR-7): the rights are read before each call, page or not."""
    away = Away(desk)

    async def stopped() -> bool:
        return bool(rows(desk, "missions")[0]["status"] != "running")

    async with away.app.router.lifespan_context(away.app):
        async with away.left():
            for table in ("knowledge_base_members", "memberships"):
                desk.execute(
                    desk.acme,
                    f"DELETE FROM {table} WHERE organization_id = %s AND user_id = %s",
                    desk.acme,
                    desk.carole.id,
                )
        await until(stopped)
    assert away.worker.stages == ["prepare", "read"]
    assert rows(desk, "missions")[0]["status"] != "completed"
    assert rows(desk, "conversation_messages") == []


async def test_a_server_that_stops_ends_the_mission(desk: World) -> None:
    """AC-8 (FR-10): its end is written, and told to its person when the server is back."""
    away = Away(desk)
    async with away.app.router.lifespan_context(away.app):
        away.path, page = await approval_page(away.app, desk)
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(page.read)
            await away.blocked.reached()
            page.closed.set()
            await page.over.wait()
    away.blocked.release.set()
    (row,) = rows(desk, "missions")
    assert (row["status"], row["lease_expires_at"], row["unseen"]) == ("interrupted", None, True)
    assert mission_run(desk)["result"] == "interrupted"
    assert away.worker.stages == ["prepare", "read"]
