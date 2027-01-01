"""Hybrid search in the knowledge bases: by the sense and by the exact words, fused by their ranks
(spec 004, T039; spec 007, T011; plans « Requête de recherche » (004) and « Recherche hybride »
(007), P4 to P6; FR-37 to FR-39 (004), FR-1, FR-2, FR-6 to FR-8, FR-11, FR-13 (007); ADR-0008).

`search` is ONE parameterized query, nothing concatenated (the question is a bound parameter, only
read by the SQL function `app_search_query`, never by a query syntax: FR-4). Its passages are taken
from ONE admissible set, built once (`_admissible`) and read by both rankings (FR-11):

- of the active organization (explicit filter, RLS underneath: constitution X);
- of the bases asked for AND of the bases the user is a member of, read in the same query (P10 of
  spec 004, constitution XI): even if a route forgot its checks, nothing of a base the user cannot
  read would come out, and the scope is recomputed at every search (FR-37);
- or, when the search is given a conversation (`AttachedTo`, spec 017), of the files that this very
  person attached to it; no other search ever sees an attached file (it is in no base);
- of `indexed` documents only (FR-38);
- made by the embedding model of the question (`model_id`, FR-32, AC-38);
- of the Drive files that pass the filter below, minus `excluded_files`, or of `allowed_files`.

Then, on that set only (no window, order nor aggregate reads a row before it is admitted):

- the ranking by the sense: the cosine distance of EVERY admissible passage, `rank()` by it (P6:
  an expression that the HNSW index cannot serve; HNSW is approximate and its graph holds every
  organization's passages, so its result could depend on passages the user cannot read, FR-13);
- the ranking by the words (`_word_ranking`): the passages whose `search_vector` matches the
  question's terms, `rank()` by `ts_rank(search_vector, query, 1)` (IMMUTABLE: the frequency of the
  question's terms in THIS passage over 1 + log of ITS length, no statistic of any other passage,
  P4), then the distance; a question without a useful word finds nothing here (FR-7);
- the fusion (P5): the `CHANNEL_DEPTH` first of each ranking (ties included), score
  Σ 1 / (`RRF_K` + rank), equal weights; order: that score, then the best rank by the words, then
  the distance, then the id; `k` passages at most. Without any word found, order and scores are
  exactly those of the search by the sense alone (FR-7). The fixed depth keeps the evaluation
  faithful: the `k` first of a search at 50 are those of a search at `k`.

Each passage carries its cosine similarity as score (FR-10: also for a passage found by the words
only) and its two ranks (`sense_rank`, `word_rank`: None outside the `CHANNEL_DEPTH` first), for
the usage counters (FR-23).

Spec 006 (plan P11, FR-35, FR-37): a passage of a Drive document only comes out for a `DriveReader`,
a person whose Drive connection can be used, named by the rights copied from Drive, or when these
rights cannot tell that they leave the person out (group, domain, link, incomplete list). This is a
condition of the admissible set: without a reader, the default, no Drive passage comes out at all.
It can only leave out: whoever calls `search` with a reader must then check each file live
(`services/drive_access.py`), and searches again with `excluded_files`.

`still_citable` keeps, of the passages given, those still citable now: existing, of an `indexed`
document, in a base the user is a member of (plan P11, step `verify`; AC-42). Of the Drive
passages, those of `allowed_files`, the files allowed for this very message, that still pass the
filter above; none by default.

Spec 007 (P11, FR-22, FR-24): any failure of the database during the hybrid search (either
ranking, the fusion, the candidates) is `SearchFailed`, logged `search_failed` on `forge.search`
with closed fields; never a fallback on one ranking, never the message of Postgres.

Spec 012 (plan « Droits et Drive »): `list_documents` and `read_document` give the Analyst whole
documents under the same filters, in the bases asked for: a document is the sequence of its
passages. `files_to_list` and `files_of` say which Drive files to check live before them. Called
through `services/document_access.py` only. Spec 018: so do the workflows, which also list the last
documents added, and read passages again by their identifiers (`passages_by_id`).

T040: `embed_question` turns a question into a vector through the application's embedder (the
client of the embedding service, P20), in a worker thread, within
`EMBEDDING_QUERY_TIMEOUT_SECONDS`; a service down, refused or too slow gives 503
`embedding_model_unavailable` (R8). `record_search` writes the usage log of a direct search
(`knowledge_base.search`, FR-67): the bases, the number of passages and the documents, never the
question, a text nor a name.
"""

import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Final
from uuid import UUID

import anyio
from sqlalchemy import (
    BigInteger,
    Boolean,
    ColumnElement,
    Float,
    Numeric,
    and_,
    any_,
    case,
    cast,
    func,
    literal,
    literal_column,
    not_,
    null,
    or_,
    select,
    true,
    union_all,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.sql.selectable import CTE, Select

from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb
from app.ingestion.embedder import Embedder, EmbeddingUnavailable
from app.schemas.audit import AuditDetailValue
from app.services import audit

logger = logging.getLogger("forge.search")

# The fusion (spec 007, plan P5): fixed a priori, never tuned on the evaluation set.
RRF_K: Final = 60
CHANNEL_DEPTH: Final = 50
# The normalization of `ts_rank`: divided by 1 + the logarithm of the passage's own length (P4).
WORD_RANK_NORMALIZATION: Final = 1
# Spec 047: beyond what one request can hold, the passages of a file are chosen by their words.
IMMEDIATE_WHOLE: Final = 120

# What this search is, for the identity card of the evaluation reports (spec 007, FR-6, AC-25).
SEARCH_SETTINGS: Final[Mapping[str, str | int]] = {
    "channels": "sense+words",
    "sense": "cosine-exact",
    "words": "postgres-fts/forge-fts-v1",
    "word_rank": f"ts_rank/{WORD_RANK_NORMALIZATION}",
    "fusion": "rrf",
    "rrf_k": RRF_K,
    "depth": CHANNEL_DEPTH,
}


class SearchFailed(Exception):
    """The database failed during a hybrid search (spec 007, P11, FR-22): the whole search fails,
    with no fallback on one ranking. Its message is fixed, and its cause is never chained: a
    message of Postgres may quote a word of the question (FR-24)."""

    def __init__(self) -> None:
        super().__init__("the search failed")


async def _rows(db: RequestDb, user_id: UUID, statement: Select[Any]) -> list[Any]:
    """The rows of `statement`; a failure of the database is `SearchFailed`, logged on
    `forge.search` with closed fields only (organization, user, class of the error, SQLSTATE),
    never its message."""
    try:
        return list((await db.connection.execute(statement)).all())
    except DBAPIError as error:
        logger.error(
            "search_failed organization_id=%s user_id=%s error_class=%s sqlstate=%s",
            db.organization_id,
            user_id,
            type(error.orig).__name__,
            getattr(error.orig, "sqlstate", None),
        )
        raise SearchFailed() from None


@dataclass(frozen=True)
class Passage:
    """A passage found by `search`, with its document, base, address, model and score."""

    chunk_id: UUID
    document_id: UUID
    document_name: str  # untrusted (FR-19)
    knowledge_base_id: UUID | None  # None: of a file attached to the conversation (spec 017)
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
    # Spec 007: its rank in the `CHANNEL_DEPTH` first by the sense and by the words (None: not
    # there), for the usage counters (FR-23); never shown.
    sense_rank: int | None = None
    word_rank: int | None = None

    @property
    def attachment(self) -> bool:
        return self.knowledge_base_id is None

    @property
    def base_id(self) -> UUID:
        """The base of a passage found without a conversation's files: always there."""
        if self.knowledge_base_id is None:
            raise RuntimeError("a passage of an attached file is in no base")
        return self.knowledge_base_id


@dataclass(frozen=True)
class AttachedTo:
    """The conversation whose files are searched with the bases (spec 017, FR-14): only the
    person's own, by the search's own filter. `standard_only`: the confidential ones left out, for a
    model that may not receive them (FR-19). Without it, no search sees an attached file (FR-15).
    `drive_checked`: Google has just said that the person may open the files taken from their Drive
    (`drive_files.require_open`, spec 053); otherwise nothing of those is ever read."""

    conversation_id: UUID
    standard_only: bool = False
    drive_checked: bool = False


@dataclass(frozen=True)
class DriveReader:
    """The person who reads, as Google knows them: the normalized address of their own Drive
    connection, which can be used now."""

    email: str = field(repr=False)


def _passage_columns() -> list[ColumnElement[Any]]:
    """The columns of a `Passage` (`_passage`), but its score and its ranks."""
    c, d, i = tables.chunks, tables.documents, tables.drive_items
    return [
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
        i.c.file_id,
        i.c.path,
    ]


def _passage(row: Any) -> Passage:
    return Passage(
        chunk_id=row.id,
        document_id=row.document_id,
        document_name=row.name,
        knowledge_base_id=row.knowledge_base_id,
        text=row.text,
        heading_path=list(row.heading_path),
        page_start=row.page_start,
        page_end=row.page_end,
        location_kind=row.location_kind,
        embedding_model=row.embedding_model or "",  # none: read at once (spec 047)
        score=float(row.score),
        drive_file_id=row.file_id,
        drive_path=None if row.path is None else list(row.path),
    )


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


def _of_document() -> ColumnElement[bool]:
    """A passage and its document (a base's or a conversation's): the join of every search."""
    c, d = tables.chunks, tables.documents
    return and_(d.c.organization_id == c.c.organization_id, d.c.id == c.c.document_id)


def not_from_drive() -> ColumnElement[bool]:
    """The document was not taken from a Drive into a discussion (spec 053)."""
    return tables.documents.c.origin["source"].astext.is_distinct_from("google_drive")


def _readable_passages(
    organization_id: UUID,
    user_id: UUID,
    kb_ids: Sequence[UUID] | None,
    attached: AttachedTo | None,
) -> ColumnElement[bool]:
    """The passages of the bases the user is a member of, only those of `kb_ids` when given, and
    those of the files the user attached to the conversation `attached`, when given."""
    c, d = tables.chunks, tables.documents
    of_bases: ColumnElement[bool] = c.c.knowledge_base_id.in_(
        _member_bases(organization_id, user_id)
    )
    if kb_ids is not None:
        of_bases = and_(of_bases, c.c.knowledge_base_id.in_(list(kb_ids)))
    if attached is None:
        return of_bases
    of_files: ColumnElement[bool] = and_(
        c.c.conversation_id == attached.conversation_id, c.c.user_id == user_id
    )
    if attached.standard_only:
        of_files = and_(of_files, d.c.attachment_level == "standard")
    if not attached.drive_checked:
        of_files = and_(of_files, not_from_drive())
    return or_(of_bases, of_files)


def _citable_chunks(
    organization_id: UUID,
    user_id: UUID,
    drive: DriveReader | None,
    *,
    kb_ids: Sequence[UUID] | None,
    attached: AttachedTo | None = None,
) -> Any:
    """The passages of the organization in an `indexed` document that the user may read
    (`_readable_passages`), the Drive ones for their reader only: the FROM and WHERE shared by
    `search` and `still_citable`."""
    c, d, i = tables.chunks, tables.documents, tables.drive_items
    return (
        select()
        .select_from(
            c.join(d, _of_document()).outerjoin(
                i, and_(i.c.organization_id == d.c.organization_id, i.c.id == d.c.drive_item_id)
            )
        )
        .where(c.c.organization_id == organization_id)
        .where(d.c.organization_id == organization_id)
        .where(_readable_passages(organization_id, user_id, kb_ids, attached))
        .where(d.c.status == "indexed")
        .where(_passes_drive_filter(drive))
    )


def _of_files(file_ids: Collection[str]) -> ColumnElement[bool]:
    """The document was uploaded, or is one of these Drive files."""
    uploaded = tables.documents.c.drive_item_id.is_(None)
    if not file_ids:
        return uploaded
    return or_(uploaded, tables.drive_items.c.file_id.in_(list(file_ids)))


@dataclass(frozen=True)
class _Scope:
    """What decides the admissible passages of one search (FR-11)."""

    organization_id: UUID
    user_id: UUID
    kb_ids: Sequence[UUID]
    model_id: str
    drive: DriveReader | None
    excluded_files: Collection[str]
    allowed_files: Collection[str] | None
    attached: AttachedTo | None = None


def _admissible(scope: _Scope, query_vector: Sequence[float]) -> CTE:
    """The admissible passages of `scope` (module docstring), each with its cosine distance to the
    question: built ONCE, read by both rankings and by the final rows. `+ 0`: an expression that
    the HNSW index cannot serve (P6), so the distance of every admissible passage is computed."""
    c, d, i = tables.chunks, tables.documents, tables.drive_items
    distance = c.c.embedding.cosine_distance(list(query_vector)) + literal_column("0")
    statement = (
        _citable_chunks(
            scope.organization_id,
            scope.user_id,
            scope.drive,
            kb_ids=scope.kb_ids,
            attached=scope.attached,
        )
        .add_columns(c.c.id, distance.label("distance"))
        .where(c.c.embedding_model == scope.model_id)
    )
    if scope.excluded_files:
        statement = statement.where(
            or_(d.c.drive_item_id.is_(None), i.c.file_id.not_in(list(scope.excluded_files)))
        )
    if scope.allowed_files is not None:
        statement = statement.where(_of_files(scope.allowed_files))
    return statement.cte("admissible").prefix_with("MATERIALIZED")


def _sense_ranking(admissible: CTE) -> Select[Any]:
    """Every admissible passage, ranked by its distance (ties at the same rank)."""
    rank = func.rank().over(order_by=admissible.c.distance)
    return select(admissible.c.id, rank.label("rnk"))


def _word_ranking(admissible: CTE, query: CTE, scope: _Scope) -> Select[Any]:
    """The admissible passages that hold a term of the question, ranked by `ts_rank` (normalized
    by their own length only, P4), then by their distance (ties at the same rank). The terms are
    those of `admissible`'s rows, read by their key in the organization (FR-11, FR-13)."""
    c = tables.chunks
    score = func.ts_rank(
        c.c.search_vector, query.c.query, literal_column(str(WORD_RANK_NORMALIZATION))
    )
    rank = func.rank().over(order_by=(score.desc(), admissible.c.distance))
    return (
        select(admissible.c.id, rank.label("rnk"))
        .select_from(
            admissible.join(
                c, and_(c.c.organization_id == scope.organization_id, c.c.id == admissible.c.id)
            ).join(query, true())
        )
        .where(c.c.search_vector.op("@@", return_type=Boolean)(query.c.query))
    )


def _fused(sense: CTE, words: CTE) -> CTE:
    """The `CHANNEL_DEPTH` first of each ranking, their ranks and their RRF score (P5)."""
    depth: ColumnElement[Any] = literal_column(str(CHANNEL_DEPTH))
    no_rank = cast(null(), BigInteger)
    ranks = union_all(
        select(sense.c.id, sense.c.rnk.label("sense_rnk"), no_rank.label("word_rnk")).where(
            sense.c.rnk <= depth
        ),
        select(words.c.id, no_rank, words.c.rnk).where(words.c.rnk <= depth),
    ).subquery("ranks")
    contribution = literal_column("1.0", Numeric) / (
        literal_column(str(RRF_K)) + func.coalesce(ranks.c.sense_rnk, ranks.c.word_rnk)
    )
    return (
        select(
            ranks.c.id,
            func.min(ranks.c.sense_rnk).label("sense_rank"),
            func.min(ranks.c.word_rnk).label("word_rank"),
            func.sum(contribution).label("rrf"),
        )
        .group_by(ranks.c.id)
        .cte("fused")
    )


def _rankings(scope: _Scope, query_vector: Sequence[float], query_text: str) -> tuple[CTE, CTE]:
    """The admissible passages of `scope` and their fusion (module docstring): every rank is
    computed on these passages only."""
    admissible = _admissible(scope, query_vector)
    query = (
        select(func.app_search_query(literal(query_text)).label("query"))
        .cte("q")
        .prefix_with("MATERIALIZED")
    )
    sense = _sense_ranking(admissible).cte("sense")
    words = _word_ranking(admissible, query, scope).cte("words")
    return admissible, _fused(sense, words)


def _statement(
    scope: _Scope, query_vector: Sequence[float], query_text: str, k: int
) -> Select[Any]:
    """The hybrid search of `query_text` in `scope`: its `k` first passages, with their columns."""
    organization_id = scope.organization_id
    c, d, i = tables.chunks, tables.documents, tables.drive_items
    admissible, fused = _rankings(scope, query_vector, query_text)
    return (
        select(
            *_passage_columns(),
            (1 - admissible.c.distance).label("score"),
            fused.c.sense_rank,
            fused.c.word_rank,
        )
        .select_from(
            fused.join(admissible, admissible.c.id == fused.c.id)
            .join(c, and_(c.c.organization_id == organization_id, c.c.id == fused.c.id))
            .join(d, _of_document())
            .outerjoin(
                i, and_(i.c.organization_id == d.c.organization_id, i.c.id == d.c.drive_item_id)
            )
        )
        .where(d.c.organization_id == organization_id)
        .order_by(
            fused.c.rrf.desc(),
            fused.c.word_rank.asc().nulls_last(),
            admissible.c.distance,
            c.c.id,
        )
        .limit(k)
    )


@dataclass(frozen=True)
class DriveCandidate:
    """A Drive file among the `CHANNEL_DEPTH` first of either ranking (spec 007, P10): to check
    live before the final ranking. Never shown."""

    file_id: str
    document_id: UUID


async def drive_candidates(
    db: RequestDb,
    user_id: UUID,
    kb_ids: Sequence[UUID],
    query_vector: Sequence[float],
    model_id: str,
    *,
    query_text: str,
    drive: DriveReader,
    attached: AttachedTo | None = None,
) -> list[DriveCandidate]:
    """Spec 007, P10 (amended): the Drive files whose passages are among the `CHANNEL_DEPTH` first
    of EITHER ranking, on the admissible passages of `drive` (the filter of the copied rights
    applied, no live check yet), in the order of their best place in the fusion, then of their
    identifier. Identifiers only: no text, no name. `db` carries the organization's context."""
    if not kb_ids:
        return []
    scope = _Scope(_organization(db), user_id, kb_ids, model_id, drive, (), None, attached)
    c, d, i = tables.chunks, tables.documents, tables.drive_items
    admissible, fused = _rankings(scope, query_vector, query_text)
    place = func.row_number().over(
        order_by=(
            fused.c.rrf.desc(),
            fused.c.word_rank.asc().nulls_last(),
            admissible.c.distance,
            fused.c.id,
        )
    )
    placed = (
        select(fused.c.id, place.label("place"))
        .select_from(fused.join(admissible, admissible.c.id == fused.c.id))
        .cte("placed")
    )
    best = func.min(placed.c.place)
    statement = (
        select(i.c.file_id, d.c.id.label("document_id"))
        .select_from(
            placed.join(
                c, and_(c.c.organization_id == scope.organization_id, c.c.id == placed.c.id)
            )
            .join(d, _of_document())
            .join(i, and_(i.c.organization_id == d.c.organization_id, i.c.id == d.c.drive_item_id))
        )
        .where(d.c.organization_id == scope.organization_id)
        .group_by(i.c.file_id, d.c.id)
        .order_by(best, i.c.file_id)
    )
    rows = await _rows(db, user_id, statement)
    return [DriveCandidate(row.file_id, row.document_id) for row in rows]


async def search(
    db: RequestDb,
    user_id: UUID,
    kb_ids: Sequence[UUID],
    query_vector: Sequence[float],
    model_id: str,
    k: int,
    *,
    query_text: str,
    drive: DriveReader | None = None,
    excluded_files: Collection[str] = (),
    allowed_files: Collection[str] | None = None,
    attached: AttachedTo | None = None,
) -> list[Passage]:
    """The `k` most relevant passages for the question `query_text` (its vector `query_vector`) in
    the bases `kb_ids` that `user_id` is a member of (module docstring), in the order of the
    fusion. `db` carries the organization's context. Of the Drive files (by their Drive
    identifiers), those of `excluded_files` are left out, as all but `allowed_files` when it is
    given; the uploaded documents are never concerned. The files of the conversation `attached`
    are ranked with the bases, without any place set aside (spec 017, FR-14)."""
    if (not kb_ids and attached is None) or k < 1:
        return []
    scope = _Scope(
        _organization(db), user_id, kb_ids, model_id, drive, excluded_files, allowed_files, attached
    )
    rows = await _rows(db, user_id, _statement(scope, query_vector, query_text, k))
    return [
        replace(_passage(row), sense_rank=row.sense_rank, word_rank=row.word_rank) for row in rows
    ]


async def immediate_passages(
    db: RequestDb, user_id: UUID, attached: AttachedTo, *, query_text: str
) -> tuple[list[Passage], int]:
    """The passages of the files of a conversation that were read at once (spec 047), for a person
    who may read them, and how many there are in all. No vector: up to `IMMEDIATE_WHOLE`, all of
    them, in their order; beyond, those with the words of the question first, then the beginning."""
    c, d = tables.chunks, tables.documents
    query = select(func.app_search_query(literal(query_text))).scalar_subquery()
    normalization: ColumnElement[int] = literal_column(str(WORD_RANK_NORMALIZATION))
    rank = func.coalesce(func.ts_rank(c.c.search_vector, query, normalization), 0.0)
    statement = (
        _citable_chunks(_organization(db), user_id, None, kb_ids=(), attached=attached)
        .add_columns(
            *_passage_columns(),
            rank.label("score"),
            func.count().over().label("total"),
            d.c.created_at.label("attached_at"),
            c.c.ordinal,
        )
        .where(d.c.reading == "immediate")
        .order_by(rank.desc(), d.c.created_at, d.c.id, c.c.ordinal)
        .limit(IMMEDIATE_WHOLE)
    )
    rows = await _rows(db, user_id, statement)
    total = rows[0].total if rows else 0
    if total <= IMMEDIATE_WHOLE:
        rows.sort(key=lambda row: (row.attached_at, row.document_id, row.ordinal))
    return [_passage(row) for row in rows], total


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
    kb_ids: Sequence[UUID] | None = None,
    drive: DriveReader | None = None,
    allowed_files: Collection[str] = (),
    attached: AttachedTo | None = None,
) -> set[UUID]:
    """Of `chunk_ids`, those still citable by `user_id` now (module docstring), in one query; only
    those of the bases `kb_ids` when given, and of the files of the conversation `attached`."""
    if not chunk_ids:
        return set()
    c = tables.chunks
    statement = (
        _citable_chunks(_organization(db), user_id, drive, kb_ids=kb_ids, attached=attached)
        .add_columns(c.c.id)
        .where(c.c.id.in_(list(chunk_ids)))
        .where(_of_files(allowed_files))
    )
    return set((await db.connection.execute(statement)).scalars().all())


async def passages_by_id(
    db: RequestDb,
    user_id: UUID,
    kb_ids: Sequence[UUID],
    chunk_ids: Sequence[UUID],
    *,
    drive: DriveReader | None = None,
    allowed_files: Collection[str] = (),
) -> dict[UUID, Passage]:
    """Spec 018 (FR-26, FR-28): of `chunk_ids`, the passages that `user_id` may read now in the
    bases `kb_ids`, with their texts, in the order given. The same filters as `still_citable`: one
    out of reach is absent, whatever the reason. Nothing was searched: their score is 0."""
    if not kb_ids or not chunk_ids:
        return {}
    c = tables.chunks
    statement = (
        _citable_chunks(_organization(db), user_id, drive, kb_ids=kb_ids)
        .add_columns(*_passage_columns(), literal(0.0).label("score"))
        .where(c.c.id.in_(list(chunk_ids)))
        .where(_of_files(allowed_files))
    )
    found = {row.id: _passage(row) for row in await _rows(db, user_id, statement)}
    return {chunk_id: found[chunk_id] for chunk_id in chunk_ids if chunk_id in found}


@dataclass(frozen=True)
class ListedDocument:
    """A document this person may read, with its length in characters: the sum of its passages
    (their overlap included, since it is sent as well)."""

    document_id: UUID
    knowledge_base_id: UUID
    name: str  # untrusted (FR-20)
    characters: int
    added_at: datetime | None = None  # to its base


def _readable_documents(
    organization_id: UUID, user_id: UUID, kb_ids: Sequence[UUID], drive: DriveReader | None
) -> Any:
    """The `indexed` documents of the bases `kb_ids` that the user is a member of, those of Drive
    for their reader only: `_citable_chunks`, document by document."""
    d, i = tables.documents, tables.drive_items
    return (
        select()
        .select_from(
            d.outerjoin(
                i, and_(i.c.organization_id == d.c.organization_id, i.c.id == d.c.drive_item_id)
            )
        )
        .where(d.c.organization_id == organization_id)
        .where(d.c.knowledge_base_id.in_(list(kb_ids)))
        .where(d.c.knowledge_base_id.in_(_member_bases(organization_id, user_id)))
        .where(d.c.status == "indexed")
        .where(_passes_drive_filter(drive))
    )


def _list_order(added_since: datetime | None) -> tuple[ColumnElement[Any], ...]:
    """The order of a list: by name, or the last added first when it is limited to a period."""
    d = tables.documents
    by_name = (d.c.name_key, d.c.id)
    return by_name if added_since is None else (d.c.created_at.desc(), *by_name)


async def list_documents(
    db: RequestDb,
    user_id: UUID,
    kb_ids: Sequence[UUID],
    limit: int,
    *,
    document_ids: Collection[UUID] | None = None,
    added_since: datetime | None = None,
    drive: DriveReader | None = None,
    allowed_files: Collection[str] = (),
) -> list[ListedDocument]:
    """Spec 012: the `limit` first documents, by name, that `user_id` may read now in the bases
    `kb_ids`; only those of `document_ids` when given. With `added_since` (spec 018), only those
    added to their base since then, the last added first. Of the Drive documents, those of
    `allowed_files` only, as for `still_citable`."""
    if not kb_ids:
        return []
    organization_id = _organization(db)
    c, d = tables.chunks, tables.documents
    characters = (
        select(func.coalesce(func.sum(func.char_length(c.c.text)), 0))
        .where(c.c.organization_id == organization_id)
        .where(c.c.knowledge_base_id == d.c.knowledge_base_id)
        .where(c.c.document_id == d.c.id)
        .correlate(d)
        .scalar_subquery()
    )
    statement = (
        _readable_documents(organization_id, user_id, kb_ids, drive)
        .add_columns(
            d.c.id, d.c.knowledge_base_id, d.c.name, d.c.created_at, characters.label("characters")
        )
        .where(_of_files(allowed_files))
        .order_by(*_list_order(added_since))
        .limit(limit)
    )
    if document_ids is not None:
        statement = statement.where(d.c.id.in_(list(document_ids)))
    if added_since is not None:
        statement = statement.where(d.c.created_at >= added_since)
    rows = await _rows(db, user_id, statement)
    return [
        ListedDocument(row.id, row.knowledge_base_id, row.name, int(row.characters), row.created_at)
        for row in rows
    ]


async def files_to_list(
    db: RequestDb,
    user_id: UUID,
    kb_ids: Sequence[UUID],
    limit: int,
    *,
    document_ids: Collection[UUID] | None = None,
    added_since: datetime | None = None,
    drive: DriveReader,
) -> list[str]:
    """Spec 012: the Drive files, in the order of `list_documents`, that could be among its
    `limit` first documents if Google confirmed them: `limit` uploaded documents do not already
    come before them. Identifiers only, to check live."""
    if not kb_ids:
        return []
    d, i = tables.documents, tables.drive_items
    order = _list_order(added_since)
    uploaded = d.c.drive_item_id.is_(None)
    placed = _readable_documents(_organization(db), user_id, kb_ids, drive).add_columns(
        i.c.file_id,
        func.row_number().over(order_by=order).label("place"),
        func.count().filter(uploaded).over(order_by=order, rows=(None, 0)).label("uploaded"),
    )
    if document_ids is not None:
        placed = placed.where(d.c.id.in_(list(document_ids)))
    if added_since is not None:
        placed = placed.where(d.c.created_at >= added_since)
    placed = placed.subquery("placed")
    statement = (
        select(placed.c.file_id)
        .where(placed.c.file_id.is_not(None))
        .where(placed.c.uploaded < limit)
        .order_by(placed.c.place)
    )
    return [row.file_id for row in await _rows(db, user_id, statement)]


async def files_of(
    db: RequestDb,
    user_id: UUID,
    *,
    document_id: UUID | None = None,
    chunk_ids: Sequence[UUID] = (),
    kb_ids: Sequence[UUID],
    drive: DriveReader,
) -> list[str]:
    """Spec 012: the Drive files of these passages, or of this document, in the bases `kb_ids`,
    that the filters above let through for `drive`: to check live before the final query."""
    c, i = tables.chunks, tables.drive_items
    wanted = c.c.id.in_(list(chunk_ids)) if document_id is None else c.c.document_id == document_id
    statement = (
        _citable_chunks(_organization(db), user_id, drive, kb_ids=kb_ids)
        .add_columns(i.c.file_id)
        .where(i.c.file_id.is_not(None))
        .where(wanted)
        .distinct()
        .order_by(i.c.file_id)
    )
    return [row.file_id for row in await _rows(db, user_id, statement)]


@dataclass(frozen=True)
class DocumentText:
    """What was read of a document: its passages, in the order of the text, and its whole length
    in characters."""

    document_id: UUID
    name: str  # untrusted (FR-20)
    characters: int
    passages: list[Passage]

    @property
    def complete(self) -> bool:
        return sum(len(passage.text) for passage in self.passages) == self.characters


async def read_document(
    db: RequestDb,
    user_id: UUID,
    kb_ids: Sequence[UUID],
    document_id: UUID,
    *,
    max_characters: int,
    near: tuple[Sequence[float], str] | None = None,
    drive: DriveReader | None = None,
    allowed_files: Collection[str] = (),
) -> DocumentText | None:
    """Spec 012, plan « Lire un document »: the passages of a document that `user_id` may read now
    in the bases `kb_ids`, `max_characters` in all at most, in the order of the text. They are
    taken from its start or, with `near` (a vector and its embedding model), nearest to it first,
    their score being then their similarity to it. None: nothing to read, whatever the reason."""
    if not kb_ids:
        return None
    organization_id = _organization(db)
    c = tables.chunks
    distance: ColumnElement[Any] = cast(null(), Float)
    if near is not None:
        vector, model_id = near  # the vectors of another model cannot be compared to it
        distance = case(
            (c.c.embedding_model == model_id, c.c.embedding.cosine_distance(list(vector)))
        )
    length = func.char_length(c.c.text)
    taken = func.sum(length).over(
        order_by=(distance.asc().nulls_last(), c.c.ordinal), rows=(None, 0)
    )
    readable = (
        _citable_chunks(organization_id, user_id, drive, kb_ids=kb_ids)
        .add_columns(
            *_passage_columns(),
            func.coalesce(1 - distance, 0).label("score"),
            c.c.ordinal,
            func.sum(length).over().label("characters"),
            taken.label("taken"),
        )
        .where(c.c.document_id == document_id)
        .where(_of_files(allowed_files))
        .subquery("readable")
    )
    rows = await _rows(
        db,
        user_id,
        select(readable).where(readable.c.taken <= max_characters).order_by(readable.c.ordinal),
    )
    if not rows:
        return None
    return DocumentText(
        document_id, rows[0].name, int(rows[0].characters), [_passage(row) for row in rows]
    )


@dataclass(frozen=True)
class OriginalFile:
    """Spec 035: what is needed to open the file of a document again. `first`: its first passage,
    which stands for the document in the checks of rights and in the citations. `mime_type`: of
    the file at Google; None: uploaded."""

    first: Passage
    media_type: str
    mime_type: str | None = field(default=None, repr=False)


TABLE_MEDIA: Final[frozenset[str]] = frozenset({"xlsx", "csv"})


async def attached_tables(db: RequestDb, user_id: UUID, attached: AttachedTo) -> list[UUID]:
    """The sheets attached to a conversation that a person may read now, the first one first
    (spec 048)."""
    c, d = tables.chunks, tables.documents
    statement = (
        _citable_chunks(_organization(db), user_id, None, kb_ids=(), attached=attached)
        .add_columns(d.c.id)
        .where(d.c.media_type.in_(TABLE_MEDIA), c.c.ordinal == 0)
        .order_by(d.c.created_at, d.c.id)
    )
    return [row.id for row in await _rows(db, user_id, statement)]


async def tables_among(db: RequestDb, user_id: UUID, document_ids: Collection[UUID]) -> set[UUID]:
    """Of documents of the bases that a search just gave this person, those that are sheets (spec
    061). Opening one reads the rights again, those of Drive included."""
    if not document_ids:
        return set()
    organization_id, d = _organization(db), tables.documents
    statement = (
        select(d.c.id)
        .where(d.c.organization_id == organization_id)
        .where(d.c.id.in_(list(document_ids)))
        .where(d.c.knowledge_base_id.in_(_member_bases(organization_id, user_id)))
        .where(d.c.media_type.in_(TABLE_MEDIA))
    )
    return {row.id for row in await _rows(db, user_id, statement)}


async def may_hold_tables(db: RequestDb, user_id: UUID, kb_ids: Sequence[UUID]) -> bool:
    """Whether a question on these bases may need a calculation, for its cost (spec 061, FR-5). A
    base with a folder of Drive always may: the cost must not tell that a sheet is there to someone
    who cannot open it."""
    if not kb_ids:
        return False
    if await mounted(db, user_id, kb_ids):
        return True
    c, d = tables.chunks, tables.documents
    statement = (
        _citable_chunks(_organization(db), user_id, None, kb_ids=kb_ids)
        .add_columns(d.c.id)
        .where(d.c.media_type.in_(TABLE_MEDIA), c.c.ordinal == 0)
        .limit(1)
    )
    return bool(await _rows(db, user_id, statement))


async def original_file(
    db: RequestDb,
    user_id: UUID,
    kb_ids: Sequence[UUID],
    document_id: UUID,
    *,
    drive: DriveReader | None = None,
    allowed_files: Collection[str] = (),
    attached: AttachedTo | None = None,
) -> OriginalFile | None:
    """The document that `user_id` may read now in the bases `kb_ids`, or among the files of the
    conversation `attached`, by the same filters as its passages; None: nothing to read, whatever
    the reason."""
    if not kb_ids and attached is None:
        return None
    c, d, i = tables.chunks, tables.documents, tables.drive_items
    statement = (
        _citable_chunks(_organization(db), user_id, drive, kb_ids=kb_ids, attached=attached)
        .add_columns(
            *_passage_columns(), literal(0.0).label("score"), d.c.media_type, i.c.mime_type
        )
        .where(c.c.document_id == document_id)
        .where(_of_files(allowed_files))
        .order_by(c.c.ordinal)
        .limit(1)
    )
    for row in await _rows(db, user_id, statement):
        return OriginalFile(_passage(row), row.media_type, row.mime_type)
    return None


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


def origin_counts(passages: Sequence[Passage]) -> dict[str, AuditDetailValue]:
    """Spec 007 (FR-23, P12): of the passages GIVEN (after the Drive intersection: nothing of a
    file left out is ever counted), those found by the sense only, by the words only, by both
    (their rank in the `CHANNEL_DEPTH` first of each ranking). Their sum is the number of
    passages. Numbers only, for the usage log."""
    sense = sum(p.sense_rank is not None and p.word_rank is None for p in passages)
    words = sum(p.sense_rank is None and p.word_rank is not None for p in passages)
    both = sum(p.sense_rank is not None and p.word_rank is not None for p in passages)
    return {"passages_sense_only": sense, "passages_words_only": words, "passages_both": both}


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
    comma-separated (the details stay flat), the passages by origin (spec 007, `origin_counts`), and
    what Drive did (spec 006, FR-57: `drive`, numbers only). Never the question, a text nor a
    document name."""
    documents = dict.fromkeys(passage.document_id for passage in passages)
    await audit.record(
        db,
        action="knowledge_base.search",
        outcome="success",
        now=now,
        details={
            "knowledge_base_ids": ",".join(str(kb) for kb in knowledge_base_ids),
            "passages": len(passages),
            **origin_counts(passages),
            "document_ids": ",".join(str(document) for document in documents),
            **(drive or {}),
        },
    )
