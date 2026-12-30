"""« Rédiger » from everything a task of a Mission was given (spec 033, T003; plan P1 and P4; FR-18
to FR-20; AC-9, AC-10): notes, passages and texts already written, together."""

import dataclasses
from typing import Any

import pytest
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.agents.blocks.limits import MAX_INPUT_BYTES
from app.agents.blocks.prompts import passage_element
from app.agents.blocks.read import DocumentNotes
from app.agents.blocks.write import (
    NOTES_SHARE,
    AccessLost,
    Material,
    NothingRead,
    WrittenText,
    to_keep,
    verify,
    write_from,
)
from app.agents.rag.citations import short_id
from app.agents.rag.prompts import escape_text
from app.core.llm import input_bytes
from tests.agents.bench import Bench, model_of, sent
from tests.agents.test_blocks_write import notes_of
from tests.fakes.models import FakeModels


def shown(material: Material) -> list[BaseMessage]:
    parts = [
        escape_text("\n".join(d.lines)) if d.lines else "\n".join(map(passage_element, d.passages))
        for d in material.documents
    ]
    parts += ["(left out)" if text is None else escape_text(text) for text in material.texts]
    return [SystemMessage("rules"), HumanMessage("\n\n".join(parts))]


async def written(bench: Bench, models: FakeModels, **given: Any) -> Any:
    access = bench.access(bench.world.contrats, bench.world.rh)
    given = {"documents": [], "texts": [], **given}
    meter = given.pop("meter", None) or bench.meter(await bench.approved())
    draft = await write_from(model_of(models), access, meter, messages_of=shown, **given)
    return draft, await verify(access, draft)


async def test_everything_given_serves_and_is_answered_for(bench: Bench) -> None:
    """A text written from the three sorts of material cites each of them, and whoever takes it up
    must be able to read them all, even the one it never cites."""
    world = bench.world
    noted, found, first, silent = (
        world.indexed_document(world.contrats, [f"Fait {n}"], name=f"{n}.pdf") for n in range(4)
    )
    ids = [short_id(d.chunks[0]) for d in (noted, found, first)]
    passages = dataclasses.replace(notes_of(found, "Fait 1"), lines=())
    earlier = WrittenText(
        f"Fait 2 [{ids[2]}]", (first.chunks[0],), (first.chunks[0], silent.chunks[0])
    )
    models = FakeModels(default=[" ".join(f"Fait [{i}]" for i in ids)])
    draft, result = await written(
        bench, models, documents=[notes_of(noted, "Fait 0"), passages], texts=[earlier]
    )
    assert [c.document_id for c in result.answer.citations] == [noted.id, found.id, first.id]
    kept = to_keep(draft, result)
    assert set(kept.supports) == {d.chunks[0] for d in (noted, found, first, silent)}


@pytest.mark.parametrize("lost", ["source", "support"])
async def test_a_text_that_owes_something_to_a_lost_document_is_left_out(
    bench: Bench, lost: str
) -> None:
    """AC-10: nobody can tell what it owes to it. The rest still serves, and nothing says why."""
    world = bench.world
    kept = world.indexed_document(world.contrats, ["Préavis"], name="Gardé.pdf")
    world.add_kb_member(world.rh, world.carole, "reader")
    secret = world.indexed_document(world.rh, ["Salaire canari"], name="Paie.pdf")
    bench.leave(world.rh)
    other = kept.chunks[0]
    text = WrittenText(
        f"Salaire canari [{short_id(secret.chunks[0] if lost == 'source' else other)}]",
        (secret.chunks[0] if lost == "source" else other,),
        (secret.chunks[0], other),
    )
    models, meter = (
        FakeModels(default=[f"Trois mois [{short_id(other)}]"]),
        bench.meter(await bench.approved()),
    )
    _, result = await written(
        bench, models, meter=meter, documents=[notes_of(kept, "Trois mois")], texts=[text]
    )
    assert result.answer.outcome == "answered"
    (given,) = models.received
    assert "canari" not in sent(given) and "(left out)" in sent(given)

    models = FakeModels(default=["Rien"])
    with pytest.raises(AccessLost):
        await written(bench, models, meter=meter, texts=[text])
    assert models.received == []


async def test_nothing_to_write_from(bench: Bench) -> None:
    world, models = bench.world, FakeModels(default=["Rien"])
    document = world.indexed_document(world.contrats, ["Préavis"])
    meter = bench.meter(await bench.approved())
    with pytest.raises(NothingRead):
        await written(bench, models, meter=meter, documents=[DocumentNotes(document.id)])
    empty = dataclasses.replace(notes_of(document), reading="full")
    _, result = await written(bench, models, meter=meter, documents=[empty])
    assert result.answer.outcome == "not_found"
    assert models.received == []


async def test_everything_fits_in_one_call(bench: Bench) -> None:
    """Each sort of material keeps its share, and a text that was cut is told."""
    world = bench.world
    a, b, c = (world.indexed_document(world.contrats, ["x"], name=f"{n}.pdf") for n in range(3))
    long = "é&" * 200
    noted = dataclasses.replace(notes_of(a, "x"), lines=(long,) * 400)
    found = dataclasses.replace(notes_of(b, long * 5), lines=())
    text = WrittenText("\n".join([long] * 400), (c.chunks[0],), (c.chunks[0],))
    models = FakeModels(default=[f"Fait [{short_id(a.chunks[0])}]"])
    draft, _ = await written(bench, models, documents=[noted, found], texts=[text])
    (given,) = models.received
    assert MAX_INPUT_BYTES * 0.6 < input_bytes(given) <= MAX_INPUT_BYTES
    assert draft.truncated
    assert draft.documents[0].reading == "partial" and draft.documents[1].passages


@pytest.mark.parametrize("fixed", [False, True])
async def test_a_fixed_share_leaves_room_that_nothing_takes(bench: Bench, fixed: bool) -> None:
    """Spec 038, FR-11: notes alone take the whole call, or 40 % of it; what is cut is told."""
    document = bench.world.indexed_document(bench.world.contrats, ["x"], name="Long.pdf")
    noted = dataclasses.replace(notes_of(document, "x"), lines=("fait " * 50,) * 400)
    models = FakeModels(default=[f"Fait [{short_id(document.chunks[0])}]"])
    draft, _ = await written(bench, models, documents=[noted], fixed_shares=fixed)
    (given,) = models.received
    assert draft.documents[0].reading == "partial"
    assert (input_bytes(given) <= NOTES_SHARE + 1_000) is fixed
    assert input_bytes(given) > NOTES_SHARE * 0.9
