"""What a request for a proposal costs, and how it stops (spec 021, T010, T011 and T015; plan P5 to
P7; FR-4, FR-15, FR-23 to FR-26; AC-12 to AC-15)."""

from collections.abc import Callable
from typing import Any

import anyio
import pytest
from langchain_core.exceptions import ModelAuthenticationError, ModelConnectionError
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.messages.ai import UsageMetadata

from app.agents.blocks import limits
from app.agents.proposal.answer import AnswerNeed
from app.core.llm import input_bytes
from app.core.llm.costs import INPUT_MARGIN_TOKENS
from app.schemas.workflow_proposals import MAX_NEED_LENGTH
from app.services import workflows
from tests.api.analyst import CLAUDE, GEMINI, allow, data_of, events_of
from tests.api.proposals import (
    BAD,
    GOOD,
    MAXIMUM,
    OPTIONS,
    Counter,
    answering,
    logged,
    names,
)
from tests.api.spending import COST, OUTPUT, USAGE, spend
from tests.api.test_analyst_runs import Blocked
from tests.factories import World
from tests.fakes.catalog import TEST_CATALOG, retired
from tests.fakes.models import FakeModels


def test_refusals_come_before_any_call(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-13 (FR-24): the model, the maximum she agreed to, the number of workflows, then the
    budget: each refusal hides the next ones. No call, nothing set aside, one entry each."""
    monkeypatch.setattr(workflows, "MAX_WORKFLOWS", 1)
    world, counter, models = kb_world, Counter(kb_world), answering(GOOD)
    workflow = world.workflow(world.carole, [world.contrats])
    world.set_spending_limits(world.acme, member=MAXIMUM - 1)
    carole = counter.client(models)
    less = {"max_cost_usd": (MAXIMUM - 1) / 1_000_000}

    def refused(status: int, code: str, **fields: Any) -> dict[str, Any]:
        answer = counter.ask(carole, **fields)
        assert (answer.status_code, answer.json()["code"]) == (status, code), answer.text
        told: dict[str, Any] = answer.json()
        return told

    refused(403, "model_not_allowed", model_id=CLAUDE, **less)
    refused(409, "proposal_cost_changed", **less)
    refused(409, "too_many_workflows")
    world.execute(world.acme, "DELETE FROM workflows WHERE id = %s", workflow.id)
    told = refused(409, "spending_limit_reached")["spending"]
    assert (told["limit"], told["needed_usd"]) == ("person", MAXIMUM / 1_000_000)
    assert told["available_usd"] == (MAXIMUM - 1) / 1_000_000

    counter.nothing_was_paid(models)
    entries = [logged(counter.person, "refused", "denied", 0) for _ in range(4)]
    entries[0] |= {"model_id": CLAUDE, "provider": "anthropic"}
    codes = ("model_not_allowed", "proposal_cost_changed", "too_many_workflows")
    for entry, code in zip(entries, (*codes, "spending_limit_reached"), strict=True):
        entry["reason"] = code
    entries[3]["spending_limit"] = "person"
    assert counter.journal() == entries

    # With room for one more workflow and enough budget, the same request goes.
    world.set_spending_limits(world.acme, member=MAXIMUM)
    assert data_of(events_of(counter.ask(carole)), "final")["outcome"] == "proposal"


def test_guest_without_budget_gets_the_same_answer(kb_world: World) -> None:
    """AC-13: the permission comes first. The answer to Dave, a Guest, tells neither his budget nor
    the models."""
    world, models = kb_world, answering(GOOD)
    counter = Counter(world, world.dave)
    dave = counter.client(models)
    answers = [counter.ask(dave)]
    world.set_spending_limits(world.acme, guest=0)
    answers += [counter.ask(dave), counter.ask(dave, model_id=CLAUDE)]
    assert [(a.status_code, a.json()) for a in answers] == [(403, answers[0].json())] * 3
    assert answers[0].json()["code"] == "permission_denied"
    counter.nothing_was_paid(models)


def test_model_withdrawn(kb_world: World) -> None:
    """AC-14 (FR-4): the model shown is taken out of those of Acme, or of the catalog, before she
    sends: refused, no other takes its place."""
    world, counter, models = kb_world, Counter(kb_world), answering(GOOD)
    allow(world, GEMINI, CLAUDE)
    carole = counter.client(models)
    offered = [offer["model"]["id"] for offer in carole.get(OPTIONS).json()["models"]]
    assert set(offered) == {GEMINI, CLAUDE}
    allow(world, CLAUDE)
    assert counter.ask(carole).json()["code"] == "model_not_allowed"
    allow(world, GEMINI, CLAUDE)
    without = counter.client(models, catalog=retired(TEST_CATALOG, GEMINI))
    assert counter.ask(without).status_code in (403, 409)
    counter.nothing_was_paid(models)
    assert [entry["result"] for entry in counter.journal()] == ["refused"] * 2


def test_two_dearest_answers_stay_under_the_maximum(kb_world: World) -> None:
    """AC-12 (FR-23): the longest need once escaped, and a model that uses all that each call may
    use, twice. What is billed is what is counted, never more than what was shown."""
    counter, billed = Counter(kb_world), []

    def greedy(messages: list[BaseMessage]) -> AIMessage:
        given = input_bytes(messages, [AnswerNeed]) + INPUT_MARGIN_TOKENS
        billed.append(given + OUTPUT)
        usage = UsageMetadata(
            input_tokens=given, output_tokens=OUTPUT // 2, total_tokens=given + OUTPUT // 2
        )
        return BAD.model_copy(update={"usage_metadata": usage})

    carole = counter.client(FakeModels(default=greedy))
    shown = carole.get(OPTIONS).json()["models"][0]["max_cost_usd"]
    counter.ask(carole, need='"' * MAX_NEED_LENGTH, max_cost_usd=shown)
    assert len(billed) == 2
    assert counter.used == sum(billed) == MAXIMUM == round(shown * 1_000_000)


@pytest.mark.parametrize(("replies", "calls"), [((GOOD,), 1), ((BAD, GOOD), 2)])
def test_rest_is_given_back(kb_world: World, replies: tuple[AIMessage, ...], calls: int) -> None:
    """AC-12 (FR-23): both calls are set aside at once; what did not serve is given back."""
    counter = Counter(kb_world)
    spend(kb_world, kb_world.acme, counter.person, 7)
    counter.ask(counter.client(answering(*replies)))
    assert counter.reservations() == [(MAXIMUM, calls * COST)]
    assert counter.used == calls * COST + 7


# --- down, slow, or not permitted any more ---


def test_provider_down_is_tried_twice(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-14 (FR-15): a second call, of the same model; then the page is told to try again, without
    a technical detail. A call that never told what it used counts for its most."""
    monkeypatch.setattr(limits, "RETRY_PAUSE", limits.RETRY_PAUSE * 0)
    counter = Counter(kb_world)
    allow(kb_world, GEMINI, CLAUDE)
    models = FakeModels(by_model={GEMINI: ModelConnectionError("host 10.0.0.7 is down")})
    response = counter.ask(counter.client(models))
    events = events_of(response)
    assert names(events) == ["metadata", "error", "done"]
    assert data_of(events, "error")["code"] == "model_unavailable"
    assert "10.0.0.7" not in response.text
    assert models.calls == [GEMINI] * 2
    (entry,) = counter.journal()
    assert (entry["result"], entry["category"], entry["model_calls"]) == ("failed", "connection", 2)
    assert (entry["input_tokens"], entry["output_tokens"]) == (None, None)
    assert 2 * OUTPUT < entry["cost_micros"] <= MAXIMUM
    assert counter.used == entry["cost_micros"]


def test_refused_key_is_tried_once(kb_world: World) -> None:
    """AC-14 (FR-15): it would be refused again."""
    counter = Counter(kb_world)
    models = FakeModels(by_model={GEMINI: ModelAuthenticationError("key canary refused")})
    response = counter.ask(counter.client(models))
    assert data_of(events_of(response), "error")["code"] == "model_unavailable"
    assert "canary" not in response.text
    assert models.calls == [GEMINI]
    (entry,) = counter.journal()
    assert (entry["result"], entry["category"]) == ("failed", "authentication")


def test_too_slow(kb_world: World) -> None:
    """AC-14 (FR-26): five minutes in all. A first answer that comes too late and cannot be used
    is not followed by another call."""
    counter = Counter(kb_world)

    def slow(messages: list[BaseMessage]) -> AIMessage:
        kb_world.clock.advance(minutes=5)
        return BAD

    models = FakeModels(default=slow, usage=USAGE)
    events = events_of(counter.ask(counter.client(models)))
    assert data_of(events, "error")["code"] == "model_unavailable"
    assert models.calls == [GEMINI]
    expected = logged(counter.person, "failed", "error", 1, category="timeout")
    assert counter.journal() == [expected]


Break = Callable[[Any], None]


@pytest.mark.parametrize("how", ["close", "cancel"])
@pytest.mark.parametrize("call", [1, 2])
async def test_closed_page_counts_the_cut_call(kb_world: World, call: int, how: str) -> None:
    """AC-15 (FR-25): Carole stops or closes the page, or the server cancels the request, while the
    model writes its first or its second answer. No other call leaves, nothing is shown; the call
    that was cut counts for its most, the rest is given back, and « stopped » is logged once."""
    counter = Counter(kb_world)
    blocked = Blocked(lambda messages: GOOD)
    models = FakeModels(usage=USAGE)

    def reply(messages: list[BaseMessage]) -> AIMessage:
        return BAD if len(models.calls) < call else blocked(messages)

    models.default = reply
    app = counter.app(models)
    async with app.router.lifespan_context(app):
        page = counter.page(app)
        with anyio.CancelScope() as server:
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(page.read)
                try:
                    await blocked.reached()
                    if how == "close":
                        page.closed.set()
                        await page.over.wait()  # while the model still writes
                    else:
                        server.cancel()
                finally:
                    if how == "close":
                        blocked.release.set()
    # Released once the request is cancelled: the call can no longer tell what it used.
    blocked.release.set()
    assert "event: final" not in page.text and "event: error" not in page.text
    assert len(models.calls) == call
    (entry,) = counter.journal()
    assert (entry["result"], entry["outcome"], entry["model_calls"]) == ("stopped", "error", call)
    before = (call - 1) * COST
    assert before + OUTPUT < entry["cost_micros"] < MAXIMUM - OUTPUT + before
    assert counter.reservations() == [(MAXIMUM, entry["cost_micros"])]
    assert counter.used == entry["cost_micros"]


async def test_page_gone_before_the_first_event(kb_world: World) -> None:
    """AC-15: nothing was asked, and everything is given back."""
    counter, models = Counter(kb_world), answering(GOOD)

    def gone(message: dict[str, Any]) -> None:
        raise OSError("the client went away")

    app = counter.app(models)
    async with app.router.lifespan_context(app):
        with pytest.raises(BaseException):  # noqa: B017 - whatever the server makes of it
            await counter.page(app, on_message=gone).read()
    assert models.calls == []
    assert counter.reservations() == [(MAXIMUM, 0)]
    assert counter.journal() == [logged(counter.person, "stopped", "error", 0)]
