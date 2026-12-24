"""« Chercher »: the documents of a run, by topic or by date (spec 018, plan « Chercher »; FR-3,
FR-4, FR-25, FR-26, FR-29).

By topic, ONE hybrid search for a text that no model wrote: its passages, grouped by document, give
the most relevant ones. The access of the person filters before anything is counted, so a document
out of reach takes the place of no other. No model, hence free.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from app.agents.blocks.limits import Meter
from app.agents.workflow.context import Found, FoundDocument
from app.schemas.workflows import SearchStep
from app.services.document_access import DocumentAccess

PASSAGES_SEARCHED: Final = 60


def topic(step: SearchStep, answers: Sequence[str]) -> str:
    """What a search by topic looks for: the text of the creator, then the answers chosen, all of
    them short (`WorkflowInput`), on one line."""
    return " ".join(" ".join([step.text, *(answers[n] for n in step.question_indexes)]).split())


async def find(
    access: DocumentAccess, meter: Meter, step: SearchStep, answers: Sequence[str], *, now: datetime
) -> Found:
    """The documents of `step`, as many as it asks and the limits allow. `answers`: those of the
    launch, one for each question. The run is checked first, like before a call; the embedding
    service that does not answer is its usual 503."""
    await meter.check()
    most = min(step.max_documents, meter.max_documents)
    if step.mode == "recent":
        since = now - timedelta(days=step.recent_days)
        listing = await access.list_documents(added_since=since, limit=step.max_documents)
        recent = [
            FoundDocument(d.document_id, d.knowledge_base_id, d.characters, ())
            for d in listing.documents
        ]
        return Found(tuple(recent[:most]), limited=len(recent) > most)
    useful: dict[UUID, list[UUID]] = {}
    for passage in await access.search(topic(step, answers), PASSAGES_SEARCHED):
        useful.setdefault(passage.document_id, []).append(passage.chunk_id)
    if not useful:
        return Found(())
    listed = {d.document_id: d for d in (await access.list_documents(list(useful))).documents}
    documents = [
        FoundDocument(i, listed[i].knowledge_base_id, listed[i].characters, tuple(passages))
        for i, passages in useful.items()
        if i in listed
    ]
    limited = min(len(documents), step.max_documents) > most
    return Found(tuple(documents[:most]), limited=limited)
