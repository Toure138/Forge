"""The agreement of the person before something private leaves (spec 037, T015; plan P4; FR-6, FR-7;
AC-5; constitution XII), through the API."""

import json
import uuid
from typing import Any

import anyio
import pytest
from fastapi import FastAPI
from langchain_core.messages import BaseMessage

from app.api import mission_runs
from tests.agents.missions import answer, called, prepared, task, writer
from tests.api.analyst import GEMINI, Page, allow, data_of, rows
from tests.api.missions import SETTINGS, MissionWorker, open_the_web
from tests.api.test_mission_runs import approval_page, mission_run
from tests.conftest import create_test_app
from tests.factories import World
from tests.fakes.models import FakeModels
from tests.web.sites import FakeEngine, Sites, html

APPROVED = "délais publics"
WITNESS = "Dupont 48 210 EUR"
PLAN = [
    task("t1", "web_search", instructions=APPROVED),
    task("t2", "web_read", "t1", max_documents=1),
    task("t3", "search", instructions="préavis", max_documents=2),
    task("t4", "write", "t2", "t3"),
]
ADDED = [
    task("n1", "web_search", instructions=WITNESS),
    task("n2", "web_read", "n1", max_documents=1),
    task("n3", "write", "t4", "n2"),
]


@pytest.fixture
def desk(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    allow(kb_world, GEMINI)
    monkeypatch.setattr(mission_runs, "SENDING_POLL", 0.02)
    kb_world.indexed_document(kb_world.contrats, [f"Préavis {WITNESS}"], name="Bail.pdf")
    return kb_world


class Stage:
    """A Mission whose model wants more from the web, with what it read."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.engine = FakeEngine(default=["https://regles.example.com/a"])
        self.engine.found = {
            WITNESS: ["https://regles.example.com/b"],
            "délai légal": ["https://regles.example.com/c"],
        }
        self.sites = Sites(
            {f"regles.example.com/{one}": html(f"<p>Page {one}</p>") for one in "abc"}
        )
        items = [{"text": "Le préavis"}, {"text": "La loi"}]

        def written(messages: list[BaseMessage]) -> str:
            text = writer(messages)
            return text.split("\n@2")[0] + "\n@2 none"

        worker = MissionWorker(
            prepare=lambda _: prepared(answer(tasks=PLAN) | {"expected_items": items}),
            write=written,
            revise=lambda _: called("RevisePlan", tasks=ADDED),
        )
        models = FakeModels(default=worker, usage=(1_000, 100))
        self.app: FastAPI = create_test_app(
            world.clock, world.fake_google, models=models, embedder=world.embedder, **SETTINGS
        )

    async def play(self, *answers: dict[str, Any] | str) -> Page:
        """The Mission, its person giving `answers` in order; a word: they do that instead."""
        async with self.app.router.lifespan_context(self.app):
            open_the_web(self.world, self.app, self.engine, self.sites)
            path, page = await approval_page(self.app, self.world)
            self.path = path
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(page.read)
                for n, given in enumerate(answers):
                    asked = await self.question(page, n)
                    await self.give(page, asked, given)
        return page

    async def question(self, page: Page, n: int) -> dict[str, Any]:
        with anyio.fail_after(20):
            while True:
                found = [data for name, data in self.events(page) if name == "sending"]
                if len(found) > n:
                    return found[n]
                assert not page.over.is_set(), page.text
                await anyio.sleep(0.01)

    @staticmethod
    def events(page: Page) -> list[tuple[str, dict[str, Any]]]:
        found = []
        for block in page.text.replace("\r\n", "\n").split("\n\n"):
            lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
            if "event" in lines and "data" in lines:
                found.append((lines["event"], json.loads(lines["data"])))
        return found

    async def give(self, page: Page, asked: dict[str, Any], given: dict[str, Any] | str) -> None:
        world, path = self.world, f"{self.path}/sending"
        if given == "silence":
            world.clock.advance(minutes=11)
        elif given == "stop":
            assert (await Page(self.app, world, f"{self.path}/stop").read()).status == 204
        else:
            assert isinstance(given, dict)
            (row,) = rows(world, "missions")
            assert row["sending"] == {"id": asked["sending_id"]}  # never the text
            body = {"sending_id": asked["sending_id"], **given}
            stranger = body | {"sending_id": str(uuid.uuid4())}
            assert (await Page(self.app, world, path, stranger).read()).status == 409
            other = await Page(self.app, world, path, body, person=world.alice).read()
            assert other.status == 404
            assert (await Page(self.app, world, path, body).read()).status == 204
            assert (await Page(self.app, world, path, body).read()).status == 409  # only once


async def test_only_what_was_shown_leaves_once_agreed(desk: World) -> None:
    """AC-5: the witness is shown as it would leave, then the page; each leaves once."""
    stage = Stage(desk)
    page = await stage.play({"agreed": True}, {"agreed": True})
    shown = [data for name, data in stage.events(page) if name == "sending"]
    assert [(one["kind"], one["texts"]) for one in shown] == [
        ("search", [WITNESS]),
        ("pages", ["https://regles.example.com/b"]),
    ]
    assert stage.engine.asked == [APPROVED, WITNESS]
    assert stage.sites.opened == ["regles.example.com/a", "regles.example.com/b"]
    assert len([1 for name, _ in stage.events(page) if name == "sending_over"]) == 2
    final = data_of(stage.events(page), "final")
    assert final["web"]["searches"] == stage.engine.asked and final["web"]["not_sent"] == 0
    (row,) = rows(desk, "missions")
    assert (row["label"], row["sending"]) == ("private_standard", None)
    entry = mission_run(desk)
    assert (entry["web_agreements"], entry["web_refused"]) == (2, 0)


async def test_corrected_words_leave_instead(desk: World) -> None:
    stage = Stage(desk)
    await stage.play({"agreed": True, "words": " délai légal "}, {"agreed": False})
    assert stage.engine.asked == [APPROVED, "délai légal"]
    assert stage.sites.opened == ["regles.example.com/a"]


@pytest.mark.parametrize("given", [{"agreed": False}, "silence"])
async def test_refused_or_without_an_answer(desk: World, given: Any) -> None:
    """FR-7: nothing leaves, the Mission goes on and says it."""
    stage = Stage(desk)
    page = await stage.play(given)
    final = data_of(stage.events(page), "final")
    assert stage.engine.asked == [APPROVED] and final["web"]["not_sent"] == 1
    assert (1, "no_web") in [(f["item"], f["cause"]) for f in final["findings"]]
    assert WITNESS not in json.dumps(final["web"])


async def test_a_confidential_base_asks_nothing(desk: World) -> None:
    desk.execute(
        desk.acme,
        "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s",
        desk.contrats.id,
    )
    allow(desk, GEMINI, confidential=[GEMINI])
    stage = Stage(desk)
    page = await stage.play()
    assert "event: sending" not in page.text and stage.engine.asked == [APPROVED]
    assert data_of(stage.events(page), "final")["web"]["not_sent"] == 1


async def test_a_mission_stopped_while_it_asks(desk: World) -> None:
    stage = Stage(desk)
    page = await stage.play("stop")
    assert data_of(stage.events(page), "error")["code"] == "mission_stopped"
    (row,) = rows(desk, "missions")
    assert (row["status"], row["sending"], stage.engine.asked) == ("interrupted", None, [APPROVED])


@pytest.mark.parametrize("words", ["", " ", "a\nb", "x" * 301])
async def test_words_that_are_none(desk: World, words: str) -> None:
    client = desk.client_as(desk.carole, desk.acme, settings=SETTINGS)
    body = {"sending_id": str(uuid.uuid4()), "agreed": True, "words": words}
    assert client.post(f"/api/missions/{uuid.uuid4()}/sending", json=body).status_code == 422
