"""Prepare the exact text to encode, separately from the stored passage."""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

from app.core.config import EmbeddingInputPolicy
from app.ingestion.embedder import MAX_SEQ_LENGTH
from app.ingestion.embedding_service import MAX_DOCUMENTS, MAX_FRAME_BYTES

# Reserve the complete JSON envelope, including quotes and separators for a full batch.
_FRAME_OVERHEAD: Final = len('{"op":"documents","texts":[]}') + MAX_DOCUMENTS * 3
MAX_TEXT_BYTES: Final = (MAX_FRAME_BYTES - _FRAME_OVERHEAD) // MAX_DOCUMENTS


@dataclass(frozen=True)
class EmbeddingInput:
    text: str
    context_omitted: bool = False


def prepare_embedding_input(
    policy: EmbeddingInputPolicy,
    document_name: str,
    heading_path: Sequence[str],
    text: str,
    count_input_tokens: Callable[[str], int],
    *,
    max_tokens: int = MAX_SEQ_LENGTH,
    max_text_bytes: int = MAX_TEXT_BYTES,
) -> EmbeddingInput:
    """Keep the original passage intact while fitting its context in the model and wire budgets."""
    if policy == "raw-v1":
        return EmbeddingInput(text)

    name = " ".join(document_name.split())
    headings = [title for heading in heading_path if (title := " ".join(heading.split()))]
    if not name and not headings:
        return EmbeddingInput(text)

    def fits(value: str) -> bool:
        wire_size = len(json.dumps(value, ensure_ascii=False).encode("utf-8")) - 2
        return wire_size <= max_text_bytes and count_input_tokens(value) <= max_tokens

    def with_context(title: str, sections: Sequence[str]) -> str:
        prefix = "\n".join(line for line in (title, " > ".join(sections)) if line)
        return f"{prefix}\n\n{text}" if prefix else text

    if not fits(text):
        return EmbeddingInput(text, context_omitted=True)

    while True:
        prepared = with_context(name, headings)
        if fits(prepared):
            return EmbeddingInput(prepared, context_omitted=not (name or headings))
        if len(headings) > 1:
            headings = headings[1:]
        elif headings:
            nearest = headings[0][: len(headings[0]) // 2].rstrip()
            headings = [nearest] if nearest else []
        else:
            name = name[: len(name) // 2].rstrip()
