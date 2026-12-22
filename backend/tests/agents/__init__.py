"""Tests of the RAG agent's parts (spec 004, phase 9): prompt, citations, graph."""

import uuid
from uuid import UUID

from app.services.search import Passage


def make_passage(
    text: str = "Le préavis de résiliation est de trois mois.",
    *,
    chunk_id: UUID | None = None,
    document_id: UUID | None = None,
    document_name: str = "Contrat de maintenance fictif.pdf",
    knowledge_base_id: UUID | None = None,
    heading_path: list[str] | None = None,
    page_start: int | None = 4,
    page_end: int | None = 4,
    location_kind: str = "page",
    score: float = 0.9,
) -> Passage:
    """A passage as `search` returns it (no database needed)."""
    return Passage(
        chunk_id=chunk_id or uuid.uuid4(),
        document_id=document_id or uuid.uuid4(),
        document_name=document_name,
        knowledge_base_id=knowledge_base_id or uuid.uuid4(),
        text=text,
        heading_path=["Article 9 Résiliation"] if heading_path is None else heading_path,
        page_start=page_start,
        page_end=page_end,
        location_kind=location_kind,
        embedding_model="BAAI/bge-m3@test",
        score=score,
    )
