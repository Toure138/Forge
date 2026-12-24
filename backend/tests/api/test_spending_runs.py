"""The calls of a run, once it is open (spec 013, T010 to T013; plan « Conception par agent »): who
pays for them, what a limit reached on the way changes, and what stays counted when the cost of a
call is not known.

A model that declares no usage keeps its whole reservation: that is how a budget runs out here.
"""

import asyncio
import json
import threading
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from langchain_core.language_models.chat_models import generate_from_stream
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGenerationChunk, ChatResult

from app.agents.rag.prompts import (
    CONTEXTUALIZE_PROMPT,
    REPHRASE_PROMPT,
    answer_bytes,
    rephrase_messages,
)
from app.agents.registry import AGENTS
from app.core.llm import input_bytes, reserved_micros
from app.services import spending
from tests.api.analyst import Worker, approve, data_of
from tests.api.spending import COST, GEMINI, LOCAL, OUTPUT, QUESTION, USAGE, Desk
from tests.api.test_conversations import sse_events
from tests.api.test_model_usage_log import WAIT_SECONDS
from tests.api.test_rag_agent import cited, run_result, stream_until_disconnect, streamed_text
from tests.conftest import create_test_app
from tests.factories import World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeEntryModel, FakeModels, Reply, gemini_refusal

NOTICE = "Le délai de préavis est de trois mois."
DEPOSIT = "Le montant de la caution est de mille euros."
FOLLOW_UP = "Et pour le bail ?"
NOT_FOUND = "[NOT_FOUND] Rien trouvé."
ONE = {"rag_top_k": 1}  # one passage per search: the second one brings another passage
CAPPED = AGENTS["rag"].capped(TEST_CATALOG.require(GEMINI))
SLACK = 10_000  # less than any call
UNREACHED = 10**9
MODES = ["invoke", "stream"]

# What the internal steps answer, by the step their instructions tell.
STEPS: dict[str, tuple[str, Reply]] = {
    CONTEXTUALIZE_PROMPT: ("contextualize", "Quel est le délai de préavis du bail ?"),
    REPHRASE_PROMPT: ("rephrase", "Quel est le montant de la caution ?"),
    "You research one question": ("sub-agent", "Trois mois"),
}


class Script:
    """A fake model that answers `answers` in order (the last one again and again), apart from the
    internal steps; `steps`: what it was asked for."""

    def __init__(self, *answers: Reply) -> None:
        self.answers = list(answers)
        self.steps: list[str] = []

    def __call__(self, messages: list[BaseMessage]) -> Reply:
        system = str(messages[0].content)
        for instructions, (step, reply) in STEPS.items():
            if instructions in system:
                self.steps.append(step)
                return reply
        self.steps.append("answer")
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def delegation(text: str) -> AIMessage:
    task = {"description": "Cherche le préavis", "subagent_type": "researcher"}
    call = {"name": "task", "args": task, "id": f"t{uuid.uuid4().hex}"}
    return AIMessage(text, tool_calls=[call])


@pytest.fixture
def desk(kb_world: World) -> Desk:
    return Desk(kb_world)


@pytest.fixture
def notice(desk: Desk) -> str:
    """An answer that cites the notice period, the first of two documents."""
    found = desk.world.indexed_document(desk.world.contrats, [NOTICE])
    desk.world.indexed_document(desk.world.contrats, [DEPOSIT])
    return cited(found.chunks[0], NOTICE)


def thread_of(response: httpx.Response, mode: str) -> dict[str, str]:
    assert response.status_code == 200, response.text
    if mode == "invoke":
        return {"thread_id": response.json()["thread_id"]}
    return {"thread_id": dict(sse_events(response.text))["metadata"]["thread_id"]}


# --- who pays ---


@pytest.mark.parametrize("agent", ["rag", "configured", "assistant"])
def test_free_model_and_search_ignore_the_limit(desk: Desk, notice: str, agent: str) -> None:
    """AC-6 (FR-8): with nothing left, a model of the platform answers, and the direct search too;
    no account is opened."""
    world = desk.world
    world.set_spending_limit(world.acme, desk.person, 0)
    models = FakeModels(default=lambda messages: notice, usage=USAGE)
    eve = world.client_as(desk.person, world.acme, models=models)

    assert desk.ask(eve, agent).status_code == 409
    answered = desk.ask(eve, agent, model_id=LOCAL)
    found = eve.post(
        "/api/knowledge-bases/search",
        json={"query": QUESTION, "knowledge_base_ids": [str(world.contrats.id)]},
    )

    assert answered.status_code == 200 and "event: error" not in answered.text, answered.text
    assert set(models.calls) == {LOCAL}
    assert found.status_code == 200 and len(found.json()["hits"]) == 2
    assert desk.used == {} and desk.reservations() == []


RAG_STEPS = ["answer", "contextualize", "answer", "rephrase", "answer"]


@pytest.mark.parametrize(
    ("agent", "steps"),
    [
        ("rag", RAG_STEPS),
        ("configured", RAG_STEPS),
        ("assistant", ["answer", "sub-agent", "answer", "answer"]),
        ("analyst", ["understand", "select", "read", "read", "write"]),
    ],
)
def test_every_call_is_counted_for_the_asker(
    desk: Desk, notice: str, agent: str, steps: list[str]
) -> None:
    """AC-4 (FR-6, FR-7): two messages, the internal steps included, or a plan and its approval:
    what Eve and Acme spent is exactly the cost of the calls, one reservation each, except for an
    analysis, which has a single one; nothing for Carole, who shares the agent."""
    answers = (notice, NOT_FOUND, "Mille euros.")
    if agent == "assistant":
        answers = (delegation("Je délègue. "), "Trois mois.", "De rien.")  # type: ignore[assignment]
    script, worker = Script(*answers), Worker()
    models = FakeModels(default=worker if agent == "analyst" else script, usage=USAGE)
    world = desk.world
    eve = world.client_as(desk.person, world.acme, models=models, settings=ONE)

    first = desk.ask(eve, agent)
    if agent == "analyst":
        followed = approve(eve, data_of(sse_events(first.text), "plan"))
    else:
        followed = desk.ask(eve, agent, message=FOLLOW_UP, **thread_of(first, "stream"))

    assert followed.status_code == 200 and "event: error" not in followed.text, followed.text
    assert script.steps + worker.stages == steps
    assert desk.used == {desk.person.id: len(steps) * COST}
    alone = [COST, COST, 3 * COST] if agent == "analyst" else [COST] * len(steps)
    assert [spent for _, spent in desk.reservations()] == alone


# --- a limit reached on the way ---


@pytest.mark.parametrize("mode", MODES)
def test_rag_skips_optional_steps(desk: Desk, notice: str, mode: str) -> None:
    """AC-9 (FR-12): with enough for the answer alone, a follow-up question gets a whole answer,
    without its rewriting; an answer « not found » stands, without another wording, or with it but
    without a second answer."""
    world, script = desk.world, Script(notice, notice, NOT_FOUND, NOT_FOUND, "Jamais")
    eve = world.client_as(desk.person, world.acme, models=FakeModels(default=script), settings=ONE)

    def leave(message: str, history: list[tuple[str, str]], more: int = 0) -> None:
        opening = reserved_micros(CAPPED, answer_bytes(message, history))
        used = desk.used.get(desk.person.id, 0)
        world.set_spending_limits(world.acme, member=used + opening + more + SLACK)

    def asked(message: str, **more: Any) -> tuple[str, dict[str, Any], list[str]]:
        script.steps.clear()
        response = desk.ask(eve, "rag", mode, message, **more)
        assert response.status_code == 200 and "event: error" not in response.text, response.text
        _, output, rag = run_result(response, mode)
        return output, rag, list(script.steps)

    first = desk.ask(eve, "rag", mode)
    leave(FOLLOW_UP, [(QUESTION, "Le délai de préavis est de trois mois.")])
    output, rag, steps = asked(FOLLOW_UP, **thread_of(first, mode))
    assert steps == ["answer"]
    assert (output, rag["outcome"], rag["truncated"]) == (
        "Le délai de préavis est de trois mois [1].",
        "answered",
        False,
    )

    leave(QUESTION, [])
    output, rag, steps = asked(QUESTION)
    assert (steps, output, rag["outcome"]) == (["answer"], "Rien trouvé.", "not_found")

    leave(QUESTION, [], reserved_micros(CAPPED, input_bytes(rephrase_messages(QUESTION))))
    output, rag, steps = asked(QUESTION)
    assert steps == ["answer", "rephrase"]
    assert (output, rag["outcome"]) == ("Rien trouvé.", "not_found")


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(
    ("room", "steps"),
    [(60_000, ["answer"]), (100_000, ["answer", "sub-agent"])],
    ids=["in the sub-agent", "after it"],
)
def test_assistant_stops_between_calls_and_goes_on(
    desk: Desk, mode: str, room: int, steps: list[str]
) -> None:
    """AC-9 (FR-12): nothing is left for the next call: `assistant` stops there. What it wrote for
    this message stays, with « incomplete », and it is no error. Once the limit is raised, the
    conversation goes on."""
    world = desk.world
    script = Script(delegation("Je délègue."), delegation(""), "La suite.")
    models = FakeModels(default=script)
    eve = world.client_as(desk.person, world.acme, models=models)

    def stopped(expected: str, **thread: str) -> dict[str, str]:
        response = desk.ask(eve, "assistant", mode, **thread)
        assert response.status_code == 200, response.text
        if mode == "invoke":
            body = response.json()
            assert (body["output"], body["incomplete"]) == (expected, "spending_limit")
        else:
            events = sse_events(response.text)
            assert streamed_text(events) == expected
            told = {
                "code": "spending_limit_reached",
                "spending": desk.refusal("person")["spending"],
            }
            assert events[-2:] == [("notice", told), ("done", {})]
            assert "error" not in dict(events)
        entry = desk.last_run()
        assert (entry["outcome"], entry["details"]["result"]) == ("denied", "stopped")
        return thread_of(response, mode)

    world.set_spending_limits(world.acme, member=room)
    thread = stopped("Je délègue.")
    assert script.steps == steps
    assert desk.used[desk.person.id] <= room

    # Stopped before any text of this message: the one of the previous message is not given again.
    world.set_spending_limits(world.acme, member=desk.used[desk.person.id] + 70_000)
    stopped("", **thread)

    world.set_spending_limits(world.acme, member=UNREACHED)
    resumed = desk.ask(eve, "assistant", mode, "Continue", **thread)
    assert resumed.status_code == 200 and "event: error" not in resumed.text, resumed.text
    if mode == "invoke":
        assert (resumed.json()["output"], resumed.json()["incomplete"]) == ("La suite.", None)
    else:
        assert streamed_text(sse_events(resumed.text)) == "La suite."
        assert "notice" not in dict(sse_events(resumed.text))
    given = models.received[-1]
    calls = {call["id"] for m in given if isinstance(m, AIMessage) for call in m.tool_calls}
    results = {m.tool_call_id for m in given if isinstance(m, ToolMessage)}
    assert len(calls) == 2 and calls == results  # what a provider requires


class TwoSubAgents(FakeEntryModel):
    """Writes, then delegates two tasks at once. The sub-agent that is paid answers only after the
    other one was refused, and long after: whatever would cut it has the time to do so."""

    refused: asyncio.Event

    async def _astream(
        self, messages: list[BaseMessage], *args: Any, **kwargs: Any
    ) -> AsyncIterator[ChatGenerationChunk]:
        if "You research one question" in str(messages[0].content):
            await asyncio.wait_for(self.refused.wait(), WAIT_SECONDS)
            await asyncio.sleep(0.3)
        async for chunk in super()._astream(messages, *args, **kwargs):
            yield chunk

    async def _agenerate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> Any:
        chunks = [chunk async for chunk in self._astream(messages, *args, **kwargs)]
        return generate_from_stream(iter(chunks))


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("goes_on", [False, True], ids=["it is over", "it wants another call"])
def test_refusal_lets_the_other_sub_agent_finish_its_call(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, mode: str, goes_on: bool
) -> None:
    """AC-9 (FR-12): two sub-agents call at the same time, with enough for one: the call that left
    ends and counts for its real cost; then `assistant` stops, even though what that call gave back
    would pay for another one. What is written stays, and the conversation goes on."""
    world, refused = desk.world, asyncio.Event()
    reserve = spending.reserve

    async def told(*args: Any, **kwargs: Any) -> None:
        try:
            await reserve(*args, **kwargs)
        except spending.SpendingRefused:
            refused.set()
            raise

    monkeypatch.setattr(spending, "reserve", told)
    both = delegation("Je délègue.")
    both.tool_calls += delegation("").tool_calls
    script = Script(both, "La suite.")
    listing = AIMessage("", tool_calls=[{"name": "ls", "args": {"path": "/"}, "id": "l1"}])

    def answer(messages: list[BaseMessage]) -> Reply:
        reply = script(messages)
        return listing if goes_on and script.steps[-1] == "sub-agent" else reply

    model = TwoSubAgents(model_id=GEMINI, messages=iter(()), refused=refused)
    model._compute, model._usage = answer, USAGE
    eve = world.client_as(desk.person, world.acme, models=lambda _entry: model)  # type: ignore[arg-type]
    world.set_spending_limits(world.acme, member=60_000)

    response = desk.ask(eve, "assistant", mode)

    assert refused.is_set() and script.steps == ["answer", "sub-agent"]
    if mode == "invoke":
        body = response.json()
        assert (body["output"], body["incomplete"]) == ("Je délègue.", "spending_limit")
    else:
        events = sse_events(response.text)
        assert streamed_text(events) == "Je délègue."
        told_limit = {
            "code": "spending_limit_reached",
            "spending": desk.refusal("person")["spending"],
        }
        assert events[-2:] == [("notice", told_limit), ("done", {})]
    assert [spent for _, spent in desk.reservations()] == [COST, COST]
    assert desk.used == {desk.person.id: 2 * COST}
    details = desk.last_run()["details"]
    assert (details["result"], details["cost_micros"]) == ("stopped", 2 * COST)

    thread = thread_of(response, mode)
    resumed = desk.ask(eve, "assistant", "invoke", "Continue", **thread)
    assert (resumed.status_code, resumed.json()["output"]) == (200, "La suite."), resumed.text
    assert resumed.json()["incomplete"] is None


def test_account_lost_on_the_way_is_an_error(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-10: an account that cannot be used any more is no limit reached: `agent_error`."""
    world, script = desk.world, Script(delegation("Je délègue."), "Jamais")
    reserve = spending.reserve
    calls: list[int] = []

    async def fails(*args: Any, **kwargs: Any) -> None:
        calls.append(1)
        if len(calls) > 1:
            raise OSError("no database")
        await reserve(*args, **kwargs)

    monkeypatch.setattr(spending, "reserve", fails)
    eve = world.client_as(desk.person, world.acme, models=FakeModels(default=script))
    events = sse_events(desk.ask(eve, "assistant").text)
    assert script.steps == ["answer"]
    assert dict(events)["error"]["code"] == "agent_error" and "notice" not in dict(events)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("text", ["Trois mois", ""], ids=["cut", "empty"])
def test_answer_cut_by_its_length_says_so(desk: Desk, notice: str, text: str, mode: str) -> None:
    """FR-13: `rag` in its result, `assistant` by a notice or `incomplete`; for `assistant`, only
    its last call counts, not one that it went on after."""
    cut = AIMessage(text, response_metadata={"finish_reason": "MAX_TOKENS"})
    world = desk.world

    def answered(agent: str, *replies: Reply) -> httpx.Response:
        models = FakeModels(default=Script(*replies), usage=USAGE)
        response = desk.ask(world.client_as(desk.person, world.acme, models=models), agent, mode)
        assert response.status_code == 200 and "event: error" not in response.text, response.text
        return response

    _, _, rag = run_result(answered("rag", cut), mode)
    assert rag["truncated"] is True

    went_on = delegation("Je délègue.")
    went_on.response_metadata = {"finish_reason": "MAX_TOKENS"}
    for replies, expected in (((cut,), True), ((went_on, "Trois mois."), False)):
        response = answered("assistant", *replies)
        if mode == "invoke":
            assert response.json()["incomplete"] == ("max_output" if expected else None)
        else:
            events = sse_events(response.text)
            assert (("notice", {"code": "answer_truncated"}) in events) is expected
            assert events[-1] == ("done", {})


# --- a cost that is not known ---


class ClosedPage(FakeEntryModel):
    """Writes a first fragment, with a partial usage, then hangs until the person goes away:
    `entered` is set once the fragment is received."""

    entered: threading.Event

    async def _astream(self, *args: Any, **kwargs: Any) -> AsyncIterator[ChatGenerationChunk]:
        usage = {"input_tokens": 1_000, "output_tokens": 1, "total_tokens": 1_001}
        yield ChatGenerationChunk(message=AIMessageChunk("Trois", usage_metadata=usage))
        self.entered.set()
        await asyncio.sleep(WAIT_SECONDS)

    async def _agenerate(self, *args: Any, **kwargs: Any) -> ChatResult:
        """For the Analyst, which does not stream its calls: hangs before any answer."""
        self.entered.set()
        await asyncio.sleep(WAIT_SECONDS)
        raise AssertionError("the page was not closed")


@pytest.mark.parametrize("agent", ["rag", "configured", "assistant"])
@pytest.mark.parametrize("case", ["unknown", "closed", "refused", "crashed"])
async def test_unknown_cut_refused_and_crashed_calls(
    desk: Desk, notice: str, monkeypatch: pytest.MonkeyPatch, agent: str, case: str
) -> None:
    """AC-5 (FR-7, FR-15): the most of the call for an answer that does not say what it used and
    for a page closed meanwhile; nothing for a key that the provider refuses; the whole
    reservation when the server stops before it settles anything."""
    world = desk.world
    models = FakeModels(default=lambda messages: notice)
    if case == "closed":
        model = ClosedPage(model_id=GEMINI, messages=iter(()), entered=threading.Event())
        app = create_test_app(
            world.clock, world.fake_google, models=lambda _entry: model, embedder=world.embedder
        )
        body, path = json.dumps(desk.body(agent)).encode(), desk.path(agent, "stream")
        await stream_until_disconnect(app, world, desk.person, path, body, model.entered)
        assert desk.last_run()["details"]["result"] == "interrupted"
    else:
        if case == "refused":
            models = FakeModels(by_model={GEMINI: gemini_refusal(401)})
        if case == "crashed":

            async def never(*args: Any, **kwargs: Any) -> bool:
                raise OSError("the server is gone")

            monkeypatch.setattr(spending, "settle", never)
        response = desk.ask(world.client_as(desk.person, world.acme, models=models), agent)
        assert ("model_unavailable" in response.text) is (case == "refused")

    ((reserved, spent),) = desk.reservations()
    assert reserved > OUTPUT
    assert spent == {"unknown": reserved, "closed": reserved, "refused": 0, "crashed": None}[case]
    assert desk.used == {desk.person.id: 0 if case == "refused" else reserved}
