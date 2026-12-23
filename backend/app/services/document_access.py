"""What one person may give to an analysis, now (spec 012; plan « Droits et Drive »; FR-7, FR-15,
FR-17, FR-19).

`DocumentAccess` is bound to one person, one organization and the bases of a conversation. It only
lists the documents, searches passages, reads one document and tells which passages may still be
cited: no other capability reaches the parts of the Analyst (`app/agents/blocks/`). Each of them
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
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.dependencies import Principal
from app.core.authz import permissions_now
from app.core.clock import Clock
from app.core.config import Settings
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

_FilesToCheck = Callable[[RequestDb, DriveReader], Awaitable[list[str]]]


@dataclass(frozen=True)
class Listing:
    """The documents given to the choice of the plan; `incomplete`: this person may read others."""

    documents: list[ListedDocument]
    incomplete: bool


class DocumentAccess:
    """One instance per preparation or analysis: its lists and searches share the bounds of one
    preparation."""

    def __init__(
        self,
        engine: AsyncEngine,
        principal: Principal,
        organization_id: UUID,
        kb_ids: Sequence[UUID],
        *,
        drive: DriveConnections | None,
        embedder: Embedder,
        settings: Settings,
        clock: Clock,
    ) -> None:
        self._engine = engine
        self._principal = principal
        self._organization_id = organization_id
        self._kb_ids = tuple(kb_ids)
        self._drive = drive
        self._embedder = embedder
        self._settings = settings
        self._clock = clock
        self._preparation = CheckBudget()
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

    async def list_documents(self, document_ids: Collection[UUID] | None = None) -> Listing:
        """The first documents by name, `MAX_LISTED_DOCUMENTS` at most; only those of
        `document_ids` when given."""
        user_id, limit = self._principal.user_id, MAX_LISTED_DOCUMENTS + 1  # are there others?

        async def files(db: RequestDb, reader: DriveReader) -> list[str]:
            return await search.files_to_list(
                db, user_id, self._kb_ids, limit, document_ids=document_ids, drive=reader
            )

        reader, allowed = await self._allowed(await self._prepare(), PREPARATION, files)
        async with self._transaction() as db:
            found = await search.list_documents(
                db,
                user_id,
                self._kb_ids,
                limit,
                document_ids=document_ids,
                drive=reader,
                allowed_files=allowed,
            )
        return Listing(found[:MAX_LISTED_DOCUMENTS], len(found) > MAX_LISTED_DOCUMENTS)

    async def search(self, text: str, k: int) -> list[Passage]:
        """The `k` most relevant passages for `text`, as for a question to `rag`."""
        vector = await self.vector_of(text)
        retrieval = await drive_access.passages_in(
            self._engine,
            self._principal,
            self._organization_id,
            self._kb_ids,
            vector,
            self._embedder.model_id,
            k,
            question=text,
            scope=await self._prepare(),
            settings=self._settings,
            clock=self._clock,
            bounds=PREPARATION,
        )
        return retrieval.passages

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
                    self._kb_ids,
                    document_id,
                    max_characters=max_characters,
                    near=None if near is None else (near, self._embedder.model_id),
                    drive=reader,
                    allowed_files=allowed,
                )

        async def files(db: RequestDb, reader: DriveReader) -> list[str]:
            return await search.files_of(
                db, self._principal.user_id, document_id=document_id, drive=reader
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
        bounds = bounds or WRITING
        user_id = self._principal.user_id

        async def files(db: RequestDb, reader: DriveReader) -> list[str]:
            return await search.files_of(db, user_id, chunk_ids=chunk_ids, drive=reader)

        async with self._transaction() as db:
            uploaded = await search.still_citable(db, user_id, chunk_ids)
        if uploaded.issuperset(chunk_ids):
            return uploaded
        reader, allowed = await self._allowed(
            await self._scope(bounds, CheckBudget()), bounds, files
        )
        async with self._transaction() as db:  # all of them again: Google took its time
            return await search.still_citable(
                db, user_id, chunk_ids, drive=reader, allowed_files=allowed
            )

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
        began = time.monotonic()
        try:
            async with asyncio.timeout(bounds.seconds):
                scope = await drive_access.drive_scope(
                    self._engine,
                    self._principal,
                    self._organization_id,
                    self._kb_ids,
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
        return reader.drive, frozenset(checks.allowed)
