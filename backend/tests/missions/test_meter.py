"""The limits of a passage, held before each call (spec 032, AC-6; FR-15)."""

import pytest
from langchain_core.messages import AIMessage

from tests.evaluations.execution import CapReached, CostCap
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeModels, Reply
from tests.missions.meter import Limit, Meter, Stopped, metered

ENTRY = next(e for e in TEST_CATALOG.entries if e.cost and e.cost.output_usd_per_mtok > 0)


class _Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def _usd(tokens: tuple[int, int]) -> float:
    assert ENTRY.cost is not None
    prices = (ENTRY.cost.input_usd_per_mtok, ENTRY.cost.output_usd_per_mtok)
    return (tokens[0] * prices[0] + tokens[1] * prices[1]) / 1_000_000


async def test_no_call_leaves_once_the_budget_is_reached() -> None:
    models = FakeModels(default=["a", "b", "c"], usage=(1_000, 1_000))
    meter = Meter()
    model = metered(models, meter)(ENTRY)
    meter.start(Limit(usd=2.5 * _usd((1_000, 1_000)), seconds=60))
    # The first estimate is the prudent one: 2 000 tokens written.
    await model.ainvoke("1")
    await model.ainvoke("2")
    for text in ("3", "4"):
        with pytest.raises(Stopped):
            await model.ainvoke(text)
    work = meter.finish()
    assert models.calls == [ENTRY.id] * 2
    assert (work.calls, work.stopped) == (2, "cost")
    assert (work.input_tokens, work.output_tokens) == (2_000, 2_000)
    assert work.usd == pytest.approx(2 * _usd((1_000, 1_000)))

    meter.start(Limit(usd=1, seconds=60))  # the next passage goes on
    await model.ainvoke("5")
    assert meter.finish().stopped is None


async def test_no_call_leaves_once_the_time_is_over() -> None:
    clock = _Clock()
    models = FakeModels(default=["a", "b"], usage=(1, 1))
    meter = Meter(clock=clock)
    model = metered(models, meter)(ENTRY)
    meter.start(Limit(usd=1, seconds=600))
    await model.ainvoke("1")
    clock.now = 600
    with pytest.raises(Stopped):
        await model.ainvoke("2")
    work = meter.finish()
    assert (len(models.calls), work.stopped, work.seconds) == (1, "time", 600)


async def test_the_cap_of_the_campaign_ends_the_passage_without_a_result() -> None:
    models = FakeModels(default=["a"], usage=(1, 1))
    meter = Meter(CostCap(cap_usd=0))
    model = metered(models, meter)(ENTRY)
    meter.start(Limit(usd=1, seconds=60))
    with pytest.raises(Stopped):
        await model.ainvoke("1")
    with pytest.raises(CapReached):
        meter.finish()
    assert models.calls == []


async def test_repeated_calls_errors_and_retries_are_counted() -> None:
    def tool(name: str) -> AIMessage:
        return AIMessage("", tool_calls=[{"name": name, "args": {"text": "x"}, "id": "1"}])

    replies: list[Reply] = [tool("search"), tool("search"), "end"]
    models = FakeModels(default=replies, usage=(10, 10))
    meter = Meter()
    model = metered(models, meter)(ENTRY)
    broken = metered(FakeModels(by_model={ENTRY.id: ConnectionError("no")}), meter)(ENTRY)
    meter.start(Limit(usd=1, seconds=60))
    await model.ainvoke("same")
    await model.ainvoke("same")  # the same call, and it asks for the same tool again
    with pytest.raises(ConnectionError):
        await broken.ainvoke("other")
    await model.ainvoke("other")  # the retry: its call is the same one
    work = meter.finish()
    assert (work.calls, work.repeated) == (4, 3)
    assert (work.errors, work.retries, work.recovered) == (1, 1, 1)
    assert work.input_tokens is None  # the failed call did not tell its own
    assert work.usd > 3 * _usd((10, 10))  # it is counted at its estimate
