"""« Limiter »: the only way to the model of the Analyst (spec 012, T010; plan « Les cinq parties »,
« Coût maximal », « Limites »; FR-11, FR-12, FR-18, FR-25; AC-8, AC-15, AC-21)."""

import asyncio
import contextlib
import random
import time
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from app.agents.blocks import limits
from app.agents.blocks.limits import (
    MAX_INPUT_BYTES,
    OUTPUT_TOKENS,
    AnalysisStopped,
    CallFailed,
    LimitReached,
    ModelNotPermitted,
)
from app.core.llm import PLATFORM_CATALOG, ModelEntry, bounded, input_bytes, reserved_micros
from app.services import analyses
from tests.agents.bench import CLAUDE, GEMINI, MAX_TOKENS, Bench, forbidden, model_of
from tests.fakes.models import FakeModels

PRICED = [
    PLATFORM_CATALOG.require("google_genai:gemini-3.8-flash"),
    PLATFORM_CATALOG.require("anthropic:claude-opus-5-5"),
]


def request(text: str = "Relève le préavis.") -> list[BaseMessage]:
    return [SystemMessage("Règles"), HumanMessage(text)]


def usage(read: int, written: int) -> Any:
    return {"input_tokens": read, "output_tokens": written, "total_tokens": read + written}


class Provider:
    """A provider at its worst: it bills up to one token per byte and the whole output, whether
    the answer comes, is empty because of the reasoning, fails, or does not say what it used."""

    def __init__(self, entry: ModelEntry, chance: random.Random) -> None:
        self.entry, self.chance, self.billed = entry, chance, 0.0

    def __call__(self, messages: list[BaseMessage]) -> AIMessage:
        assert self.entry.cost is not None
        read = input_bytes(messages) + self.chance.randint(0, 2_000)
        case = self.chance.choice(["answer", "answer", "reasoning", "silent", "failure", "late"])
        written = self.chance.randint(1, 16_000) if case == "answer" else 16_000
        self.billed += read * self.entry.cost.input_usd_per_mtok
        self.billed += written * self.entry.cost.output_usd_per_mtok
        if case in ("failure", "late"):
            raise TimeoutError if case == "late" else ConnectionError
        return AIMessage(
            "" if case == "reasoning" else "Trois mois",
            usage_metadata=None if case == "silent" else usage(read, written),
            response_metadata=MAX_TOKENS if case == "reasoning" else {},
        )


@pytest.mark.parametrize("entry", PRICED, ids=lambda e: e.id)
async def test_cost_never_exceeds_the_maximum(bench: Bench, entry: ModelEntry) -> None:
    """FR-11, FR-12, AC-8: whatever the texts and the answers, what the provider bills stays under
    the maximum, the writing included, and the reading always leaves enough to write once."""
    analysis = await bench.approved()
    for seed in range(12):
        chance = random.Random(seed)
        provider = Provider(entry, chance)
        model = model_of(FakeModels(default=provider), entry)
        maximum = chance.randint(1_000_000, 5_000_000)
        meter = bench.meter(
            analysis, entry=entry, cost_micros=maximum, spent_micros=chance.randint(0, 50_000)
        )
        provider.billed = meter.spent_micros

        async def call(stage: Any, size: int, *, chance: Any = chance, to: Any = meter) -> None:
            text = "".join(chance.choice(["é", "契", "🧾", "a", "'"]) for _ in range(size))
            with contextlib.suppress(CallFailed):
                await to.call(model, request(text), stage=stage)  # noqa: B023

        with pytest.raises(LimitReached) as reached:
            while True:
                await call("read", chance.randint(1, 23_000))
        assert reached.value.limit == "cost"
        await call("write", 23_000)  # the first attempt to write is always possible
        with pytest.raises(LimitReached):
            while True:
                await call("write", 23_000)
        assert provider.billed <= meter.spent_micros <= maximum, seed


async def test_reservation_holds_until_the_usage_is_known(bench: Bench) -> None:
    """Plan « Garantie »: the reservation is made from the capped entry, the definition of the
    tools counted; the real cost replaces it, and an unknown one leaves it whole."""

    def propose(numbers: list[str]) -> None:
        """Propose the documents to read."""

    entry = bounded(GEMINI, OUTPUT_TOKENS)
    messages = request()
    seen: list[int] = []

    def answer(received: list[BaseMessage]) -> AIMessage:
        seen.append(meter.spent_micros)
        return replies.pop(0)

    replies = [
        AIMessage("Trois mois", usage_metadata=usage(300, 20)),
        AIMessage("Trois mois"),
        AIMessage("Trois mois", usage_metadata=usage(300, 20)),
    ]
    model = model_of(FakeModels(default=answer))
    meter = bench.meter(None)
    whole = reserved_micros(entry, input_bytes(messages))
    await meter.call(model, messages, stage="prepare")
    assert (seen[-1], meter.spent_micros) == (whole, 300 * 1 + 20 * 2)
    assert (meter.calls, meter.input_tokens, meter.output_tokens) == (1, 300, 20)
    await meter.call(model, messages, stage="prepare")
    assert meter.spent_micros == 340 + whole
    assert (meter.calls, meter.input_tokens, meter.output_tokens) == (2, None, None)

    await meter.call(model, messages, stage="prepare", tools=[propose])
    assert seen[-1] - (340 + whole) > whole + 50  # the name, the description, the arguments

    # What `input_bytes` does not count is refused rather than sent for less than it costs.
    too_long = request("é" * (MAX_INPUT_BYTES // 2))
    hidden = [*messages, AIMessage("", tool_calls=[{"name": "x", "args": {}, "id": "1"}])]
    for refused in (too_long, hidden, [HumanMessage([{"type": "text", "text": "a"}])]):
        with pytest.raises(ValueError):
            await meter.call(model, refused, stage="prepare")
    assert meter.calls == 3


async def test_no_connection_is_held_during_a_call(bench: Bench) -> None:
    """Plan « Meter.call », step 4: the lease is extended in a transaction of its own, over when
    the model is called."""
    held: list[int] = []

    def answer(messages: list[BaseMessage]) -> str:
        held.append(bench.engine.sync_engine.pool.checkedout())  # type: ignore[attr-defined]
        return "Trois mois"

    analysis = await bench.approved()
    bench.world.clock.advance(minutes=4)
    model = model_of(FakeModels(default=answer))
    await bench.meter(analysis).call(model, request(), stage="read")
    assert held == [0]
    (row,) = bench.desk.rows("analyses")
    assert row["lease_expires_at"] == bench.world.now + analyses.LEASE


@pytest.mark.parametrize("entry", [GEMINI, CLAUDE], ids=lambda e: e.id)
async def test_forbidden_model_or_stopped_analysis_is_never_called(
    bench: Bench, entry: ModelEntry
) -> None:
    """FR-14, FR-18, AC-9, AC-15: both are asked before every call, the model first; a refusal
    stops the analysis, without another model. Nothing is read or written without an approval."""
    world, models = bench.world, FakeModels(default=["Trois mois"] * 9)
    model = model_of(models, entry)
    analysis = await bench.approved()
    answers = [True, True, False]

    async def until_confidential() -> bool:
        return answers.pop(0)

    meter = bench.meter(analysis, entry=entry, still_permitted=until_confidential)
    await meter.call(model, request(), stage="read")
    await meter.call(model, request(), stage="read")
    spent = meter.spent_micros
    with pytest.raises(ModelNotPermitted):
        await meter.call(model, request(), stage="write")
    assert models.calls == [entry.id] * 2
    assert meter.spent_micros == spent

    for stage in ("read", "write"):
        with pytest.raises(AnalysisStopped):
            await bench.meter(None).call(model, request(), stage=stage)

    async with bench.desk.as_person(world.carole) as db:
        await analyses.stop(db, analysis.analysis_id, now=world.now)
    for stage in ("prepare", "read", "write"):
        with pytest.raises(AnalysisStopped):
            await bench.meter(analysis).call(model, request(), stage=stage)
    with pytest.raises(ModelNotPermitted):  # the model is asked about first
        await bench.meter(analysis, still_permitted=forbidden).check()
    assert len(models.calls) == 2


async def test_time_is_kept_for_writing(bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-11, plan « Limites »: 30 minutes from the approval, the last five to write; a call lasts
    five minutes at most, and a reading still running at the 25th is cut."""
    world, models = bench.world, FakeModels(default=["Trois mois"] * 9)
    model = model_of(models)
    analysis = await bench.approved()

    async def still_running(*args: Any, **kwargs: Any) -> bool:
        return True  # the lease is another matter

    monkeypatch.setattr(analyses, "keep_running", still_running)
    meter = bench.meter(analysis)
    world.clock.advance(minutes=24, seconds=59)
    await meter.call(model, request(), stage="read")
    world.clock.advance(seconds=1)
    with pytest.raises(LimitReached) as reached:
        await meter.call(model, request(), stage="read")
    assert reached.value.limit == "duration"
    await meter.call(model, request(), stage="write")
    world.clock.advance(minutes=5)
    with pytest.raises(LimitReached, match="duration"):
        await meter.call(model, request(), stage="write")
    assert len(models.calls) == 2

    class Silent(type(model)):  # type: ignore[misc]
        async def _agenerate(self, *args: Any, **kwargs: Any) -> Any:
            await asyncio.sleep(60)

    silent = Silent(model_id=GEMINI.id, messages=iter([]))
    began = time.monotonic()
    approved_at = world.now - timedelta(minutes=25) + timedelta(seconds=0.2)
    late = limits.ApprovedAnalysis(
        analysis.engine,
        analysis.principal,
        analysis.organization_id,
        analysis.analysis_id,
        approved_at,
    )
    meter = bench.meter(late)
    with pytest.raises(LimitReached, match="duration"):  # cut by the 25th minute
        await meter.call(silent, request(), stage="read")
    whole = reserved_micros(bounded(GEMINI, OUTPUT_TOKENS), input_bytes(request()))
    assert meter.spent_micros == whole

    assert timedelta(minutes=5) == limits.CALL_TIME
    monkeypatch.setattr(limits, "CALL_TIME", timedelta(seconds=0.2))
    with pytest.raises(CallFailed) as failed:  # too long, with time left
        await meter.call(silent, request(), stage="write")
    assert (failed.value.category, failed.value.fatal) == ("timeout", False)
    assert meter.spent_micros == 2 * whole
    assert time.monotonic() - began < 10


async def test_searches_volume_and_attempts_are_counted(bench: Bench) -> None:
    """FR-11: twenty searches, one of them kept to rank the passages of the long documents; two
    failures per document."""
    meter = bench.meter(None, searches=4, searches_used=1, characters=100)
    for _ in range(2):
        meter.count_search()
    with pytest.raises(LimitReached, match="searches"):
        meter.count_search()
    meter.count_search(ranking=True)
    with pytest.raises(LimitReached, match="searches"):
        meter.count_search(ranking=True)
    assert meter.searches_used == 4

    meter.count_characters(60)
    assert meter.characters_left == 40

    one, other = bench.world.contrats.id, bench.world.rh.id
    for _ in range(2):
        assert meter.may_try(one)
        meter.count_failure(one)
    assert not meter.may_try(one)
    assert meter.may_try(other)
