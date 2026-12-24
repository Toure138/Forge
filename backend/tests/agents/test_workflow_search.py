"""« Chercher » of a workflow: by topic or by date, with the rights of the person, without any model
(spec 018, T008; plan « Chercher »; FR-3, FR-4, FR-25; AC-17)."""

import inspect
import uuid
from typing import Any

import pytest

from app.agents.blocks.limits import AnalysisStopped, ApprovedRun, ModelNotPermitted
from app.agents.workflow.context import Found
from app.agents.workflow.search import find
from app.schemas.workflows import SearchStep
from tests.agents.bench import Bench, forbidden, permitted
from tests.agents.test_blocks_search import Counting

ANSWERS = ["  Fournisseurs\n", "Secret du client : une très longue lettre", "", "Pénalités"]


def step(**settings: Any) -> SearchStep:
    given = {"mode": "topic", "text": "Préavis des contrats", "max_documents": 12, **settings}
    return SearchStep.model_validate({"block": "search", "name": "Trouver", **given})


def ids(found: Found) -> list[uuid.UUID]:
    return [document.document_id for document in found.documents]


async def test_search_uses_the_chosen_short_answers(bench: Bench) -> None:
    """FR-3, FR-4: one search, for the text of the creator then the answers chosen, in their order;
    neither a long answer nor one that was not chosen. Its passages give the documents, the most
    relevant first, as many as asked; a base out of reach gives none, and takes no place."""
    world = bench.world
    near = " ".join(["Préavis des contrats Fournisseurs"] * 3)
    far = world.indexed_document(
        world.contrats, ["Préavis d'un bail de bureaux", "Cantine"], name="A.pdf"
    )
    best = world.indexed_document(
        world.contrats, [f"{near} {n}" for n in range(12)] + ["Annexe"], name="Z.pdf"
    )
    last = world.indexed_document(world.contrats, ["Horaires de la cantine"], name="B.pdf")
    hidden = world.indexed_document(world.rh, [near], name="Paie.pdf")
    world.embedder = embedder = Counting(bench)
    access, meter = bench.access(world.contrats, world.rh), bench.meter(await bench.approved())

    async def search(**settings: Any) -> Found:
        return await find(access, meter, step(**settings), ANSWERS, now=world.now)

    found = await search(question_indexes=[3, 0, 2])
    assert embedder.asked == ["Préavis des contrats Pénalités Fournisseurs"]
    assert ids(found)[0] == best.id
    assert set(ids(found)) == {best.id, far.id, last.id}
    assert hidden.id not in ids(found)
    (first, *_) = found.documents
    assert (first.knowledge_base_id, set(first.passages)) == (world.contrats.id, set(best.chunks))
    assert first.passages[-1] == best.chunks[-1]  # the most relevant first
    assert first.characters == sum(len(f"{near} {n}") for n in range(12)) + len("Annexe")

    assert ids(await search(question_indexes=[0], max_documents=1)) == [best.id]
    meter.max_documents = 2  # of the operator, when it is lower
    fewer = await search(question_indexes=[0])
    assert (ids(fewer), fewer.limited, found.limited) == (ids(found)[:2], True, False)
    assert "Secret" not in "".join(embedder.asked)
    assert set(embedder.held) == {0}
    assert (meter.calls, meter.spent_micros) == (0, 0)


async def test_recent_mode_ignores_the_text(bench: Bench) -> None:
    """FR-3, AC-17: the documents added to the base since then, the last one first. Nothing is
    searched, and no passage is « useful »: each document will be taken from its beginning."""
    world = bench.world
    old = world.indexed_document(world.contrats, ["Préavis des contrats"], name="A.pdf")
    world.clock.advance(days=30)
    recent = world.indexed_document(world.contrats, ["Horaires", "Cantine"], name="B.pdf")
    world.clock.advance(days=5)
    newest = world.indexed_document(world.contrats, ["Parking"], name="C.pdf")
    world.indexed_document(world.rh, ["Paie"])
    world.clock.advance(days=5)
    world.embedder = embedder = Counting(bench)
    access, meter = bench.access(world.contrats, world.rh), bench.meter(await bench.approved())

    async def search(**settings: Any) -> Found:
        recently = step(mode="recent", question_indexes=[0], **settings)
        return await find(access, meter, recently, ANSWERS, now=world.now)

    found = await search(recent_days=30)
    assert ids(found) == [newest.id, recent.id]
    assert [(d.passages, d.characters) for d in found.documents] == [((), 7), ((), 15)]
    assert ids(await search(recent_days=90)) == [newest.id, recent.id, old.id]
    assert ids(await search(recent_days=90, max_documents=1)) == [newest.id]
    assert ids(await search(recent_days=7)) == [newest.id]
    meter.max_documents = 1  # of the operator, when it is lower
    assert ids(await search(recent_days=90)) == [newest.id]
    assert embedder.asked == []


@pytest.mark.parametrize("mode", ["topic", "recent"])
async def test_nothing_found_calls_no_model(bench: Bench, mode: str) -> None:
    """FR-25: nothing to read is an empty result, not a failure, and « Chercher » is not even given
    a model. It refuses by itself for a run that is over, or a model no longer permitted."""
    world = bench.world
    world.indexed_document(world.rh, ["Préavis des contrats"])
    access, searched = bench.access(world.contrats, world.rh), step(mode=mode)
    meter = bench.meter(await bench.approved())
    assert await find(access, meter, searched, ANSWERS, now=world.now) == Found(())
    assert meter.calls == 0
    assert "model" not in inspect.signature(find).parameters

    async def over() -> bool:
        return False

    world.embedder = embedder = Counting(bench)
    with pytest.raises(AnalysisStopped):
        stopped = bench.meter(ApprovedRun(world.now, over))
        await find(bench.access(), stopped, searched, ANSWERS, now=world.now)
    with pytest.raises(ModelNotPermitted):
        refused = bench.meter(ApprovedRun(world.now, permitted), still_permitted=forbidden)
        await find(bench.access(), refused, searched, ANSWERS, now=world.now)
    assert embedder.asked == []
