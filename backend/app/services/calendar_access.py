"""Read approved events with the current person's grant (spec 029, plan P5 to P7)."""

from collections.abc import Collection, Sequence
from datetime import datetime
from uuid import UUID

from app.auth.dependencies import Principal
from app.core.clock import Clock
from app.core.mail_refs import CalendarRefs
from app.drive.calendar import CalendarClient, CalendarEvent
from app.drive.event_text import MAX_EVENT_CHARACTERS, event_text, event_title
from app.drive.reading import ReadResult
from app.schemas.calendar import ApprovalEvent, CalendarPeriod
from app.services.google_grants import GoogleGrants
from app.services.personal_access import FoundItem, Heading, PersonalAccess, SourceSearchFailed
from app.services.search import DocumentText


class CalendarAccess(PersonalAccess):
    source = "calendar"

    def __init__(
        self,
        principal: Principal,
        run_id: UUID,
        items: Sequence[FoundItem],
        grants: GoogleGrants,
        calendar: CalendarClient,
        keys: CalendarRefs | None,
        clock: Clock,
    ) -> None:
        super().__init__(principal, run_id, items, grants, keys, clock)
        self._calendar = calendar

    async def search(
        self, words: str, period: CalendarPeriod, now: datetime, limit: int
    ) -> tuple[FoundItem, ...]:
        result = await self._request(
            lambda token: self._calendar.search(token, words, period, now, limit)
        )
        if result.value is None:
            raise SourceSearchFailed()
        return self._keep([event.ref for event in result.value], MAX_EVENT_CHARACTERS)

    async def _get_event(self, token: str, source_id: str) -> ReadResult[CalendarEvent]:
        return await self._calendar.event(token, source_id)

    async def _get_text(
        self, token: str, source_id: str, item_id: UUID
    ) -> ReadResult[DocumentText]:
        result = await self._calendar.event(token, source_id)
        text = None if result.value is None else event_text(result.value, item_id)
        return ReadResult(result.outcome, text, result.token_refused)

    async def _get_heading(self, token: str, source_id: str) -> ReadResult[Heading]:
        result = await self._calendar.event(token, source_id)
        heading = None if result.value is None else Heading(event_title(result.value))
        return ReadResult(result.outcome, heading, result.token_refused)

    async def approval_events(self, event_ids: Collection[UUID]) -> list[ApprovalEvent]:
        return [
            ApprovalEvent(
                event_id=item_id,
                title=event_title(event),
                private=event.private,
                **event.when.model_dump(),
            )
            for item_id, event in await self._headings(event_ids, self._get_event)
        ]
