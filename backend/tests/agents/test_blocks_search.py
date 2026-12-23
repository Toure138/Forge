"""« Chercher »: searches counted, bounded, with the rights of the person (spec 012, T011; plan
« Les cinq parties », « Limites »; FR-11, FR-15, FR-25; AC-8, AC-11, AC-21)."""

import pytest

from app.agents.blocks.limits import LimitReached
from app.agents.blocks.search import PASSAGES_PER_SEARCH, ranking_vector, search_passages
from app.core.errors import ApiError
from tests.agents.bench import Bench
from tests.fakes.embedder import FakeEmbedder


class Counting(FakeEmbedder):
    """Every text to embed is one search launched; `held`, the connections taken meanwhile."""

    def __init__(self, bench: Bench) -> None:
        super().__init__()
        self.asked: list[str] = []
        self.held: list[int] = []
        self.pool = bench.engine.sync_engine.pool

    def embed_query(self, text: str) -> list[float]:
        self.asked.append(text)
        self.held.append(self.pool.checkedout())  # type: ignore[attr-defined]
        return super().embed_query(text)


async def test_searches_are_counted_and_bounded(bench: Bench) -> None:
    """FR-11, AC-8: twenty searches, one of them kept to rank the passages of the long documents;
    one too many is not launched. Eight passages at most for each."""
    world = bench.world
    world.indexed_document(world.contrats, [f"Préavis numéro {n}" for n in range(10)])
    world.embedder = embedder = Counting(bench)
    access, meter = bench.access(), bench.meter(None)

    for n in range(19):
        found = await search_passages(access, meter, f"  « préavis {n} »\n")
        assert len(found) == PASSAGES_PER_SEARCH == 8
    with pytest.raises(LimitReached) as reached:
        await search_passages(access, meter, "préavis")
    assert reached.value.limit == "searches"
    assert len(await ranking_vector(access, meter, "Comparer les préavis")) == 1024
    with pytest.raises(LimitReached):
        await ranking_vector(access, meter, "Comparer les préavis")
    assert embedder.asked == [f"préavis {n}" for n in range(19)] + ["Comparer les préavis"]
    assert set(embedder.held) == {0}

    # A text written by the model that cannot be searched is not a search.
    meter = bench.meter(None)
    for text in ("", " \n", "x" * 501, "pré\u202eavis"):
        assert await search_passages(access, meter, text) == []
    assert (len(embedder.asked), meter.searches_used) == (20, 0)

    world.embedder = FakeEmbedder(available=False)
    with pytest.raises(ApiError) as unavailable:
        await search_passages(bench.access(), meter, "préavis")
    assert (unavailable.value.status_code, meter.searches_used) == (503, 1)


async def test_unreadable_base_gives_nothing(bench: Bench) -> None:
    """FR-15, AC-11, AC-21: Eve asks for « RH », for Globex and for a base she has just lost, with
    the very words of their documents: the answer of a base without any document."""
    world = bench.world
    text = "Préavis de trois mois"
    contract = world.indexed_document(world.contrats, [text])
    for base in (world.rh, world.ventes):
        world.indexed_document(base, [text])
    bases = [world.contrats, world.rh, world.ventes]
    access, meter = bench.access(*bases, person=world.eve), bench.meter(None)

    found = await search_passages(access, meter, text)
    assert {passage.document_id for passage in found} == {contract.id}
    bench.leave(world.contrats, world.eve)
    assert await search_passages(access, meter, text) == []
