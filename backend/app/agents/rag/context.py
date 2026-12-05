"""Run context of the RAG agent (spec 004; plan P11, « Contexte d'exécution », amended after
T001; review m1 of spec 003).

The route builds one `RagContext` per run and passes it with `ainvoke(..., context=...)` /
`astream(..., context=...)`. It is never part of the state: the state is data only.

- `search()` is bound by the route to the organization, the user, the readable bases of the
  conversation, `top_k` and the vector of the question, computed by the route BEFORE the run
  (a short transaction per call; membership is read again in the SQL, P10);
- `still_citable(chunk_ids)` gives, of `chunk_ids`, those still citable now (AC-42);
- `top_k` bounds the passages given to the model, whatever `search` returns.

`RetrievalError` wraps any failure of these two calls. It is neither a `ConnectionError` nor a
`TimeoutError`: a database that does not answer, or an internal deadline, is an agent error, never
taken for an unavailable model (`classify_provider_error`).
"""

from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from app.services.search import Passage


class RetrievalError(Exception):
    """The search or the citation check of a RAG run failed (never a provider failure)."""


@dataclass(frozen=True)
class RagContext:
    search: Callable[[], Awaitable[Sequence[Passage]]]
    still_citable: Callable[[Sequence[UUID]], Awaitable[Collection[UUID]]]
    top_k: int
