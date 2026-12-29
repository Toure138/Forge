"""The images that an answer cites, shown under it (spec 028, plan P10; FR-13, FR-14).

A gallery is made from the sources alone, with the rights of the person who receives the answer,
read now. It is neither kept nor logged, and carries no address, name nor text: an image is told by
the number of the first source that cites it. A failure costs only the gallery.
"""

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.core.authz import OrgContext
from app.db.context import RequestDb
from app.schemas.answer_blocks import MAX_GALLERY_ITEMS, GalleryBlock, GalleryItem
from app.schemas.previews import IMAGES, PreviewRef
from app.schemas.search import Citation
from app.services import previews

logger = logging.getLogger("forge.agents")


@dataclass(frozen=True)
class CitedPage:
    n: int
    document_id: UUID
    page: int


def cited_pages(citations: Iterable[Citation]) -> list[CitedPage]:
    return [CitedPage(c.n, c.document_id, c.address.page_start or 1) for c in citations]


def stored_pages(references: Iterable[Mapping[str, Any]]) -> list[CitedPage]:
    """The same from what the memory keeps of the citations (`conversations.citation_reference`)."""
    return [
        CitedPage(ref["n"], UUID(ref["document_id"]), ref["address"].get("page_start") or 1)
        for ref in references
        if "page" not in ref  # of a browser, not kept (spec 042)
    ]


async def of_answer(
    db: RequestDb, ctx: OrgContext, citations: Sequence[Citation], outcome: str
) -> list[GalleryBlock]:
    """The gallery of a verified answer, if it has one: to add after its charts."""
    if outcome != "answered":
        return []
    return (await of_answers(db, ctx, [cited_pages(citations)]))[0]


async def of_answers(
    db: RequestDb, ctx: OrgContext, answers: Sequence[Sequence[CitedPage]]
) -> list[list[GalleryBlock]]:
    """One list per answer, of one gallery at most. The transaction of `db` goes on whatever
    happens here."""
    if not any(answers):
        return [[] for _ in answers]
    try:
        async with db.connection.begin_nested():
            documents = {cited.document_id for answer in answers for cited in answer}
            types = await previews.viewable(db, ctx, documents)
            shown = {
                (cited.document_id, cited.page)
                for answer in answers
                for cited in answer
                if types.get(cited.document_id) in IMAGES
            }
            thumbnails = await previews.references(db, ctx, "thumbnail", shown)
        return [_gallery(answer, thumbnails) for answer in answers]
    except Exception as error:
        logger.warning(
            "gallery failed organization_id=%s user_id=%s error=%s",
            ctx.organization_id,
            ctx.principal.user_id,
            type(error).__name__,
        )
        return [[] for _ in answers]


def _gallery(
    answer: Sequence[CitedPage], thumbnails: Mapping[tuple[UUID, int], PreviewRef]
) -> list[GalleryBlock]:
    items: dict[tuple[UUID, int], GalleryItem] = {}
    for cited in sorted(answer, key=lambda cited: cited.n):
        place = (cited.document_id, cited.page)
        if place in thumbnails and place not in items:
            items[place] = GalleryItem(n=cited.n, image=thumbnails[place])
    if not items:
        return []
    first = [*items.values()][:MAX_GALLERY_ITEMS]
    return [GalleryBlock(items=first, more=len(items) - len(first))]
