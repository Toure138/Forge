"""Order the authorized candidate head, or return the original hybrid prefix."""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Final, Literal, Protocol

if TYPE_CHECKING:
    from app.services.search import Passage

CANDIDATE_LIMIT: Final = 50
RerankFailure = Literal["unavailable", "busy", "timeout", "invalid_response"]
RerankOutcome = Literal["scored", "empty", RerankFailure]
logger = logging.getLogger("forge.rerank")


class RerankUnavailable(Exception):
    def __init__(self, reason: RerankFailure) -> None:
        self.reason = reason
        super().__init__(reason)


class Reranker(Protocol):
    async def score(self, question: str, texts: Sequence[str]) -> list[float]: ...


def scores_of(value: object, count: int) -> list[float] | None:
    if not isinstance(value, list) or len(value) != count:
        return None
    scores: list[float] = []
    for score in value:
        if not isinstance(score, int | float) or isinstance(score, bool):
            return None
        try:
            number = float(score)
        except OverflowError:
            return None
        if not math.isfinite(number):
            return None
        scores.append(number)
    return scores


async def rerank_passages(
    question: str,
    passages: list[Passage],
    limit: int,
    reranker: Reranker | None,
    *,
    observe: Callable[[RerankOutcome], None] | None = None,
) -> list[Passage]:
    if reranker is None:
        return passages[:limit]
    if not passages:
        if observe is not None:
            observe("empty")
        return []
    head = passages[:CANDIDATE_LIMIT]
    began = time.monotonic()
    try:
        scores = scores_of(await reranker.score(question, [part.text for part in head]), len(head))
        if scores is None:
            raise RerankUnavailable("invalid_response")
    except RerankUnavailable as error:
        if observe is not None:
            observe(error.reason)
        # WARNING: the API sets no log level, an INFO event would never come out (FR-6).
        logger.warning(
            "rerank_fallback reason=%s candidates=%s duration_ms=%s",
            error.reason,
            len(head),
            int((time.monotonic() - began) * 1000),
        )
        return passages[:limit]
    if observe is not None:
        observe("scored")
    # Python's stable sort uses the original hybrid order when scores tie.
    scored = zip(head, scores, strict=True)
    ordered = [part for part, _ in sorted(scored, key=lambda pair: pair[1], reverse=True)]
    return (ordered + passages[CANDIDATE_LIMIT:])[:limit]
