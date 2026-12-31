"""Read every source of historical answers under the current person's rights (spec 014)."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import Uuid, and_, cast, column, null, or_, select, values

from app.core.authz import KnowledgeBaseRole, OrgContext, kb_permissions_for
from app.db import tables
from app.db.context import RequestDb
from app.schemas.origins import ORIGIN
from app.schemas.search import Citation, PassageAddress
from app.services.drive_access import CheckBounds, CheckBudget, FileAccess, LiveChecks, Reader


@dataclass(frozen=True)
class SourceKey:
    knowledge_base_id: UUID | None
    document_id: UUID
    chunk_id: UUID | None = None
    # Of a file attached to a conversation (spec 017): the conversation of the answer that cites it,
    # the only one where it may be read. A key has a base or a conversation.
    conversation_id: UUID | None = None


@dataclass(frozen=True)
class CitationRef:
    n: int
    source: SourceKey


@dataclass(frozen=True)
class AnswerReferences:
    citations: tuple[CitationRef, ...] = ()
    # The Analyst must check all documents it read, whether cited or not.
    documents: tuple[SourceKey, ...] = ()

    @property
    def required(self) -> tuple[SourceKey, ...]:
        return tuple(ref.source for ref in self.citations) + self.documents


@dataclass(frozen=True)
class CurrentSource:
    name: str
    base_name: str | None
    text: str | None
    address: PassageAddress | None
    file_id: str | None
    drive_path: list[str] | None
    acl_emails: tuple[str, ...]
    acl_uncertain: bool
    origin: dict[str, Any] | None = None  # of a file that Forge took itself (specs 051 to 053)


async def _attached_sources(
    db: RequestDb, ctx: OrgContext, keys: Sequence[SourceKey]
) -> dict[SourceKey, CurrentSource]:
    """Of `keys`, the passages of files attached to a conversation (spec 017): still there, of an
    `indexed` file of the very conversation of the answer, attached by the person who reads."""
    wanted = {key.chunk_id: key for key in keys if key.chunk_id is not None}
    if not wanted:
        return {}
    d, c = tables.documents, tables.chunks
    statement = (
        select(
            c.c.id,
            c.c.text,
            c.c.location_kind,
            c.c.page_start,
            c.c.page_end,
            c.c.heading_path,
            d.c.id.label("document_id"),
            d.c.conversation_id,
            d.c.name,
            d.c.origin,
        )
        .select_from(
            c.join(d, and_(d.c.organization_id == c.c.organization_id, d.c.id == c.c.document_id))
        )
        .where(
            c.c.id.in_(list(wanted)),
            d.c.organization_id == ctx.organization_id,
            d.c.uploaded_by == ctx.principal.user_id,
            d.c.conversation_id.in_({key.conversation_id for key in keys}),
            d.c.status == "indexed",
        )
    )
    result: dict[SourceKey, CurrentSource] = {}
    for row in await db.connection.execute(statement):
        key = SourceKey(None, row.document_id, row.id, row.conversation_id)
        if key != wanted[row.id]:
            continue
        result[key] = CurrentSource(
            name=row.name,
            base_name=None,
            text=row.text,
            address=PassageAddress(
                location_kind=row.location_kind,
                page_start=row.page_start,
                page_end=row.page_end,
                heading_path=list(row.heading_path),
            ),
            # Taken from a Drive (spec 053): asked to Google like a document of a mounted folder.
            file_id=row.origin["file_id"]
            if row.origin is not None and row.origin["source"] == "google_drive"
            else None,
            drive_path=None,
            acl_emails=(),
            acl_uncertain=True,
            origin=row.origin,
        )
    return result


async def _current_sources(
    db: RequestDb, ctx: OrgContext, keys: Sequence[SourceKey]
) -> dict[SourceKey, CurrentSource]:
    if not keys:
        return {}
    requested = values(
        column("base_id", Uuid),
        column("document_id", Uuid),
        column("chunk_id", Uuid),
        name="requested",
    ).data(
        [
            (
                key.knowledge_base_id,
                key.document_id,
                key.chunk_id if key.chunk_id is not None else cast(null(), Uuid),
            )
            for key in keys
        ]
    )
    d, b, m, c, i = (
        tables.documents,
        tables.knowledge_bases,
        tables.knowledge_base_members,
        tables.chunks,
        tables.drive_items,
    )
    members = [role.value for role in KnowledgeBaseRole if "kb:read" in kb_permissions_for(role)]
    statement = (
        select(
            requested.c.base_id,
            requested.c.document_id,
            requested.c.chunk_id,
            d.c.name,
            b.c.name.label("base_name"),
            c.c.text,
            c.c.location_kind,
            c.c.page_start,
            c.c.page_end,
            c.c.heading_path,
            i.c.file_id,
            i.c.path,
            i.c.acl_emails,
            i.c.acl_uncertain,
        )
        .select_from(
            requested.join(
                d,
                and_(
                    d.c.id == requested.c.document_id, d.c.knowledge_base_id == requested.c.base_id
                ),
            )
            .join(
                b, and_(b.c.id == d.c.knowledge_base_id, b.c.organization_id == d.c.organization_id)
            )
            .join(
                m,
                and_(
                    m.c.knowledge_base_id == b.c.id,
                    m.c.organization_id == b.c.organization_id,
                    m.c.user_id == ctx.principal.user_id,
                ),
            )
            .outerjoin(
                c,
                and_(
                    c.c.id == requested.c.chunk_id,
                    c.c.document_id == d.c.id,
                    c.c.knowledge_base_id == b.c.id,
                    c.c.organization_id == d.c.organization_id,
                ),
            )
            .outerjoin(
                i, and_(i.c.id == d.c.drive_item_id, i.c.organization_id == d.c.organization_id)
            )
        )
        .where(
            d.c.organization_id == ctx.organization_id,
            d.c.status == "indexed",
            m.c.role.in_(members),
            or_(requested.c.chunk_id.is_(None), c.c.id.is_not(None)),
            or_(d.c.drive_item_id.is_(None), i.c.id.is_not(None)),
        )
    )
    result: dict[SourceKey, CurrentSource] = {}
    for row in await db.connection.execute(statement):
        key = SourceKey(row.base_id, row.document_id, row.chunk_id)
        result[key] = CurrentSource(
            name=row.name,
            base_name=row.base_name if "knowledge_bases:use" in ctx.permissions else None,
            text=row.text,
            address=None
            if row.chunk_id is None
            else PassageAddress(
                location_kind=row.location_kind,
                page_start=row.page_start,
                page_end=row.page_end,
                heading_path=list(row.heading_path),
            ),
            file_id=row.file_id,
            drive_path=None if row.path is None else list(row.path),
            acl_emails=tuple(row.acl_emails or ()),
            acl_uncertain=bool(row.acl_uncertain),
        )
    return result


async def _readable_drive(
    db: RequestDb,
    ctx: OrgContext,
    sources: Sequence[CurrentSource],
    access: FileAccess | None,
    budget: CheckBudget | None = None,
    bounds: CheckBounds | None = None,
) -> set[str]:
    if not sources or access is None or "drive:connect" not in ctx.permissions:
        return set()
    await db.release()
    try:
        # Includes acquiring the person's reader; uncertainty and late replies reveal nothing.
        async with asyncio.timeout(
            3
            if budget is None
            else (bounds.seconds if bounds else access.settings.drive_check_budget_seconds)
        ):
            reader = await access.reader(ctx.principal, ctx.organization_id, permitted=True)
            if not isinstance(reader, Reader):
                return set()
            files = list(
                dict.fromkeys(
                    source.file_id
                    for source in sources
                    if source.file_id is not None
                    and (source.acl_uncertain or reader.email in source.acl_emails)
                )
            )
            if budget is None:
                files = files[: min(20, access.max_checks)]
                return set(files).intersection(await access.readable(reader, files))
            checks = LiveChecks(
                access.engine,
                reader,
                settings=access.settings,
                clock=access.clock,
                budget=budget,
                bounds=bounds,
            )
            await checks.check(files)
            return checks.allowed
    except Exception:
        return set()


def _citation(ref: CitationRef, row: CurrentSource) -> Citation:
    assert ref.source.chunk_id is not None and row.address is not None and row.text is not None
    return Citation(
        n=ref.n,
        chunk_id=ref.source.chunk_id,
        document_id=ref.source.document_id,
        knowledge_base_id=ref.source.knowledge_base_id,
        attachment=ref.source.knowledge_base_id is None,
        document_name=row.name,
        knowledge_base_name=row.base_name,
        address=row.address,
        text=row.text,
        drive_path=row.drive_path,
        origin=None if row.origin is None else ORIGIN.validate_python(row.origin),
    )


async def check_answers(
    db: RequestDb,
    ctx: OrgContext,
    answers: Sequence[AnswerReferences],
    access: FileAccess | None,
    *,
    budget: CheckBudget | None = None,
    bounds: CheckBounds | None = None,
) -> list[list[Citation] | None]:
    """Per answer, current citations or None when even one required source is unreachable.

    Answers arrive newest first. The caller collects their metadata before this call, as the
    request connection is released if live Drive checks are necessary.
    """
    keys = list(dict.fromkeys(key for answer in answers for key in answer.required))
    if not keys:
        return [[] for _ in answers]
    of_bases = [key for key in keys if key.knowledge_base_id is not None]
    of_files = [key for key in keys if key.knowledge_base_id is None]
    rows = await _current_sources(db, ctx, of_bases) | await _attached_sources(db, ctx, of_files)
    files = [rows[key] for key in keys if key in rows and rows[key].file_id is not None]
    readable = await _readable_drive(db, ctx, files, access, budget, bounds)
    result: list[list[Citation] | None] = []
    for answer in answers:
        if not all(
            key in rows and (rows[key].file_id is None or rows[key].file_id in readable)
            for key in answer.required
        ):
            result.append(None)
        else:
            result.append([_citation(ref, rows[ref.source]) for ref in answer.citations])
    return result
