"""The sheets attached to one conversation, for the calculations (spec 048, plan « Serveur »).

`AttachedOriginals` is to these files what `DocumentAccess` is to those of the bases: bound to one
person, one organization and one conversation, by the filter of their passages, read again at each
opening. A file of somebody else, taken away or past its end gives the same nothing.
"""

from collections.abc import AsyncIterator, Collection
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import cast
from uuid import UUID

import anyio
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.dependencies import Principal
from app.db.context import RequestDb, organization_transaction
from app.schemas.documents import MediaType
from app.services import search
from app.services.document_access import Original
from app.services.search import AttachedTo
from app.services.storage import OriginalStore


@dataclass(frozen=True)
class AttachedTable:
    document_id: UUID
    knowledge_base_id: None = None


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
