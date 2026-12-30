"""Read approved mail with the current person's grant (spec 023, P7)."""

from collections.abc import Collection, Sequence
from datetime import datetime
from uuid import UUID

from app.auth.dependencies import Principal
from app.core.clock import Clock
from app.core.mail_refs import MailRefs
from app.drive.gmail import GmailClient, GmailMetadata
from app.drive.mail_text import MAX_MAIL_CHARACTERS, mail_text
from app.drive.reading import ReadResult
from app.schemas.mail import ApprovalEmail
from app.services.google_grants import GoogleGrants
from app.services.personal_access import FoundItem, Heading, PersonalAccess, SourceSearchFailed
from app.services.search import DocumentText


class MailAccess(PersonalAccess):
    source = "mail"

    def __init__(
        self,
        principal: Principal,
        run_id: UUID,
        items: Sequence[FoundItem],
        grants: GoogleGrants,
        gmail: GmailClient,
        keys: MailRefs | None,
        clock: Clock,
    ) -> None:
        super().__init__(principal, run_id, items, grants, keys, clock)
        self._gmail = gmail

    async def search(self, words: str, since: datetime, limit: int) -> tuple[FoundItem, ...]:
        result = await self._request(lambda token: self._gmail.search(token, words, since, limit))
        if result.value is None:
            raise SourceSearchFailed()
        return self._keep([m.gmail_id for m in result.value], MAX_MAIL_CHARACTERS)

    async def _get_text(
        self, token: str, source_id: str, item_id: UUID
    ) -> ReadResult[DocumentText]:
        result = await self._gmail.message(token, source_id)
        text = None if result.value is None else mail_text(result.value, item_id)
        return ReadResult(result.outcome, text, result.token_refused)

    async def _get_metadata(self, token: str, source_id: str) -> ReadResult[GmailMetadata]:
        return await self._gmail.metadata(token, source_id)

    async def _get_heading(self, token: str, source_id: str) -> ReadResult[Heading]:
        result = await self._gmail.metadata(token, source_id)
        value = result.value
        heading = None if value is None else Heading(value.subject or "(sans objet)", value.date)
        return ReadResult(result.outcome, heading, result.token_refused)

    async def approval_emails(self, email_ids: Collection[UUID]) -> list[ApprovalEmail]:
        return [
            ApprovalEmail(email_id=item_id, sender=m.sender, subject=m.subject, date=m.date)
            for item_id, m in await self._headings(email_ids, self._get_metadata)
        ]
