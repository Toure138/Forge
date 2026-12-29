"""« Chercher »: passages for a text written by the model (spec 012; plan « Les cinq parties »;
FR-11, FR-15, FR-25), or the documents of a run, by topic or by date (spec 018, plan « Chercher »;
FR-3, FR-4, FR-25, FR-26, FR-29).

Each search is counted before it is launched, then goes through the access of the person, which
reads the memberships and asks Drive again. The text only says what to look for: neither a base,
nor a document, nor a right. No connection is held while its vector is computed; an embedding
service that does not answer is its usual 503.

By topic, `find_documents` makes ONE hybrid search: its passages, grouped by document, give the most
relevant ones. The access of the person filters before anything is counted, so a document out of
reach takes the place of no other. No model, hence free.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from app.agents.blocks.access import SourceAccess
from app.agents.blocks.limits import Meter
from app.agents.blocks.read import DocumentNotes
from app.agents.rag.queries import search_query
from app.services.document_access import DocumentAccess
from app.services.search import Passage

PASSAGES_PER_SEARCH: Final = 8
PASSAGES_SEARCHED: Final = 60  # by `find_documents`


@dataclass(frozen=True)
class FoundDocument:
    """`characters`: its length. `passages`: those that are useful, the most relevant first; none
    for a recent document, which is taken from its beginning."""

    document_id: UUID
    knowledge_base_id: UUID
    characters: int
    passages: tuple[UUID, ...]


@dataclass(frozen=True)
class Found:
    """What `find_documents` gives, in the order the documents will be read. Empty: nothing found
    (spec 018, FR-25). `limited`: the limit of the operator, lower than what was asked, left some
    out."""

    documents: tuple[FoundDocument, ...]
    limited: bool = False


async def search_passages(access: DocumentAccess, meter: Meter, text: str) -> list[Passage]:
    """The passages nearest to `text`; none, without a search, when it cannot be one
    (`queries.search_query`). `LimitReached`: not launched."""
    query = search_query(text)
    if query is None:
        return []
    await meter.check()
    meter.count_search()
    return await access.search(query, PASSAGES_PER_SEARCH)


async def ranking_vector(access: DocumentAccess, meter: Meter, understanding: str) -> list[float]:
    """What ranks the passages of the documents that are too long to be read whole. Asked once per
    analysis: it counts as one search, the one kept for it."""
    await meter.check()
    meter.count_search(ranking=True)
    return await access.vector_of(understanding)


async def find_documents(
    access: DocumentAccess,
    meter: Meter,
    *,
    text: str,
    recent_days: int | None,
    max_documents: int,
    now: datetime,
) -> Found:
    """The documents about `text`, or with `recent_days` those added since then, as many as
    `max_documents` and the limits allow. The run is checked first, like before a call; the
    embedding service that does not answer is its usual 503."""
    await meter.check()
    most = min(max_documents, meter.max_documents)
    if recent_days is not None:
        since = now - timedelta(days=recent_days)
        listing = await access.list_documents(added_since=since, limit=max_documents)
        recent = [
            FoundDocument(d.document_id, d.knowledge_base_id, d.characters, ())
            for d in listing.documents
        ]
        return Found(tuple(recent[:most]), limited=len(recent) > most)
    useful: dict[UUID, list[UUID]] = {}
    for passage in await access.search(text, PASSAGES_SEARCHED):
        useful.setdefault(passage.document_id, []).append(passage.chunk_id)
    if not useful:
        return Found(())
    listed = {d.document_id: d for d in (await access.list_documents(list(useful))).documents}
    documents = [
        FoundDocument(i, listed[i].knowledge_base_id, listed[i].characters, tuple(passages))
        for i, passages in useful.items()
        if i in listed
    ]
    limited = min(len(documents), max_documents) > most
    return Found(tuple(documents[:most]), limited=limited)


async def passages_of(
    access: SourceAccess, found: Found, *, max_characters: int
) -> list[DocumentNotes]:
    """The useful passages of each document found, the most relevant first, or the beginning of a
    recent one (`max_characters`), with the rights of the moment: « unread » once out of reach."""
    useful = [chunk_id for document in found.documents for chunk_id in document.passages]
    readable = {p.chunk_id: p for p in await access.passages(useful)} if useful else {}
    documents = []
    for document in found.documents:
        passages = [readable[i] for i in document.passages if i in readable]
        if not document.passages:
            text = await access.read(document.document_id, max_characters=max_characters)
            passages = [] if text is None else text.passages
        documents.append(_given(document, passages))
    return documents


def _given(document: FoundDocument, passages: Sequence[Passage]) -> DocumentNotes:
    if not passages:
        return DocumentNotes(document.document_id)
    whole = sum(len(passage.text) for passage in passages) >= document.characters
    return DocumentNotes(
        document.document_id,
        "full" if whole else "partial",
        passages[0].document_name,
        passages=tuple(passages),
    )
