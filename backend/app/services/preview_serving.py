"""One image, given to who may see it now (spec 028, plan P8; ADR-0023, point 6)."""

from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import and_, select
from starlette.responses import Response

from app.core.authz import OrgContext, permission_denied
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb
from app.services import conversations, knowledge_bases

# An image, that no page of another origin can hold, that no browser guesses nor keeps. Its name is
# the same for every document.
PREVIEW_HEADERS: Final = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; sandbox",
    "Cache-Control": "no-store, private",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "Content-Disposition": 'inline; filename="apercu.jpg"',
}


def preview_not_found() -> ApiError:
    """Unknown, of another organization, of a base or of a conversation of others, or gone with its
    document: one answer (FR-19)."""
    return ApiError(404, "preview_not_found", "Preview not found.")


async def serve(
    db: RequestDb, ctx: OrgContext, preview_id: UUID, *, now: datetime, retention_days: int
) -> Response:
    """The rights are read at each request, never deduced from the address: those of the download of
    the original (FR-18). Whoever may use no base is refused before the document is looked at, so
    that the refusal says nothing of it."""
    p, d, c = tables.document_previews, tables.documents, tables.conversations
    row = (
        await db.connection.execute(
            select(p.c.id, d.c.knowledge_base_id, d.c.conversation_id)
            .select_from(
                p.join(
                    d,
                    and_(d.c.organization_id == p.c.organization_id, d.c.id == p.c.document_id),
                )
            )
            .where(p.c.organization_id == ctx.organization_id)
            .where(p.c.id == preview_id)
            .where(d.c.status == "indexed")
            .where(d.c.drive_item_id.is_(None))
        )
    ).one_or_none()
    if row is not None and row.conversation_id is not None:
        seen = select(c.c.id).where(
            c.c.id == row.conversation_id, conversations.readable(ctx, now, retention_days)
        )
        if (
            "conversations:manage_own" not in ctx.permissions
            or (await db.connection.execute(seen)).one_or_none() is None
        ):
            raise preview_not_found()
    else:
        if "knowledge_bases:use" not in ctx.permissions:
            await db.record_denial(
                permission_denied(),
                action="permission.denied",
                now=now,
                target_type="organization",
                target_id=str(ctx.organization_id),
                details={"permission": "knowledge_bases:use"},
            )
        if row is None:
            raise preview_not_found()
        try:
            await knowledge_bases.authorize(
                db, ctx, row.knowledge_base_id, "kb:read", administer=False, now=now
            )
        except ApiError as refused:
            if refused.status_code == 404:
                raise preview_not_found() from None
            raise
    content = await db.connection.scalar(
        select(p.c.content)
        .where(p.c.organization_id == ctx.organization_id)
        .where(p.c.id == preview_id)
    )
    if content is None:
        raise preview_not_found()
    return Response(bytes(content), media_type="image/jpeg", headers=PREVIEW_HEADERS)
