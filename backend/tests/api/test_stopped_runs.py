"""What a stopped answer leaves (spec 025, T004; FR-28, FR-29, AC-16): the call of the model is
cancelled and no other leaves; the next question goes on in the same conversation.

« Arrêter » is the page that closes its request. The server has no route for it.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGenerationChunk
from langchain_core.tools import tool
from pydantic import PrivateAttr

from app.agents.assistant import graph as assistant
from app.core.llm import ModelEntry
from tests.agents.bench import sent
from tests.api.analyst import Page
from tests.api.spending import COST, GEMINI, LOCAL, OUTPUT, QUESTION, USAGE, Desk
from tests.api.test_model_usage_log import WAIT_SECONDS
from tests.api.test_rag_agent import cited, messages_of, streamed_text
from tests.api.test_spending_runs import Script
from tests.conftest import create_test_app
from tests.factories import World
from tests.fakes.models import FakeEntryModel, FakeModels, Reply

ASSISTANT = "/api/agents/assistant/stream"
NOTICE = "Le délai de préavis est de trois mois."
CUT = "Quetzalcoatl"  # the model writes it, then waits for the person to stop
UNFINISHED = f"Le début {CUT} jamais la fin"
NEXT = "Et pour le bail ?"


class Writer(FakeEntryModel):
    """Stops writing right after `CUT`, until its call is cancelled."""

    _cancelled: asyncio.Event = PrivateAttr()

    async def _astream(self, *args: Any, **kwargs: Any) -> AsyncIterator[ChatGenerationChunk]:
        async for chunk in super()._astream(*args, **kwargs):
            if chunk.text != CUT:
                yield chunk
                continue
            try:
                yield chunk
                await asyncio.sleep(WAIT_SECONDS)
            except (asyncio.CancelledError, GeneratorExit):
                self._cancelled.set()
                raise
            raise AssertionError("the call was not cancelled")


class Writers(FakeModels):
    """`FakeModels` whose models are `Writer`; `cancelled`: a call was, while it wrote."""

    def __init__(self, reply: Script) -> None:
        super().__init__(default=reply, usage=USAGE)
        self.cancelled = asyncio.Event()

    def __call__(self, entry: ModelEntry) -> BaseChatModel:
        made = super().__call__(entry)
        assert isinstance(made, FakeEntryModel)
        model = Writer(model_id=entry.id, messages=made.messages)
        for name in ("_calls", "_received", "_compute", "_usage"):
            setattr(model, name, getattr(made, name))
        model._cancelled = self.cancelled
        return model


class Discussion:
    """The questions of Eve to one agent, in one conversation, with `answers` in order."""

    def __init__(self, desk: Desk, agent: str, *answers: Reply, **more: Any) -> None:
        self.desk, self.agent, self.more = desk, agent, more
        self.script = Script(*answers)
        self.models = Writers(self.script)
        world = desk.world
        self.app: FastAPI = create_test_app(
            world.clock, world.fake_google, models=self.models, embedder=world.embedder
        )

    def page(self, message: str, **options: Any) -> Page:
        body = self.desk.body(self.agent, message, **self.more)
        path = self.desk.path(self.agent, "stream")
        return Page(self.app, self.desk.world, path, body, person=self.desk.person, **options)

    async def ask(self, message: str = QUESTION) -> Page:
        """The whole answer, or what came before the person stopped it at `CUT`."""
        reached = asyncio.Event()

        def look(message_sent: dict[str, Any]) -> None:
            if CUT.encode() in message_sent.get("body", b""):
                reached.set()

        page = self.page(message, on_message=look)
        reading = asyncio.create_task(page.read())
        stop = asyncio.create_task(reached.wait())
        await asyncio.wait({reading, stop}, return_when=asyncio.FIRST_COMPLETED)
        page.closed.set()
        stop.cancel()
        await reading
        self.more = {"thread_id": thread_of(page)}
        return page


@pytest.fixture
def desk(kb_world: World) -> Desk:
    return Desk(kb_world)


@pytest.fixture
def notice(desk: Desk) -> str:
    """An answer that cites the only document."""
    document = desk.world.indexed_document(desk.world.contrats, [NOTICE])
    return cited(document.chunks[0], NOTICE)


def clock_request() -> AIMessage:
    """The assistant asks what time it is: a step that ends at once."""
    return AIMessage("", tool_calls=[{"name": "get_current_time", "args": {}, "id": "call-time"}])


def ended(page: Page) -> list[str]:
    return [name for name, _ in page.events if name in ("final", "error", "done")]


async def stopped(page: Page, reached: asyncio.Event) -> Page:
    """The page, closed by the person once `reached`."""
    reading = asyncio.create_task(page.read())
    await asyncio.wait_for(reached.wait(), timeout=WAIT_SECONDS)
    page.closed.set()
    return await reading


def thread_of(page: Page) -> str:
    return str(dict(page.events)["metadata"]["thread_id"])


async def test_assistant_goes_on_after_a_stop_inside_a_tool(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-16: stopped while a tool works, next to another one already over, the assistant answers
    the next question of the same conversation. The tool is not started again, and every request
    for a tool has its answer: a provider refuses a history without them."""
    started, cancelled = asyncio.Event(), asyncio.Event()
    runs: list[str] = []

    @tool
    async def long_search(topic: str) -> str:
        """Search for a long time."""
        runs.append(topic)
        started.set()
        try:
            await asyncio.sleep(WAIT_SECONDS)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return "never"

    @tool
    async def short_search(topic: str) -> str:
        """Search at once."""
        runs.append(topic)
        return "found"

    monkeypatch.setattr(assistant, "TOOLS", [long_search, short_search])
    asked = AIMessage(
        "Je cherche.",
        tool_calls=[
            {"name": "short_search", "args": {"topic": "short"}, "id": "call-short"},
            {"name": "long_search", "args": {"topic": "long"}, "id": "call-long"},
        ],
    )

    def reply(messages: list[BaseMessage]) -> AIMessage | str:
        return "Voici la suite." if "Et ensuite ?" in sent(messages) else asked

    models = FakeModels(default=reply)
    app = create_test_app(world.clock, world.fake_google, models=models)

    async with app.router.lifespan_context(app):
        first = await stopped(Page(app, world, ASSISTANT, {"message": "Cherche"}), started)
        assert cancelled.is_set() and len(models.calls) == 1
        body: dict[str, Any] = {"message": "Et ensuite ?", "thread_id": thread_of(first)}
        second = await Page(app, world, ASSISTANT, body).read()
        third = await Page(app, world, ASSISTANT, {**body, "message": "Merci"}).read()

    for page in (second, third):
        assert ended(page) == ["done"]
        assert streamed_text(page.events) == "Voici la suite."
    assert sorted(runs) == ["long", "short"]
    assert len(models.calls) == 3
    for received in models.received[1:]:
        kinds = [type(message).__name__ for message in received[1:5]]
        assert kinds == ["HumanMessage", "AIMessage", "ToolMessage", "ToolMessage"]
        answers = [m for m in received if isinstance(m, ToolMessage)]
        assert {m.tool_call_id for m in answers} == {"call-short", "call-long"}


async def test_assistant_does_not_know_the_text_it_was_writing(desk: Desk) -> None:
    """AC-16: the question and the finished step stay in the memory, never the text that was cut,
    though the person read its beginning."""
    chat = Discussion(desk, "assistant", clock_request(), UNFINISHED, "Voici la suite.")

    async with chat.app.router.lifespan_context(chat.app):
        cut = await chat.ask()
        assert chat.models.cancelled.is_set() and len(chat.models.calls) == 2
        following = await chat.ask(NEXT)

    assert CUT in streamed_text(cut.events) and ended(cut) == []
    assert ended(following) == ["done"] and streamed_text(following.events) == "Voici la suite."
    received = chat.models.received[-1]
    assert [type(message).__name__ for message in received[1:]] == [
        "HumanMessage",
        "AIMessage",
        "ToolMessage",
        "HumanMessage",
    ]
    assert QUESTION in sent(received) and NEXT in sent(received)
    assert CUT not in sent(received) and "Le début" not in sent(received)


@pytest.mark.parametrize("agent", ["rag", "configured"])
async def test_stopped_answer_from_documents_leaves_nothing(
    desk: Desk, notice: str, agent: str
) -> None:
    """AC-16: stopped while it writes, the exchange is not saved: the next question is the first
    one of the conversation for the agent, which has nothing to put it back in context."""
    chat = Discussion(desk, agent, UNFINISHED, notice)

    async with chat.app.router.lifespan_context(chat.app):
        cut = await chat.ask()
        thread_id = thread_of(cut)
        assert chat.models.cancelled.is_set() and len(chat.models.calls) == 1
        assert messages_of(desk.world, desk.person, thread_id) == []
        following = await chat.ask(NEXT)

    assert CUT in streamed_text(cut.events) and ended(cut) == []
    assert thread_of(following) == thread_id and ended(following) == ["final", "done"]
    assert chat.script.steps == ["answer", "answer"]
    received = sent(chat.models.received[-1])
    assert NEXT in received and QUESTION not in received and CUT not in received
    stored = messages_of(desk.world, desk.person, thread_id)
    assert [row["content"] for row in stored] == [
        NEXT,
        "Le délai de préavis est de trois mois [1].",
    ]


@pytest.mark.parametrize("model_id", [GEMINI, LOCAL])
@pytest.mark.parametrize("agent", ["assistant", "rag", "configured"])
async def test_stop_counts_the_maximum_of_the_call(
    desk: Desk, notice: str, agent: str, model_id: str
) -> None:
    """AC-16 (D9): the calls that ended count for what they cost, the one that was cut for the most
    it could cost, and no other leaves; a free model costs nothing."""
    before: list[Reply] = [clock_request()] if agent == "assistant" else [notice]
    chat = Discussion(desk, agent, *before, UNFINISHED, model_id=model_id)

    async with chat.app.router.lifespan_context(chat.app):
        if agent != "assistant":
            assert ended(await chat.ask()) == ["final", "done"]
        cut = await chat.ask(NEXT)

    assert CUT in streamed_text(cut.events) and chat.models.cancelled.is_set()
    steps = ["answer", "answer"] if agent == "assistant" else ["answer", "contextualize", "answer"]
    assert chat.script.steps == steps
    logged = desk.last_run()["details"]
    assert logged["result"] == "interrupted"
    if model_id == LOCAL:
        assert desk.reservations() == [] and desk.used == {} and logged["cost_micros"] == 0
        return
    counted = [(amount, spent) for amount, spent in desk.reservations() if spent != COST]
    ((most, spent),) = counted
    assert spent == most > OUTPUT
    assert desk.used == {desk.person.id: most + COST * (len(steps) - 1)}
    assert logged["cost_micros"] == most + COST  # of this answer alone: one call ended before
