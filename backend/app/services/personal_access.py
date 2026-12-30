"""What a run reads of a person's own source, with their own grant: their mail (spec 023, P7) or
their calendar (spec 029, P6 to P8). Only the items that the run found, and the person kept.

The names of the fields that a run keeps (`email_id`, `mail_citations`) are those of 023: renaming
them would mean rewriting the runs that wait, for nothing that anyone sees (spec 029, plan P8).
"""

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
from typing import ClassVar, Literal
from uuid import UUID

from app.agents.blocks.write import AccessLost
from app.auth.dependencies import Principal
from app.core.authz import OrganizationPermission, OrgContext, permissions_now
from app.core.clock import Clock
from app.core.mail_refs import MailRefs
from app.db.context import RequestDb
from app.drive.client import DriveError
from app.drive.plain_text import NO_BASE
from app.drive.reading import ReadResult
from app.drive.tokens import ConnectionGone, ReconnectRequired
from app.services import calendar_connections, mail_connections, organizations
from app.services.document_access import Listing
from app.services.drive_access import CheckBounds
from app.services.google_grants import GoogleGrants, status_of
from app.services.search import DocumentText, ListedDocument, Passage

PersonalSource = Literal["mail", "calendar"]
SourceReason = Literal[
    "mail_disabled",
    "mail_not_authorized",
    "mail_unreachable",
    "calendar_disabled",
    "calendar_not_authorized",
    "calendar_unreachable",
]


class SourceUnavailable(Exception):
    def __init__(self, reason: SourceReason) -> None:
        super().__init__(reason)
        self.reason = reason


class SourceSearchFailed(Exception):
    """The search had no usable answer and may be tried again."""


async def source_level_now(
    db: RequestDb,
    ctx: OrgContext,
    source: PersonalSource,
    *,
    permission: OrganizationPermission = "workflows:use",
) -> Literal["standard", "confidential"]:
    """What the organization allows of `source` now, for a person who may still read their own.
    `permission`: that of what reads it."""
    await organizations.require_open(db)  # spec 030
    if permission not in await permissions_now(db, ctx.organization_id, ctx.principal.user_id):
        raise AccessLost
    if source == "mail":
        level, mine = await organizations.mail_access_now(db), await mail_connections.read_mine(db)
    else:
        level = await organizations.calendar_access_now(db)
        mine = await calendar_connections.read_mine(db)
    if level == "off":
        raise SourceUnavailable("mail_disabled" if source == "mail" else "calendar_disabled")
    if status_of(mine) != "active":
        raise SourceUnavailable(NOT_AUTHORIZED[source])
    return level


NOT_AUTHORIZED: dict[PersonalSource, SourceReason] = {
    "mail": "mail_not_authorized",
    "calendar": "calendar_not_authorized",
}


@dataclass(frozen=True)
class FoundItem:
    """An email or an event that a run found: an opaque ID, an encrypted reference, the most that
    reading it gives."""

    email_id: UUID
    ref: str = field(repr=False)
    characters: int = 60_000  # `MAX_MAIL_CHARACTERS`; those of an event are given


@dataclass(frozen=True)
class ItemCitation:
    chunk_id: UUID
    email_id: UUID
    ref: str = field(repr=False)


async def _of[T](
    get: Callable[[str, str], Awaitable[ReadResult[T]]], source_id: str, token: str
) -> ReadResult[T]:
    return await get(token, source_id)


@dataclass(frozen=True)
class Heading:
    """What says which item it is, to the person."""

    name: str
    date: datetime | None = None


class PersonalAccess(ABC):
    source: ClassVar[PersonalSource]

    def __init__(
        self,
        principal: Principal,
        run_id: UUID,
        items: Sequence[FoundItem],
        grants: GoogleGrants,
        keys: MailRefs | None,
        clock: Clock,
    ) -> None:
        self._principal = principal
        self._run_id = run_id
        self._items = {item.email_id: item for item in items}
        self._grants = grants
        self._keys = keys
        self._clock = clock
        self._texts: dict[UUID, DocumentText | None] = {}

    def add(self, items: Sequence[FoundItem]) -> None:
        """More items that the person agreed to, for a Mission of several tasks (spec 044)."""
        self._items.update({item.email_id: item for item in items})

    @property
    def items(self) -> Mapping[UUID, FoundItem]:
        return self._items

    @abstractmethod
    async def _get_text(
        self, token: str, source_id: str, item_id: UUID
    ) -> ReadResult[DocumentText]: ...

    @abstractmethod
    async def _get_heading(self, token: str, source_id: str) -> ReadResult[Heading]: ...

    def _no_authorization(self) -> SourceUnavailable:
        return SourceUnavailable(NOT_AUTHORIZED[self.source])

    def _keep(self, source_ids: Collection[str], characters: int) -> tuple[FoundItem, ...]:
        """What the run keeps of the items it found: nothing that Google would understand."""
        if self._keys is None:
            raise self._no_authorization()
        run_id, user_id = self._run_id, self._principal.user_id
        return tuple(
            FoundItem(
                self._keys.email_id(run_id, source_id),
                self._keys.seal_ref(user_id, run_id, source_id),
                characters,
            )
            for source_id in source_ids
        )

    def _open(self, item_id: UUID) -> str | None:
        item = self._items.get(item_id)
        if item is None or self._keys is None:
            return None
        source_id = self._keys.open_ref(self._principal.user_id, self._run_id, item.ref)
        if source_id is None or self._keys.email_id(self._run_id, source_id) != item_id:
            return None
        return source_id

    async def _request[T](
        self, request: Callable[[str], Awaitable[ReadResult[T]]]
    ) -> ReadResult[T]:
        if self._keys is None or not self._grants.available:
            raise self._no_authorization()
        connection = await self._grants.current(self._principal)
        if connection is None or connection.status != "connected":
            raise self._no_authorization()
        user_id = self._principal.user_id
        try:
            refresh = await self._grants.refresh_token(self._principal, connection)
            token = await self._grants.tokens.get(user_id, connection.connection_id, refresh)
            result = await request(token)
            if result.token_refused:
                self._grants.tokens.forget(user_id, refused=token)
                token = await self._grants.tokens.get(user_id, connection.connection_id, refresh)
                result = await request(token)
            if result.outcome != "refused":
                return result
        except ConnectionGone:
            raise self._no_authorization() from None
        except ReconnectRequired:
            pass
        except DriveError:
            return ReadResult("unreachable")
        self._grants.tokens.forget(user_id)
        await self._grants.to_be_renewed(self._principal, connection)
        raise self._no_authorization()

    async def _twice[T](self, request: Callable[[str], Awaitable[ReadResult[T]]]) -> ReadResult[T]:
        result = await self._request(request)
        return await self._request(request) if result.outcome == "unreachable" else result

    async def _read(self, item_id: UUID) -> DocumentText | None:
        if self._keys is None:
            raise self._no_authorization()
        source_id = self._open(item_id)
        if source_id is None:
            return None
        if item_id not in self._texts:
            result = await self._twice(lambda token: self._get_text(token, source_id, item_id))
            self._texts[item_id] = result.value
        return self._texts[item_id]

    async def read(
        self, document_id: UUID, *, max_characters: int, near: Sequence[float] | None = None
    ) -> DocumentText | None:
        text = await self._read(document_id)
        if text is None:
            return None
        passages = []
        remaining = max_characters
        for passage in text.passages:
            if len(passage.text) > remaining:
                break
            passages.append(passage)
            remaining -= len(passage.text)
        return replace(text, passages=passages) if passages else None

    async def passages(
        self, chunk_ids: Sequence[UUID], *, bounds: CheckBounds | None = None
    ) -> list[Passage]:
        wanted = set(chunk_ids)
        found = {
            p.chunk_id: p
            for text in self._texts.values()
            if text is not None
            for p in text.passages
            if p.chunk_id in wanted
        }
        for item_id in self._items:
            if wanted <= found.keys():
                break
            if item_id in self._texts:
                continue
            text = await self._read(item_id)
            if text is not None:
                found.update((p.chunk_id, p) for p in text.passages if p.chunk_id in wanted)
        return [found[chunk_id] for chunk_id in chunk_ids if chunk_id in found]

    async def still_citable(
        self, chunk_ids: Sequence[UUID], *, bounds: CheckBounds | None = None
    ) -> set[UUID]:
        return {p.chunk_id for p in await self.passages(chunk_ids, bounds=bounds)}

    async def _headings[T](
        self,
        item_ids: Collection[UUID] | None,
        get: Callable[[str, str], Awaitable[ReadResult[T]]],
    ) -> list[tuple[UUID, T]]:
        """What Google says now of these items, all by default; without those it lost."""
        if self._keys is None:
            raise self._no_authorization()
        found = []
        for item_id in self._items:
            if item_ids is not None and item_id not in item_ids:
                continue
            source_id = self._open(item_id)
            if source_id is None:
                continue
            result = await self._twice(partial(_of, get, source_id))
            if result.value is not None:
                found.append((item_id, result.value))
        return found

    async def list_documents(
        self,
        document_ids: Collection[UUID] | None = None,
        *,
        added_since: datetime | None = None,
        limit: int | None = None,
    ) -> Listing:
        documents = [
            ListedDocument(item_id, NO_BASE, heading.name, self._items[item_id].characters)
            for item_id, heading in await self._headings(document_ids, self._get_heading)
            if added_since is None or (heading.date is not None and heading.date >= added_since)
        ]
        return Listing(documents[:limit], limit is not None and len(documents) > limit)
