"""Deterministic fake embedder (FR-73, plan « Outils de test », T010).

A hashed bag of words, normalized to length 1: two texts that share most of their words have close
vectors, unrelated texts have near-orthogonal ones. `overrides` force the exact vector of a given
text, to build cases such as "the nearest passage is in a forbidden base" (AC-46).

Hashing uses `hashlib.blake2b`, never Python's `hash()` (salted per process by `PYTHONHASHSEED`):
the same text gives the same vector in every process (test, worker child, another run).
"""

import hashlib
import math
import re
import unicodedata
from collections.abc import Mapping, Sequence

from app.ingestion.embedder import EmbeddingUnavailable

DIMENSION = 1024

_WORD = re.compile(r"\w+")


def _bucket(token: str) -> int:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % DIMENSION


def _check_model_id(model_id: str) -> str:
    name, sep, version = model_id.partition("@")
    if not sep or not name or not version or "@" in version:
        raise ValueError(f"model_id must be 'name@version', got {model_id!r}")
    return model_id


class FakeEmbedder:
    """Implements `app.ingestion.embedder.Embedder` without any model.

    `model_id` is `"name@version"` (FR-32: two versions never mix, AC-38); the vectors do not depend
    on it. `available=False` stands for a stopped embedding service: `available()` is false and
    `embed_*` raise `EmbeddingUnavailable`, while `count_tokens` (local tokenizer) still works.
    """

    dimension = DIMENSION

    def __init__(
        self,
        model_id: str = "fake-embedder@1",
        overrides: Mapping[str, Sequence[float]] | None = None,
        available: bool = True,
    ) -> None:
        self.model_id = _check_model_id(model_id)
        self._overrides: dict[str, list[float]] = {}
        for text, vector in (overrides or {}).items():
            if len(vector) != DIMENSION:
                raise ValueError(f"override vectors need {DIMENSION} dimensions, got {len(vector)}")
            self._overrides[text] = [float(x) for x in vector]
        self._available = available

    def available(self) -> bool:
        return self._available

    def count_tokens(self, text: str, *, add_special_tokens: bool = False) -> int:
        """Whitespace-separated words (the chunker cuts overlong sentences at spaces)."""
        return len(text.split()) + (2 if add_special_tokens else 0)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self._require_available()
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        self._require_available()
        return self._vector(text)

    def _require_available(self) -> None:
        if not self._available:
            raise EmbeddingUnavailable("fake embedding service is unavailable")

    def _vector(self, text: str) -> list[float]:
        forced = self._overrides.get(text)
        if forced is not None:
            return list(forced)
        words = _WORD.findall(unicodedata.normalize("NFC", text).casefold())
        vector = [0.0] * DIMENSION
        for word in words or [""]:  # no word at all: a fixed unit vector, still of norm 1
            vector[_bucket(word)] += 1.0
        norm = math.sqrt(sum(x * x for x in vector))
        return [x / norm for x in vector]
