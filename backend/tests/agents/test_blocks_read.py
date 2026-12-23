"""« Lire »: one document, part by part, with the rights of the moment (spec 012, T012; plan
« Lire un document », « Limites »; FR-7, FR-9, FR-11, FR-15, FR-20, FR-25; AC-6, AC-13, AC-21)."""

from datetime import timedelta
from typing import Any

import pytest
from langchain_core.exceptions import ModelAPIError, ModelAuthenticationError
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.messages.ai import UsageMetadata

from app.agents.blocks.limits import ApprovedAnalysis, CallFailed, Meter
from app.agents.blocks.read import (
    DOCUMENT_NOTES_BYTES,
    PART_BYTES,
    DocumentNotes,
    notes_share,
    read_document,
)
from app.agents.blocks.search import ranking_vector
from app.agents.rag.citations import short_id
from app.agents.rag.prompts import escape_text
from app.core.llm import ModelEntry, input_bytes
from app.services.analyses import PlannedReading
from app.services.document_access import DocumentAccess
from tests.agents.bench import (
    CLAUDE,
    GEMINI,
    MAX_TOKENS,
    PASSAGE_ID,
    Bench,
    model_of,
    noted,
    planned,
    sent,
)
from tests.factories import Block
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels
from tests.services.test_search import unit

EMPTY = AIMessage(
    "",
    usage_metadata=UsageMetadata(input_tokens=900, output_tokens=16_000, total_tokens=16_900),
    response_metadata=MAX_TOKENS,
)
CUT = AIMessage("Préavis : trois mois [", response_metadata=MAX_TOKENS)
CLAUDE_CUT = AIMessage("Préavis", response_metadata={"stop_reason": "max_tokens"})


async def read(
    access: DocumentAccess,
    meter: Meter,
    document: PlannedReading,
    models: FakeModels,
    *,
    entry: ModelEntry = GEMINI,
    near: list[float] | None = None,
    notes_bytes: int = DOCUMENT_NOTES_BYTES,
) -> DocumentNotes:
    return await read_document(
        model_of(models, entry),
        access,
        meter,
        document,
        understanding="Comparer les préavis",
        near=near,
        notes_bytes=notes_bytes,
    )


async def test_document_is_read_in_parts_that_fit_once_escaped(bench: Bench) -> None:
    """FR-7: every passage is sent once, in the order of the text, in parts of 90 000 bytes at
    most, delimiters and escaping included; each call gets one part only."""
    world = bench.world
    texts = [f"{n} " + "l'été " * 1_500 for n in range(9)]  # 11 bytes become 13 or more
    document = world.indexed_document(world.contrats, texts, name="Bail & avenants.pdf")
    models = FakeModels(default=noted)
    meter = bench.meter(await bench.approved())
    characters = sum(map(len, texts))

    notes = await read(bench.access(), meter, planned(document, characters), models)

    assert len(models.received) > 1
    ids = [PASSAGE_ID.findall(sent(messages)) for messages in models.received]
    assert [i for part in ids for i in part] == [short_id(chunk) for chunk in document.chunks]
    for messages in models.received:
        zone = sent(messages).split("<documents>")[-1].split("</documents>")[0]
        assert len(zone.encode()) <= PART_BYTES + 200  # the element of the document
        assert input_bytes(messages) <= 95_000
    assert (notes.document_id, notes.name) == (document.id, "Bail & avenants.pdf")
    assert (notes.reading, notes.limits, len(notes.lines)) == ("full", (), 9)
    assert [passage.chunk_id for passage in notes.passages] == list(document.chunks)
    assert meter.characters_left == 1_800_000 - characters


@pytest.mark.parametrize("second", ["read", "empty"])
async def test_gemini_reasoning_that_uses_all_the_output_is_retried_once(
    bench: Bench, second: str
) -> None:
    """FR-11, AC-6: an empty answer, billed, is a failure; the second attempt is a call like
    another, and there is no third one: the document is « unread », without a reason."""
    world = bench.world
    document = world.indexed_document(world.contrats, ["Préavis de trois mois"])
    note = f"Préavis : trois mois [{short_id(document.chunks[0])}]"
    models = FakeModels(default=[EMPTY, note if second == "read" else EMPTY, note, note])
    access, meter = bench.access(), bench.meter(await bench.approved())
    share = planned(document, 21)

    notes = await read(access, meter, share, models)
    assert len(models.calls) == meter.calls == 2
    assert meter.spent_micros >= 900 + 16_000 * 2
    if second == "read":
        assert (notes.reading, notes.lines) == ("full", (note,))
        return
    assert notes == DocumentNotes(document.id)
    assert notes.reading == "unread"
    assert await read(access, meter, share, models) == notes  # asked again: not tried again
    assert len(models.calls) == 2


@pytest.mark.parametrize(
    ("entry", "failure"),
    [(GEMINI, CUT), (CLAUDE, CLAUDE_CUT), (GEMINI, "call"), (GEMINI, "error")],
    ids=["gemini-cut", "claude-cut", "tool-call", "error"],
)
async def test_other_failures_count_and_keep_what_was_read(
    bench: Bench, entry: ModelEntry, failure: Any
) -> None:
    """AC-6: a cut output, a tool call instead of notes (never run) and an error are failures as
    well. Two of them, in the second part, stop the document, which is then read « in part »."""
    world = bench.world
    document = world.indexed_document(world.contrats, ["a" * 60_000, "b" * 60_000, "c" * 60_000])

    def answer(messages: list[BaseMessage]) -> Any:
        if "a" * 20 in sent(messages):
            return noted(messages)
        if failure == "error":
            raise ModelAPIError("overloaded")
        if failure == "call":
            return AIMessage("", tool_calls=[{"name": "read", "args": {}, "id": "c1"}])
        return failure

    models = FakeModels(default=answer)
    meter = bench.meter(await bench.approved(), entry=entry)
    notes = await read(bench.access(), meter, planned(document, 180_000), models, entry=entry)
    assert len(models.calls) == 3
    assert (notes.reading, len(notes.lines), notes.limits) == ("partial", 1, ())


async def test_refused_key_is_not_a_failure_of_the_document(bench: Bench) -> None:
    """Plan « Limites »: another document would fail as well; the analysis stops at once."""
    world = bench.world
    document = world.indexed_document(world.contrats, ["Préavis"])
    models = FakeModels(by_model={GEMINI.id: ModelAuthenticationError("canary")})
    with pytest.raises(CallFailed) as failed:
        await read(
            bench.access(), bench.meter(await bench.approved()), planned(document, 7), models
        )
    assert (failed.value.fatal, len(models.calls)) == (True, 1)


@pytest.mark.parametrize("lost", ["before", "second part", "second attempt"])
async def test_right_lost_before_a_part_sends_nothing(bench: Bench, lost: str) -> None:
    """FR-15, FR-16, AC-13: the rights are read again before each part and each attempt. Lost
    meanwhile: nothing more is sent, what was noted is dropped, and nothing says why."""
    world = bench.world
    document = world.indexed_document(world.contrats, ["a" * 60_000, "b" * 60_000])

    def answer(messages: list[BaseMessage]) -> Any:
        bench.leave(world.contrats)
        return EMPTY if lost == "second attempt" else noted(messages)

    models = FakeModels(default=answer)
    access, meter = bench.access(), bench.meter(await bench.approved())
    if lost == "before":
        bench.leave(world.contrats)
    notes = await read(access, meter, planned(document, 120_000), models)
    assert notes == DocumentNotes(document.id)
    assert len(models.calls) == (0 if lost == "before" else 1)
    assert "b" * 20 not in "".join(sent(messages) for messages in models.received)


async def test_notes_without_a_passage_of_the_part_are_dropped(bench: Bench) -> None:
    """FR-8, plan « Conception de l'agent »: a line is kept only if it cites a passage of this
    part. The notes stop at their share, on a whole line: the document is then read in part."""
    world = bench.world
    document = world.indexed_document(world.contrats, ["Préavis", "Pénalités"])
    other = world.indexed_document(world.contrats, ["Ailleurs"])
    one, two = (short_id(chunk) for chunk in document.chunks)
    kept = [f"- Préavis : l'accord dit « trois mois » [{one}]", f"Pénalités : 5 % [{two}, {one}]"]
    answer = "\n".join(
        [
            "# Notes",
            f"  {kept[0]}  ",
            "Sans source",
            f"Autre document [{short_id(other.chunks[0])}]",
            "Inventé [ffffffff] [1]",
            kept[1],
        ]
    )
    access, meter = bench.access(), bench.meter(await bench.approved())

    async def notes_of(text: str, **options: Any) -> DocumentNotes:
        return await read(access, meter, planned(document, 16), FakeModels([text]), **options)

    notes = await notes_of(answer)
    assert (notes.reading, notes.lines) == ("full", tuple(kept))
    assert {passage.chunk_id for passage in notes.passages} == set(document.chunks)

    size = len(escape_text(kept[0]).encode()) + 1
    notes = await notes_of(answer, notes_bytes=size)
    assert (notes.reading, notes.lines) == ("partial", (kept[0],))
    assert [passage.chunk_id for passage in notes.passages] == [document.chunks[0]]

    # Nothing useful: it was read, and its rights can still be checked before the writing.
    notes = await notes_of("[NOT_FOUND]")
    assert (notes.reading, notes.lines, notes.passages) == ("full", (), ())
    assert notes.to_check == [document.chunks[0]]

    assert [notes_share(n) for n in (1, 4, 5, 20)] == [20_000, 20_000, 16_000, 4_000]


async def test_grown_document_is_not_read_beyond_its_share(bench: Bench) -> None:
    """FR-7, FR-9, FR-11: the share of the plan holds whatever the document has become, and so
    does what is left of the volume. The passages nearest to the request come first; the document
    is read « in part »."""
    world, wish = bench.world, "Comparer les préavis"
    texts = [letter * 10 for letter in "abcd"]
    weights = zip(texts, (0.4, 0.1, 0.3, 0.2), strict=True)
    world.embedder = FakeEmbedder(
        overrides={wish: unit((0, 1.0))} | {t: unit((0, 1.0), (1, d)) for t, d in weights}
    )
    document = world.indexed_document(world.contrats, [Block(text) for text in texts])
    models = FakeModels(default=noted)
    access, meter = bench.access(), bench.meter(await bench.approved(), characters=30)
    near = await ranking_vector(access, meter, wish)

    notes = await read(access, meter, planned(document, 20), models, near=near)
    assert (notes.reading, notes.limits) == ("partial", ())
    assert [passage.text for passage in notes.passages] == [texts[1], texts[3]]

    notes = await read(access, meter, planned(document, 40), models, near=near)
    assert (notes.reading, notes.limits) == ("partial", ("volume",))
    assert [passage.text for passage in notes.passages] == [texts[1]]

    calls = len(models.calls)
    notes = await read(access, meter, planned(document, 40), models, near=near)
    assert notes == DocumentNotes(document.id, limits=("volume",))
    assert len(models.calls) == calls


async def test_limit_reached_in_a_document_keeps_its_first_parts(bench: Bench) -> None:
    """FR-12: the reading stops, and what was read serves to write."""
    world = bench.world
    document = world.indexed_document(world.contrats, ["a" * 60_000, "b" * 60_000])
    analysis = await bench.approved()
    late = ApprovedAnalysis(
        analysis.engine,
        analysis.principal,
        analysis.organization_id,
        analysis.analysis_id,
        world.now - timedelta(minutes=24),
    )

    def slowly(messages: list[BaseMessage]) -> str:
        world.clock.advance(minutes=1)
        return noted(messages)

    models = FakeModels(default=slowly)
    notes = await read(bench.access(), bench.meter(late), planned(document, 120_000), models)
    assert (notes.reading, len(notes.lines), notes.limits) == ("partial", 1, ("duration",))
    assert len(models.calls) == 1
