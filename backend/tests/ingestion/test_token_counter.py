"""The local token counter of the chunker (spec 004, T038; FR-31, plan « Embeddings » and P20).

`TokenCounter` reads `tokenizer.json` of bge-m3 with `tokenizers` (Rust, no PyTorch): the worker
counts the tokens of its passages without holding the model. Here, a small tokenizer is built by
the test itself (no model, no download); the real one is compared to bge-m3's in the `models`
tests.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from tokenizers import Tokenizer, models, pre_tokenizers, processors

from app.ingestion.embedder import EmbeddingUnavailable, TokenCounter, expected_model_id, model_dir
from tests.conftest import settings_for_tests

BACKEND_DIR = Path(__file__).resolve().parents[2]
VOCABULARY = ["[UNK]", "[CLS]", "[SEP]", "le", "préavis", "est", "de", "trois", "mois", "."]


def _write_tokenizer(folder: Path) -> Path:
    """A word-level tokenizer that adds `[CLS]` and `[SEP]` around a text, and that truncates at 4
    tokens: the counter counts the text's own tokens, all of them."""
    tokenizer = Tokenizer(
        models.WordLevel({word: i for i, word in enumerate(VOCABULARY)}, unk_token="[UNK]")
    )
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    tokenizer.post_processor = processors.TemplateProcessing(
        single="[CLS] $A [SEP]", special_tokens=[("[CLS]", 1), ("[SEP]", 2)]
    )
    tokenizer.enable_truncation(max_length=4)
    folder.mkdir(parents=True, exist_ok=True)
    tokenizer.save(str(folder / "tokenizer.json"))
    return folder


def test_counts_with_local_tokenizer_file(tmp_path: Path) -> None:
    """The tokens of the text as the model's tokenizer splits it, without the special tokens the
    model adds around an input (the chunker adds up sentences: 400 tokens of text stay within the
    512 of the model), and without the truncation the file may declare."""
    counter = TokenCounter(_write_tokenizer(tmp_path / "bge-m3"))
    assert counter.count_tokens("le préavis est de trois mois .") == 7
    assert counter.count_tokens("le préavis") == 2
    assert counter.count_tokens("inconnu") == 1  # [UNK]
    assert counter.count_tokens("") == 0
    assert counter.count_tokens("le préavis est de trois mois . " * 100) == 700
    assert counter("le préavis") == 2  # usable as the chunker's `count_tokens`
    assert counter.count_tokens("le préavis", add_special_tokens=True) == 4
    assert counter.count_tokens("le préavis est de trois mois .", add_special_tokens=True) == 9


def test_missing_tokenizer_raises_embedding_unavailable(tmp_path: Path) -> None:
    """No `tokenizer.json` (models not downloaded): `EmbeddingUnavailable`, with the command that
    installs the models; a corrupt file is the same, without its parser's message."""
    with pytest.raises(EmbeddingUnavailable) as caught:
        TokenCounter(tmp_path / "not-downloaded")
    assert "absent" in str(caught.value)
    assert "app.ingestion.local_models download" in str(caught.value)
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "tokenizer.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(EmbeddingUnavailable) as caught:
        TokenCounter(tmp_path / "broken")
    assert "illisible" in str(caught.value)
    assert caught.value.__suppress_context__


def test_model_folder_and_id_follow_the_settings(tmp_path: Path) -> None:
    """bge-m3 is read from `LOCAL_MODELS_DIR/bge-m3/<revision>` (layout of T001, `local_models`);
    its id is `EMBEDDING_MODEL@EMBEDDING_MODEL_REVISION`, stored on every passage (FR-32)."""
    settings = settings_for_tests(
        local_models_dir=tmp_path, embedding_model="BAAI/bge-m3", embedding_model_revision="abc123"
    )
    assert model_dir(settings) == tmp_path / "bge-m3" / "abc123"
    assert expected_model_id(settings) == "BAAI/bge-m3@abc123"


IMPORT_PROBE = """
import json, sys
import app.ingestion.embedder
from app.ingestion.embedder import SentenceTransformerEmbedder, TokenCounter
print(json.dumps(sorted(
    m for m in ("torch", "sentence_transformers", "transformers", "tokenizers", "docling")
    if m in sys.modules
)))
"""


def test_import_does_not_load_torch() -> None:
    """P18, P20: the API and the worker import this module; PyTorch and sentence-transformers are
    imported by `SentenceTransformerEmbedder`'s constructor only (the embedding service), and even
    `tokenizers` waits for a `TokenCounter`. Checked in a fresh interpreter."""
    completed = subprocess.run(
        [sys.executable, "-c", IMPORT_PROBE],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    assert json.loads(completed.stdout.strip().splitlines()[-1]) == []
