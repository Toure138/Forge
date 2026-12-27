"""Free, metadata-only search of the launcher's mailbox (spec 023)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.agents.blocks.limits import Meter
from app.schemas.workflows import SearchStep
from app.services.mail_access import FoundEmail, MailAccess


@dataclass(frozen=True)
class FoundEmails:
    emails: tuple[FoundEmail, ...]


async def find_mail(
    access: MailAccess, meter: Meter, step: SearchStep, answers: Sequence[str], *, now: datetime
) -> FoundEmails:
    await meter.check()
    words = " ".join([step.text, *(answers[n] for n in step.question_indexes)])
    emails = await access.search(
        words, now - timedelta(days=step.recent_days), min(step.max_documents, meter.max_documents)
    )
    return FoundEmails(emails)
