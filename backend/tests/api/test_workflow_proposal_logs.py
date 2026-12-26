"""What a request for a proposal leaves behind it, whatever its end (spec 021, T014; plan P8; FR-27,
FR-28; AC-16): one entry of closed values and numbers, and no text anywhere."""

import logging
from datetime import timedelta
from typing import Any

import anyio
import pytest
from langchain_core.exceptions import ModelAPIError
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.blocks import limits
from app.db import tables
from tests.agents.test_proposal import PROPOSAL, SEARCH, WRITE, answered, step, with_steps
from tests.api.analyst import CLAUDE, GEMINI, Page, allow, events_of
from tests.api.proposals import PROPOSALS, Counter, journal, names
from tests.api.spending import USAGE
from tests.api.test_analyst_logs import assert_no_content, failure, words_in
from tests.api.test_analyst_runs import Blocked
from tests.conftest import MIGRATION_TOOL_TABLES, live_row_counts, read_every_context, unseen_rows
from tests.factories import World
from tests.fakes.models import FakeModels

# One invented word per text: ASCII, and never what a hexadecimal identifier could hold.
WORDS = {
    "need": "Xylophone",
    "name": "Zanzibar",
    "description": "Quokka",
    "step": "Wombat",
    "instructions": "Bandonion",
    "search": "Numbat",
    "why": "Kookaburra",
    "base": "Pangolin",
    "check": "Tamanoir",
    "not done": "Cormoran",
    "precision": "Ocelot",
    "reason": "Marabout",
    "secret": "Zibeline",  # in the exception of the provider, with all the others
}
QUOTED = " / ".join(WORDS.values())
NEED = f"Comparer selon le {WORDS['need']}."

NAMED = {"name": f"Etape {WORDS['step']}", "why": f"Pour le {WORDS['why']}."}
STEPS = [
    step(SEARCH, text=f"contrat {WORDS['search']}", **NAMED),
    step(WRITE, instructions=f"Un tableau du {WORDS['instructions']}.", **NAMED),
]
WRITTEN = with_steps(
    *STEPS,
    name=f"Suivi {WORDS['name']}",
    description=f"Le {WORDS['description']}",
    suited_base=f"Des {WORDS['base']}.",
    to_check=[f"Le {WORDS['check']}."],
    not_done=[f"Le {WORDS['not done']}."],
)
REPLIES = {
    "proposal": WRITTEN,
    "precisions": {"outcome": "precisions", "precisions": [f"Quel {WORDS['precision']} ?"]},
    "impossible": {"outcome": "impossible", "reason": f"Pas de {WORDS['reason']}."},
    "rejected": {**WRITTEN, "default_model_id": f"RH {QUOTED}"},
}
ENTRY = {
    *("by", "outcome", "target", "user_id", "model_id", "provider", "result"),
    *("model_calls", "input_tokens", "output_tokens", "cost_micros"),
}


class Story:
    """The requests of Carole, one for each end of FR-28."""

    def __init__(self, world: World) -> None:
        self.world, self.counter, self.ending = world, Counter(world), ""
        self.models = FakeModels(default=self.reply, usage=USAGE)
        self.blocked = Blocked(lambda messages: answered(WRITTEN))

    def reply(self, messages: list[BaseMessage]) -> Any:
        if self.ending == "stopped":
            return self.blocked(messages)
        if self.ending == "failed":
            raise failure(ModelAPIError, QUOTED)
        if self.ending == "broken":
            raise failure(RuntimeError, QUOTED)
        if self.ending == "lost":
            allow(self.world, CLAUDE)
        found: AIMessage = answered(REPLIES.get(self.ending, REPLIES["rejected"]))
        return found

    async def tell(self) -> None:
        app = self.counter.app(self.models)
        async with app.router.lifespan_context(app):
            for ending in (*REPLIES, "failed", "broken"):
                self.ending = ending
                page = await self.page(app).read()
                last = "final" if ending in ("proposal", "precisions", "impossible") else "error"
                assert names(page.events) == ["metadata", last, "done"], ending

            self.ending, page = "stopped", self.page(app)
            await self.close_while_writing(page)

            self.ending = "lost"
            assert '"model_not_allowed"' in (await self.page(app).read()).text
            assert (await self.page(app).read()).status == 403  # the model is still refused
            assert (await self.page(app, need=NEED + " \x00").read()).status == 422

    async def close_while_writing(self, page: Page) -> None:
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(page.read)
            try:
                await self.blocked.reached()
                page.closed.set()
                await page.over.wait()
            finally:
                self.blocked.release.set()

    def page(self, app: Any, need: str = NEED) -> Page:
        body = self.counter.body(need=need)
        return Page(app, self.world, PROPOSALS, body, person=self.counter.person)


async def test_every_outcome_is_logged_without_content(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-16 (FR-27, FR-28): one entry for each request, by Carole, with exactly the fields of the
    plan; a text that is not a request has none. No log of any kind, at DEBUG, holds a text of the
    story, not even when the exception of the provider quotes them all. Then every row of every
    table is read, and none is missed: none holds one either, for nothing was saved."""
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    world, story = kb_world, Story(kb_world)
    caplog.set_level(logging.DEBUG)
    # SQLAlchemy sets its own logger to WARNING: its statements are captured only if enabled.
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    await story.tell()
    assert all(WORDS["need"] in str(messages) for messages in story.models.received)

    entries = story.counter.journal()
    reason, category = {"reason"}, {"category"}
    assert [(e["outcome"], e["result"], e.get("reason"), {*e} - ENTRY) for e in entries] == [
        ("success", "proposal", None, set()),
        ("success", "precisions", None, set()),
        ("success", "impossible", None, set()),
        ("error", "rejected", None, set()),
        ("error", "failed", None, category),
        ("error", "failed", "agent_error", reason),
        ("error", "stopped", None, set()),
        ("denied", "refused", "model_not_allowed", reason),
        ("denied", "refused", "model_not_allowed", reason),
    ]
    assert all(entry.keys() >= ENTRY for entry in entries)
    assert {(e["by"], e["model_id"], e["target"]) for e in entries} == {
        (world.carole.id, GEMINI, None)
    }
    loggers = {record.name for record in caplog.records}
    assert {"forge.agents", "sqlalchemy.engine.Engine"} <= loggers
    assert_no_content(world, caplog, WORDS)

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
    everything = "\n".join(text for texts in found.values() for text in texts.values())
    assert "workflow.proposed" in everything
    assert words_in(everything, WORDS) == set()


def test_entry_is_invisible_from_globex(kb_world: World) -> None:
    """AC-16: the log of Acme shows it to its administrators, with no text; that of Globex does not
    hold it."""
    world, counter = kb_world, Counter(kb_world)
    models = FakeModels(default=[answered(PROPOSAL)], usage=USAGE)
    events_of(counter.ask(counter.client(models)))
    assert len(counter.journal()) == 1 and journal(world, world.globex) == []
    log = "/api/organization/audit"
    acme = world.client_as(world.alice, world.acme).get(log)
    globex = world.client_as(world.gina, world.globex).get(log)
    assert acme.status_code == globex.status_code == 200
    (shown,) = [e for e in acme.json()["items"] if e["action"] == "workflow.proposed"]
    assert shown["details"]["result"] == "proposal"
    assert "workflow.proposed" not in globex.text and str(world.carole.id) not in globex.text
