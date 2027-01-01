"""The sheets that the calculation of an answer may open: those attached to its conversation (spec
048, plan « Serveur »), and those of the bases it searched (spec 061).

`AttachedOriginals` is to these files what `DocumentAccess` is to those of the bases: bound to one
person, one organization and one conversation, by the filter of their passages, read again at each
opening. A file of somebody else, taken away or past its end gives the same nothing.
"""

from collections.abc import AsyncIterator, Collection, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import cast
from uuid import UUID

import anyio
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.dependencies import Principal
from app.db.context import RequestDb, organization_transaction
from app.schemas.documents import MediaType
from app.services import search
from app.services.document_access import DocumentAccess, Original
from app.services.search import AttachedTo, Passage
from app.services.storage import OriginalStore


@dataclass(frozen=True)
class AttachedTable:
    document_id: UUID
    knowledge_base_id: None = None


@dataclass(frozen=True)
class BaseTable:
    document_id: UUID
    knowledge_base_id: UUID


@dataclass(frozen=True)
class AttachedOriginals:
    engine: AsyncEngine
    principal: Principal
    organization_id: UUID
    attached: AttachedTo
    store: OriginalStore

    async def tables(self) -> list[AttachedTable]:
        async with self._transaction() as db:
            found = await search.attached_tables(db, self.principal.user_id, self.attached)
        return [AttachedTable(document_id) for document_id in found]

    @asynccontextmanager
    async def original(
        self, document_id: UUID, *, media: Collection[str]
    ) -> AsyncIterator[Original | None]:
        async with self._transaction() as db:
            found = await search.original_file(
                db, self.principal.user_id, (), document_id, attached=self.attached
            )
        path = self.store.path_for(self.organization_id, document_id)
        there = found is not None and found.media_type in media
        if found is None or not there or not await anyio.to_thread.run_sync(path.is_file):
            yield None
            return
        yield Original(found.first, cast(MediaType, found.media_type), path)

    def _transaction(self) -> AbstractAsyncContextManager[RequestDb]:
        return organization_transaction(self.engine, self.principal, self.organization_id)


@dataclass(frozen=True)
class AnswerOriginals:
    """The files of the conversation, then the documents of the bases: each by its own checks."""

    attached: AttachedOriginals | None
    documents: DocumentAccess
    engine: AsyncEngine
    principal: Principal
    organization_id: UUID

    async def tables(self) -> list[AttachedTable]:
        return [] if self.attached is None else await self.attached.tables()

    async def found(self, passages: Sequence[Passage]) -> list[BaseTable]:
        """The sheets of the bases among the documents of a search, in its order."""
        based = {
            one.document_id: one.knowledge_base_id
            for one in passages
            if one.knowledge_base_id is not None
        }
        if not based:
            return []
        async with organization_transaction(
            self.engine, self.principal, self.organization_id
        ) as db:
            sheets = await search.tables_among(db, self.principal.user_id, based)
        return [BaseTable(one, base) for one, base in based.items() if one in sheets]

    @asynccontextmanager
    async def original(
        self, document_id: UUID, *, media: Collection[str]
    ) -> AsyncIterator[Original | None]:
        async with AsyncExitStack() as stack:
            original = None
            if self.attached is not None:
                original = await stack.enter_async_context(
                    self.attached.original(document_id, media=media)
                )
            if original is None:
                original = await stack.enter_async_context(
                    self.documents.original(document_id, media=media)
                )
            yield original
