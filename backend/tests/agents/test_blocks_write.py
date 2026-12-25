"""« Rédiger »: the result, from the notes still permitted, and its citations (spec 012, T013; plan
« Lecture et rédaction », « Limites »; case C2; FR-8, FR-10, FR-12, FR-16, FR-25; AC-5, AC-13,
AC-21)."""

import dataclasses
from collections.abc import Sequence
from typing import Any, cast
from uuid import UUID

import pytest
from langchain_core.exceptions import ModelAPIError, ModelAuthenticationError, ModelRateLimitError
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.messages.ai import UsageMetadata

from app.agents.blocks.limits import ApprovedRun, CallFailed, LimitReached, Meter
from app.agents.blocks.prompts import passage_element
from app.agents.blocks.read import DOCUMENT_NOTES_BYTES, DocumentNotes, read_document
from app.agents.blocks.write import (
    AccessLost,
    Draft,
    NothingRead,
    WritingFailed,
    WrittenText,
    rewrite,
    to_keep,
    verify,
    write,
    write_from_passages,
)
from app.agents.rag.citations import short_id
from app.core.llm import ModelEntry, bounded, input_bytes, reserved_micros
from app.services.document_access import DocumentAccess
from app.services.search import Passage
from tests.agents import make_passage
from tests.agents.bench import (
    CLAUDE,
    GEMINI,
    MAX_TOKENS,
    Bench,
    model_of,
    noted,
    permitted,
    planned,
    sent,
)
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


def again(text: str) -> list[BaseMessage]:
    return [SystemMessage("Réécriture"), HumanMessage(text)]


async def first_text(
    bench: Bench, access: DocumentAccess, documents: Sequence[DocumentNotes], text: str
) -> WrittenText:
    """What a first writing hands to the next step."""
    meter = bench.meter(ApprovedRun(bench.world.now, permitted))
    draft = await draft_of(access, meter, documents, FakeModels([text]))
    return to_keep(draft, await verify(access, draft))


@pytest.mark.parametrize(
    "lost", ["cited", "never cited", "while it was written", "between attempts"]
)
async def test_rewriting_stops_if_a_support_is_lost(bench: Bench, lost: str) -> None:
    """Spec 018 (FR-28; plan « Reprendre un texte »): a text owes something to every document its
    writing was given, cited or not. One of them lost, it is not sent again: the run stops, without
    saying which one. A text taken up twice keeps the supports of the first one."""
    world = bench.world
    other = world.kb("Projets", world.acme, members={world.alice: "owner", world.carole: "reader"})
    kept = world.indexed_document(world.contrats, ["Préavis"])
    gone = world.indexed_document(other, ["Pénalités"])
    documents = [notes_of(kept, "Trois mois"), notes_of(gone, "5 %", name="Secret.pdf")]
    cited = f"Trois mois [{short_id(kept.chunks[0])}]"
    if lost == "cited":
        cited += f"\nPénalités : 5 % [{short_id(gone.chunks[0])}]"
    access = bench.access(world.contrats, other)
    if lost == "while it was written":
        meter = bench.meter(await bench.approved())
        draft = await draft_of(access, meter, documents, FakeModels([cited]))
        bench.leave(other)
        text = to_keep(draft, await verify(access, draft))
    else:
        text = await first_text(bench, access, documents, cited)
    assert (set(text.supports), text.text) == ({kept.chunks[0], gone.chunks[0]}, cited)

    async def sleep(seconds: float) -> None:
        bench.leave(other)

    models = FakeModels(default=[cited] * 9)
    model, meter = model_of(models), bench.meter(ApprovedRun(world.now, permitted), sleep=sleep)
    if lost == "between attempts":  # the rights are read again before the second one

        def busy(messages: list[BaseMessage]) -> str:
            if len(models.calls) == 1:
                raise ModelRateLimitError("429")
            return cited

        models = FakeModels(default=busy)
        with pytest.raises(AccessLost):
            await rewrite(model_of(models), access, meter, previous=text, messages_of=again)
        assert len(models.calls) == 1
        return
    if lost != "while it was written":
        draft = await rewrite(model, access, meter, previous=text, messages_of=again)
        text = to_keep(draft, await verify(access, draft))
        assert set(text.supports) == {kept.chunks[0], gone.chunks[0]}
        bench.leave(other)
    calls = len(models.calls)
    with pytest.raises(AccessLost) as stopped:
        await rewrite(model, access, meter, previous=text, messages_of=again)
    assert len(models.calls) == calls
    assert "Secret" not in str(stopped.value)


async def test_rewriting_keeps_only_known_sources(bench: Bench) -> None:
    """FR-20, AC-13: the sources of the previous text, written by identifier, and no other: neither
    an invented one, nor a passage of the same document that it did not cite, nor a number. A
    source lost while it is written again is not shown. The rights are read before each attempt."""
    world = bench.world
    other = world.kb("Projets", world.acme, members={world.alice: "owner", world.carole: "reader"})
    read = world.indexed_document(world.contrats, ["Préavis", "Durée"])
    lost = world.indexed_document(other, ["Pénalités"])
    one, uncited, two = (short_id(c) for c in (*read.chunks, *lost.chunks))
    documents = [notes_of(read, "Trois mois", "Un an"), notes_of(lost, "5 %")]
    access = bench.access(world.contrats, other)
    text = await first_text(
        bench, access, documents, f"5 % [{two}, ffffffff] et trois mois [{one}] [1]"
    )
    assert text == WrittenText(
        f"5 % [{two}] et trois mois [{one}]",
        (lost.chunks[0], read.chunks[0]),
        (read.chunks[0], lost.chunks[0]),
    )

    second = f"Madame, trois mois [{one}][{uncited}] [ffffffff] [2], 5 % [{two}]."
    models = FakeModels(default=[EMPTY, second])
    meter = bench.meter(await bench.approved())
    draft = await rewrite(model_of(models), access, meter, previous=text, messages_of=again)
    assert [sent(messages) for messages in models.received] == [f"Réécriture\n{text.text}"] * 2
    result = await verify(access, draft)
    assert result.answer.answer == "Madame, trois mois [1], 5 % [2]."
    assert [c.chunk_id for c in result.answer.citations] == [read.chunks[0], lost.chunks[0]]
    bench.leave(other)
    result = await verify(access, draft)
    assert result.answer.answer == "Madame, trois mois [1], 5 %."

    # No known source, not even that of a document only given to the first writing: the usual
    # message replaces it. A text without a source is not even sent.
    alone = WrittenText(f"Trois mois [{one}]", (read.chunks[0],), (read.chunks[0],))
    supported = dataclasses.replace(alone, supports=(read.chunks[0], read.chunks[1]))
    for previous, reply, outcome in (
        (alone, "Madame [ffffffff]", "no_source"),
        (supported, f"Madame [{uncited}]", "no_source"),
        (WrittenText("Rien", (), (read.chunks[0],)), None, "not_found"),
    ):
        models = FakeModels([reply] if reply else [])
        draft = await rewrite(model_of(models), access, meter, previous=previous, messages_of=again)
        result = await verify(access, draft)
        assert (result.answer.outcome, result.answer.answer) == (outcome, "")
        assert len(models.calls) == (1 if reply else 0)


async def test_code_survives_a_rewriting() -> None:
    """Spec 025 (FR-22, AC-13): the codes and the formulas of a text are taken up as they are; the
    reference of a passage written in one is a source like any other, just after it. No database:
    the rights are not the subject."""
    passage = make_passage("Trois mois")
    ref = short_id(passage.chunk_id)

    class Access:
        async def still_citable(self, chunk_ids: Sequence[UUID]) -> set[UUID]:
            return set(chunk_ids)

        async def passages(self, chunk_ids: Sequence[UUID]) -> list[Passage]:
            return [passage] * len(chunk_ids)

    class Free:
        async def call(self, model: Any, messages: list[BaseMessage], **_: Any) -> AIMessage:
            answer = await model.ainvoke(messages)
            assert isinstance(answer, AIMessage)
            return answer

    access, meter = cast(DocumentAccess, Access()), cast(Meter, Free())
    notes = DocumentNotes(
        passage.document_id, "full", "A.pdf", lines=("Trois mois",), passages=(passage,)
    )
    code = "`prix[0]`, \\(\\sqrt[3]{x}\\) [1]\n```py\nprix[1]  # voir [dddddddd]"
    first = f"{code} [{ref}]\n```\nFin."
    models = FakeModels(
        lambda messages: first if messages[0].content != "Réécriture" else f"Bien. {first}"
    )
    draft = await draft_of(access, meter, [notes], models)
    text = to_keep(draft, await verify(access, draft))
    code = code.replace(" [1]", "")  # outside, a number of the model still goes
    kept = f"{code}\n```\n\n[n]\n\nFin."
    assert text.text == kept.replace("[n]", f"[{ref}]")
    draft = await rewrite(model_of(models), access, meter, previous=text, messages_of=again)
    assert sent(models.received[1]) == f"Réécriture\n{text.text}"
    result = await verify(access, draft)
    assert result.answer.answer == "Bien. " + kept.replace("[n]", "[1]")
    assert [c.chunk_id for c in result.answer.citations] == [passage.chunk_id]


async def test_passages_lost_before_the_call_are_not_sent(bench: Bench) -> None:
    """Spec 018 (FR-26, FR-28): right after a search, the rights on the passages are read again just
    before each attempt; what they leave is what may be cited."""
    world = bench.world
    other = world.kb("Projets", world.acme, members={world.alice: "owner", world.carole: "reader"})
    kept = world.indexed_document(world.contrats, ["Préavis"])
    lost = world.indexed_document(other, ["Pénalités"])
    documents = [
        dataclasses.replace(notes_of(document, fact), lines=())
        for document, fact in ((kept, "Trois mois"), (lost, "Secret perdu"))
    ]
    good = f"Trois mois [{short_id(kept.chunks[0])}] [{short_id(lost.chunks[0])}]"

    def messages_of(given: Sequence[tuple[str, Any]]) -> list[BaseMessage]:
        texts = [passage.text for _, passages in given for passage in passages]
        return [SystemMessage("Écriture"), HumanMessage("\n".join(texts))]

    def answer(messages: list[BaseMessage]) -> str:
        if len(models.calls) == 1:
            raise ModelRateLimitError("429")
        return good

    async def sleep(seconds: float) -> None:
        bench.leave(other)

    models = FakeModels(default=answer)
    access = bench.access(world.contrats, other)
    meter = bench.meter(await bench.approved(), sleep=sleep)
    draft = await write_from_passages(
        model_of(models), access, meter, documents=documents, messages_of=messages_of
    )
    assert [sent(m) for m in models.received] == [
        "Écriture\nTrois mois\nSecret perdu",
        "Écriture\nTrois mois",
    ]
    assert [d.reading for d in draft.documents] == ["full", "unread"]
    assert (await verify(access, draft)).answer.answer == "Trois mois [1]"

    bench.leave(world.contrats)
    with pytest.raises(AccessLost):
        await write_from_passages(
            model_of(models), access, meter, documents=documents, messages_of=messages_of
        )
    assert len(models.calls) == 2


async def test_caller_writes_the_messages_of_each_call(bench: Bench) -> None:
    """Spec 018 (plan « Ce qui change dans les blocs »): a workflow reads and writes with its own
    messages, never those of the Analyst. Whatever they weigh, each call fits: a document in more
    parts, the notes cut."""
    world, heavy = bench.world, "Consigne " * 5_000  # 45 000 bytes
    document = world.indexed_document(world.contrats, ["a" * 30_000, "b" * 30_000])

    def reading(understanding: str, name: str, passages: Any, *, characters: int) -> Any:
        texts = "\n".join(map(passage_element, passages))
        return [SystemMessage("Lecture"), HumanMessage(f"{heavy}{understanding}{name}{texts}")]

    def writing(request: str, understanding: str, notes: Any) -> Any:
        texts = "\n".join(line for _, lines in notes for line in lines)
        return [SystemMessage("Écriture"), HumanMessage(f"{heavy}{request}{texts}")]

    models = FakeModels(default=lambda messages: noted(messages) or "Trois mois")
    model, access, meter = model_of(models), bench.access(), bench.meter(await bench.approved())
    found = await read_document(
        model,
        access,
        meter,
        planned(document, 60_000),
        understanding="Préavis",
        near=None,
        notes_bytes=DOCUMENT_NOTES_BYTES,
        messages_of=reading,
    )
    assert (found.reading, len(found.lines)) == ("full", 2)
    long = DocumentNotes(
        document.id, "full", "Bail", ("n" * 40_000, "n" * 40_000), found.passages, found.first_read
    )
    draft = await write(
        model,
        access,
        meter,
        request="Compare",
        understanding="",
        documents=[long],
        messages_of=writing,
    )
    assert [d.reading for d in draft.documents] == ["partial"]
    told = [str(messages[0].content) for messages in models.received]
    assert told == ["Lecture", "Lecture", "Écriture"]
    assert all(input_bytes(messages) <= 95_000 for messages in models.received)
