"""The graph of a workflow (spec 018, T011; plan « Le graphe »; FR-3, FR-4, FR-20, FR-25; AC-17):
one segment per run, from a start to the next approval or to the end, the parts replaced by a fake
model."""

import dataclasses
import re
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.blocks.limits import (
    CALL_TIME,
    AnalysisStopped,
    ApprovedRun,
    Limits,
    Meter,
    ModelNotPermitted,
)
from app.agents.blocks.write import WrittenText
from app.agents.rag.citations import VerifiedAnswer
from app.agents.workflow import graph as workflow
from app.agents.workflow import prompts
from app.agents.workflow.context import (
    DocumentRead,
    Finished,
    Found,
    Held,
    Waiting,
    WorkflowContext,
)
from app.agents.workflow.cost import writing_reserve
from app.core.errors import ApiError
from app.ingestion.embedder import EmbeddingUnavailable
from app.schemas.workflows import WorkflowInput, WorkflowProgress
from app.services.document_access import DocumentAccess
from tests.agents.bench import GEMINI, MAX_TOKENS, Bench, model_of, noted, permitted, sent
from tests.agents.test_blocks_search import Counting
from tests.conftest import settings_for_tests
from tests.factories import IndexedDocument
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import (
    CONTRACTS,
    LETTER,
    NEWS,
    approve,
    body,
    read,
    search,
    write,
)


def progress(index: int, block: str, *counted: int) -> dict[str, Any]:
    names = ("documents_read", "documents_total")
    return {"step_index": index, "block": block, **dict(zip(names, counted, strict=False))}


def context_of(
    bench: Bench,
    steps: list[dict[str, Any]],
    answers: Sequence[str] = (),
    *,
    meter: Meter | None = None,
    **given: Any,
) -> WorkflowContext:
    """What a launch gives; `resumed` for what an approval does."""
    accepted = WorkflowInput.model_validate(body(steps)).steps
    return WorkflowContext(
        access=bench.access(),
        renew_access=bench.access,
        meter=meter or bench.meter(ApprovedRun(bench.world.now, permitted)),
        steps=accepted,
        answers=answers,
        now=bench.world.now,
        **given,
    )


def resumed(context: WorkflowContext, waiting: Waiting) -> WorkflowContext:
    return dataclasses.replace(context, start=waiting.step_index + 1, held=waiting.held)


async def run(
    models: FakeModels, context: WorkflowContext
) -> tuple[Waiting | Finished, list[dict[str, Any]]]:
    """How a segment ends, and the steps it announced, as the route will read them."""
    outcome, steps = None, []
    graph = workflow.build(model_of(models))
    async for mode, chunk in graph.astream(
        {}, context=context, stream_mode=["custom", "values"], output_keys=workflow.OUTPUT_KEYS
    ):
        if mode == "custom":
            if chunk["event"] == "limits":
                continue
            assert chunk["event"] == "step"
            WorkflowProgress.model_validate(chunk["data"])
            steps.append(chunk["data"])
        else:
            assert set(chunk) <= {"outcome"}  # nothing else of the state comes out
            outcome = chunk.get("outcome", outcome)
    assert isinstance(outcome, Waiting | Finished)
    return outcome, steps


def answered(outcome: Waiting | Finished) -> VerifiedAnswer:
    assert isinstance(outcome, Finished)
    assert outcome.answer is not None
    return outcome.answer


def two_documents(bench: Bench) -> tuple[IndexedDocument, IndexedDocument]:
    world = bench.world
    return (
        world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf"),
        world.indexed_document(world.contrats, ["contrat Globex : préavis"], name="Globex.pdf"),
    )


def writer(messages: list[BaseMessage]) -> str:
    """Notes, or a text that cites everything it was given."""
    if messages[0].content == prompts.READ_PROMPT:
        return noted(messages)
    material = str(messages[1].content).split("<instructions>")[0]
    ids = dict.fromkeys(re.findall(r'(?:\[|id=")([0-9a-f]{8})[\]"]', material))
    return "Voici. " + " ".join(f"Trois mois [{found}]" for found in ids)


@pytest.mark.parametrize("example", ["A", "B", "C"])
async def test_steps_run_in_order_and_stop_at_an_approval(bench: Bench, example: str) -> None:
    """FR-3, FR-15, FR-16, AC-8: the steps in order, on one model; nothing runs past an approval,
    and the run goes on after it from what it held, without searching again."""
    world, documents = bench.world, two_documents(bench)
    world.embedder = embedder = Counting(bench)
    models = FakeModels(default=writer)
    steps, answers = {
        "A": (CONTRACTS, ["contrat", "Paris"]),
        "B": (NEWS, []),
        "C": (LETTER, ["contrat", "Une longue lettre du client"]),
    }[example]
    context = context_of(bench, steps, answers)
    outcome, told = await run(models, context)

    if example == "A":
        assert isinstance(outcome, Waiting)
        assert (outcome.step_index, told) == (2, [progress(1, "search")])
        assert isinstance(outcome.held.material, Found)
        assert {d.document_id for d in outcome.held.material.documents} == {d.id for d in documents}
        assert models.received == []
        outcome, told = await run(models, resumed(context, outcome))
        expected = [progress(3, "read", n, 2) for n in (0, 1, 2)] + [progress(4, "write")]
        zones, readings = ["documents", "documents", "notes"], "full"
    elif example == "B":
        expected = [progress(0, "search"), *(progress(1, "read", n, 2) for n in (0, 1, 2))]
        expected += [progress(2, "write")]
        zones, readings = ["documents", "documents", "notes"], "full"
    else:
        assert isinstance(outcome, Waiting)
        assert (outcome.step_index, told) == (3, [progress(1, "search"), progress(2, "write")])
        assert isinstance(outcome.held.material, WrittenText)
        assert len(models.received) == 1
        outcome, told = await run(models, resumed(context, outcome))
        expected, zones, readings = [progress(4, "write")], ["passages", "previous_text"], "full"

    assert told == expected
    assert isinstance(outcome, Finished)
    assert [
        str(messages[1].content).split(">")[0].removeprefix("<") for messages in models.received
    ] == zones
    assert all("Une longue lettre du client" in sent(m) for m in models.received) == (
        example == "C"
    )
    assert len(embedder.asked) == (0 if example == "B" else 1)
    assert answered(outcome).outcome == "answered"
    assert {c.document_id for c in answered(outcome).citations} == {d.id for d in documents}
    assert {(r.document_id, r.reading) for r in outcome.readings} == {
        (d.id, readings) for d in documents
    }
    assert (outcome.limits, outcome.incomplete, outcome.truncated) == ((), False, False)
    assert outcome.failed_step is None


async def test_state_never_leaves_the_memory(bench: Bench) -> None:
    """Plan « Le graphe », « Ce qui est gardé »; AC-11: no checkpointer, and only `outcome` comes
    out (`run` checks it). What an approval holds has neither a name nor a passage; the notes never
    get there."""
    model = model_of(FakeModels())
    with pytest.raises(ValueError, match="checkpointer"):
        workflow.build(model, InMemorySaver())
    assert workflow.build(model).checkpointer is None

    two_documents(bench)
    steps = [search(), approve(), read(), write(), approve(), write()]
    models, context = FakeModels(default=writer), context_of(bench, steps)
    held = []
    outcome, told = await run(models, context)
    while isinstance(outcome, Waiting):
        held.append(repr(outcome))
        outcome, more = await run(models, resumed(context, outcome))
        told += more
    assert len(held) == 2
    for kept in (*held, repr(told)):
        assert not any(word in kept for word in ("Acme", "Globex", "contrat", "Préavis"))
    assert "Trois mois" in held[1]  # the text to approve, and nothing else
    with pytest.raises(TypeError):
        await workflow.build(model).ainvoke({}, context=None)


@pytest.mark.parametrize("steps", [CONTRACTS, NEWS, LETTER], ids=["A", "B", "C"])
async def test_nothing_found_ends_the_run_without_a_call(
    bench: Bench, steps: list[dict[str, Any]]
) -> None:
    """FR-25, AC-17: it says so at once, even before an approval, and nothing is paid."""
    models = FakeModels()
    context = context_of(bench, steps, ["", ""] if steps[0]["block"] == "ask" else [])
    outcome, told = await run(models, context)
    assert isinstance(outcome, Finished)
    assert (outcome.answer, outcome.readings, outcome.incomplete) == (None, (), False)
    assert [step["block"] for step in told] == ["search"]
    assert (models.received, context.meter.spent_micros) == ([], 0)


async def test_text_without_source_ends_the_run(bench: Bench) -> None:
    """FR-20, AC-13: the usual message replaces the result; the approval and the step that would
    take this text up never come."""
    two_documents(bench)
    models = FakeModels(default=["Sans source [ffffffff]"])
    outcome, _ = await run(models, context_of(bench, LETTER, ["contrat", ""]))
    assert isinstance(outcome, Finished)
    assert (answered(outcome).outcome, answered(outcome).answer) == ("no_source", "")
    assert len(models.received) == 1


@pytest.mark.parametrize("waits", [True, False], ids=["approval", "no approval"])
async def test_what_was_read_is_told_after_a_rewriting(bench: Bench, waits: bool) -> None:
    """FR-20, FR-23: how each document was read, the limit reached and a text cut by its maximum
    are those of the whole run: the last writing, from a text, knows nothing of them."""
    world = bench.world
    short = world.indexed_document(world.contrats, ["contrat court"], name="Court.pdf")
    long = world.indexed_document(world.contrats, ["contrat " * 40] * 6, name="Long.pdf")

    def answer(messages: list[BaseMessage]) -> AIMessage:
        content = sent(messages)
        if "<notes>\n" not in content:
            return AIMessage(writer(messages))
        return AIMessage(writer(messages) + "\nCoup", response_metadata=MAX_TOKENS)

    steps = [search(), read(), write(), *([approve()] if waits else []), write()]
    meter = bench.meter(ApprovedRun(world.now, permitted), characters=1_000)
    models, context = FakeModels(default=answer), context_of(bench, steps, meter=meter)
    outcome, _ = await run(models, context)
    if waits:
        assert isinstance(outcome, Waiting)
        assert (outcome.held.truncated, outcome.held.limits) == (True, ("volume",))
        outcome, _ = await run(models, resumed(context, outcome))
    assert isinstance(outcome, Finished)
    assert set(outcome.readings) == {
        DocumentRead(short.id, "full"),
        DocumentRead(long.id, "partial"),
    }
    assert outcome.limits == ("volume",)
    assert (outcome.truncated, outcome.incomplete) == (True, True)
    assert "Coup" not in answered(outcome).answer


async def test_limit_reached_while_reading_still_writes(bench: Bench) -> None:
    """FR-23, AC-15: the reading stops, what was read serves to write, the limit is named and the
    documents left are « unread »; one that the operator lowered leaves documents out."""
    world = bench.world
    for n in range(3):
        world.indexed_document(world.contrats, [f"contrat {n}"], name=f"{n}.pdf")

    def answer(messages: list[BaseMessage]) -> str:
        world.clock.advance(minutes=13)
        return writer(messages)

    models = FakeModels(default=answer)
    meter = bench.meter(ApprovedRun(world.now, permitted))
    outcome, told = await run(models, context_of(bench, NEWS, meter=meter))
    assert isinstance(outcome, Finished)
    assert [r.reading for r in outcome.readings] == ["full", "full", "unread"]
    assert (outcome.limits, outcome.incomplete) == (("duration",), True)
    assert answered(outcome).outcome == "answered"
    assert told[-2:] == [progress(1, "read", 2, 3), progress(2, "write")]

    for allowed, limits in ((2, ("documents",)), (3, ())):
        meter = bench.meter(ApprovedRun(world.clock.now(), permitted), documents=allowed)
        found, _ = await run(FakeModels(default=writer), context_of(bench, NEWS, meter=meter))
        assert isinstance(found, Finished)
        assert (len(found.readings), found.limits) == (allowed, limits)


async def test_every_step_checks_the_run_first(bench: Bench) -> None:
    """FR-32: a run that is over (stopped, or its workflow deleted, which also empties its bases)
    is a stop at whatever step, never « nothing found »."""

    async def over() -> bool:
        return False

    steps = [search(), approve(), read(), write(), approve(), write()]
    for start in range(len(steps)):
        meter = bench.meter(ApprovedRun(bench.world.now, over))
        context = context_of(bench, steps, meter=meter, start=start, held=Held())
        with pytest.raises(AnalysisStopped):
            await run(FakeModels(), context)


@pytest.mark.parametrize("limit", ["cost", "duration"])
async def test_second_attempt_may_use_what_the_next_writing_needs(bench: Bench, limit: str) -> None:
    """T011 (FR-22, FR-24): the second attempt of a first « Rédiger » is made even if it leaves too
    little for the next one: refused, the run would end there, without any text. Neither
    the maximum announced nor the time is exceeded."""
    two_documents(bench)
    world, steps = bench.world, [search(), write(), write()]

    async def go_on(**limits: Any) -> FakeModels:
        def answer(messages: list[BaseMessage]) -> str:
            if limit == "duration":
                world.clock.advance(minutes=25 if len(models.received) == 1 else 5)
            return "" if len(models.received) == 1 else writer(messages)

        models = FakeModels(default=answer)  # never tells its usage: all is kept
        meter = bench.meter(ApprovedRun(world.clock.now(), permitted), **limits)
        outcome, _ = await run(models, context_of(bench, steps, meter=meter))
        assert isinstance(outcome, Finished)
        assert (outcome.limits, outcome.failed_step, outcome.incomplete) == ((limit,), 2, True)
        assert answered(outcome).outcome == "answered"  # the text of the first one (T016)
        assert meter.spent_micros <= limits.get("cost_micros", 5_000_000)
        return models

    if limit == "cost":  # just enough for the two attempts
        probe = bench.meter(ApprovedRun(world.now, permitted))
        await run(FakeModels(default=["", "Rien"]), context_of(bench, steps, meter=probe))
        models = await go_on(cost_micros=probe.spent_micros)
    else:
        models = await go_on()
    assert len(models.received) == 2  # both for the first writing


async def test_reading_keeps_enough_for_a_writing_after_an_approval(bench: Bench) -> None:
    """T011: the maximum announced and the 30 minutes are those of the whole run. A reading that
    left nothing for the writing after the approval would make the person approve for nothing."""
    world = bench.world
    for n in range(8):
        world.indexed_document(world.contrats, [f"contrat {n}"], name=f"{n}.pdf")
    steps = [search(), read(), write(), approve(), write()]
    accepted = WorkflowInput.model_validate(body(steps)).steps

    def answer(messages: list[BaseMessage]) -> str:
        world.clock.advance(minutes=4)
        return writer(messages)

    started = world.clock.now()
    limits = Limits.from_settings(settings_for_tests())
    writings, writing_time = writing_reserve(GEMINI, accepted, 0, limits)
    assert (writings, writing_time) == (3, 2 * CALL_TIME)
    meter = bench.meter(
        ApprovedRun(started, permitted), writings=writings, writing_time=writing_time
    )
    context = context_of(bench, steps, meter=meter)
    waiting, _ = await run(FakeModels(default=answer), context)
    assert isinstance(waiting, Waiting)
    assert waiting.held.limits == ("duration",)
    worked = world.clock.now() - started
    assert timedelta(minutes=30) - worked >= CALL_TIME

    world.clock.advance(hours=20)
    rest = bench.meter(
        ApprovedRun(world.clock.now(), permitted, worked=worked), spent_micros=meter.spent_micros
    )
    outcome, _ = await run(
        FakeModels(default=writer), dataclasses.replace(resumed(context, waiting), meter=rest)
    )
    assert isinstance(outcome, Finished)
    assert (answered(outcome).outcome, outcome.limits) == ("answered", ("duration",))


@pytest.mark.parametrize("failures", [1, 2])
async def test_search_service_is_asked_twice_with_a_new_access(bench: Bench, failures: int) -> None:
    """T016 (FR-24): the service that ranks the passages of a long document in « Lire » is asked a
    second time as well, with an access that has not given up on Google, and never a third."""
    world = bench.world
    world.indexed_document(world.contrats, ["contrat " * 40] * 6, name="Long.pdf")

    class Faulty(Counting):
        def embed_query(self, text: str) -> list[float]:
            vector = super().embed_query(text)
            if 1 < len(self.asked) <= 1 + failures:  # the first one is « Chercher »
                raise EmbeddingUnavailable("down")
            return vector

    world.embedder = embedder = Faulty(bench)
    renewed: list[DocumentAccess] = []

    def renew() -> DocumentAccess:
        renewed.append(bench.access())
        return renewed[-1]

    meter = bench.meter(ApprovedRun(world.now, permitted), characters=1_000)
    context = context_of(bench, [search(), read(), write()], meter=meter)
    context = dataclasses.replace(context, renew_access=renew)
    models = FakeModels(default=writer)
    if failures == 2:
        with pytest.raises(ApiError):
            await run(models, context)
        assert models.received == []
    else:
        outcome, _ = await run(models, context)
        assert answered(outcome).outcome == "answered"
    assert (len(embedder.asked), len(renewed)) == (3, 1)


async def test_refusal_is_not_a_failure(bench: Bench) -> None:
    """T016 (FR-30): the model is refused before the second writing, even for an instant: the run
    is over, and the text already finished is not shown as after a failure."""
    two_documents(bench)
    models, asked = FakeModels(default=writer), 0

    async def refused_once() -> bool:
        nonlocal asked
        asked += len(models.received) == 1
        return asked != 2  # 1: before the step; 2: before its call

    meter = bench.meter(ApprovedRun(bench.world.now, permitted), still_permitted=refused_once)
    with pytest.raises(ModelNotPermitted):
        await run(models, context_of(bench, [search(), write(), write()], meter=meter))
    assert (len(models.received), asked) == (1, 2)
