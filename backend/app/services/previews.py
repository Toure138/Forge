"""The previews that a person may see now (spec 028, plan P8 to P11; ADR-0023, point 6).

Every reading of `document_previews` starts from `viewable`: a preview shows a document, so it asks
for what the original asks. Whoever cannot download the original gets no preview either: a Guest,
even as a Reader of the base, an Owner of the organization who is not a member of it, or anyone who
lost their access since. A document of Drive has no preview.

What is said of one is its identifier and its size (`PreviewRef`). The image itself is asked for
apart, and its rights are read again then (`preview_serving`).
"""

from collections.abc import Collection
from typing import Final
from uuid import UUID

from sqlalchemy import select, tuple_

from app.core.authz import OrgContext, permissions_now
from app.db import tables
from app.db.context import RequestDb
from app.schemas.documents import MediaType
from app.schemas.previews import ILLUSTRATED, PreviewKind, PreviewRef, SourcePreview
from app.services import knowledge_bases

_d = tables.documents
_p = tables.document_previews
_ONE_IMAGE: Final = frozenset({"png", "jpeg"})


async def viewable(
    db: RequestDb, ctx: OrgContext, document_ids: Collection[UUID]
) -> dict[UUID, MediaType]:
    """Of `document_ids`, those whose previews the person may see now, with their type: ready and
    illustrated, of a base that they read, or attached by themselves (RLS says it again)."""
    if not document_ids:
        return {}
    user_id = ctx.principal.user_id
    rows = (
        await db.connection.execute(
            select(
                _d.c.id,
                _d.c.media_type,
                _d.c.knowledge_base_id,
                _d.c.conversation_id,
                _d.c.uploaded_by,
            )
            .where(_d.c.organization_id == ctx.organization_id)
            .where(_d.c.id.in_(document_ids))
            .where(_d.c.status == "indexed")
            .where(_d.c.drive_item_id.is_(None))
            .where(_d.c.origin["source"].astext.is_distinct_from("google_drive"))  # spec 053
            .where(_d.c.media_type.in_(ILLUSTRATED))
        )
    ).all()
    bases = {row.knowledge_base_id for row in rows if row.conversation_id is None}
    readable: set[UUID] = set()
    if bases and "knowledge_bases:use" in await permissions_now(db, ctx.organization_id, user_id):
        read = await knowledge_bases.readable_now(db, ctx, sorted(bases))
        readable = {base.knowledge_base_id for base in read}
    return {
        row.id: row.media_type
        for row in rows
        if (
            row.knowledge_base_id in readable
            if row.conversation_id is None
            else row.uploaded_by == user_id
        )
    }


async def references(
    db: RequestDb, ctx: OrgContext, kind: PreviewKind, places: Collection[tuple[UUID, int]]
) -> dict[tuple[UUID, int], PreviewRef]:
    """The previews of these pages (document, page) that exist, of documents that `viewable`
    accepted."""
    if not places:
        return {}
    rows = await db.connection.execute(
        select(_p.c.id, _p.c.document_id, _p.c.page, _p.c.width, _p.c.height)
        .where(_p.c.organization_id == ctx.organization_id)
        .where(_p.c.kind == kind)
        .where(tuple_(_p.c.document_id, _p.c.page).in_(places))
    )
    return {
        (row.document_id, row.page): PreviewRef(id=row.id, width=row.width, height=row.height)
        for row in rows
    }


async def of_source(
    db: RequestDb, ctx: OrgContext, document_id: UUID, page_start: int | None
) -> SourcePreview | None:
    """« Voir la page » of a source that the person opens (FR-11, FR-12): the page where its passage
    starts. None: this document has no page to show to this person, and nothing says why."""
    media_type = (await viewable(db, ctx, [document_id])).get(document_id)
    if media_type is None:
        return None
    page = page_start or 1
    image = (await references(db, ctx, "page", [(document_id, page)])).get((document_id, page))
    return SourcePreview(
        status="unavailable" if image is None else "available",
        page=page,
        label="image" if media_type in _ONE_IMAGE else "page",
        image=image,
    )
