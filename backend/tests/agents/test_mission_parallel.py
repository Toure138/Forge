"""Several tasks of a Mission together (spec 034, T001 to T003; plan P1 to P3; FR-1 to FR-3; AC-1,
AC-2): at most three, the same result whatever ends first, and nothing leaves once it is over."""

import asyncio
import random
import re
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.agents.blocks.limits import AnalysisStopped, ApprovedRun, LimitReached
from app.agents.mission import prompts
from app.core.llm import bounded, input_bytes, reserved_micros
from app.schemas.missions import MissionPlan
from tests.agents.bench import GEMINI, Bench, model_of, permitted, sent
from tests.agents.missions import approved, executing, meter_of, run, writer
from tests.fakes.models import FakeModels

SIX_WRITINGS = [("search", ()), *[("write", (0,))] * 6, ("write", (1, 2, 3, 4, 5, 6))]


class Slow:
    """A model that takes a while, and counts how many calls are at work together. Each one runs in
    a thread of its own. The first `together` calls wait for each other, so that a loaded computer
    does not hide that they left at the same time."""

    def __init__(
        self, seconds: Callable[[], float], reply: Any = writer, *, together: int = 1
    ) -> None:
        self.seconds, self.reply = seconds, reply
        self._first, self._left = threading.Barrier(together, timeout=20), together
        self.now = self.most = 0
        self._lock = threading.Lock()

    def __call__(self, messages: list[BaseMessage]) -> Any:
        with self._lock:
            self.now += 1
            self.most = max(self.most, self.now)
            self._left -= 1
            early = self._left >= 0
        if early:
            self._first.wait()
        time.sleep(self.seconds())
        with self._lock:
            self.now -= 1
        return self.reply(messages)


def with_documents(plan: MissionPlan, most: int) -> MissionPlan:
    first = plan.tasks[0].model_copy(update={"max_documents": most})
    return plan.model_copy(update={"tasks": (first, *plan.tasks[1:])})


async def test_three_tasks_at_most_and_the_same_result(bench: Bench) -> None:
    """AC-1: six independent writings, ended in several orders, against one after the other."""
    world = bench.world
    for name in ("Acme", "Globex"):
        world.indexed_document(world.contrats, [f"préavis {name}"], name=f"{name}.pdf")
    plan = approved(*SIX_WRITINGS, bases=[world.contrats])

    async def play(parallel: int, seconds: Callable[[], float]) -> tuple[Any, ...]:
        slow, meter = Slow(seconds, together=parallel), meter_of(bench, plan)
        models = FakeModels(default=slow, usage=(1_000, 100))
        done, _ = await run(models, executing(bench, plan, meter=meter, parallel=parallel))
        assert slow.most == parallel
        last = sent(models.received[-1])
        return done, last, meter.spent_micros, meter.input_tokens, meter.limits.cost_micros

    alone = await play(1, lambda: 0.0)
    assert alone[0].states == ("done",) * 8 and alone[0].ending == "complete"
    for seed in range(3):
        chance = random.Random(seed)
        assert await play(3, lambda chance=chance: chance.uniform(0.01, 0.08)) == alone


async def test_eight_documents_take_half_the_time(bench: Bench) -> None:
    """The reading of several documents by one task counts in the three."""
    world = bench.world
    for n in range(8):
        world.indexed_document(world.contrats, [f"préavis numéro {n}"], name=f"{n}.pdf")
    plan = with_documents(
        approved(("search", ()), ("read", (0,)), ("write", (1,)), bases=[world.contrats]), 8
    )
    took, answers = {}, []
    for parallel in (1, 3):
        slow = Slow(lambda: 0.25)
        begun = time.perf_counter()
        done, _ = await run(FakeModels(default=slow), executing(bench, plan, parallel=parallel))
        took[parallel] = time.perf_counter() - begun
        answers.append((done.answer, done.readings))
        assert slow.most == parallel and len(done.readings) == 8
    assert took[3] <= took[1] / 2 and answers[0] == answers[1]


async def test_a_stop_reaches_every_task_at_work(bench: Bench) -> None:
    """AC-2: three calls are under way when the person stops: they end, and no other leaves."""
    world = bench.world
    world.indexed_document(world.contrats, ["préavis de trois mois"])
    plan = approved(*SIX_WRITINGS, bases=[world.contrats])
    together, at_work = threading.Barrier(3, timeout=20), [True]

    def reply(messages: list[BaseMessage]) -> str:
        together.wait()
        at_work[0] = False
        return writer(messages)

    async def running() -> bool:
        return at_work[0]

    models = FakeModels(default=reply, usage=(1_000, 100))
    meter = meter_of(bench, plan, run=ApprovedRun(world.now, running))
    with pytest.raises(AnalysisStopped):
        await run(models, executing(bench, plan, meter=meter))
    assert len(models.received) == 3
    assert meter.input_tokens == 3_000  # those under way are paid at their real cost


async def test_a_base_lost_reaches_every_task_at_work(bench: Bench) -> None:
    """AC-2: nothing of it is sent any more, and nothing says so."""
    world = bench.world
    world.add_kb_member(world.rh, world.carole, "reader")
    world.indexed_document(world.contrats, ["préavis de trois mois"], name="Contrat.pdf")
    world.indexed_document(world.rh, ["préavis salaire canari"], name="Paie.pdf")
    bases = (world.contrats, world.rh)
    plan = approved(*SIX_WRITINGS, bases=bases, items=["Les préavis"])
    together, lost = threading.Barrier(3, timeout=20), threading.Lock()
    first: list[int] = []

    def reply(messages: list[BaseMessage]) -> str:
        with lost:
            first.append(1)
            number = len(first)
        if number <= 3:
            together.wait()
            with lost:
                if number == 1:
                    bench.leave(world.rh)
            together.wait()
        return writer(messages) + "\ncanari" * (number <= 3)

    models = FakeModels(default=reply)
    done, _ = await run(models, executing(bench, plan, *bases))
    assert all("canari" not in sent(m) for m in models.received[3:])
    assert "canari" not in done.answer.answer
    assert {c.document_name for c in done.answer.citations} == {"Contrat.pdf"}
    assert {finding.cause for finding in done.findings} <= {"not_found"}


async def test_a_limit_reaches_every_task_at_work(bench: Bench) -> None:
    """AC-2: the time runs out during three calls: no other leaves, what was written is shown."""
    world = bench.world
    world.indexed_document(world.contrats, ["préavis de trois mois"])
    plan = approved(*SIX_WRITINGS, bases=[world.contrats])
    together = threading.Barrier(3, timeout=20)

    def reply(messages: list[BaseMessage]) -> str:
        if together.wait() == 0:
            world.clock.advance(minutes=31)
        return writer(messages)

    models = FakeModels(default=reply)
    done, _ = await run(models, executing(bench, plan))
    assert len(models.received) == 3 and done.limits == ("duration",)
    assert re.match("Texte de T3", done.answer.answer) and done.ending == "incomplete"


async def test_a_call_waits_for_the_others_before_it_is_refused(bench: Bench) -> None:
    """Plan P2: what a call may cost is much more than what it costs. Beside others, one that does
    not fit waits for them: only alone is it refused."""
    messages = [SystemMessage("Règles"), HumanMessage("Rédige.")]
    largest = reserved_micros(bounded(GEMINI, 16_000), input_bytes(messages))
    slow = Slow(lambda: 0.05, lambda _: "Trois mois", together=2)
    model = model_of(FakeModels(default=slow, usage=(10, 1)))
    meter = bench.meter(ApprovedRun(bench.world.now, permitted), cost_micros=int(largest * 2.5))
    await asyncio.gather(*(meter.call(model, messages, stage="write") for _ in range(6)))
    assert slow.most == 2 and meter.calls == 6 and meter.input_tokens == 60
    assert 0 < meter.spent_micros < largest

    refused = bench.meter(ApprovedRun(bench.world.now, permitted), cost_micros=largest - 1)
    with pytest.raises(LimitReached):
        await refused.call(model, messages, stage="write")


def test_the_prompts_know_how_many_documents_are_left() -> None:
    messages = prompts.revise_messages("a", [], [], [], [], "", documents=7)
    assert "7 documents at most" in str(messages[0].content)
