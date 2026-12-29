"""What an analysis leaves behind it, in the database and in the logs, whatever its end (spec 012,
T022; plan « Mémoire », « Journal d'usage »; FR-22, FR-24; AC-19, AC-20)."""

import gc
import json
import logging
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import anyio
import anyio.lowlevel
import pytest
from langchain_core.exceptions import ModelAPIError, ModelAuthenticationError
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.blocks import limits
from app.db import tables
from tests.agents.bench import MAX_TOKENS, PASSAGE_ID, sent
from tests.api.analyst import (
    GEMINI,
    Worker,
    allow,
    approve,
    ask,
    called,
    choose_all,
    data_of,
    events_of,
    names,
    runs,
)
from tests.api.test_analyst_runs import Blocked, approval_page
from tests.api.test_drive_connection import logged_by_the_platform
from tests.conftest import (
    MIGRATION_TOOL_TABLES,
    create_test_app,
    live_row_counts,
    read_every_context,
    unseen_rows,
)
from tests.factories import Block, World
from tests.fakes.models import FakeModels

# One invented word per text: ASCII, so that JSON, `repr` and hexadecimal write it as it is.
WORDS = {
    "request": "Xylophone",
    "understanding": "Bandonion",
    "search": "Numbat",
    "name": "Pangolin",
    "passage": "Cormoran",
    "heading": "Tamanoir",
    "note": "Ocelot",
    "draft": "Axolotl",  # what the verification takes out of the result
    "result": "Marabout",
    "secret": "Zibeline",  # in the exception of the provider, with all the others
}
QUOTED = " / ".join(WORDS.values())


def words_in(text: str, words: Mapping[str, str] = WORDS) -> set[str]:
    """The texts of `words` that `text` holds, as they are or in hexadecimal (a `bytea`)."""
    text = text.casefold()
    return {
        kind
        for kind, word in words.items()
        if word.casefold() in text or word.encode().hex() in text
    }


def failure(kind: type[Exception], quoted: str = QUOTED) -> Exception:
    """An exception that quotes everything, and so does its cause."""
    error = kind(f"Bearer {quoted}")
    error.__cause__ = ValueError(quoted)
    return error


class Story:
    """Carole's analyses, one for each way they can end (`tell`)."""

    def __init__(self, world: World) -> None:
        allow(world, GEMINI)
        for n in range(2):
            block = Block(f"Le préavis du {WORDS['passage']} {n}", (WORDS["heading"],))
            world.indexed_document(world.contrats, [block], name=f"{WORDS['name']}-{n}.pdf")
        self.world, self.ending, self.path = world, "", ""
        self.worker = Worker(
            understand=self.understand, select=choose_all, read=self.read, write=self.write
        )
        self.models = FakeModels(default=self.worker, usage=(1_000, 100))

    def understand(self, messages: list[BaseMessage]) -> AIMessage:
        if self.ending == "failed while preparing":
            raise failure(ModelAuthenticationError)
        return called(
            "ProposeSearches",
            understanding=f"Comparer les délais du {WORDS['understanding']}",
            searches=[f"Délai du {WORDS['search']}"],
        )

    def read(self, messages: list[BaseMessage]) -> str:
        if self.ending == "failed while reading":
            raise failure(RuntimeError)
        if self.ending == "limited":
            self.world.clock.advance(minutes=26)
        found = PASSAGE_ID.findall(sent(messages))
        return "\n".join(f"Relevé de l'{WORDS['note']} [{passage}]" for passage in found)

    def write(self, messages: list[BaseMessage]) -> AIMessage:
        if self.ending == "failed while writing":
            raise failure(ModelAPIError)
        if self.ending == "stopped":
            assert self.carole.post(f"{self.path}/stop").status_code == 204
        cited = [line.split()[-1] for line in sent(messages).splitlines() if "Relevé" in line]
        text = f"Trois mois pour le {WORDS['result']} {' '.join(cited)}\nPuis l'{WORDS['draft']}"
        return AIMessage(text, response_metadata=MAX_TOKENS)

    def ask(self, ending: str, **body: Any) -> Any:
        self.ending = ending
        bases = () if body else (self.world.contrats,)
        message = f"Compare les délais du {WORDS['request']}"
        events = events_of(ask(self.carole, *bases, message=message, **body))
        if ending != "failed while preparing":
            self.path = f"/api/analyses/{data_of(events, 'plan')['analysis_id']}"
        return events

    def analyze(self, ending: str, last: str) -> None:
        plan = data_of(self.ask(ending), "plan")
        assert names(events_of(approve(self.carole, plan)))[-2] == last, ending

    def tell(self) -> None:
        world = self.world
        self.carole = world.client_as(world.carole, world.acme, models=self.models)
        self.analyze("completed", "final")
        self.ask("refused")
        assert self.carole.post(f"{self.path}/refuse").status_code == 204
        self.analyze("stopped", "error")
        self.analyze("limited", "final")
        self.analyze("failed while reading", "error")
        self.analyze("failed while writing", "error")
        assert names(self.ask("failed while preparing"))[-2] == "error"
        thread_id = data_of(self.ask("abandoned"), "metadata")["thread_id"]
        self.ask("waiting", thread_id=thread_id)
        # What the model was given: all of them went through the application.
        given = words_in("".join(map(sent, self.models.received)))
        assert given == {*WORDS} - {"search", "result", "draft", "secret"}


@pytest.fixture
def story(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> Story:
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    return Story(kb_world)


def test_nothing_of_a_document_is_kept(story: Story) -> None:
    """AC-19, FR-22: every row of every table is read after the story, checkpoints included, and
    none is missed. The texts and the names of the documents are where they were indexed, and
    nowhere else; a note, a search, a draft and the text of an exception are nowhere. The request
    and what was understood of it are kept, and the result, once it was shown only."""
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
        for kind in words_in("\n".join(texts.values())):
            kept[kind].add(table)
    assert kept == {
        # The title of a conversation is its first question (spec 014).
        "request": {"analyses", "conversation_messages", "conversations"},
        "understanding": {"analyses"},
        "result": {"conversation_messages"},
        "name": {"documents", "chunks"},  # `search_vector`: the words of the name (spec 007)
        "passage": {"chunks"},
        # The address of a citation is part of its reference (FR-22; spec 004, FR-62).
        "heading": {"chunks", "conversation_messages"},
        **{kind: set() for kind in ("search", "note", "draft", "secret")},
    }
    assert len(found["analyses"]) == 8
    messages = [words_in(text) for text in found["conversation_messages"].values()]
    # Completed and limited: the only results shown, thus the only ones kept.
    assert sorted(map(sorted, messages)) == [["heading", "result"]] * 2 + [["request"]] * 2
    checkpoints = [name for name in found if name.startswith("checkpoint")]
    assert checkpoints != [] and [live[name] for name in checkpoints] == [0] * len(checkpoints)


RUN = {
    "model_id",
    "provider",
    "mode",
    "result",
    "stage",
    "knowledge_base_ids",
    "model_calls",
    "input_tokens",
    "output_tokens",
    "cost_micros",
}
ANALYSIS = RUN | {"limits", "document_ids"}
CITED = ANALYSIS | {"citations_kept", "citations_removed"}
DECIDED = {"decision", "model_id", "provider", "documents_kept", "documents_removed"}


def assert_no_content(
    world: World, caplog: pytest.LogCaptureFixture, words: Mapping[str, str] = WORDS
) -> None:
    """Neither the audit and usage log, nor any record at DEBUG, its trace included."""
    audited = [world.audit(org) for org in (world.acme, world.globex)]
    assert words_in(json.dumps(audited, default=str, ensure_ascii=False), words) == set()
    leaks = {
        record.name: found
        for record in caplog.records
        if (found := words_in(caplog.handler.format(record), words))
    }
    assert leaks == {}
    assert words_in(logged_by_the_platform(caplog), words) == set()


def test_every_outcome_is_logged_without_content(
    story: Story, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-20, FR-24: each plan and each run is in the usage log, by Carole, with exactly the fields
    of the plan « Journal d'usage », and no log of any kind, at DEBUG, holds a text of the story:
    not even when the provider's exception quotes them all, with a secret."""
    world = story.world
    caplog.set_level(logging.DEBUG)
    # SQLAlchemy sets its own logger to WARNING: its statements are captured only if enabled.
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    story.tell()

    entries = runs(world)
    assert {entry["by"] for entry in entries} == {world.carole.id}
    prepared, approved = (
        ("agent.run", "success", "completed", RUN),
        ("agent.plan_decided", "success", "approved", DECIDED),
    )
    category = {"category"}
    assert [
        (e["action"], e["outcome"], e.get("result") or e["decision"], set(e) - {"action", "by"})
        for e in entries
    ] == [
        (action, outcome, result, fields | {"outcome"})
        for action, outcome, result, fields in [
            *(prepared, approved, ("agent.run", "success", "completed", CITED)),
            *(prepared, ("agent.plan_decided", "success", "refused", DECIDED)),
            *(prepared, approved, ("agent.run", "error", "interrupted", ANALYSIS)),
            *(prepared, approved, ("agent.run", "success", "completed", CITED)),
            *(prepared, approved, ("agent.run", "error", "agent_error", ANALYSIS)),
            *(prepared, approved, ("agent.run", "error", "provider_error", ANALYSIS | category)),
            ("agent.run", "error", "provider_error", RUN | category),
            *(prepared, ("agent.plan_decided", "success", "abandoned", DECIDED), prepared),
        ]
    ]
    analyses = [entry for entry in entries if entry.get("stage") == "analysis"]
    assert [entry["model_calls"] for entry in analyses] == [3, 3, 2, 2, 4]
    # A reading that fails without saying what it cost keeps its whole reservation: the maximum of
    # so small a plan leaves room for a second attempt, not for the next document.
    assert [entry["limits"] for entry in analyses] == ["", "", "duration", "cost", ""]
    read = [len(list(filter(None, entry["document_ids"].split(",")))) for entry in analyses]
    assert read == [2, 2, 1, 0, 2]
    loggers = {record.name for record in caplog.records}
    assert {"forge.agents", "sqlalchemy.engine.Engine", "asyncio"} <= loggers
    assert_no_content(world, caplog)


@pytest.mark.parametrize("stage", ["read", "write"])
async def test_closed_page_leaves_no_content_in_the_logs(
    story: Story, caplog: pytest.LogCaptureFixture, stage: str
) -> None:
    """AC-20, FR-14: Carole closes the page during a call, which then fails for nobody: neither the
    cancellation nor that late exception writes a text in a log."""
    world = story.world
    caplog.set_level(logging.DEBUG)

    def failing(messages: list[BaseMessage]) -> str:
        raise failure(ModelAPIError)

    blocked = story.worker.steps[stage] = Blocked(failing)
    app = create_test_app(world.clock, world.fake_google, models=story.models)
    async with app.router.lifespan_context(app):
        _, page = await approval_page(app, world)
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(page.read)
            try:
                await blocked.reached()
                page.closed.set()
                await page.over.wait()
            finally:
                blocked.release.set()
    gc.collect()  # an exception that nobody read would be logged now
    await anyio.lowlevel.checkpoint()
    assert runs(world)[-1]["result"] == "interrupted"
    assert_no_content(world, caplog)
