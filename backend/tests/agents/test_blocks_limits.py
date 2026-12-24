"""« Limiter »: the only way to the model of the Analyst (spec 012, T010; plan « Les cinq parties »,
« Coût maximal », « Limites »; FR-11, FR-12, FR-18, FR-25; AC-8, AC-15, AC-21)."""

import asyncio
import contextlib
import dataclasses
import json
import random
import socket
import time
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.exceptions import ModelConnectionError, ModelRateLimitError
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from app.agents.blocks import limits
from app.agents.blocks.limits import (
    MAX_INPUT_BYTES,
    OUTPUT_TOKENS,
    AnalysisStopped,
    ApprovedRun,
    CallFailed,
    LimitReached,
    ModelNotPermitted,
)
from app.agents.blocks.read import read_document
from app.core.llm import (
    PLATFORM_CATALOG,
    MeteredModel,
    ModelEntry,
    bounded,
    get_chat_model,
    input_bytes,
    reserved_micros,
)
from app.services import analyses
from app.services.spending import SpendingRefused, SpendingUnavailable
from tests.agents.bench import (
    CLAUDE,
    GEMINI,
    MAX_TOKENS,
    Bench,
    forbidden,
    model_of,
    permitted,
    planned,
)
from tests.conftest import settings_for_tests
from tests.fakes.models import FakeModels
from tests.fakes.provider_server import FakeProviderServer
from tests.fakes.spending import FakeAccount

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

    # A call too large for its reservation, or that holds anything but plain texts, is refused.
    too_long = request("é" * (MAX_INPUT_BYTES // 2))
    hidden = [*messages, AIMessage("", tool_calls=[{"name": "x", "args": {}, "id": "1"}])]
    for refused in (too_long, hidden, [HumanMessage([{"type": "text", "text": "a"}])]):
        with pytest.raises(ValueError):
            await meter.call(model, refused, stage="prepare")
    assert meter.calls == 3


def broken_off(status: int) -> str:
    """The body of an answer of Gemini that began (HTTP 200), then broke off with an error."""
    begun = {"candidates": [{"content": {"role": "model", "parts": [{"text": "Trois"}]}}]}
    error = {"error": {"code": status, "message": "fake", "status": "UNAVAILABLE"}}
    return "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in (begun, error))


@pytest.mark.parametrize(
    ("entry", "how", "category", "released"),
    [
        (GEMINI, 429, "rate_limit", True),
        (GEMINI, 503, "provider_error", True),
        (CLAUDE, 429, "rate_limit", True),
        (CLAUDE, 503, "provider_error", False),
        (GEMINI, "broken off 503", "provider_error", False),
        (GEMINI, "broken off 429", "rate_limit", False),
        (GEMINI, "silent", "timeout", False),
        (GEMINI, "unreachable", "connection", False),
    ],
    ids=lambda value: value.provider if isinstance(value, ModelEntry) else str(value),
)
async def test_only_a_call_refused_without_a_bill_is_released(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    entry: ModelEntry,
    how: int | str,
    category: str,
    released: bool,
) -> None:
    """FR-11, decision of 2026-12-23: a request refused with HTTP 429, or with HTTP 5xx by Google,
    is not billed: its reservation is given back, and its usage is known, nothing. Anything else
    keeps the whole of it. With the real clients, which report an answer broken off like a
    refusal."""
    request_ = request()
    whole = reserved_micros(bounded(entry, OUTPUT_TOKENS), input_bytes(request_))
    meter = bench.meter(None, entry=entry)
    counted = FakeModels(default=[AIMessage("Trois mois", usage_metadata=usage(300, 20))])
    await meter.call(model_of(counted, entry), request_, stage="prepare")
    before = meter.spent_micros

    with FakeProviderServer() as server, socket.create_server(("127.0.0.1", 0)) as mute:
        url = server.base_url
        if how == "silent":
            url = f"http://127.0.0.1:{mute.getsockname()[1]}"  # accepts, never answers
            monkeypatch.setattr(limits, "CALL_TIME", timedelta(seconds=0.5))
        elif isinstance(how, int):
            server.respond(how, {"error": {"code": how, "message": "fake", "status": "FAKE"}})
        elif "broken off" in how:
            server.respond(200, broken_off(int(how[-3:])), "text/event-stream")
        settings = settings_for_tests(anthropic_base_url=url, google_base_url=url)
        model = get_chat_model(bounded(entry, OUTPUT_TOKENS), settings)
        if how == "unreachable":
            model = model_of(FakeModels(by_model={entry.id: ModelConnectionError("fake")}))
        with pytest.raises(CallFailed) as failed:
            await meter.call(model, request_, stage="prepare")

    assert failed.value.category == category
    assert meter.spent_micros == before + (0 if released else whole)
    assert meter.calls == 2
    known = (300, 20) if released else (None, None)
    assert (meter.input_tokens, meter.output_tokens) == known


@pytest.mark.parametrize("error", [SpendingRefused, SpendingUnavailable])
async def test_spending_refusal_goes_through_the_meter(
    bench: Bench, error: type[Exception], caplog: pytest.LogCaptureFixture
) -> None:
    """Spec 013 (FR-9, FR-10): a call that the account refuses never took place: no failure of the
    model, which would be tried again, and nothing counted, its usage included."""
    account = FakeAccount(calls_left=1)
    models = FakeModels(default=lambda messages: "Trois mois", usage=(300, 20))
    model = MeteredModel(model_of(models), bounded(GEMINI, OUTPUT_TOKENS), account, retries=0)
    meter = bench.meter(None)
    await meter.call(model, request(), stage="prepare")
    account.unavailable = error is SpendingUnavailable

    with pytest.raises(error):
        await meter.call(model, request(), stage="prepare")

    assert len(models.calls) == 1
    assert (meter.spent_micros, meter.calls) == (340, 1)
    assert (meter.input_tokens, meter.output_tokens) == (300, 20)
    assert "analysis_call_failed" not in caplog.text


def test_announced_estimate_is_not_the_price_of_a_long_prompt(bench: Bench) -> None:
    """Spec 013 (T002): fifteen parts of a document are fifteen calls, each under the threshold
    where Claude Haiku costs five times more; the announced maximum counts them as such."""
    haiku = PLATFORM_CATALOG.require("anthropic:claude-haiku-5-5")
    maximum, may_stop = bench.meter(None, entry=haiku).announce([1_100_000])
    parts = 1_320_000 / 90_000  # 1.2 byte for a character
    most = 3 * (97_000 * 0.10 + 16_000 * 0.50)  # two readings and the writing, at their most
    assert most < maximum <= most + 660_000 * 0.10 + (parts + 1) * (4_000 * 0.50 + 1)
    assert may_stop is False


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
        await analyses.stop(db, analysis.analysis_id)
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
    late = dataclasses.replace(analysis, started_at=approved_at)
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


@pytest.mark.parametrize("writings", [1, 2])
async def test_reading_leaves_enough_for_each_writing(bench: Bench, writings: int) -> None:
    """Spec 018, FR-22, FR-23, AC-15: a reading stops while each writing still to come can be paid
    at its most, and has its five minutes. Any run will do: the meter knows nothing else of it."""
    entry = bounded(GEMINI, OUTPUT_TOKENS)
    largest = request("a" * (MAX_INPUT_BYTES - input_bytes(request(""))))
    assert input_bytes(largest) == MAX_INPUT_BYTES
    reading = reserved_micros(entry, input_bytes(request()))
    writing = reserved_micros(entry, MAX_INPUT_BYTES)
    models = FakeModels(default=["Trois mois"] * 9)  # never tells its usage: all is kept
    model, run = model_of(models), ApprovedRun(bench.world.now, permitted)

    def meter(cost_micros: int) -> Any:
        kept = {"writings": writings, "writing_time": timedelta(minutes=5 * writings)}
        return bench.meter(run, cost_micros=cost_micros, **kept)

    with pytest.raises(LimitReached, match="cost"):
        await meter(reading + writings * writing - 1).call(model, request(), stage="read")
    assert models.calls == []

    paid = meter(reading + writings * writing)
    await paid.call(model, request(), stage="read")
    with pytest.raises(LimitReached, match="cost"):
        await paid.call(model, request(), stage="read")
    for _ in range(writings):
        await paid.call(model, largest, stage="write")
    with pytest.raises(LimitReached, match="cost"):
        await paid.call(model, request(), stage="write")
    assert len(models.calls) == 1 + writings

    timed = meter(5_000_000)
    bench.world.clock.advance(minutes=30 - 5 * writings, seconds=-1)
    await timed.call(model, request(), stage="read")
    bench.world.clock.advance(seconds=1)
    with pytest.raises(LimitReached, match="duration"):
        await timed.call(model, request(), stage="read")
    await timed.call(model, request(), stage="write")


async def test_time_already_worked_counts(bench: Bench) -> None:
    """Spec 018, FR-22, AC-15: a run that goes on after an approval has what is left of its 30
    minutes, not 30 new ones; the wait itself is not counted, whatever it lasted."""
    world, models = bench.world, FakeModels(default=["Trois mois"] * 9)
    model = model_of(models)
    world.clock.advance(hours=20)
    run = ApprovedRun(world.clock.now(), permitted, worked=timedelta(minutes=20))
    meter = bench.meter(run)
    world.clock.advance(minutes=4, seconds=59)
    await meter.call(model, request(), stage="read")
    world.clock.advance(seconds=1)
    with pytest.raises(LimitReached, match="duration"):
        await meter.call(model, request(), stage="read")
    with pytest.raises(LimitReached, match="duration"):
        await meter.pause(CallFailed("rate_limit"), "read")
    await meter.call(model, request(), stage="write")
    world.clock.advance(minutes=5)
    with pytest.raises(LimitReached, match="duration"):
        await meter.call(model, request(), stage="write")
    assert len(models.calls) == 2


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


async def test_pause_stays_within_the_time_left(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-11: only a provider that is saturated or unavailable is given a moment, never beyond the
    time of the reading or of the writing."""
    meter = bench.meter(await bench.approved())
    for category in ("rate_limit", "provider_error", "connection"):
        await meter.pause(CallFailed(category), "read")
    assert bench.pauses == [limits.RETRY_PAUSE.total_seconds()] * 3
    for other in (None, "timeout", "invalid_request", "refusal", "context_overflow"):
        await meter.pause(CallFailed(other), "read")  # type: ignore[arg-type]
    assert len(bench.pauses) == 3

    busy = CallFailed("rate_limit")
    bench.world.clock.advance(minutes=24, seconds=50)
    with pytest.raises(LimitReached, match="duration"):
        await meter.pause(busy, "read")
    await meter.pause(busy, "write")
    bench.world.clock.advance(minutes=5)
    with pytest.raises(LimitReached, match="duration"):
        await meter.pause(busy, "write")
    assert len(bench.pauses) == 4


@pytest.mark.parametrize("how", ["stopped", "cancelled"])
async def test_nothing_is_called_after_a_stop_during_the_pause(bench: Bench, how: str) -> None:
    """FR-14: stopped by its route or by the end of the stream, no second attempt follows."""
    world = bench.world
    document = world.indexed_document(world.contrats, ["Préavis"])
    analysis = await bench.approved()
    models = FakeModels(by_model={GEMINI.id: ModelRateLimitError("429")})
    waiting = asyncio.Event()

    async def sleep(seconds: float) -> None:
        if how == "cancelled":
            waiting.set()
            await asyncio.sleep(seconds)
        async with bench.desk.as_person(world.carole) as db:
            await analyses.stop(db, analysis.analysis_id)

    reading = asyncio.create_task(
        read_document(
            model_of(models),
            bench.access(),
            bench.meter(analysis, sleep=sleep),
            planned(document, 7),
            understanding="Préavis",
            near=None,
            notes_bytes=4_000,
        )
    )
    if how == "cancelled":
        await waiting.wait()
        reading.cancel()
    with pytest.raises(asyncio.CancelledError if how == "cancelled" else AnalysisStopped):
        await reading
    assert len(models.calls) == 1
