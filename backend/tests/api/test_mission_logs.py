"""What a Mission leaves behind it, in the database and in the logs, whatever its end (spec 033,
T015; plan P6; FR-25, FR-26, FR-29; AC-14; constitution VIII)."""

import logging
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.exceptions import ModelAPIError, ModelAuthenticationError
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.blocks import limits
from app.db import tables
from tests.agents.bench import PASSAGE_ID, sent
from tests.agents.missions import called, prepared
from tests.api.analyst import GEMINI, allow, data_of, events_of, names, runs
from tests.api.missions import MissionWorker, approve, ask, desk_of
from tests.api.test_analyst_logs import assert_no_content, failure, words_in
from tests.conftest import MIGRATION_TOOL_TABLES, live_row_counts, read_every_context, unseen_rows
from tests.factories import Block, World
from tests.fakes.models import FakeModels

# One invented word per text: ASCII, so that JSON, `repr` and hexadecimal write it as it is.
WORDS = {
    "request": "Xylophone",
    "understanding": "Bandonion",
    "task": "Numbat",
    "name": "Pangolin",
    "passage": "Cormoran",
    "heading": "Tamanoir",
    "note": "Ocelot",
    "item": "Salamandre",
    "revision": "Quokka",  # what the model wrote to revise the plan
    "text": "Capybara",  # of a task that is not the last one
    "result": "Marabout",
    "secret": "Zibeline",  # in the exception of the provider, with all the others
}
QUOTED = " / ".join(WORDS.values())


def broken(kind: type[Exception]) -> Exception:
    return failure(kind, QUOTED)


def step(id: str, capability: str, *after: str, words: str = "consigne") -> dict[str, Any]:
    return {
        "id": id,
        "name": f"{WORDS['task']} {id}",
        "capability": capability,
        "instructions": words,
        "expected": "un rendu",
        "after": list(after),
    }


class Story:
    """Carole's Missions, one for each way they can end (`tell`)."""

    def __init__(self, world: World) -> None:
        allow(world, GEMINI)
        block = Block(f"Le préavis du {WORDS['passage']}", (WORDS["heading"],))
        world.indexed_document(world.contrats, [block], name=f"{WORDS['name']}.pdf")
        self.world, self.ending, self.shown = world, "", {}
        worker = MissionWorker(
            prepare=self.prepare, read=self.read, write=self.write, revise=self.revise
        )
        self.models = FakeModels(default=worker, usage=(1_000, 100))
        self.carole = desk_of(world, self.models)

    def prepare(self, messages: list[BaseMessage]) -> AIMessage:
        if self.ending == "failed while preparing":
            raise broken(ModelAuthenticationError)
        tasks = [
            step("t1", "search", words="préavis"),
            step("t2", "read", "t1"),
            step("t3", "write", "t2"),
            step("t4", "write", "t3"),
        ]
        if self.ending == "not planned":
            tasks = [step("t1", WORDS["task"])]
        goal = f"Comparer les délais du {WORDS['understanding']}"
        return prepared(
            {"outcome": "plan", "goal": goal, "deliverable": "Un texte", "tasks": tasks}
            | {"expected_items": [{"text": f"Le délai du {WORDS['item']}"}]}
        )

    def read(self, messages: list[BaseMessage]) -> str:
        if self.ending == "failed while reading":
            raise broken(RuntimeError)
        found = PASSAGE_ID.findall(sent(messages))
        return "\n".join(f"Relevé de l'{WORDS['note']} [{passage}]" for passage in found)

    def revise(self, messages: list[BaseMessage]) -> AIMessage | str:
        if self.ending != "revised":
            return "Rien à changer"
        added = step("n1", "write", "t2") | {"name": f"{WORDS['revision']} n1"}
        return called("RevisePlan", tasks=[added])

    def write(self, messages: list[BaseMessage]) -> str:
        user = str(messages[1].content)
        added = f'name="{WORDS["revision"]} n1"' in user
        last = f'name="{WORDS["task"]} t4"' in user or added
        if self.ending == "failed at the end" and last:
            raise broken(ModelAPIError)
        if self.ending == "stopped":
            path = f"/api/missions/{self.shown['mission_id']}/stop"
            assert self.carole.post(path).status_code == 204
        cited = {part[:8] for part in str(messages[1].content).split("[")[1:] if part[8:9] == "]"}
        word = WORDS["result"] if last else WORDS["text"]
        text = f"Trois mois pour le {word} " + " ".join(f"[{one}]" for one in cited)
        answered = added or (last and self.ending != "revised")
        return f"{text}\n@1 {' '.join(cited)}" if answered else text

    def ask(self, ending: str, **body: Any) -> Any:
        self.ending = ending
        bases = () if body else (self.world.contrats,)
        message = f"Compare les délais du {WORDS['request']}"
        events = events_of(ask(self.carole, *bases, message=message, **body))
        self.shown = dict(events).get("mission", {})
        return events

    def run(self, ending: str, last: str) -> None:
        self.ask(ending)
        steps = [
            (name, {"step": ""} | data)
            for name, data in events_of(approve(self.carole, self.shown))
        ]
        assert names(steps)[-2] == last, ending

    def tell(self) -> None:
        self.run("completed", "final")
        self.run("revised", "final")
        self.ask("refused")
        path = f"/api/missions/{self.shown['mission_id']}/refuse"
        assert self.carole.post(path).status_code == 204
        self.run("stopped", "error")
        self.run("failed while reading", "error")
        self.run("failed at the end", "final")  # the text before it is shown
        assert dict(self.ask("failed while preparing"))["error"]["code"] == "model_unavailable"
        assert dict(self.ask("not planned"))["error"]["code"] == "mission_not_planned"
        thread_id = data_of(self.ask("abandoned"), "metadata")["thread_id"]
        self.ask("waiting", thread_id=thread_id)
        given = words_in("".join(map(sent, self.models.received)), WORDS)
        assert given >= {*WORDS} - {"result", "secret"}


@pytest.fixture
def story(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> Story:
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    return Story(kb_world)


def test_nothing_of_the_work_is_kept(story: Story) -> None:
    """AC-14, FR-25: every row of every table is read after the story. The request, the plan and the
    results shown are kept; the notes, the texts of the other tasks and the text of an exception
    are nowhere, and nothing of a document is in the plan."""
    world = story.world
    story.tell()
    world.close()  # the applications' sessions end: Postgres's counts are final
    contexts = [
        (person.id, person.email, organization_id)
        for person in world.people.values()
        for organization_id in (None, *world.organizations.values())
    ]
    found = read_every_context(contexts)
    live = live_row_counts(world.conn)
    assert set(found) == set(tables.metadata.tables) == set(live) - MIGRATION_TOOL_TABLES
    assert {k: v for k, v in unseen_rows(found, live).items() if k in found} == {}
    kept: dict[str, set[str]] = {kind: set() for kind in WORDS}
    for table, texts in found.items():
        for kind in words_in("\n".join(texts.values()), WORDS):
            kept[kind].add(table)
    assert kept == {
        "request": {"missions", "conversation_messages", "conversations"},
        "understanding": {"missions"},
        "task": {"missions"},
        "item": {"missions"},
        # The plan that gave the result, with the tasks that a revision added (spec 039).
        "revision": {"missions"},
        "name": {"documents", "chunks"},
        "passage": {"chunks"},
        "heading": {"chunks", "conversation_messages"},  # the address of a citation
        # Of the Mission whose last task failed: the last text before it is its result.
        "text": {"conversation_messages"},
        "result": {"conversation_messages"},
        "note": set(),
        "secret": set(),
    }


def test_every_outcome_is_logged_without_content(
    story: Story, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-14, FR-26, FR-29: each preparation, each decision and each run is in the usage log, and no
    log of any kind, at DEBUG, holds a text of the story."""
    world = story.world
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    story.tell()

    entries = runs(world)
    assert {entry["by"] for entry in entries} == {world.carole.id}
    ready = ("preparation", "completed")
    assert [(e.get("stage"), e.get("result") or e["decision"]) for e in entries] == [
        *(ready, (None, "approved"), ("mission", "completed")) * 2,
        *(ready, (None, "refused")),
        *(ready, (None, "approved"), ("mission", "interrupted")),
        *(ready, (None, "approved"), ("mission", "agent_error")),
        *(ready, (None, "approved"), ("mission", "completed")),
        ("preparation", "provider_error"),
        ("preparation", "agent_error"),
        *(ready, ready, (None, "abandoned")),  # by the second one
    ]
    missions = [entry for entry in entries if entry.get("stage") == "mission"]
    assert [entry["tasks_failed"] for entry in missions] == [0, 0, 0, 3, 1]
    assert [entry["revisions"] for entry in missions] == [0, 1, 0, 0, 0]
    assert [entry.get("ending") for entry in missions][:2] == ["complete"] * 2
    assert {entry["tasks"] for entry in missions} == {4}
    assert_no_content(world, caplog, WORDS)
