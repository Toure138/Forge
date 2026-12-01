"""Embeddings contract (spec 004, FR-32, plan « Embeddings et recherche » and P20).

Only bge-m3 in the embedding service (`app.ingestion.embedding_service`) holds the real model; the
API and the worker talk to it through a client that implements `Embedder`, and tests inject
`tests.fakes.embedder.FakeEmbedder`. This module therefore never imports `torch` nor
`sentence_transformers`.
"""

from collections.abc import Sequence
from typing import Protocol, runtime_checkable


class EmbeddingUnavailable(Exception):
    """No vector can be computed now: service down or starting, key missing, or wrong model version.

    The API answers 503 `embedding_model_unavailable`; the worker claims nothing until it is back.
    """


@runtime_checkable
class Embedder(Protocol):
    model_id: str
    """`"<name>@<version>"`, e.g. `"BAAI/bge-m3@5617a9f6…"`: stored on every chunk (FR-32)."""

    dimension: int
    """Length of every vector (1024 for bge-m3)."""

    def available(self) -> bool:
        """Whether vectors can be computed now (the worker checks it before claiming a job)."""
        ...

    def count_tokens(self, text: str) -> int:
        """Tokens of `text` as the model counts them (chunk sizes); local, needs no service."""
        ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """One normalized vector per passage, in order. Raises `EmbeddingUnavailable`."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """The normalized vector of a question. Raises `EmbeddingUnavailable`."""
        ...
