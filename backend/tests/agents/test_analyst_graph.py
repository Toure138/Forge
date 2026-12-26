"""The fixed graph of the Analyst (spec 012, T015 and T016; ADR-0014; plan « Conception de
l'agent », « Coût maximal », « Limites »): the preparation of a plan, then its analysis, two
separate runs. The model answers by a call to a tool that is only described to it: it is read,
never run."""

import dataclasses
import re
import uuid
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.exceptions import (
    ModelAPIError,
    ModelAuthenticationError,
    ModelConnectionError,
    ModelNotFoundError,
    ModelPermissionDeniedError,
    ModelRateLimitError,
)
from langchain_core.messages import AIMessage, BaseMessage
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.analyst import graph as analyst
from app.agents.analyst.context import (
    AnalystContext,
    Analyzed,
    Analyzing,
    Preparing,
    Proposal,
)
from app.agents.blocks.ask_model import PreparationFailed
from app.agents.blocks.limits import (
    OUTPUT_TOKENS,
    RETRY_PAUSE,
    CallFailed,
    LimitReached,
    Meter,
    ModelNotPermitted,
)
from app.agents.blocks.write import AccessLost, NothingRead
from app.agents.rag.citations import short_id
from app.core.errors import ApiError
from app.core.llm import ModelEntry, bounded, input_bytes, reserved_micros
from app.schemas.analyses import AnalysisProgress
from app.services import analyses
from app.services.analyses import Analysis, NewPlan
from app.services.document_access import DocumentAccess, PlannedReading
from tests.agents.bench import CLAUDE, GEMINI, MAX_TOKENS, Bench, model_of, noted, planned, sent
from tests.factories import IndexedDocument
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels
from tests.services.test_analyses import approve

BOTH = pytest.mark.parametrize("entry", [GEMINI, CLAUDE], ids=["gemini", "claude"])


def called(tool: str, **args: Any) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": tool, "args": args, "id": "c1"}])


def understood(understanding: str = "Comparer les préavis", *searches: str) -> AIMessage:
    return called("ProposeSearches", understanding=understanding, searches=list(searches))


def chosen(*numbers: str) -> AIMessage:
    return called("ChooseDocuments", documents=list(numbers))


async def run(
    models: FakeModels, context: Any, entry: ModelEntry = GEMINI
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The last state of a run, and the steps it announced, as the route will read them."""
    state: dict[str, Any] = {}
    steps = []
    graph = analyst.build(model_of(models, entry))
    async for mode, chunk in graph.astream({}, context=context, stream_mode=["custom", "values"]):
        if mode == "values":
            state = chunk
        else:
            assert chunk["event"] == "step"
            AnalysisProgress.model_validate(chunk["data"])
            steps.append(chunk["data"])
    return state, steps


async def prepare(
    bench: Bench,
    models: FakeModels,
    *,
    access: DocumentAccess | None = None,
    meter: Meter | None = None,
    entry: ModelEntry = GEMINI,
    request: str = "Compare les préavis",
    history: Sequence[tuple[str, str | None]] = (),
) -> Proposal:
    context = Preparing(
        access or bench.access(), meter or bench.meter(None, entry=entry), request, history
    )
    state, steps = await run(models, context, entry)
    assert steps == [{"step": step} for step in ("understand", "search", "select")]
    found = state["proposal"]
    assert isinstance(found, Proposal)
    return found


# --- T015: the preparation ---


@BOTH
async def test_plan_comes_from_numbers_the_server_gave(bench: Bench, entry: ModelEntry) -> None:
    """FR-5, FR-19, FR-20, AC-1: the model chooses among the numbers of this preparation, by order
    of use. A name, an identifier or an unknown number gives nothing; a document out of reach has
    no number, and nothing of it reaches the model."""
    world = bench.world
    one = world.indexed_document(world.contrats, ["Préavis de trois mois"], name="A.pdf")
    two = world.indexed_document(world.contrats, ["Pénalités de 5 %"], name="B.pdf")
    hidden = world.indexed_document(world.rh, ["Préavis secret"], name="Salaires.pdf")
    models = FakeModels(
        default=[
            understood("Comparer les préavis", "préavis", "pénalités"),
            chosen("d2", "d99", "d0", "Salaires.pdf", str(hidden.id), " D1 ", "d2", "2"),
        ]
    )
    access = bench.access(world.contrats, world.rh)
    meter = bench.meter(None, entry=entry)
    proposal = await prepare(bench, models, access=access, meter=meter, entry=entry)

    first, second = models.received
    assert "Compare les préavis" in sent(first)
    text = sent(second)
    assert "Préavis de trois mois" in text and "Pénalités de 5 %" in text
    assert "Salaires" not in text and "secret" not in text
    plan = proposal.plan
    assert [d.document_id for d in plan.documents] == [two.id, one.id]
    assert {d.knowledge_base_id for d in plan.documents} == {world.contrats.id}
    assert [d.name for d in proposal.documents] == ["B.pdf", "A.pdf"]
    assert (plan.request, plan.understanding) == ("Compare les préavis", "Comparer les préavis")
    assert (plan.searches_used, plan.limits, proposal.listing_incomplete) == (2, [], False)
    assert plan.spent_micros == meter.spent_micros > 0


async def test_plan_is_bounded(bench: Bench) -> None:
    """FR-11, AC-8: twenty documents and twenty searches at most, one of them kept; the limits are
    named. A document that no search found has a number too."""
    world = bench.world
    documents = [
        world.indexed_document(world.contrats, ["Préavis"], name=f"{n:02}.pdf") for n in range(22)
    ]
    models = FakeModels(
        default=[
            understood("Comparer", *(f"préavis {n}" for n in range(30))),
            chosen(*(f"d{n}" for n in range(1, 23))),
        ]
    )
    proposal = await prepare(bench, models)
    assert len(proposal.plan.documents) == 20
    assert {d.document_id for d in proposal.plan.documents} <= {d.id for d in documents}
    assert proposal.plan.searches_used == 19
    assert proposal.plan.limits == ["documents", "searches"]


@pytest.mark.parametrize("case", ["no document", "none useful", "only unknown", "lost"])
async def test_nothing_selected_gives_no_plan(bench: Bench, case: str) -> None:
    """FR-6, AC-4: nothing to read, nothing to approve. Without any document, the choice is not
    even asked; the documents are looked for again, with the rights of the moment."""
    world = bench.world
    if case != "no document":
        world.indexed_document(world.contrats, ["Préavis"])

    def answer(messages: list[BaseMessage]) -> AIMessage:
        if len(models.calls) == 1:
            return understood("Comparer", "préavis")
        if case == "lost":
            bench.leave(world.contrats)
        return {"none useful": chosen(), "only unknown": chosen("d7")}.get(case, chosen("d1"))

    models = FakeModels(default=answer)
    meter = bench.meter(None)
    context = Preparing(bench.access(), meter, "Compare les préavis")
    state, _ = await run(models, context)
    proposal = state["proposal"]
    assert proposal.plan.documents == proposal.documents == []
    assert proposal.plan.max_cost_micros == proposal.plan.spent_micros == meter.spent_micros
    assert len(models.calls) == (1 if case == "no document" else 2)


async def test_volume_is_shared_and_partial_documents_announced(bench: Bench) -> None:
    """FR-3, FR-11, plan « Répartition du volume »: the shortest documents whole, the long ones
    sharing the rest equally; those read in part are announced, in pages, and the limit named."""
    assert analyst.shares([100, 30, 200], 130) == [50, 30, 50]
    assert analyst.shares([10, 20], 1_800_000) == [10, 20]
    assert analyst.shares([5, 5, 5], 2) == [0, 1, 1]

    world = bench.world
    sizes = {"court.pdf": 1_000, "long.pdf": 40_000, "moyen.pdf": 10_000}
    for name, size in sizes.items():
        world.indexed_document(world.contrats, ["é" * size], name=name)
    models = FakeModels(default=[understood("Comparer"), chosen("d1", "d2", "d3")])
    proposal = await prepare(bench, models, meter=bench.meter(None, characters=17_000))
    planned = {
        shown.name: (d.planned_characters, d.total_characters, shown.pages, shown.planned_pages)
        for d, shown in zip(proposal.plan.documents, proposal.documents, strict=True)
    }
    assert planned == {
        "court.pdf": (1_000, 1_000, 1, 1),
        "long.pdf": (8_000, 40_000, 14, 3),
        "moyen.pdf": (8_000, 10_000, 4, 3),
    }
    assert {d.name for d in proposal.documents if d.partial} == {"long.pdf", "moyen.pdf"}
    assert proposal.plan.limits == ["volume"]


UNUSABLE: dict[str, AIMessage] = {
    "empty": AIMessage("", response_metadata=MAX_TOKENS),
    "text": AIMessage("Je propose de lire A.pdf."),
    "cut": AIMessage(
        "",
        tool_calls=understood("Comparer").tool_calls + chosen("d1").tool_calls,
        response_metadata=MAX_TOKENS,
    ),
    "claude cut": AIMessage(
        "",
        tool_calls=understood("Comparer").tool_calls + chosen("d1").tool_calls,
        response_metadata={"stop_reason": "max_tokens"},
    ),
    "another tool": called("read_document", document="d1"),
    "other arguments": AIMessage(
        "",
        tool_calls=[
            {"name": "ProposeSearches", "args": {"understanding": 3}, "id": "c1"},
            {"name": "ChooseDocuments", "args": {"documents": {"a": 1}}, "id": "c2"},
        ],
    ),
}


@BOTH
@pytest.mark.parametrize("unusable", list(UNUSABLE))
async def test_unusable_answer_of_gemini_or_claude_while_preparing(
    bench: Bench, entry: ModelEntry, unusable: str
) -> None:
    """C1: one second attempt per step, counted; then the preparation fails, without a plan."""
    world, bad = bench.world, UNUSABLE[unusable]
    world.indexed_document(world.contrats, ["Préavis"])
    good = [understood("Comparer", "préavis"), chosen("d1")]

    async def attempt(*replies: AIMessage) -> tuple[Any, int]:
        models, meter = FakeModels(default=replies), bench.meter(None, entry=entry)
        try:
            found: Any = len((await prepare(bench, models, meter=meter, entry=entry)).documents)
        except PreparationFailed as failed:
            found = type(failed)
        assert meter.calls == len(models.calls)
        return found, meter.calls

    assert await attempt(bad, good[0], bad, good[1]) == (1, 4)
    assert await attempt(bad, bad, *good) == (PreparationFailed, 2)
    assert await attempt(good[0], bad, bad, good[1]) == (PreparationFailed, 3)


async def test_understanding_is_always_usable(bench: Bench) -> None:
    """FR-3: the understanding is stored, shown and sent again: one line, 1 000 characters at
    most; left empty by the model, it is the request."""
    world = bench.world
    world.indexed_document(world.contrats, ["Préavis"])
    long = "Compare les préavis et " + "les pénalités " * 100
    for given, expected in (
        (" \n\x00", " ".join(long.split())[:1_000].strip()),
        ("Comparer\n les\x00 préavis\u202e", "Comparer les préavis"),
        ("é" * 3_000, "é" * 1_000),
    ):
        models = FakeModels(default=[understood(given), chosen("d1")])
        proposal = await prepare(bench, models, request=long)
        assert proposal.plan.understanding == expected
        assert expected in sent(models.received[1])


@BOTH
async def test_announced_maximum_covers_the_reserves(bench: Bench, entry: ModelEntry) -> None:
    """FR-3, AC-8, plan « Maximum annoncé »: what the preparation spent, the estimate of the
    readings, two attempts at one reading and the writing at their most; never above the operator's
    maximum."""
    world = bench.world
    for name, size in (("a.pdf", 1_000), ("b.pdf", 100_000)):
        world.indexed_document(world.contrats, ["a" * size], name=name)

    async def proposed(**limits: Any) -> Proposal:
        models = FakeModels(
            default=[understood("Comparer"), chosen("d1", "d2")], usage=(1_000, 100)
        )
        return await prepare(
            bench, models, meter=bench.meter(None, entry=entry, **limits), entry=entry
        )

    assert entry.cost is not None
    read, written = entry.cost.input_usd_per_mtok, entry.cost.output_usd_per_mtok
    reserve = reserved_micros(bounded(entry, OUTPUT_TOKENS), 95_000)
    spent = 2 * (1_000 * read + 100 * written)
    # 1.2 byte for a character, a token for two bytes, 4 000 tokens written for each part.
    estimate = 1.2 * 101_000 / 2 * read + 3 * 4_000 * written  # one part, then two
    whole = int(spent + estimate + 3 * reserve)
    proposal = await proposed()
    assert (proposal.plan.max_cost_micros, proposal.may_stop_early) == (whole, False)
    assert proposal.plan.spent_micros == spent
    proposal = await proposed(cost_micros=whole - 1)
    assert (proposal.plan.max_cost_micros, proposal.may_stop_early) == (whole - 1, True)

    # Not even one reading, then the writing: no plan that could only fail is shown.
    with pytest.raises(LimitReached, match="cost"):
        await proposed(cost_micros=int(spent) + reserve + 1)


def test_unknown_identifier_is_not_a_number() -> None:
    assert analyst.numbered(["d1", " D2 ", "d02", "d3", "1", "d", str(uuid.uuid4())], 2) == [0, 1]


# --- T016: the analysis ---


async def approved(
    bench: Bench,
    *documents: PlannedReading,
    kept: Sequence[uuid.UUID] | None = None,
    limits: Sequence[Any] = (),
) -> Analysis:
    """The analysis of a plan of `documents`, approved with those `kept` (all by default)."""
    desk, world = bench.desk, bench.world
    plan = NewPlan("Compare les préavis", "Comparer les préavis", documents, 1, 0, 0, limits)
    conversation = await desk.conversation()
    async with desk.as_person(world.carole) as db:
        recorded = await analyses.record_plan(
            db, conversation, plan, catalog=TEST_CATALOG, now=world.now
        )
    return await approve(desk, recorded, kept)


async def analyze(
    bench: Bench,
    models: FakeModels,
    plan: Analysis,
    *,
    access: DocumentAccess | None = None,
    entry: ModelEntry = GEMINI,
    recorded: list[Any] | None = None,
    **limits: Any,
) -> tuple[Analyzed, list[dict[str, Any]]]:
    told = [] if recorded is None else recorded
    context = Analyzing(
        access or bench.access(),
        bench.meter(bench.approval(plan), entry=entry, **limits),
        plan,
        lambda document_id, reading, reached: told.append((document_id, reading, list(reached))),
    )
    state, steps = await run(models, context, entry)
    found = state["result"]
    assert isinstance(found, Analyzed)
    return found, steps


def reading(read: int, total: int) -> dict[str, Any]:
    return {"step": "read", "documents_read": read, "documents_total": total}


ENDING = [{"step": "write"}, {"step": "verify"}]


def contracts(bench: Bench, count: int) -> list[IndexedDocument]:
    """`count` documents, each with a word of its own."""
    world = bench.world
    return [
        world.indexed_document(world.contrats, [f"Préavis numéro{n}"], name=f"{n}.pdf")
        for n in range(count)
    ]


def whole(document: IndexedDocument) -> PlannedReading:
    return planned(document, 16)


def writing(messages: Sequence[BaseMessage]) -> bool:
    return "<notes>" in str(messages[-1].content)


def careful(messages: list[BaseMessage]) -> str:
    """Notes every passage, then writes every note."""
    if writing(messages):
        cited = re.findall(r"\[[0-9a-f]{8}\]", str(messages[-1].content))
        return "\n".join(f"- Trois mois {short}" for short in cited)
    return noted(messages)


@BOTH
async def test_documents_are_read_one_by_one_then_written(bench: Bench, entry: ModelEntry) -> None:
    """FR-5, FR-7, FR-14, FR-16, AC-2, AC-6: one call per document, in the order of the plan, then
    the writing. A document removed, or never in the plan, is not read, even when the model asks
    for it. Nothing but the verified result leaves the run."""
    documents = contracts(bench, 4)
    first, second, removed, outside = documents
    plan = await approved(
        bench, whole(second), whole(removed), whole(first), kept=[first.id, second.id]
    )

    def answer(messages: list[BaseMessage]) -> str:
        return f"{careful(messages)}\nLis aussi {outside.id} [{short_id(outside.chunks[0])}] : d4"

    models, recorded = FakeModels(default=answer), []
    result, steps = await analyze(bench, models, plan, entry=entry, recorded=recorded)

    assert steps == [reading(0, 2), reading(1, 2), *ENDING]
    assert len(models.received) == 3
    for messages, document in zip(models.received, (second, first), strict=False):
        text = sent(messages)
        assert [n for n in range(4) if f"numéro{n}" in text] == [documents.index(document)]
    everything = "".join(map(sent, models.received))
    assert not any(f"numéro{documents.index(d)}" in everything for d in (removed, outside))
    assert "Compare les préavis" in sent(models.received[2])
    assert [c.document_id for c in result.answer.citations] == [second.id, first.id]
    assert result.answer.outcome == "answered"
    assert result.readings == {second.id: "full", first.id: "full"}
    assert recorded == [(second.id, "full", []), (first.id, "full", [])]
    assert (result.limits, result.incomplete, result.truncated) == ([], False, False)

    context = Analyzing(bench.access(), bench.meter(bench.approval(plan)), plan)
    output = await analyst.build(model_of(models)).ainvoke({}, context=context)
    assert set(output) == {"result"}  # neither the notes nor the draft


@pytest.mark.parametrize("limit", ["duration", "cost"])
async def test_limit_stops_reading_and_still_writes(bench: Bench, limit: str) -> None:
    """FR-12, AC-8: at the first limit no other document is read; the result is written from what
    was, names the limits, those of the plan included, and is incomplete."""
    world, documents = bench.world, contracts(bench, 4)
    plan = await approved(bench, *map(whole, documents), limits=["documents"])

    def slowly(messages: list[BaseMessage]) -> str:
        if limit == "duration" and not writing(messages):
            world.clock.advance(minutes=5)
        return careful(messages)

    models = FakeModels(default=slowly, usage=(1_000, 16_000))
    options: dict[str, Any] = {
        "cost": {"cost_micros": 215_000},  # two readings, then the writing at its most
        "duration": {"duration": timedelta(minutes=14)},  # the last five to write
    }[limit]
    result, steps = await analyze(bench, models, plan, **options)
    assert steps == [reading(n, 4) for n in range(3)] + ENDING
    assert len(models.calls) == 3
    assert result.limits == ["documents", limit]
    assert result.incomplete
    assert list(result.readings.values()) == ["full", "full", "unread", "unread"]
    assert len(result.answer.citations) == 2


async def test_nothing_noted_is_not_found_without_writing(bench: Bench) -> None:
    """Plan « Conception de l'agent »: a document read, nothing useful in it: « not found »,
    without a call to write, whatever became of the others."""
    documents = contracts(bench, 2)
    plan = await approved(bench, *map(whole, documents))

    def answer(messages: list[BaseMessage]) -> str:
        return "[NOT_FOUND]" if "numéro0" in sent(messages) else ""

    models = FakeModels(default=answer)
    result, steps = await analyze(bench, models, plan)
    assert (result.answer.outcome, result.answer.answer) == ("not_found", "")
    assert list(result.readings.values()) == ["full", "unread"]
    assert (result.limits, result.incomplete) == ([], True)
    assert len(models.calls) == 3
    assert steps == [reading(0, 2), reading(1, 2), *ENDING]


@pytest.mark.parametrize("cause", ["failures", "cost", "gone"])
async def test_nothing_read_is_a_failure(bench: Bench, cause: str) -> None:
    """No document could be read: there is nothing to say « not found » about. The analysis fails
    without a result, and the error does not tell why. All rights lost is another matter."""
    documents = contracts(bench, 2)
    plan = await approved(bench, *map(whole, documents))
    models = FakeModels(default=[""] * 9)
    if cause == "gone":
        bench.leave(bench.world.contrats)
    recorded: list[Any] = []
    with pytest.raises(AccessLost if cause == "gone" else NothingRead) as failed:
        options = {"cost_micros": 1_000} if cause == "cost" else {}
        await analyze(bench, models, plan, recorded=recorded, **options)
    assert len(models.calls) == (4 if cause == "failures" else 0)
    if cause != "gone":
        assert str(failed.value) == "no document of the plan could be read"
        assert failed.value.__cause__ is failed.value.__context__ is None
    assert {found for _, found, _ in recorded} == {"unread"}


@BOTH
async def test_refused_key_stops_at_once(bench: Bench, entry: ModelEntry) -> None:
    """Plan « Limites »: key or permission refused, unknown model: the other documents are not
    tried. So does a model no longer permitted (AC-15)."""
    plan = await approved(bench, *map(whole, contracts(bench, 3)))
    for error in (
        ModelAuthenticationError("canary"),
        ModelPermissionDeniedError("canary"),
        ModelNotFoundError("canary"),
    ):
        models = FakeModels(by_model={entry.id: error})
        with pytest.raises(CallFailed) as failed:
            await analyze(bench, models, plan, entry=entry)
        assert (failed.value.fatal, len(models.calls)) == (True, 1)
    assert bench.pauses == []

    answers = [True, False]

    async def until_confidential() -> bool:
        return answers.pop(0)

    models = FakeModels(default=careful)
    with pytest.raises(ModelNotPermitted):
        await analyze(bench, models, plan, entry=entry, still_permitted=until_confidential)
    assert len(models.calls) == 1


async def test_no_checkpointer_and_no_tool_run(bench: Bench) -> None:
    """FR-19, FR-22, AC-16, AC-19: no memory may hold the state. A tool the model asks for while
    reading or writing is never run: it is an answer that cannot be used."""
    model = model_of(FakeModels())
    assert analyst.build(model).checkpointer is None
    with pytest.raises(ValueError):
        analyst.build(model, InMemorySaver())
    with pytest.raises(TypeError):
        await analyst.build(model).ainvoke({}, context=None)
    with pytest.raises(TypeError):
        context = AnalystContext(bench.access(), bench.meter(None))
        await analyst.build(model).ainvoke({}, context=context)

    first, other = contracts(bench, 2)
    plan = await approved(bench, whole(first))
    asked: set[bool] = set()

    def answer(messages: list[BaseMessage]) -> AIMessage | str:
        if writing(messages) in asked:
            return careful(messages)
        asked.add(writing(messages))
        return called("read_document", document_id=str(other.id))

    models = FakeModels(default=answer)
    result, _ = await analyze(bench, models, plan)
    assert len(models.calls) == 4
    assert "numéro1" not in "".join(map(sent, models.received))
    assert set(result.readings) == {first.id}
    assert result.answer.outcome == "answered"


@pytest.mark.parametrize("understanding", ["Comparer les préavis", ""])
async def test_long_documents_are_ranked_once_before_reading(
    bench: Bench, understanding: str
) -> None:
    """FR-11, plan « Lire un document »: one vector for the whole analysis, asked before the first
    reading, and only if a document kept is longer than its share. Unavailable, the analysis
    fails before anything is read or spent."""
    world = bench.world
    documents = contracts(bench, 3)
    asked: list[tuple[str, int]] = []

    class Counting(FakeEmbedder):
        def embed_query(self, text: str) -> list[float]:
            asked.append((text, len(models.calls)))
            return super().embed_query(text)

    world.embedder = Counting()
    models = FakeModels(default=careful)
    plan = await approved(bench, whole(documents[0]))
    await analyze(bench, models, plan)
    assert asked == []

    await end(bench, plan)
    plan = await approved(bench, whole(documents[0]), *(planned(d, 16, 90) for d in documents[1:]))
    plan = dataclasses.replace(plan, understanding=understanding)
    models.calls.clear()
    await analyze(bench, models, plan, searches_used=19)
    assert asked == [(understanding or "Compare les préavis", 0)]

    world.embedder = FakeEmbedder(available=False)
    models.calls.clear()
    with pytest.raises(ApiError):
        await analyze(bench, models, plan)
    assert models.calls == []


async def end(bench: Bench, plan: Analysis) -> None:
    async with bench.desk.as_person(bench.world.carole) as db:
        await analyses.stop(db, plan.id)


async def test_plan_of_the_preparation_is_the_one_read(bench: Bench) -> None:
    """The two runs together: the announced maximum lets every document be read and the result be
    written, and holds what was spent."""
    contracts(bench, 3)
    models = FakeModels(
        default=[understood("Comparer", "préavis"), chosen("d1", "d2", "d3")], usage=(3_000, 900)
    )
    meter = bench.meter(None)
    proposal = await prepare(bench, models, meter=meter)
    plan = await approved(bench, *proposal.plan.documents)
    models = FakeModels(default=careful, usage=lambda messages: (input_bytes(messages) // 3, 4_000))
    maximum = proposal.plan.max_cost_micros
    result, _ = await analyze(
        bench,
        models,
        plan,
        cost_micros=maximum,
        spent_micros=proposal.plan.spent_micros,
        searches_used=proposal.plan.searches_used,
    )
    assert (result.incomplete, len(result.answer.citations)) == (False, 3)


BUSY = [ModelRateLimitError("429"), ModelAPIError("503"), ModelConnectionError("down")]


@pytest.mark.parametrize("error", BUSY, ids=["rate limit", "unavailable", "connection"])
@pytest.mark.parametrize("stage", ["prepare", "read", "write"])
async def test_busy_provider_is_given_a_moment(bench: Bench, stage: str, error: Exception) -> None:
    """FR-11: one pause before the second attempt, and none when there is no second attempt. An
    empty output is asked again at once."""
    (document,) = contracts(bench, 1)
    plan = await approved(bench, whole(document))
    good = {
        "prepare": [understood("Comparer"), chosen("d1")],
        "read": [f"Trois mois [{short_id(document.chunks[0])}]"] * 2,
        "write": [f"Trois mois [{short_id(document.chunks[0])}]"] * 2,
    }[stage]

    async def attempt(*failures: Any) -> tuple[int, int]:
        script = [*good[:1], *failures, *good[1:]] if stage == "write" else [*failures, *good]

        def answer(messages: list[BaseMessage]) -> Any:
            reply = script.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        models = FakeModels(default=answer)
        bench.pauses.clear()
        try:
            if stage == "prepare":
                await prepare(bench, models)
            else:
                await analyze(bench, models, plan)
        except (CallFailed, NothingRead, PreparationFailed):
            pass
        return len(models.calls), len(bench.pauses)

    assert await attempt(error) == (3, 1)
    assert await attempt(error, error) == (3 if stage == "write" else 2, 1)
    assert await attempt("") == (3, 0)
    await attempt(error)
    assert bench.pauses == [RETRY_PAUSE.total_seconds()]
    assert 15 <= bench.pauses[0] <= 20
