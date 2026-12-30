"""Free search of the launcher's own mailbox (spec 023) or calendar (spec 029)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.agents.blocks.limits import Meter
from app.schemas.workflows import SearchStep
from app.services.calendar_access import CalendarAccess
from app.services.mail_access import MailAccess
from app.services.personal_access import FoundItem


@dataclass(frozen=True)
class FoundItems:
    """What was found, and may wait for the person: opaque IDs and encrypted references. The field
    keeps the name of 023, for emails as for events (spec 029, plan P8)."""

    emails: tuple[FoundItem, ...]


async def find_personal(
    access: MailAccess | CalendarAccess,
    meter: Meter,
    step: SearchStep,
    answers: Sequence[str],
    *,
    now: datetime,
) -> FoundItems:
    await meter.check()
    words = " ".join([step.text, *(answers[n] for n in step.question_indexes)])
    limit = min(step.max_documents, meter.max_documents)
    if isinstance(access, CalendarAccess):
        assert step.period is not None  # a rule of the block
        return FoundItems(await access.search(words, step.period, now, limit))
    return FoundItems(await access.search(words, now - timedelta(days=step.recent_days), limit))
