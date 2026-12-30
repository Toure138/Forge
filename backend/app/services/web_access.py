"""The pages of a run served like documents (spec 037, plan P3).

`WebAccess` answers for the pages that `WebSession` holds, and leaves everything else, unchanged, to
the access of the person. So reading, writing and the check of the citations are the same for both,
and a page can never stand for a document: its base is `WEB_BASE`, that no organization has.
"""

from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Final, get_args
from uuid import UUID, uuid5

from app.schemas.documents import MediaType
from app.services.document_access import DocumentAccess, Listing, Original
from app.services.drive_access import CheckBounds
from app.services.search import DocumentText, ListedDocument, Passage
from app.web.session import WebPage

WEB_BASE: Final = UUID("00000000-0000-5000-8000-000000000037")


def is_web(knowledge_base_id: UUID | None) -> bool:
    return knowledge_base_id == WEB_BASE


def passages_of(page: WebPage) -> list[Passage]:
    return [
        Passage(
            chunk_id=uuid5(page.id, str(n)),
            document_id=page.id,
            document_name=page.title,
            knowledge_base_id=WEB_BASE,
            text=passage.text,
            heading_path=[passage.heading] if passage.heading else [],
            page_start=None,
            page_end=None,
            location_kind="none",
            embedding_model="",
            score=0.0,
        )
        for n, passage in enumerate(page.text.passages)
    ]


def characters_of(page: WebPage) -> int:
    """One more than what was read when the page went on: it is then read « in part »."""
    return page.text.characters + int(page.text.cut)


class WebAccess(DocumentAccess):
    """`pages`: those of the run, which grow as it goes. A page that was read stays readable until
    the end: it is public."""

    def __init__(self, pages: Mapping[UUID, WebPage], documents: DocumentAccess) -> None:
        # Not `super().__init__`: everything goes to `documents`, or to the pages.
        self._pages, self._documents = pages, documents

    def _known(self) -> dict[UUID, Passage]:
        return {p.chunk_id: p for page in self._pages.values() for p in passages_of(page)}

    async def vector_of(self, text: str) -> list[float]:
        return await self._documents.vector_of(text)

    async def search(self, text: str, k: int) -> list[Passage]:
        return await self._documents.search(text, k)

    @asynccontextmanager
    async def original(
        self, document_id: UUID, *, media: Collection[str] = get_args(MediaType)
    ) -> AsyncIterator[Original | None]:
        async with self._documents.original(document_id, media=media) as found:
            yield found

    async def list_documents(
        self,
        document_ids: Collection[UUID] | None = None,
        *,
        added_since: datetime | None = None,
        limit: int | None = None,
    ) -> Listing:
        if document_ids is None:
            return await self._documents.list_documents(added_since=added_since, limit=limit)
        pages = [self._pages[one] for one in document_ids if one in self._pages]
        others = [one for one in document_ids if one not in self._pages]
        found = Listing([], False)
        if others or not pages:
            found = await self._documents.list_documents(
                others, added_since=added_since, limit=limit
            )
        listed = [
            ListedDocument(page.id, WEB_BASE, page.title, characters_of(page)) for page in pages
        ]
        return Listing([*found.documents, *listed], found.incomplete)

    async def read(
        self, document_id: UUID, *, max_characters: int, near: Sequence[float] | None = None
    ) -> DocumentText | None:
        """A page too long for its share is read from its beginning: it has no vector."""
        page = self._pages.get(document_id)
        if page is None:
            return await self._documents.read(document_id, max_characters=max_characters, near=near)
        kept, room = list[Passage](), max_characters
        for passage in passages_of(page):
            room -= len(passage.text)
            if room < 0:
                break
            kept.append(passage)
        return DocumentText(page.id, page.title, characters_of(page), kept) if kept else None

    async def still_citable(
        self, chunk_ids: Sequence[UUID], *, bounds: CheckBounds | None = None
    ) -> set[UUID]:
        known = self._known().keys() & set(chunk_ids)
        others = [one for one in chunk_ids if one not in known]
        if others or not known:
            known |= await self._documents.still_citable(others, bounds=bounds)
        return set(known)

    async def passages(
        self, chunk_ids: Sequence[UUID], *, bounds: CheckBounds | None = None
    ) -> list[Passage]:
        known = self._known()
        others = [one for one in chunk_ids if one not in known]
        found = {}
        if others or not chunk_ids:
            found = {p.chunk_id: p for p in await self._documents.passages(others, bounds=bounds)}
        found |= {one: known[one] for one in chunk_ids if one in known}
        return [found[one] for one in dict.fromkeys(chunk_ids) if one in found]
