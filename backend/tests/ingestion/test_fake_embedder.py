"""`FakeEmbedder`: the deterministic embedder every test injects (FR-73, FR-32, plan T010).

No real model, no network: a hashed bag of words, normalized, whose proximities the tests control
(close texts give close vectors, `overrides` force a vector for a given text, AC-46).
"""

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.ingestion.embedder import Embedder, EmbeddingUnavailable
from tests.fakes.embedder import FakeEmbedder

BACKEND_DIR = Path(__file__).resolve().parents[2]

CONTRACT = "Le contrat de maintenance est signé pour trois ans avec la société Acme."


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _norm(vector: list[float]) -> float:
    return math.sqrt(sum(x * x for x in vector))


def test_dimension_and_normalization() -> None:
    embedder = FakeEmbedder()
    assert isinstance(embedder, Embedder)
    assert embedder.dimension == 1024

    texts = [CONTRACT, "Hello world", "a", "", "   ", "!!!", "même mot même mot même mot"]
    for vector in [*embedder.embed_documents(texts), embedder.embed_query(CONTRACT)]:
        assert len(vector) == 1024
        assert all(isinstance(x, float) for x in vector)
        assert _norm(vector) == pytest.approx(1.0, abs=1e-9)

    assert embedder.embed_documents([]) == []


def test_close_texts_have_close_vectors() -> None:
    embedder = FakeEmbedder()
    contract, near, unrelated = embedder.embed_documents(
        [
            CONTRACT,
            "Le contrat de maintenance est signé pour quatre ans avec la société Acme.",
            "Recette : tarte aux pommes caramélisées, cuisson vingt minutes.",
        ]
    )
    assert _cosine(contract, near) > 0.8
    assert _cosine(contract, unrelated) < 0.3
    # Case and punctuation do not change the bag of words.
    assert _cosine(contract, embedder.embed_query(CONTRACT.upper().rstrip("."))) == pytest.approx(
        1.0
    )
    # Like bge-m3 (no instruction prefix): a question and a passage with the same text match.
    assert embedder.embed_query(CONTRACT) == contract


def test_overrides_force_vectors() -> None:
    forced = [0.0] * 1024
    forced[7] = 1.0
    embedder = FakeEmbedder(overrides={"question piège": forced, "passage interdit": forced})

    assert embedder.embed_query("question piège") == forced
    assert embedder.embed_documents(["passage interdit", CONTRACT])[0] == forced
    assert embedder.embed_documents(["passage interdit", CONTRACT])[1] != forced
    # Only the exact text is overridden.
    assert embedder.embed_query("question piège ?") != forced
    # A returned vector is a copy: a caller cannot alter the override.
    embedder.embed_query("question piège")[7] = 0.5
    assert embedder.embed_query("question piège") == forced

    with pytest.raises(ValueError, match="1024"):
        FakeEmbedder(overrides={"short": [1.0, 0.0]})


def test_model_id_carries_version() -> None:
    assert FakeEmbedder().model_id == "fake-embedder@1"
    assert FakeEmbedder(model_id="fake-embedder@2").model_id == "fake-embedder@2"
    assert FakeEmbedder("fake-embedder@2").model_id.split("@") == ["fake-embedder", "2"]

    for invalid in ("fake-embedder", "@1", "fake-embedder@", "a@b@c", ""):
        with pytest.raises(ValueError, match="name@version"):
            FakeEmbedder(model_id=invalid)


def test_count_tokens_counts_words() -> None:
    embedder = FakeEmbedder()
    assert embedder.count_tokens("") == 0
    assert embedder.count_tokens("   \n\t ") == 0
    assert embedder.count_tokens("un") == 1
    assert embedder.count_tokens("Le contrat, signé.\nIl  court\tencore !") == 7


_CHILD = """
import json, sys
from tests.fakes.embedder import FakeEmbedder
texts = json.loads(sys.argv[1])
print(json.dumps(FakeEmbedder().embed_documents(texts)))
"""


def test_deterministic_across_processes() -> None:
    texts = [CONTRACT, "Hello world", "Résiliation anticipée du contrat"]
    expected = FakeEmbedder().embed_documents(texts)

    for seed in ("1", "2"):
        child = subprocess.run(
            [sys.executable, "-c", _CHILD, json.dumps(texts)],
            cwd=BACKEND_DIR,
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        assert child.returncode == 0, child.stderr
        assert json.loads(child.stdout) == expected, f"vectors differ with PYTHONHASHSEED={seed}"


def test_unavailable_fake_raises_embedding_unavailable() -> None:
    embedder = FakeEmbedder(available=False)
    assert embedder.available() is False
    assert FakeEmbedder().available() is True

    with pytest.raises(EmbeddingUnavailable):
        embedder.embed_query(CONTRACT)
    with pytest.raises(EmbeddingUnavailable):
        embedder.embed_documents([CONTRACT])
    # Counting tokens is local (tokenizer in the worker): it does not need the service.
    assert embedder.count_tokens(CONTRACT) == 13
