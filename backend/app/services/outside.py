"""What a Mission takes from outside Forge, for the time of one run: the emails and the events that
its person agreed to, and the replies of an external tool (spec 044, plan P6 to P8; ADR-0033).

`Outside` holds them in memory, and nowhere else (FR-14). `OutsideAccess` serves them like
documents, as `WebAccess` serves the pages of the web: reading, writing and the check of the
citations are the same for all. Their bases are reserved: no organization has them, and nothing of
them can stand for a document of Forge (FR-12).

The mail and the calendar are those of the current person, with their own grant (FR-6). Whether they
may still be read is asked again before each use.
"""

import asyncio
import json
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Final, Literal, Protocol, get_args
from uuid import UUID, uuid4, uuid5

from app.agents.blocks.write import AccessLost
from app.drive.plain_text import cut, safe_text
from app.schemas.calendar import ApprovalEvent, CalendarPeriod
from app.schemas.documents import MediaType
from app.schemas.mail import ApprovalEmail
from app.schemas.missions import MissionTool
from app.schemas.outside import Service
from app.services.calendar_access import CalendarAccess
from app.services.document_access import DocumentAccess, Listing, Original
from app.services.drive_access import CheckBounds
from app.services.mail_access import MailAccess
from app.services.personal_access import (
    FoundItem,
    PersonalAccess,
    PersonalSource,
    SourceSearchFailed,
    SourceUnavailable,
)
from app.services.search import DocumentText, ListedDocument, Passage
from app.tool_servers.network import ToolServerError
from app.tool_servers.results import plain_result
from app.tool_servers.tables import ReplyTable, table_of, workbook_of

MAIL_BASE: Final = UUID("00000000-0000-5000-8000-000000000441")
CALENDAR_BASE: Final = UUID("00000000-0000-5000-8000-000000000442")
TOOL_BASE: Final = UUID("00000000-0000-5000-8000-000000000443")
BASES: Final[Mapping[str, UUID]] = {
    "mail": MAIL_BASE,
    "calendar": CALENDAR_BASE,
    "tool": TOOL_BASE,
}
_OUTSIDE: Final = frozenset(BASES.values())

NO_REPLY: Final = "[aucune réponse du serveur : l'appel a peut-être eu un effet]"
NOT_REACHED: Final = "[le serveur n'a pas répondu à cet appel]"

Level = Literal["standard", "confidential"]
Shown = ApprovalEmail | ApprovalEvent


def is_outside(knowledge_base_id: UUID | None) -> bool:
    return knowledge_base_id in _OUTSIDE


class ServiceNotUsed(Exception):
    """FR-10: refused by the person or by a rule, not available, or without an answer. The other
    tasks go on."""


@dataclass(frozen=True)
class Reply:
    """What a tool answered to one call. `table`: when the whole answer is one."""

    id: UUID
    server: str
    tool: str
    called_at: datetime
    text: str = field(repr=False)
    is_cut: bool
    failed: bool
    table: ReplyTable | None = field(default=None, repr=False)

    @property
    def name(self) -> str:
        return f"{self.server} · {self.tool}"

    @property
    def characters(self) -> int:
        """One more than its text when the answer went on: it is then read « in part »."""
        return len(self.text) + int(self.is_cut)

    @property
    def passages(self) -> list[Passage]:
        return [
            Passage(
                chunk_id=uuid5(self.id, str(n)),
                document_id=self.id,
                document_name=self.name,
                knowledge_base_id=TOOL_BASE,
                text=text,
                heading_path=[],
                page_start=None,
                page_end=None,
                location_kind="none",
                embedding_model="",
                score=0.0,
            )
            for n, text in enumerate(cut(self.text))
        ]


# One call to a tool, with its arguments; what it answered, as it was received.
Send = Callable[[Mapping[str, object]], Awaitable[Mapping[str, object]]]


class Tools(Protocol):
    """The external servers, for the current person."""

    async def level(self, tool: MissionTool) -> Level:
        """That of the server now; `ServiceNotUsed` when the tool is not the one of the plan."""
        ...

    async def schema(self, tool: MissionTool) -> tuple[str, str]:
        """What the server says of the tool, and the JSON schema of its arguments: untrusted."""
        ...

    def connect(self, tool: MissionTool, level: Level) -> AbstractAsyncContextManager[Send]:
        """The tool, checked at its server now, whose level must be `level`; else
        `ServiceNotUsed`."""
        ...


@dataclass
class Counts:
    """For the usage log: numbers, and nothing else (FR-16)."""

    found: int = 0
    kept: int = 0
    calls: int = 0
    failed: int = 0
    asked: int = 0
    refused: int = 0
    not_sent: int = 0  # calls that the person, their silence or a rule held back


# Opens the source of the current person; `permit` gives its level now, or raises.
OpenPersonal = Callable[[PersonalSource], PersonalAccess]
Permit = Callable[[PersonalSource], Awaitable[Level]]


class Outside:
    def __init__(
        self,
        *,
        open_personal: OpenPersonal,
        permit: Permit,
        tools: Tools,
        now: Callable[[], datetime],
    ) -> None:
        self._open, self._permit, self._now = open_personal, permit, now
        self.tools = tools
        self.replies: dict[UUID, Reply] = {}
        self.counts = Counts()
        self.used: set[Service] = set()  # those that something was read of
        self._personal: dict[PersonalSource, PersonalAccess] = {}
        self._kept: dict[UUID, PersonalSource] = {}
        self._passages: dict[UUID, PersonalSource] = {}  # those that were read

    # --- the mail and the calendar ---

    async def allowed(self, source: PersonalSource) -> Level:
        """The level of `source` now; `ServiceNotUsed` once it may not be read any more."""
        try:
            return await self._permit(source)
        except SourceUnavailable as error:
            raise ServiceNotUsed from error

    def _access(self, source: PersonalSource) -> PersonalAccess:
        if source not in self._personal:
            self._personal[source] = self._open(source)
        return self._personal[source]

    async def emails(
        self, words: str, since: datetime, limit: int
    ) -> tuple[dict[UUID, FoundItem], list[ApprovalEmail]]:
        """What the search finds, to show to the person: nothing of it is read yet."""
        await self.allowed("mail")
        access = self._open("mail")
        assert isinstance(access, MailAccess)
        found = await self._twice(lambda: access.search(words, since, limit))
        access.add(found)
        shown = await self._told(access.approval_emails([one.email_id for one in found]))
        self.counts.found += len(shown)
        return {one.email_id: one for one in found}, shown

    async def events(
        self, words: str, period: CalendarPeriod, now: datetime, limit: int
    ) -> tuple[dict[UUID, FoundItem], list[ApprovalEvent]]:
        await self.allowed("calendar")
        access = self._open("calendar")
        assert isinstance(access, CalendarAccess)
        found = await self._twice(lambda: access.search(words, period, now, limit))
        access.add(found)
        shown = await self._told(access.approval_events([one.email_id for one in found]))
        self.counts.found += len(shown)
        return {one.email_id: one for one in found}, shown

    async def _twice[T](self, search: Callable[[], Awaitable[T]]) -> T:
        try:
            return await self._told(search())
        except SourceSearchFailed:
            pass
        try:
            return await self._told(search())
        except SourceSearchFailed as error:
            raise ServiceNotUsed from error

    async def _told[T](self, asked: Awaitable[T]) -> T:
        try:
            return await asked
        except SourceUnavailable as error:
            raise ServiceNotUsed from error

    async def keep(
        self, source: PersonalSource, items: Sequence[FoundItem]
    ) -> list[ListedDocument]:
        """Those that the person agreed to: nothing else can be read. Read at once, and held in
        memory, to know their length; one that Google does not give stays, « unread »."""
        await self.allowed(source)
        access = self._access(source)
        access.add(items)
        self._kept |= {one.email_id: source for one in items}
        self.used.add(source)
        self.counts.kept += len(items)
        listed = []
        for one in items:
            text = await self._told(access.read(one.email_id, max_characters=one.characters))
            name, length = ("", 1) if text is None else (text.name, text.characters)
            access.add([replace(one, characters=length)])
            listed.append(ListedDocument(one.email_id, BASES[source], name, length))
        return listed

    @property
    def kept(self) -> Mapping[UUID, PersonalSource]:
        return self._kept

    def gave(self, chunk_id: UUID) -> bool:
        """Whether this passage comes from what the run took outside Forge."""
        return chunk_id in self._passages or any(
            chunk_id == passage.chunk_id
            for one in self.replies.values()
            for passage in one.passages
        )

    def item(self, item_id: UUID) -> tuple[PersonalSource, FoundItem] | None:
        source = self._kept.get(item_id)
        return None if source is None else (source, self._access(source).items[item_id])

    async def shown(self, item_ids: Collection[UUID]) -> dict[UUID, Shown]:
        """What says which ones they are, read now; without those out of reach."""
        found: dict[UUID, Shown] = {}
        for source in get_args(PersonalSource):
            wanted = [one for one in item_ids if self._kept.get(one) == source]
            access = self._access(source) if wanted else None
            try:
                if isinstance(access, MailAccess):
                    found |= {e.email_id: e for e in await access.approval_emails(wanted)}
                elif isinstance(access, CalendarAccess):
                    found |= {e.event_id: e for e in await access.approval_events(wanted)}
            except SourceUnavailable:
                continue
        return found

    async def _readable(self, source: PersonalSource) -> PersonalAccess | None:
        """None once the person, or the organization, does not allow it any more: what was read of
        it cannot be used, nor cited."""
        try:
            await self._permit(source)
        except (SourceUnavailable, AccessLost):
            return None
        return self._access(source)

    # --- the external tool ---

    async def call(
        self,
        tool: MissionTool,
        level: Level,
        calls: Sequence[str],
        *,
        check: Callable[[], Awaitable[None]],
    ) -> list[Reply]:
        """One call after the other, each one sent once. `check`: before each, whether the run goes
        on. `ServiceNotUsed` when no call gave anything."""
        replies = []
        async with self.tools.connect(tool, level) as send:
            for arguments in calls:
                await check()
                self.counts.calls += 1
                reply = await self._one(tool, send, json.loads(arguments))
                self.counts.failed += reply.failed
                replies.append(reply)
        if all(one.failed for one in replies):
            raise ServiceNotUsed
        self.replies |= {one.id: one for one in replies}
        self.used.add("tool")
        return replies

    async def _one(self, tool: MissionTool, send: Send, arguments: Mapping[str, object]) -> Reply:
        at = self._now()

        def reply(text: str, *, is_cut: bool, failed: bool, table: ReplyTable | None) -> Reply:
            written = safe_text(text) or "[réponse vide]"
            return Reply(uuid4(), tool.server, tool.name, at, written, is_cut, failed, table)

        try:
            result = await send(arguments)
        except ToolServerError as error:
            text = NO_REPLY if error.kind == "timeout" else NOT_REACHED
            return reply(text, is_cut=False, failed=True, table=None)
        plain = plain_result(result)
        table = table_of(result)
        return reply(plain.text, is_cut=plain.truncated, failed=plain.is_error, table=table)


class OutsideAccess(DocumentAccess):
    """`outside`, and everything else unchanged from `documents`."""

    def __init__(self, outside: Outside, documents: DocumentAccess) -> None:
        # Not `super().__init__`: everything goes to `documents`, or to what the run holds.
        self._outside, self._documents = outside, documents

    async def vector_of(self, text: str) -> list[float]:
        return await self._documents.vector_of(text)

    async def search(self, text: str, k: int) -> list[Passage]:
        return await self._documents.search(text, k)

    @asynccontextmanager
    async def original(
        self, document_id: UUID, *, media: Collection[str] = get_args(MediaType)
    ) -> AsyncIterator[Original | None]:
        reply = self._outside.replies.get(document_id)
        if reply is None:
            async with self._documents.original(document_id, media=media) as found:
                yield found
            return
        if reply.table is None or "xlsx" not in media:
            yield None
            return
        data = await asyncio.to_thread(workbook_of, reply.table)
        with tempfile.TemporaryDirectory(prefix="forge-reply-") as folder:
            path = Path(folder) / "reply.xlsx"
            await asyncio.to_thread(path.write_bytes, data)
            yield Original(reply.passages[0], "xlsx", path)

    async def list_documents(
        self,
        document_ids: Collection[UUID] | None = None,
        *,
        added_since: datetime | None = None,
        limit: int | None = None,
    ) -> Listing:
        if document_ids is None:
            return await self._documents.list_documents(added_since=added_since, limit=limit)
        outside, replies = self._outside, self._outside.replies
        listed = [
            ListedDocument(one, TOOL_BASE, replies[one].name, replies[one].characters)
            for one in document_ids
            if one in replies
        ]
        for source, base in ((s, BASES[s]) for s in get_args(PersonalSource)):
            wanted = [one for one in document_ids if outside._kept.get(one) == source]
            access = await outside._readable(source) if wanted else None
            if access is not None:
                try:
                    found = await access.list_documents(wanted)
                except SourceUnavailable:
                    continue
                listed += [replace(one, knowledge_base_id=base) for one in found.documents]
        others = [one for one in document_ids if one not in replies and one not in outside._kept]
        rest = Listing([], False)
        if others or not document_ids:
            rest = await self._documents.list_documents(
                others, added_since=added_since, limit=limit
            )
        return Listing([*rest.documents, *listed], rest.incomplete)

    async def read(
        self, document_id: UUID, *, max_characters: int, near: Sequence[float] | None = None
    ) -> DocumentText | None:
        """What is too long for its share is read from its beginning: it has no vector."""
        outside, reply = self._outside, self._outside.replies.get(document_id)
        if reply is not None:
            kept, room = list[Passage](), max_characters
            for passage in reply.passages:
                room -= len(passage.text)
                if room < 0:
                    break
                kept.append(passage)
            return DocumentText(reply.id, reply.name, reply.characters, kept) if kept else None
        source = outside._kept.get(document_id)
        if source is None:
            return await self._documents.read(document_id, max_characters=max_characters, near=near)
        access = await outside._readable(source)
        if access is None:
            return None
        try:
            text = await access.read(document_id, max_characters=max_characters)
        except SourceUnavailable:
            return None
        if text is None:
            return None
        outside._passages |= {passage.chunk_id: source for passage in text.passages}
        return replace(text, passages=[_of(source, passage) for passage in text.passages])

    async def still_citable(
        self, chunk_ids: Sequence[UUID], *, bounds: CheckBounds | None = None
    ) -> set[UUID]:
        mine = await self._mine(chunk_ids)
        others = self._others(chunk_ids)
        found = set(mine)
        if others or not chunk_ids:
            found |= await self._documents.still_citable(others, bounds=bounds)
        return found

    async def passages(
        self, chunk_ids: Sequence[UUID], *, bounds: CheckBounds | None = None
    ) -> list[Passage]:
        found = await self._mine(chunk_ids)
        others = self._others(chunk_ids)
        if others or not chunk_ids:
            rest = await self._documents.passages(others, bounds=bounds)
            found |= {passage.chunk_id: passage for passage in rest}
        return [found[one] for one in dict.fromkeys(chunk_ids) if one in found]

    def _replied(self) -> dict[UUID, Passage]:
        return {p.chunk_id: p for one in self._outside.replies.values() for p in one.passages}

    def _others(self, chunk_ids: Sequence[UUID]) -> list[UUID]:
        replied = self._replied()
        return [
            one for one in chunk_ids if one not in replied and one not in self._outside._passages
        ]

    async def _mine(self, chunk_ids: Sequence[UUID]) -> dict[UUID, Passage]:
        """The passages that were read of what the run holds, with the rights of the moment."""
        outside, replied = self._outside, self._replied()
        found = {one: replied[one] for one in chunk_ids if one in replied}
        for source in get_args(PersonalSource):
            wanted = [one for one in chunk_ids if outside._passages.get(one) == source]
            access = await outside._readable(source) if wanted else None
            if access is None:
                continue
            try:
                passages = await access.passages(wanted)
            except SourceUnavailable:
                continue
            found |= {passage.chunk_id: _of(source, passage) for passage in passages}
        return found


def _of(source: PersonalSource, passage: Passage) -> Passage:
    return replace(passage, knowledge_base_id=BASES[source])
