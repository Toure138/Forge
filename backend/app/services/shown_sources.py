"""The sources of an answer as they are sent (spec 026, plan P1 and P2; FR-5, FR-6).

Every place that sends sources goes through here: they lose the text of their passage, and get the
name of their base when the person who receives them holds `knowledge_bases:use` AND is a member of
this base, both read now. A Guest has no such permission, even as a Reader of the base.

A name is never kept nor logged. One that cannot be read is absent, and stops nothing: an answer is
already paid for.
"""

import logging
from collections.abc import Collection, Sequence
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.authz import OrgContext, permissions_now
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.schemas.public_data import PublicOrigin
from app.schemas.search import Citation, CitedSource

logger = logging.getLogger("forge.agents")


async def shown(db: RequestDb, citations: Sequence[Citation]) -> list[CitedSource]:
    """`citations` for the person of the transaction `db`, which goes on whatever happens here."""
    names: dict[UUID, str] = {}
    origins: dict[UUID, PublicOrigin] = {}
    if citations:
        try:
            async with db.connection.begin_nested():
                names = await _names(
                    db,
                    {
                        citation.knowledge_base_id
                        for citation in citations
                        if citation.knowledge_base_id is not None
                    },
                )
                origins = await _origins(db, {c.document_id for c in citations if c.attachment})
        except Exception as error:
            _log(db.organization_id, db.user_id, error)
    return _with_names(citations, names, origins)


async def shown_apart(
    engine: AsyncEngine, ctx: OrgContext, citations: Sequence[Citation]
) -> list[CitedSource]:
    """The same in a short transaction of its own, for a caller that has none."""
    if not citations:
        return []
    try:
        async with organization_transaction(engine, ctx.principal, ctx.organization_id) as db:
            return await shown(db, citations)
    except Exception as error:
        _log(ctx.organization_id, ctx.principal.user_id, error)
        return _with_names(citations, {}, {})


async def base_name(db: RequestDb, knowledge_base_id: UUID) -> str | None:
    """The name of the base of a passage that the person of `db` opens."""
    return (await _names(db, {knowledge_base_id})).get(knowledge_base_id)


async def _names(db: RequestDb, knowledge_base_ids: Collection[UUID]) -> dict[UUID, str]:
    """The names, by base, that the person of `db` may know now."""
    if db.organization_id is None or db.user_id is None:
        raise RuntimeError("the sources need the active organization and the current user")
    if "knowledge_bases:use" not in await permissions_now(db, db.organization_id, db.user_id):
        return {}
    kb, m = tables.knowledge_bases, tables.knowledge_base_members
    membership = and_(
        m.c.organization_id == kb.c.organization_id,
        m.c.knowledge_base_id == kb.c.id,
        m.c.user_id == db.user_id,
    )
    statement = (
        select(kb.c.id, kb.c.name)
        .select_from(kb.join(m, membership))
        .where(kb.c.organization_id == db.organization_id)
        .where(kb.c.id.in_(knowledge_base_ids))
    )
    return {row.id: row.name for row in await db.connection.execute(statement)}


async def origin_of(db: RequestDb, document_id: UUID) -> PublicOrigin | None:
    """Where the public file of a passage that its person opens comes from (spec 051, FR-8)."""
    return (await _origins(db, {document_id})).get(document_id)


async def _origins(db: RequestDb, document_ids: Collection[UUID]) -> dict[UUID, PublicOrigin]:
    """Only among the files of the person of `db`: nobody else sees them."""
    if not document_ids:
        return {}
    d = tables.documents
    statement = select(d.c.id, d.c.origin).where(
        d.c.organization_id == db.organization_id,
        d.c.uploaded_by == db.user_id,
        d.c.conversation_id.is_not(None),
        d.c.id.in_(document_ids),
        d.c.origin.is_not(None),
    )
    rows = await db.connection.execute(statement)
    return {row.id: PublicOrigin.model_validate(row.origin) for row in rows}


def _with_names(
    citations: Sequence[Citation], names: dict[UUID, str], origins: dict[UUID, PublicOrigin]
) -> list[CitedSource]:
    return [
        CitedSource(
            n=citation.n,
            chunk_id=citation.chunk_id,
            document_id=citation.document_id,
            document_name=citation.document_name,
            knowledge_base_id=citation.knowledge_base_id,
            attachment=citation.attachment,
            knowledge_base_name=(
                names.get(citation.knowledge_base_id)
                if citation.knowledge_base_id is not None
                else None
            ),
            address=citation.address,
            drive_path=citation.drive_path,
            origin=origins.get(citation.document_id),
        )
        for citation in citations
    ]


def _log(organization_id: UUID | None, user_id: UUID | None, error: Exception) -> None:
    """The kind of the error only."""
    logger.warning(
        "base_names_not_read organization_id=%s user_id=%s exception=%s",
        organization_id,
        user_id,
        type(error).__name__,
    )
