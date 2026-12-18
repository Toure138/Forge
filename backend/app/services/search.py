"""Semantic search in the knowledge bases (spec 004, T039; plan P9, P10, « Requête de recherche »;
FR-37 to FR-39).

`search` is ONE parameterized query, nothing concatenated. It returns only passages:

- of the active organization (explicit filter, RLS underneath: constitution X);
- of the bases asked for AND of the bases the user is a member of, read in the same query (P10,
  constitution XI): even if a route forgot its checks, nothing of a base the user cannot read
  would come out, and the scope is recomputed at every search (FR-37);
- of `indexed` documents only (FR-38);
- made by the embedding model of the question (`model_id`, FR-32, AC-38);

nearest first by cosine distance, `k` at most, with the cosine similarity as score (R15).
`hnsw.iterative_scan = strict_order` (pgvector 0.8) is set first, transaction-local: with a
selective filter, HNSW would otherwise return fewer than `k` rows (Note après T002).

Spec 006 (plan P11, FR-35, FR-37): a passage of a Drive document only comes out for a `DriveReader`,
a person whose Drive connection can be used, named by the rights copied from Drive, or when these
rights cannot tell that they leave the person out (group, domain, link, incomplete list). This is a
condition of the same query: without a reader, the default, no Drive passage comes out at all. It
can only leave out: whoever calls `search` with a reader must then check each file live
(`services/drive_access.py`), and asks for the next passages with `excluded_files`.

`still_citable` keeps, of the passages given, those still citable now: existing, of an `indexed`
document, in a base the user is a member of (plan P11, step `verify`; AC-42). Of the Drive
passages, those of `allowed_files`, the files allowed for this very message, that still pass the
filter above; none by default.

T040: `embed_question` turns a question into a vector through the application's embedder (the
client of the embedding service, P20), in a worker thread, within
`EMBEDDING_QUERY_TIMEOUT_SECONDS`; a service down, refused or too slow gives 503
`embedding_model_unavailable` (R8). `record_search` writes the usage log of a direct search
(`knowledge_base.search`, FR-67): the bases, the number of passages and the documents, never the
question, a text nor a name.
"""

import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final
from uuid import UUID

import anyio
from sqlalchemy import ColumnElement, and_, any_, func, literal, not_, or_, select, text

from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb
from app.ingestion.embedder import Embedder, EmbeddingUnavailable
from app.schemas.audit import AuditDetailValue
from app.services import audit

logger = logging.getLogger("forge.search")

_ITERATIVE_SCAN = text("SELECT set_config('hnsw.iterative_scan', 'strict_order', true)")

# What this search is, for the identity card of the evaluation reports (spec 007, FR-6, AC-25): a
# declaration only, read when a campaign runs; it changes nothing to the search.
SEARCH_SETTINGS: Final[Mapping[str, str | int]] = {"channels": "sense", "sense": "cosine"}


@dataclass(frozen=True)
class Passage:
    """A passage found by `search`, with its document, base, address, model and score."""

    chunk_id: UUID
    document_id: UUID
    document_name: str  # untrusted (FR-19)
    knowledge_base_id: UUID
    text: str
    heading_path: list[str]
    page_start: int | None
    page_end: int | None
    location_kind: str
    embedding_model: str
    score: float  # cosine similarity: 1 - cosine distance
    # Of a Drive document (spec 006): its file, to check it live, never shown, and its path in the
    # mounted folder, the folder's name included (FR-52), untrusted.
    drive_file_id: str | None = None
    drive_path: list[str] | None = None


@dataclass(frozen=True)
class DriveReader:
    """The person who reads, as Google knows them: the normalized address of their own Drive
    connection, which can be used now."""

    email: str = field(repr=False)


def _organization(db: RequestDb) -> UUID:
    if db.organization_id is None:
        raise RuntimeError("a search needs an active organization (set_organization)")
    return db.organization_id


def _member_bases(organization_id: UUID, user_id: UUID) -> Any:
    """The bases of the organization the user is a member of, now (a subquery of the search)."""
    m = tables.knowledge_base_members
    return (
        select(m.c.knowledge_base_id)
        .where(m.c.organization_id == organization_id)
        .where(m.c.user_id == user_id)
    )


def names_reader(drive: DriveReader) -> ColumnElement[bool]:
    """FR-37, of a row of `drive_items`: the rights copied from Drive name the reader, or cannot
    tell (the live check then decides)."""
    i = tables.drive_items
    return or_(i.c.acl_uncertain, literal(drive.email) == any_(i.c.acl_emails))


def _passes_drive_filter(drive: DriveReader | None) -> ColumnElement[bool]:
    """FR-37: the document was uploaded, or the rights copied from Drive name the reader or cannot
    tell. Without a reader: uploaded only."""
    uploaded = tables.documents.c.drive_item_id.is_(None)
    return uploaded if drive is None else or_(uploaded, names_reader(drive))


def _citable_chunks(organization_id: UUID, user_id: UUID, drive: DriveReader | None) -> Any:
    """The passages of the organization in an `indexed` document of a base the user is a member
    of, the Drive ones for their reader only: the FROM and WHERE shared by `search` and
    `still_citable`."""
    c, d, i = tables.chunks, tables.documents, tables.drive_items
    return (
        select()
        .select_from(
            c.join(
                d,
                and_(
                    d.c.organization_id == c.c.organization_id,
                    d.c.knowledge_base_id == c.c.knowledge_base_id,
                    d.c.id == c.c.document_id,
                ),
            ).outerjoin(
                i, and_(i.c.organization_id == d.c.organization_id, i.c.id == d.c.drive_item_id)
            )
        )
        .where(c.c.organization_id == organization_id)
        .where(d.c.organization_id == organization_id)
        .where(c.c.knowledge_base_id.in_(_member_bases(organization_id, user_id)))
        .where(d.c.status == "indexed")
        .where(_passes_drive_filter(drive))
    )


def _of_files(file_ids: Collection[str]) -> ColumnElement[bool]:
    """The document was uploaded, or is one of these Drive files."""
    uploaded = tables.documents.c.drive_item_id.is_(None)
    if not file_ids:
        return uploaded
    return or_(uploaded, tables.drive_items.c.file_id.in_(list(file_ids)))


async def search(
    db: RequestDb,
    user_id: UUID,
    kb_ids: Sequence[UUID],
    query_vector: Sequence[float],
    model_id: str,
    k: int,
    *,
    drive: DriveReader | None = None,
    excluded_files: Collection[str] = (),
    allowed_files: Collection[str] | None = None,
) -> list[Passage]:
    """The `k` passages nearest to `query_vector` in the bases `kb_ids` that `user_id` is a
    member of (module docstring), nearest first. `db` carries the organization's context.
    Of the Drive files (by their Drive identifiers), those of `excluded_files` are left out, as
    all but `allowed_files` when it is given; the uploaded documents are never concerned."""
    if not kb_ids or k < 1:
        return []
    organization_id = _organization(db)
    c, d, i = tables.chunks, tables.documents, tables.drive_items
    distance = c.c.embedding.cosine_distance(list(query_vector))
    statement = (
        _citable_chunks(organization_id, user_id, drive)
        .add_columns(
            c.c.id,
            c.c.document_id,
            d.c.name,
            c.c.knowledge_base_id,
            c.c.text,
            c.c.heading_path,
            c.c.page_start,
            c.c.page_end,
            c.c.location_kind,
            c.c.embedding_model,
            (1 - distance).label("score"),
            i.c.file_id,
            i.c.path,
        )
        .where(c.c.knowledge_base_id.in_(list(kb_ids)))
        .where(c.c.embedding_model == model_id)
        .order_by(distance, c.c.id)
        .limit(k)
    )
    if excluded_files:
        statement = statement.where(
            or_(d.c.drive_item_id.is_(None), i.c.file_id.not_in(list(excluded_files)))
        )
    if allowed_files is not None:
        statement = statement.where(_of_files(allowed_files))
    await db.connection.execute(_ITERATIVE_SCAN)
    rows = (await db.connection.execute(statement)).all()
    return [
        Passage(
            chunk_id=row.id,
            document_id=row.document_id,
            document_name=row.name,
            knowledge_base_id=row.knowledge_base_id,
            text=row.text,
            heading_path=list(row.heading_path),
            page_start=row.page_start,
            page_end=row.page_end,
            location_kind=row.location_kind,
            embedding_model=row.embedding_model,
            score=float(row.score),
            drive_file_id=row.file_id,
            drive_path=None if row.path is None else list(row.path),
        )
        for row in rows
    ]


async def mounted(db: RequestDb, user_id: UUID, kb_ids: Sequence[UUID]) -> bool:
    """Whether a folder of Drive is mounted on one of the bases `kb_ids` that the user is a member
    of (spec 006, FR-43: what the members of a base already see, FR-10)."""
    if not kb_ids:
        return False
    organization_id, m = _organization(db), tables.drive_mounts
    statement = select(
        select(m.c.id)
        .where(m.c.organization_id == organization_id)
        .where(m.c.knowledge_base_id.in_(list(kb_ids)))
        .where(m.c.knowledge_base_id.in_(_member_bases(organization_id, user_id)))
        .exists()
    )
    found: bool = (await db.connection.execute(statement)).scalar_one()
    return found


async def count_left_out(
    db: RequestDb, user_id: UUID, kb_ids: Sequence[UUID], *, drive: DriveReader | None
) -> int:
    """Spec 006, FR-57 (precision 4): how many indexed Drive documents of the bases `kb_ids` that
    the user is a member of the filter above leaves out for them; for the usage log only."""
    if not kb_ids:
        return 0
    organization_id = _organization(db)
    d, i = tables.documents, tables.drive_items
    statement = (
        select(func.count())
        .select_from(
            d.join(i, and_(i.c.organization_id == d.c.organization_id, i.c.id == d.c.drive_item_id))
        )
        .where(d.c.organization_id == organization_id)
        .where(d.c.knowledge_base_id.in_(list(kb_ids)))
        .where(d.c.knowledge_base_id.in_(_member_bases(organization_id, user_id)))
        .where(d.c.status == "indexed")
        .where(not_(_passes_drive_filter(drive)))
    )
    count: int = (await db.connection.execute(statement)).scalar_one()
    return count


async def still_citable(
    db: RequestDb,
    user_id: UUID,
    chunk_ids: Sequence[UUID],
    *,
    drive: DriveReader | None = None,
    allowed_files: Collection[str] = (),
) -> set[UUID]:
    """Of `chunk_ids`, those still citable by `user_id` now (module docstring), in one query."""
    if not chunk_ids:
        return set()
    c = tables.chunks
    statement = (
        _citable_chunks(_organization(db), user_id, drive)
        .add_columns(c.c.id)
        .where(c.c.id.in_(list(chunk_ids)))
        .where(_of_files(allowed_files))
    )
    return set((await db.connection.execute(statement)).scalars().all())


def embedding_model_unavailable() -> ApiError:
    return ApiError(
        503,
        "embedding_model_unavailable",
        "The embedding model is unavailable. Try again later.",
    )


async def embed_question(
    embedder: Embedder,
    question: str,
    *,
    timeout_seconds: float,
    organization_id: UUID,
    user_id: UUID,
) -> list[float]:
    """The vector of `question`, computed by `embedder` in a worker thread (the client blocks),
    within `timeout_seconds` (the thread is abandoned past it). The embedding service stopped,
    starting, refusing the key, serving another model version, or too slow -> 503
    `embedding_model_unavailable`, logged on `forge.search` with ids and a class name only, never
    the question. Called AFTER the permission checks, with no connection held."""
    try:
        with anyio.fail_after(timeout_seconds):
            return await anyio.to_thread.run_sync(
                embedder.embed_query, question, abandon_on_cancel=True
            )
    except (EmbeddingUnavailable, TimeoutError) as error:
        logger.warning(
            "embedding_unavailable organization_id=%s user_id=%s error_class=%s",
            organization_id,
            user_id,
            type(error).__name__,
        )
        raise embedding_model_unavailable() from None


async def record_search(
    db: RequestDb,
    *,
    knowledge_base_ids: Sequence[UUID],
    passages: Sequence[Passage],
    now: datetime,
    drive: Mapping[str, AuditDetailValue] | None = None,
) -> None:
    """The usage entry of a direct search (FR-67, plan « Journal d'usage »), in `db`'s
    organization, by its user: the bases searched (in the order asked), the number of passages
    returned and the documents they come from (each once, in the order of the passages),
    comma-separated (the details stay flat), and what Drive did (spec 006, FR-57: `drive`, numbers
    only). Never the question, a text nor a document name."""
    documents = dict.fromkeys(passage.document_id for passage in passages)
    await audit.record(
        db,
        action="knowledge_base.search",
        outcome="success",
        now=now,
        details={
            "knowledge_base_ids": ",".join(str(kb) for kb in knowledge_base_ids),
            "passages": len(passages),
            "document_ids": ",".join(str(document) for document in documents),
            **(drive or {}),
        },
    )
