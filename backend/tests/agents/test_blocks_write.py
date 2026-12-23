"""« Rédiger »: the result, from the notes still permitted, and its citations (spec 012, T013; plan
« Lecture et rédaction », « Limites »; case C2; FR-8, FR-10, FR-12, FR-16, FR-25; AC-5, AC-13,
AC-21)."""

from collections.abc import Sequence
from typing import Any

import pytest
from langchain_core.exceptions import ModelAPIError, ModelAuthenticationError, ModelRateLimitError
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.messages.ai import UsageMetadata

from app.agents.blocks.limits import CallFailed, LimitReached, Meter
from app.agents.blocks.read import DocumentNotes
from app.agents.blocks.write import AccessLost, Draft, NothingRead, WritingFailed, verify, write
from app.agents.rag.citations import short_id
from app.core.llm import ModelEntry, bounded, input_bytes, reserved_micros
from app.services.document_access import DocumentAccess
from tests.agents import make_passage
from tests.agents.bench import CLAUDE, GEMINI, MAX_TOKENS, Bench, model_of, sent
from tests.factories import IndexedDocument
from tests.fakes.models import FakeModels

EMPTY = AIMessage(
    "",
    usage_metadata=UsageMetadata(input_tokens=900, output_tokens=16_000, total_tokens=16_900),
    response_metadata=MAX_TOKENS,
)


def notes_of(document: IndexedDocument, *facts: str, name: str = "Contrat.pdf") -> DocumentNotes:
    """What « Lire » leaves of a document: `facts`, one per passage in their order."""
    passages = [
        make_passage(fact, chunk_id=chunk, document_id=document.id, document_name=name)
        for fact, chunk in zip(facts, document.chunks, strict=False)
    ]
    return DocumentNotes(
        document.id,
        "full",
        name,
        lines=tuple(f"{p.text} [{short_id(p.chunk_id)}]" for p in passages),
        passages=tuple(passages),
        first_read=document.chunks[0],
    )


async def draft_of(
    access: DocumentAccess,
    meter: Meter,
    documents: Sequence[DocumentNotes],
    models: FakeModels,
    entry: ModelEntry = GEMINI,
) -> Draft:
    return await write(
        model_of(models, entry),
        access,
        meter,
        request="Compare les préavis",
        understanding="Comparer les préavis des contrats",
        documents=documents,
    )


async def test_lost_document_never_reaches_the_writing(bench: Bench) -> None:
    """FR-16, AC-13: the rights on every document read are asked again before the writing. What was
    noted of a lost one is dropped, and it is « unread », even when it had left no note."""
    world = bench.world
    other = world.kb("Projets", world.acme, members={world.alice: "owner", world.carole: "reader"})
    kept = world.indexed_document(world.contrats, ["Préavis"])
    lost, silent = (world.indexed_document(other, ["Pénalités"]) for _ in range(2))
    documents = [
        notes_of(kept, "Trois mois"),
        notes_of(lost, "Secret perdu", name="Secret.pdf"),
        notes_of(silent),
    ]
    models = FakeModels(default=[f"Trois mois [{short_id(kept.chunks[0])}]"] * 3)
    access, meter = bench.access(world.contrats, other), bench.meter(await bench.approved())

    draft = await draft_of(access, meter, documents, models)
    assert "Secret perdu" in sent(models.received[0]) and "Secret.pdf" in sent(models.received[0])
    assert [d.reading for d in draft.documents] == ["full"] * 3

    bench.leave(other)
    draft = await draft_of(access, meter, documents, models)
    assert "Secret" not in sent(models.received[1])
    assert "Trois mois" in sent(models.received[1])
    assert draft.documents == [
        documents[0],
        DocumentNotes(lost.id),
        DocumentNotes(silent.id),
    ]

    bench.leave(world.contrats)
    with pytest.raises(AccessLost):
        await draft_of(access, meter, documents, models)
    with pytest.raises(AccessLost):  # lost before anything was read
        await draft_of(access, meter, [DocumentNotes(kept.id)], models)
    with pytest.raises(AccessLost):  # lost while it was being written
        await verify(access, draft)
    assert len(models.calls) == 2


async def test_right_lost_before_the_second_attempt(bench: Bench) -> None:
    """FR-15, FR-16: a call may last minutes, and a busy provider is given a moment: the rights
    are asked again before the second attempt, once this moment is over."""
    world = bench.world
    other = world.kb("Projets", world.acme, members={world.alice: "owner", world.carole: "reader"})
    kept, lost = (world.indexed_document(kb, ["Préavis"]) for kb in (world.contrats, other))
    documents = [notes_of(kept, "Trois mois"), notes_of(lost, "Secret perdu")]
    good = f"Trois mois [{short_id(kept.chunks[0])}]"

    def answer(messages: list[BaseMessage]) -> str:
        if len(models.calls) == 1:
            raise ModelRateLimitError("429")
        return good

    async def sleep(seconds: float) -> None:
        bench.leave(other)

    models = FakeModels(default=answer)
    meter = bench.meter(await bench.approved(), sleep=sleep)
    draft = await draft_of(bench.access(world.contrats, other), meter, documents, models)
    assert draft.text == good
    assert ["Secret" in sent(messages) for messages in models.received] == [True, False]
    assert [d.reading for d in draft.documents] == ["full", "unread"]


async def test_only_read_and_readable_passages_are_cited(bench: Bench) -> None:
    """FR-8, AC-5: of a passage noted, one never read, one invented and one whose right was lost
    while the result was written, only the first keeps its citation. None: no result."""
    world = bench.world
    other = world.kb("Projets", world.acme, members={world.alice: "owner", world.carole: "reader"})
    read = world.indexed_document(world.contrats, ["Préavis", "Jamais notée"])
    lost = world.indexed_document(other, ["Pénalités"])
    never = world.indexed_document(world.contrats, ["Jamais lu"])
    noted, unnoted = (short_id(chunk) for chunk in read.chunks)
    text = (
        f"| Contrat | Préavis |\n|---|---|\n| A | Trois mois [{noted}] |\n\n"
        f"Pénalités : 5 % [{short_id(lost.chunks[0])}] [{short_id(never.chunks[0])}]"
        f" [{unnoted}] [ffffffff]"
    )
    documents = [notes_of(read, "Trois mois"), notes_of(lost, "5 %")]
    access, meter = bench.access(world.contrats, other), bench.meter(await bench.approved())

    result = await verify(access, await draft_of(access, meter, documents, FakeModels([text])))
    assert [c.chunk_id for c in result.answer.citations] == [read.chunks[0], lost.chunks[0]]

    draft = await draft_of(access, meter, documents, FakeModels([text]))
    bench.leave(other)
    result = await verify(access, draft)
    assert result.answer.outcome == "answered"
    assert [c.chunk_id for c in result.answer.citations] == [read.chunks[0]]
    assert result.answer.answer.endswith("| A | Trois mois [1] |\n\nPénalités : 5 %")
    assert result.answer.citations_removed == 4
    assert [d.reading for d in result.documents] == ["full", "unread"]

    draft = await draft_of(access, meter, documents[:1], FakeModels(["Trois mois [ffffffff]"]))
    result = await verify(access, draft)
    assert (result.answer.outcome, result.answer.answer) == ("no_source", "")


async def test_nothing_noted_is_not_found_without_a_call(bench: Bench) -> None:
    """Plan « Conception de l'agent »: documents read and nothing useful. When none could be read,
    there is no result at all, and the error does not tell why."""
    world = bench.world
    document = world.indexed_document(world.contrats, ["Préavis"])
    models = FakeModels(default=["Inventé"])
    access, meter = bench.access(), bench.meter(await bench.approved())
    unread = DocumentNotes(document.id)
    for documents in ([notes_of(document)], [notes_of(document), unread]):
        result = await verify(access, await draft_of(access, meter, documents, models))
        assert (result.answer.outcome, result.answer.answer) == ("not_found", "")
        assert result.documents == documents
    with pytest.raises(NothingRead, match="no document of the plan could be read"):
        await draft_of(access, meter, [unread], models)
    assert models.calls == []


@pytest.mark.parametrize(
    ("entry", "metadata"),
    [(GEMINI, MAX_TOKENS), (CLAUDE, {"stop_reason": "max_tokens"})],
    ids=["gemini", "claude"],
)
async def test_cut_result_ends_on_a_whole_line(
    bench: Bench, entry: ModelEntry, metadata: dict[str, str]
) -> None:
    """FR-12, plan « Limites »: a result stopped by the maximum output is kept up to its last
    whole line, and says so; it is not written again."""
    world = bench.world
    document = world.indexed_document(world.contrats, ["Préavis"])
    line = f"- Préavis : trois mois [{short_id(document.chunks[0])}]"
    models = FakeModels(
        default=[AIMessage(f"# Bilan\n{line}\n- Pénalités : 5 [", response_metadata=metadata)]
    )
    access, meter = bench.access(), bench.meter(await bench.approved(), entry=entry)
    draft = await draft_of(access, meter, [notes_of(document, "Trois mois")], models, entry)
    assert (draft.text, draft.truncated) == (f"# Bilan\n{line}", True)
    result = await verify(access, draft)
    assert (result.answer.answer, result.truncated) == (
        "# Bilan\n- Préavis : trois mois [1]",
        True,
    )


async def test_gemini_empty_writing_is_retried_within_the_limits(bench: Bench) -> None:
    """FR-12, C2: an empty result, billed, is written again once, if the cost and the time still
    allow it; then the analysis fails, without a result."""
    world = bench.world
    document = world.indexed_document(world.contrats, ["Préavis"])
    documents = [notes_of(document, "Trois mois")]
    good = f"Trois mois [{short_id(document.chunks[0])}]"
    one_line = AIMessage("Trois mo", response_metadata=MAX_TOKENS)  # no whole line to keep
    call = AIMessage("", tool_calls=[{"name": "read", "args": {}, "id": "c1"}])
    access, analysis = bench.access(), await bench.approved()

    async def attempt(*replies: Any, **limits: Any) -> tuple[Any, int]:
        models = FakeModels(default=lambda messages: _next(script))
        script = list(replies)
        meter = bench.meter(analysis, **limits)
        try:
            outcome: Any = (await draft_of(access, meter, documents, models)).text
        except Exception as error:
            outcome = type(error)
        return outcome, len(models.calls)

    def _next(script: list[Any]) -> Any:
        reply = script.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    for failure in (EMPTY, one_line, call, ModelAPIError("overloaded")):
        assert await attempt(failure, good) == (good, 2)
    assert await attempt(EMPTY, EMPTY, good) == (WritingFailed, 2)
    assert await attempt(ModelAPIError("a"), ModelAPIError("b"), good) == (CallFailed, 2)
    assert await attempt(ModelAuthenticationError("canary"), good) == (CallFailed, 1)

    # One attempt fits in what is left, not two.
    whole = reserved_micros(bounded(GEMINI, 16_000), 8_000)
    assert await attempt(EMPTY, good, cost_micros=whole) == (WritingFailed, 1)
    assert await attempt(good, cost_micros=1_000) == (LimitReached, 0)


async def test_notes_are_measured_once_escaped(bench: Bench) -> None:
    """Plan « Garantie »: whatever the notes, the names and the request become once escaped, the
    call stays under what is reserved for it; a document whose notes are cut is read in part."""
    world = bench.world
    documents = []
    for n in range(20):
        document = world.indexed_document(world.contrats, ["Préavis"])
        notes = notes_of(document, "Trois mois", name='"' * 200)
        line = "'" * 700 + notes.lines[0]  # six bytes for each quote
        documents.append(
            DocumentNotes(
                document.id,
                "full",
                notes.name,
                (line,) if n else notes.lines,
                notes.passages,
                notes.first_read,
            )
        )
    models = FakeModels(default=["Trois mois"])
    draft = await draft_of(bench.access(), bench.meter(await bench.approved()), documents, models)
    (received,) = models.received
    assert input_bytes(received) <= 95_000
    assert [d.reading for d in draft.documents] == ["full", *["partial"] * 19]
