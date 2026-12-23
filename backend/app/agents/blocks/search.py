"""« Chercher »: passages for a text written by the model (spec 012; plan « Les cinq parties »;
FR-11, FR-15, FR-25).

Each search is counted before it is launched, then goes through the access of the person, which
reads the memberships and asks Drive again. The text only says what to look for: neither a base,
nor a document, nor a right. No connection is held while its vector is computed; an embedding
service that does not answer is its usual 503.
"""

from typing import Final

from app.agents.blocks.limits import Meter
from app.agents.rag.queries import search_query
from app.services.document_access import DocumentAccess
from app.services.search import Passage

PASSAGES_PER_SEARCH: Final = 8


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
