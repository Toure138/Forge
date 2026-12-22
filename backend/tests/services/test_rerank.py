import math
from collections.abc import Sequence
from uuid import uuid4

import pytest

from app.services.rerank import RerankUnavailable, rerank_passages
from app.services.search import Passage


def passages(count: int) -> list[Passage]:
    return [
        Passage(uuid4(), uuid4(), "Fictif", uuid4(), str(rank), [], None, None, "text", "fake", 0.8)
        for rank in range(count)
    ]


class Scorer:
    def __init__(self, scores: list[float] | RerankUnavailable) -> None:
        self.scores = scores
        self.calls: list[list[str]] = []

    async def score(self, question: str, texts: Sequence[str]) -> list[float]:
        self.calls.append(list(texts))
        if isinstance(self.scores, RerankUnavailable):
            raise self.scores
        return self.scores


async def test_stable_reranking_preserves_the_hybrid_tail_and_result_limit() -> None:
    hybrid = passages(53)
    scores = Scorer([0.0] * 48 + [1.0, 1.0])
    ordered = await rerank_passages("question", hybrid, 52, scores)

    assert scores.calls == [[p.text for p in hybrid[:50]]]
    assert ordered == hybrid[48:50] + hybrid[:48] + hybrid[50:52]
    assert await rerank_passages("question", hybrid, 2, scores) == ordered[:2]


@pytest.mark.parametrize("scores", [[1.0], [1.0, math.nan], RerankUnavailable("timeout")])
async def test_invalid_or_late_scores_return_the_whole_hybrid_order(scores) -> None:
    hybrid = passages(2)
    assert await rerank_passages("question", hybrid, 2, Scorer(scores)) == hybrid


async def test_empty_search_does_not_call_the_reranker() -> None:
    scorer = Scorer([])
    assert await rerank_passages("question", [], 8, scorer) == []
    assert not scorer.calls
