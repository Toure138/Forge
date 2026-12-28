"""What one person may give to an analysis (spec 012; plan « Droits et Drive »; FR-7, FR-15, FR-17,
FR-19) or to a run of a workflow (spec 018; FR-26, FR-28, FR-29, FR-32), now.

`DocumentAccess` is bound to one person, one organization and some bases: those of a conversation,
fixed, or those of a workflow (`plugged_bases`), read again each time, so that a base unplugged
takes effect at the next reading. It only lists the documents, searches passages, reads one document
or passages known by their identifiers, and tells which ones may still be cited: no other capability
reaches the parts of an agent (`app/agents/blocks/`). Each of them
reads the memberships again in the SQL (`services/search.py`), so a right lost meanwhile takes
effect at the next one, whatever the caller believes. A document out of reach, not indexed or
never written gives the same nothing, without a reason.

Drive (P4; spec 006): each of them also reads again whether the person may use Drive in this
organization, their own connection, then asks Google about the files with their own token
(`drive_access.LiveChecks`, a new one each time: only its cache of five minutes is shared). The
files are checked BEFORE anything is listed or counted, and the final query only sees those
confirmed: a refusal, a doubt, a bound reached exclude in silence, and never take the place of
another document. The bounds are never announced. An uploaded document never waits for Google.

No connection is held while Google or the embedding service answers.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Collection, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Final, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.dependencies import Principal
from app.core.authz import permissions_now
from app.core.clock import Clock
from app.core.config import Settings
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.ingestion.embedder import Embedder
from app.services import drive_access, search
from app.services.drive_access import CheckBounds, CheckBudget, DriveScope
from app.services.drive_connections import DriveConnections
from app.services.search import DocumentText, DriveReader, ListedDocument, Passage

MAX_LISTED_DOCUMENTS: Final = 200

# The bounds of the live checks (plan « Droits et Drive »).
PREPARATION: Final = CheckBounds(files=200, seconds=20)  # the list and the searches together
READING: Final = CheckBounds(files=1, seconds=5)  # before each reading
WRITING: Final = CheckBounds(files=20, seconds=10)  # before the writing, then after it

# The bases to read, asked again in the transaction of each reading.
BasesNow = Callable[[RequestDb], Awaitable[Sequence[UUID]]]

_FilesToCheck = Callable[[RequestDb, DriveReader], Awaitable[list[str]]]


class _ReadPassages[Found: Collection[UUID]](Protocol):
    """Of the passages asked for, those found by one query on the bases `kb_ids`."""

    async def __call__(
        self,
        db: RequestDb,
        kb_ids: Sequence[UUID],
        drive: DriveReader | None = None,
        allowed_files: Collection[str] = (),
    ) -> Found: ...


def plugged_bases(workflow_id: UUID, launched: Collection[UUID]) -> BasesNow:
    """The bases of a run, for the person who launched it: of those of its launch, the ones still
    plugged into the workflow now (FR-32); none once it is deleted. The workflow may be of someone
    else (spec 020): its bases are filtered on the organization, and that this person may still read
    them is a filter of each reading."""

    async def now(db: RequestDb) -> list[UUID]:
        p = tables.workflow_knowledge_bases
        statement = (
            select(p.c.knowledge_base_id)
            .where(p.c.organization_id == db.organization_id)
            .where(p.c.workflow_id == workflow_id)
            .where(p.c.knowledge_base_id.in_(list(launched)))
            .order_by(p.c.knowledge_base_id)
        )
        return list((await db.connection.execute(statement)).scalars())

    return now


@dataclass(frozen=True)
class Listing:
    """The documents given to the choice of the plan; `incomplete`: this person may read others."""

    documents: list[ListedDocument]
    incomplete: bool


@dataclass(frozen=True)
class PlannedReading:
    """A document to read, by identifier, with its share and its length in characters."""

    document_id: UUID
    knowledge_base_id: UUID
    planned_characters: int
    total_characters: int


class DocumentAccess:
    """One instance per preparation, analysis or segment of a workflow: its lists and searches
    share the bounds of one preparation. `kb_ids`: a fixed list, or `plugged_bases`."""

    def __init__(
        self,
        engine: AsyncEngine,
        principal: Principal,
        organization_id: UUID,
        kb_ids: Sequence[UUID] | BasesNow,
        *,
        drive: DriveConnections | None,
        embedder: Embedder,
        settings: Settings,
        clock: Clock,
        preparation_budget: CheckBudget | None = None,
    ) -> None:
        self._engine = engine
        self._principal = principal
        self._organization_id = organization_id
        self._kb_ids = kb_ids if callable(kb_ids) else tuple(kb_ids)
        self._drive = drive
        self._embedder = embedder
        self._settings = settings
        self._clock = clock
        self._preparation = preparation_budget if preparation_budget is not None else CheckBudget()
        self._unreachable = False  # Google gave no token while preparing: not asked again

    async def vector_of(self, text: str) -> list[float]:
        """The vector of a text to search or to compare; 503 `embedding_model_unavailable`."""
        return await search.embed_question(
            self._embedder,
            text,
            timeout_seconds=self._settings.embedding_query_timeout_seconds,
            organization_id=self._organization_id,
            user_id=self._principal.user_id,
        )

    async def list_documents(
        self,
        document_ids: Collection[UUID] | None = None,
        *,
        added_since: datetime | None = None,
        limit: int | None = None,
    ) -> Listing:
        """The first documents by name, `limit` at most (by default, and never more than,
        `MAX_LISTED_DOCUMENTS`); only those of `document_ids` when given. With `added_since`: only
        those added to their base since then, the last added first."""
        user_id = self._principal.user_id
        most = MAX_LISTED_DOCUMENTS if limit is None else min(limit, MAX_LISTED_DOCUMENTS)

        async def files(db: RequestDb, reader: DriveReader) -> list[str]:
            return await search.files_to_list(
                db,
                user_id,
                await self._bases(db),
                most + 1,  # are there others?
                document_ids=document_ids,
                added_since=added_since,
                drive=reader,
            )

        reader, allowed = await self._allowed(await self._prepare(), PREPARATION, files)
        async with self._transaction() as db:
            found = await search.list_documents(
                db,
                user_id,
                await self._bases(db),
                most + 1,
                document_ids=document_ids,
                added_since=added_since,
                drive=reader,
                allowed_files=allowed,
            )
        return Listing(found[:most], len(found) > most)

    async def search(self, text: str, k: int) -> list[Passage]:
        """The `k` most relevant passages for `text`, as for a question to `rag`: from either
        ranking, so more than `search.CHANNEL_DEPTH` may be asked."""
        vector = await self.vector_of(text)
        scope = await self._prepare()
        retrieval = await drive_access.passages_in(
            self._engine,
            self._principal,
            self._organization_id,
            await self._bases_now(),
            vector,
            self._embedder.model_id,
            k,
            question=text,
            scope=scope,
            settings=self._settings,
            clock=self._clock,
            bounds=PREPARATION,
            told=False,
        )
        if not callable(self._kb_ids):
            return retrieval.passages
        plugged = await self._bases_now()  # again: Google took its time
        return [p for p in retrieval.passages if p.knowledge_base_id in plugged]

    async def read(
        self, document_id: UUID, *, max_characters: int, near: Sequence[float] | None = None
    ) -> DocumentText | None:
        """The passages of a document, `max_characters` at most, in the order of the text: its
        beginning or, with `near` (`vector_of`), what is nearest to it. None: nothing to read."""

        async def readable(
            reader: DriveReader | None = None, allowed: Collection[str] = ()
        ) -> DocumentText | None:
            async with self._transaction() as db:
                return await search.read_document(
                    db,
                    self._principal.user_id,
                    await self._bases(db),
                    document_id,
                    max_characters=max_characters,
                    near=None if near is None else (near, self._embedder.model_id),
                    drive=reader,
                    allowed_files=allowed,
                )

        async def files(db: RequestDb, reader: DriveReader) -> list[str]:
            return await search.files_of(
                db,
                self._principal.user_id,
                document_id=document_id,
                kb_ids=await self._bases(db),
                drive=reader,
            )

        uploaded = await readable()
        if uploaded is not None:
            return uploaded
        reader, allowed = await self._allowed(
            await self._scope(READING, CheckBudget()), READING, files
        )
        return await readable(reader, allowed) if allowed else None

    async def still_citable(
        self, chunk_ids: Sequence[UUID], *, bounds: CheckBounds | None = None
    ) -> set[UUID]:
        """Of `chunk_ids`, the passages this person may still read. `bounds` of the live checks:
        those of the writing, unless told otherwise (`READING`, before a part of a document)."""

        async def citable(
            db: RequestDb,
            kb_ids: Sequence[UUID],
            drive: DriveReader | None = None,
            allowed_files: Collection[str] = (),
        ) -> set[UUID]:
            return await search.still_citable(
                db,
                self._principal.user_id,
                chunk_ids,
                kb_ids=kb_ids,
                drive=drive,
                allowed_files=allowed_files,
            )

        return await self._checked(chunk_ids, bounds or WRITING, citable)

    async def passages(
        self, chunk_ids: Sequence[UUID], *, bounds: CheckBounds | None = None
    ) -> list[Passage]:
        """Of `chunk_ids`, the passages this person may still read, with their texts, in the order
        given: to write again from known sources, or to show one (FR-28). One that is missing is
        out of reach now, for whatever reason, or Google did not say. `bounds` as above."""

        async def readable(
            db: RequestDb,
            kb_ids: Sequence[UUID],
            drive: DriveReader | None = None,
            allowed_files: Collection[str] = (),
        ) -> dict[UUID, Passage]:
            return await search.passages_by_id(
                db,
                self._principal.user_id,
                kb_ids,
                chunk_ids,
                drive=drive,
                allowed_files=allowed_files,
            )

        return list((await self._checked(chunk_ids, bounds or WRITING, readable)).values())

    async def _checked[Found: Collection[UUID]](
        self, chunk_ids: Sequence[UUID], bounds: CheckBounds, read: _ReadPassages[Found]
    ) -> Found:
        """What `read` finds of `chunk_ids`. Google is asked only when some of them are not in an
        uploaded document that this person may read."""

        async def files(db: RequestDb, reader: DriveReader) -> list[str]:
            return await search.files_of(
                db,
                self._principal.user_id,
                chunk_ids=chunk_ids,
                kb_ids=await self._bases(db),
                drive=reader,
            )

        async with self._transaction() as db:
            uploaded = await read(db, await self._bases(db))
        if all(chunk_id in uploaded for chunk_id in chunk_ids):
            return uploaded
        reader, allowed = await self._allowed(
            await self._scope(bounds, CheckBudget()), bounds, files
        )
        async with self._transaction() as db:  # all of them again: Google took its time
            return await read(db, await self._bases(db), reader, allowed)

    async def _bases(self, db: RequestDb) -> Sequence[UUID]:
        """The bases to read now, in the transaction of the reading."""
        return await self._kb_ids(db) if callable(self._kb_ids) else self._kb_ids

    async def _bases_now(self) -> Sequence[UUID]:
        if not callable(self._kb_ids):
            return self._kb_ids
        async with self._transaction() as db:
            return await self._bases(db)

    def _transaction(self) -> AbstractAsyncContextManager[RequestDb]:
        return organization_transaction(self._engine, self._principal, self._organization_id)

    async def _prepare(self) -> DriveScope:
        """The Drive side of a list or a search, on the budget of the whole preparation."""
        if self._unreachable:
            return DriveScope(has_mount=True, state="unreachable")
        scope = await self._scope(PREPARATION, self._preparation)
        self._unreachable = scope.state == "unreachable"
        return scope

    async def _scope(self, bounds: CheckBounds, budget: CheckBudget) -> DriveScope:
        """Whether the person may read Drive documents now, everything read again. The access
        token is part of the time of the checks: Google may be asked for it."""
        async with self._transaction() as db:
            permissions = await permissions_now(db, self._organization_id, self._principal.user_id)
            kb_ids = await self._bases(db)
        began = time.monotonic()
        try:
            async with asyncio.timeout(bounds.seconds):
                scope = await drive_access.drive_scope(
                    self._engine,
                    self._principal,
                    self._organization_id,
                    kb_ids,
                    drive=self._drive,
                    permitted="drive:connect" in permissions,
                )
        except TimeoutError:
            scope = DriveScope(has_mount=True, state="unreachable")
        budget.real_seconds += time.monotonic() - began
        return replace(scope, budget=budget)

    async def _allowed(
        self, scope: DriveScope, bounds: CheckBounds, files: _FilesToCheck
    ) -> tuple[DriveReader | None, frozenset[str]]:
        """Of the Drive files that `files` finds, those the person may open now."""
        reader = scope.reader
        if reader is None:
            return None, frozenset()
        async with self._transaction() as db:
            wanted = await files(db, reader.drive)
        checks = drive_access.LiveChecks(
            self._engine,
            reader,
            settings=self._settings,
            clock=self._clock,
            budget=scope.budget,
            bounds=bounds,
        )
        await checks.check(wanted)
        if scope.reader is None:  # the access turned out to be withdrawn at Google
            return None, frozenset()
        return reader.drive, frozenset(checks.allowed)
