"""Embeddings contract and the local bge-m3 (spec 004, FR-32, FR-39; plan « Embeddings et
recherche », P18 and P20, amended after T001; T010, T038).

Only the embedding service (`app.ingestion.embedding_service`) holds the real model, through
`SentenceTransformerEmbedder`; the API and the worker talk to it through a client that implements
`Embedder`, and tests inject `tests.fakes.embedder.FakeEmbedder`. The worker counts the tokens of
its passages with `TokenCounter`: bge-m3's `tokenizer.json` read by `tokenizers` (Rust), without
PyTorch.

Importing this module loads neither `torch`, nor `sentence_transformers`, nor `tokenizers`: each is
imported by the constructor that needs it (the API imports this module for its errors).
"""

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol, runtime_checkable

if TYPE_CHECKING:
    from app.core.config import Settings

DOWNLOAD_COMMAND: Final = "uv run python -m app.ingestion.local_models download"
MAX_SEQ_LENGTH: Final = 512  # passages hold at most 400 tokens; bge-m3's 8 192 would cost memory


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

    def count_tokens(self, text: str, *, add_special_tokens: bool = False) -> int:
        """Local token count, optionally including the model's special tokens."""
        ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """One normalized vector per passage, in order. Raises `EmbeddingUnavailable`."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """The normalized vector of a question. Raises `EmbeddingUnavailable`."""
        ...


def model_dir(settings: "Settings") -> Path:
    """bge-m3's folder at its pinned revision: `LOCAL_MODELS_DIR/bge-m3/<revision>` (T001)."""
    return Path(settings.local_models_dir) / "bge-m3" / settings.embedding_model_revision


def expected_model_id(settings: "Settings") -> str:
    """`EMBEDDING_MODEL@EMBEDDING_MODEL_REVISION`: stored on every passage (FR-32) and compared to
    what the service announces (AC-38)."""
    return f"{settings.embedding_model}@{settings.embedding_model_revision}"


class TokenCounter:
    """Tokens of a text as bge-m3 counts them, from its local `tokenizer.json` (no PyTorch).

    The chunker counts the text's own tokens. Embedding input preparation can also count the
    tokens the model adds around an input. Truncation and padding are disabled so the caller
    can check the limit before embedding. A missing or unreadable file raises
    `EmbeddingUnavailable`."""

    def __init__(self, folder: Path) -> None:
        from tokenizers import Tokenizer

        path = Path(folder) / "tokenizer.json"
        if not path.is_file():
            raise EmbeddingUnavailable(
                f"Tokeniseur du modèle d'embeddings absent ({path}) : lancez `{DOWNLOAD_COMMAND}`."
            )
        try:
            tokenizer = Tokenizer.from_file(str(path))
        except Exception:  # its parser's message is of no use to the operator
            raise EmbeddingUnavailable(
                f"Tokeniseur du modèle d'embeddings illisible ({path}) : "
                f"relancez `{DOWNLOAD_COMMAND}`."
            ) from None
        tokenizer.no_truncation()
        tokenizer.no_padding()
        self._tokenizer = tokenizer

    def count_tokens(self, text: str, *, add_special_tokens: bool = False) -> int:
        return len(self._tokenizer.encode(text, add_special_tokens=add_special_tokens).ids)

    __call__ = count_tokens


class SentenceTransformerEmbedder:
    """bge-m3 in this process (the embedding service only, P20): the local folder at the pinned
    revision, on the CPU, never downloaded (`local_files_only`), normalized vectors (cosine),
    at most `MAX_SEQ_LENGTH` tokens per input; no instruction prefix (bge-m3 dense retrieval needs
    none). `sentence_transformers` (and PyTorch) are imported here, in the constructor only."""

    def __init__(self, folder: Path, model_id: str) -> None:
        folder = Path(folder)
        if not (folder / "modules.json").is_file():
            raise EmbeddingUnavailable(
                f"Modèle d'embeddings absent ({folder}) : lancez `{DOWNLOAD_COMMAND}`."
            )
        from sentence_transformers import SentenceTransformer

        self.model_id = model_id
        self.model: Any = SentenceTransformer(str(folder), device="cpu", local_files_only=True)
        self.model.max_seq_length = MAX_SEQ_LENGTH
        dimension = self.model.get_embedding_dimension()
        if not isinstance(dimension, int):
            raise EmbeddingUnavailable("Le modèle d'embeddings ne donne pas sa dimension.")
        self.dimension: int = dimension
        self._counter = TokenCounter(folder)

    def available(self) -> bool:
        return True

    def count_tokens(self, text: str, *, add_special_tokens: bool = False) -> int:
        return self._counter.count_tokens(text, add_special_tokens=add_special_tokens)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self.model.encode(
            list(texts), normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False
        )
        return [[float(x) for x in vector] for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]
