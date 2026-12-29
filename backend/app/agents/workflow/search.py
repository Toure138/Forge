"""« Chercher » in a workflow: what a step asks of `blocks.search.find_documents` (spec 018, plan
« Chercher »; FR-4). By topic, the text searched was written by no model.
"""

from collections.abc import Sequence
from datetime import datetime

from app.agents.blocks.limits import Meter
from app.agents.blocks.search import Found
from app.agents.capabilities.registry import SEARCH
from app.schemas.workflows import SearchStep
from app.services.document_access import DocumentAccess


def topic(step: SearchStep, answers: Sequence[str]) -> str:
    """What a search by topic looks for: the text of the creator, then the answers chosen, all of
    them short (`WorkflowInput`), on one line."""
    return " ".join(" ".join([step.text, *(answers[n] for n in step.question_indexes)]).split())


async def find(
    access: DocumentAccess, meter: Meter, step: SearchStep, answers: Sequence[str], *, now: datetime
) -> Found:
    """The documents of `step`. `answers`: those of the launch, one for each question."""
    return await SEARCH.run(
        access,
        meter,
        text=topic(step, answers),
        recent_days=step.recent_days if step.mode == "recent" else None,
        max_documents=step.max_documents,
        now=now,
    )
