"""What the spending limits leave in the logs and in the database (spec 013, T025; FR-22, AC-19;
plan « Journal »): every fact, with its author, its amounts and the limit reached, and no text of
any kind: neither a question, an answer, a document, a name, nor what an exception quotes."""

import gc
import logging
import re
import uuid
from collections.abc import Callable
from typing import Any

import anyio
import anyio.lowlevel
import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.exceptions import ModelConnectionError
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from app.agents.rag.prompts import CONTEXTUALIZE_PROMPT
from app.services import spending
from tests.agents.bench import PASSAGE_ID, sent
from tests.api.analyst import (
    STAGES,
    Page,
    Worker,
    approve,
    called,
    data_of,
    events_of,
)
from tests.api.spending import REACHED, USAGE, Desk
from tests.api.test_analyst_logs import CITED, assert_no_content, failure, words_in
from tests.api.test_analyst_logs import RUN as ANALYST_RUN
from tests.api.test_analyst_runs import Blocked
from tests.api.test_configured_agent_logs import COMPLETED, SCOPE
from tests.api.test_spending_limits import LIMITS, member_limit
from tests.conftest import create_test_app, live_row_counts, read_every_context, unseen_rows
from tests.factories import Block, World
from tests.fakes.models import FakeModels, Reply

# One invented word per text: ASCII, so that JSON, `repr` and hexadecimal write it as it is.
WORDS = {
    "question": "Xylophone",
    "rewriting": "Bandonion",
    "answer": "Marabout",
    "agent name": "Zorglub",
    "agent description": "Wombat",
    "instructions": "Kraken",
    "base": "Cachalot",
    "document": "Pangolin",
    "heading": "Tamanoir",
    "passage": "Cormoran",
    "understanding": "Quetzal",
    "search": "Numbat",
    "note": "Ocelot",
    "result": "Axolotl",
}
QUOTED = " / ".join(WORDS.values())
SPENDING_TABLES = {"person_spending", "spending_reservations", "platform_spending"}
DOLLAR = spending.MICROS_PER_DOLLAR

MODEL = {"model_id", "provider", "mode", "result"}
LIMIT = {"reason", "spending_limit"}
ASSISTANT = MODEL | {"model_calls", "cost_micros"}
RAG = MODEL | SCOPE
# target, outcome, result, limit reached, fields
Fact = tuple[str, str, str, str | None, set[str]]


class Story:
    """Eve asks every agent, whose model writes an invented word in each of its texts; `during`,
    if any, happens once, while the model answers. `facts`: what must be in the usage log; `seen`:
    what Eve received."""

    def __init__(self, world: World) -> None:
        self.world, self.eve = world, world.eve
        readers = {world.carole: "owner", world.eve: "reader"}
        self.base = world.kb(f"Base {WORDS['base']}", world.acme, members=readers)
        for n in range(2):
            block = Block(f"Le préavis du {WORDS['passage']} {n}", (WORDS["heading"],))
            world.indexed_document(self.base, [block], name=f"{WORDS['document']}-{n}.pdf")
        self.desk = Desk(world)
        self.desk.shared = world.agent(
            world.carole,
            [self.base],
            shared_with=[world.eve],
            name=f"Agent {WORDS['agent name']}",
            description=f"Aide sur le {WORDS['agent description']}",
            instructions=f"Parle comme un {WORDS['instructions']}",
        )
        self.targets = {agent: agent for agent in ("rag", "assistant", "analyst")}
        self.targets["configured"] = str(self.desk.shared.id)
        self.during: Callable[[], Any] | None = None
        self.worker = Worker(understand=self.understand, read=self.read, write=self.write)
        self.models = FakeModels(default=self.reply, usage=USAGE)
        self.client = self.browser()
        self.facts: list[Fact] = []
        self.seen: list[str] = []

    def browser(self, **settings: Any) -> TestClient:
        return self.world.client_as(
            self.eve, self.world.acme, models=self.models, settings=settings
        )

    # --- what the model writes ---

    def understand(self, messages: list[BaseMessage]) -> AIMessage:
        return called(
            "ProposeSearches",
            understanding=f"Comparer les délais du {WORDS['understanding']}",
            searches=[f"Préavis du {WORDS['search']}"],
        )

    def read(self, messages: list[BaseMessage]) -> str:
        return "\n".join(f"{WORDS['note']} [{p}]" for p in PASSAGE_ID.findall(sent(messages)))

    def write(self, messages: list[BaseMessage]) -> str:
        cited = " ".join(re.findall(r"\[[0-9a-f]{8}\]", str(messages[-1].content)))
        return f"Trois mois pour l'{WORDS['result']} {cited}"

    def reply(self, messages: list[BaseMessage]) -> Reply:
        during, self.during = self.during, None
        if during is not None:
            during()
        system, last = str(messages[0].content), messages[-1]
        if system in STAGES:
            return self.worker(messages)
        if CONTEXTUALIZE_PROMPT in system:
            return f"Quel est le préavis du {WORDS['rewriting']} ?"
        text = f"Trois mois pour le {WORDS['answer']}"
        if passages := PASSAGE_ID.findall(str(last.content)):
            return f"{text} [{passages[0]}]."
        if isinstance(last, ToolMessage) or "You research one question" in system:
            return text
        task = {"description": f"Le {WORDS['question']}", "subagent_type": "researcher"}
        call = {"name": "task", "args": task, "id": f"t{uuid.uuid4().hex}"}
        return AIMessage(f"{text}, je délègue.", tool_calls=[call])

    # --- what Eve does ---

    def ask(self, agent: str, client: TestClient | None = None, **more: Any) -> httpx.Response:
        path = self.desk.path(agent, "stream")
        return (client or self.client).post(path, json=self.body(agent, **more))

    def body(self, agent: str, **more: Any) -> dict[str, Any]:
        if agent in ("rag", "analyst") and "thread_id" not in more:
            more["knowledge_base_ids"] = [str(self.base.id)]
        return self.desk.body(agent, f"Quel est le préavis du {WORDS['question']} ?", **more)

    def leaves(
        self,
        response: httpx.Response,
        agent: str,
        result: str,
        fields: set[str],
        limit: str | None = None,
    ) -> httpx.Response:
        """`response` is that of a run, or of a refused one, which must leave its entry."""
        assert response.status_code == (409 if result == "refused" else 200), response.text
        self.seen.append(response.text)
        self.logged(agent, result, fields, limit)
        return response

    def logged(self, agent: str, result: str, fields: set[str], limit: str | None = None) -> None:
        outcome = {"completed": "success", "refused": "denied", "stopped": "denied"}
        fields = fields | ({"agent_kind", "agent_version"} if agent == "configured" else set())
        fact = (self.targets[agent], outcome.get(result, "error"), result, limit, fields)
        self.facts.append(fact)

    def plan(self) -> dict[str, Any]:
        prepared = self.leaves(self.ask("analyst"), "analyst", "completed", ANALYST_RUN)
        return data_of(events_of(prepared), "plan")

    def spend(self) -> None:
        first = self.leaves(self.ask("rag"), "rag", "completed", RAG | COMPLETED)
        thread = {"thread_id": data_of(events_of(first), "metadata")["thread_id"]}
        for agent, more in (("rag", thread), ("configured", {})):
            self.leaves(self.ask(agent, **more), agent, "completed", RAG | COMPLETED)
        self.leaves(self.ask("assistant"), "assistant", "completed", ASSISTANT)
        self.leaves(approve(self.client, self.plan()), "analyst", "completed", CITED)

    def meet_the_limits(self) -> None:
        """Refused by each limit, then stopped on the way."""
        world, waiting, fields = self.world, self.plan(), MODEL | LIMIT
        self.limit(0)
        for agent in self.targets:
            self.leaves(self.ask(agent), agent, "refused", fields, "person")
        self.leaves(approve(self.client, waiting), "analyst", "refused", fields, "person")
        self.limit(None)
        world.set_spending_limits(world.acme, organization=REACHED)
        self.leaves(self.ask("rag"), "rag", "refused", fields, "organization")
        world.set_spending_limits(world.acme, organization=500 * DOLLAR)
        capped = self.browser(platform_monthly_cap_usd=REACHED / DOLLAR)
        self.leaves(self.ask("rag", capped), "rag", "refused", fields, "platform")
        for agent, more in (("assistant", ASSISTANT), ("analyst", ANALYST_RUN)):
            self.during = lambda: self.limit(0)
            self.leaves(self.ask(agent), agent, "stopped", more | LIMIT, "person")
            self.limit(None)

    def limit(self, micros: int | None) -> None:
        self.world.set_spending_limit(self.world.acme, self.eve, micros)

    def fail(self) -> None:
        """The provider, then the agent: their exceptions quote every text."""
        for agent, fields in (("rag", RAG), ("assistant", ASSISTANT)):
            self.during = raising(ModelConnectionError)
            more = fields | {"category"}
            self.leaves(self.ask(agent), agent, "provider_error", more)
            self.during = raising(RuntimeError)
            self.leaves(self.ask(agent), agent, "agent_error", fields)

    def lose_the_account(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """It cannot be read: nothing is called, so nothing is in the usage log. It cannot be
        settled: everything set aside is spent. It is exceeded, by more tokens than announced."""

        async def broken(*args: Any, **kwargs: Any) -> None:
            raising(OSError)()

        with monkeypatch.context() as patch:
            patch.setattr(spending, "_lock_platform", broken)
            assert self.ask("rag").status_code == 500
        with monkeypatch.context() as patch:
            patch.setattr(spending, "settle", broken)
            self.leaves(self.ask("rag"), "rag", "completed", RAG | COMPLETED)
        self.models.usage = (1_000_000, 50)
        exceeding = self.browser()  # the models it builds declare that usage
        self.leaves(self.ask("rag", exceeding), "rag", "completed", RAG | COMPLETED)

    async def close_the_page(self, agent: str, fields: set[str]) -> None:
        """While the model answers, which then fails for nobody."""
        world, blocked = self.world, Blocked(lambda messages: raising(ModelConnectionError)())
        models = FakeModels(default=blocked)
        app = create_test_app(
            world.clock, world.fake_google, models=models, embedder=world.embedder
        )
        path = self.desk.path(agent, "stream")
        async with app.router.lifespan_context(app):
            page = Page(app, world, path, self.body(agent), person=self.eve)
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(page.read)
                try:
                    await blocked.reached()
                    page.closed.set()
                    await page.over.wait()
                finally:
                    blocked.release.set()
        self.logged(agent, "interrupted", fields)


def raising(kind: type[Exception]) -> Callable[[], Any]:
    def during() -> None:
        raise failure(kind, QUOTED)

    return during


def change_the_limits(story: Story) -> list[tuple[Any, ...]]:
    """Eve may not; Alice changes two of the three limits, Bob the one of Eve, then takes it back.
    What it must leave: action, outcome, author, target, details."""
    world, eve = story.world, story.eve
    world.set_spending_limits(world.acme, organization=50 * DOLLAR, member=10 * DOLLAR, guest=0)
    alice, bob = (world.client_as(person, world.acme) for person in (world.alice, world.bob))
    amounts = {"organization_limit_usd": 500, "member_limit_usd": 20.5, "guest_limit_usd": 0}
    assert story.client.put(LIMITS, json=amounts).status_code == 403
    assert alice.put(LIMITS, json=amounts).status_code == 200
    for usd in (100, None):
        assert bob.put(member_limit(eve.id), json={"limit_usd": usd}).status_code == 204
    organization = {
        "from_organization_limit_micros": 50 * DOLLAR,
        "to_organization_limit_micros": 500 * DOLLAR,
        "from_member_limit_micros": 10 * DOLLAR,
        "to_member_limit_micros": 20_500_000,
    }
    of_eve = ("spending.member_limit_updated", "success", world.bob.id, str(eve.id))
    values = ((None, 100 * DOLLAR), (100 * DOLLAR, None))
    return [
        (
            "permission.denied",
            "denied",
            eve.id,
            str(world.acme),
            {"permission": "spending:manage"},
        ),
        (
            "spending.limits_updated",
            "success",
            world.alice.id,
            str(world.acme),
            organization,
        ),
        *(
            (
                *of_eve,
                {"user_id": str(eve.id), "from_limit_micros": before, "to_limit_micros": after},
            )
            for before, after in values
        ),
    ]


async def test_every_fact_is_logged_without_content(
    kb_world: World, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-19 (FR-22): the limits are changed, then the one of Eve; each agent answers, is refused by
    a limit, is stopped by one, fails, or loses its page; her account cannot be read, cannot be
    settled, or is exceeded. Each fact is in the log of Acme, with exactly the fields of the plan
    « Journal »; the costs add up to what she spent. No text of the story is in the audit and usage
    log, in a record of any logger at DEBUG, nor in the tables of the spending."""
    world, story = kb_world, Story(kb_world)
    start = len(world.audit(world.acme))
    caplog.set_level(logging.DEBUG)
    # SQLAlchemy sets its own logger to WARNING: its statements are captured only if enabled.
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")

    changes = change_the_limits(story)
    story.spend()
    story.meet_the_limits()
    story.fail()
    story.lose_the_account(monkeypatch)
    for agent, fields in (
        ("rag", RAG),
        ("configured", RAG),
        ("assistant", ASSISTANT),
        ("analyst", ANALYST_RUN),
    ):
        await story.close_the_page(agent, fields)
    gc.collect()  # an exception that nobody read would be logged now
    await anyio.lowlevel.checkpoint()

    entries = world.audit(world.acme)[start:]
    runs = [e for e in entries if e["action"] == "agent.run"]
    others = [e for e in entries if e["action"] != "agent.run"]
    decided = others.pop()
    assert (decided["action"], decided["details"]["decision"]) == (
        "agent.plan_decided",
        "approved",
    )
    assert [
        (e["action"], e["outcome"], e["actor_user_id"], e["target_id"], e["details"])
        for e in others
    ] == changes
    assert [
        (
            e["target_id"],
            e["outcome"],
            e["details"]["result"],
            e["details"].get("spending_limit"),
            set(e["details"]),
        )
        for e in runs
    ] == story.facts
    assert {e["actor_user_id"] for e in runs} == {story.eve.id}
    limited = [e["details"] for e in runs if "spending_limit" in e["details"]]
    assert {details["reason"] for details in limited} == {"spending_limit_reached"}
    costs = sum(e["details"].get("cost_micros", 0) for e in runs)
    assert costs == world.spending(world.acme)[story.eve.id] > 0
    assert world.audit(world.globex) == []

    # The texts went through the application; none is in a log. Nobody is given the search: the
    # model writes it with its understanding.
    for path in ("/api/knowledge-bases", "/api/configured-agents"):
        story.seen.append(story.client.get(path).text)
    given = [sent(messages) for messages in story.models.received]
    assert words_in("\n".join([*story.seen, *given]), WORDS) == {*WORDS} - {"search"}
    assert {"forge.agents", "sqlalchemy.engine.Engine", "asyncio"} <= {
        record.name for record in caplog.records
    }
    assert_no_content(world, caplog, WORDS)
    for event in ("spending_not_settled", "spending_above_reservation", "HiddenText: OSError"):
        assert event in caplog.text

    world.close()  # the applications' sessions end: Postgres's counts are final
    contexts = [
        (person.id, person.email, organization_id)
        for person in world.people.values()
        for organization_id in world.organizations.values()
    ]
    found = read_every_context(contexts)
    unseen = unseen_rows(found, live_row_counts(world.conn))
    for table in SPENDING_TABLES:
        assert found[table] and table not in unseen, table
        assert words_in("\n".join(found[table].values()), WORDS) == set(), table
