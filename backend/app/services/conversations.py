"""Conversations (FR-32): each one belongs to one user, in one organization, with one agent.

A conversation is only ever found by its owner, with its organization active, for its agent. Every
query filters explicitly on the active organization AND the current user, with RLS underneath
(`organization_id = app_current_org() AND user_id = app_current_user()`). Anything else — unknown
id, another user's, another organization's, another agent's — gets the same 404 (FR-37).

Spec 009: a conversation with a configured agent has the reserved agent name `configured`
(`tables.CONFIGURED_AGENT_NAME`) and the id of that agent: neither a built-in agent nor another
configured one ever finds it, and nobody does once the agent is deleted.

Spec 004, the memory of a RAG conversation (FR-61, FR-62; plan « Conversations et mémoire »):
`conversation_messages`, appended by `append_exchange` once the run is over, in a short
transaction of its own: the question and the displayed (verified) answer, its outcome, its
citations as REFERENCES only (`citation_reference`: number, passage, document, base, address) and
its partial access. Never a passage text nor a document name (a CHECK of migration 0005 refuses
any other key in a citation).

Opening a citation (T051; FR-49, FR-63; plan « Ouvrir une citation »): `open_citation` reads ONE
reference of an answer of the current user's conversation (`conversation_not_found` for any other
conversation, `citation_not_found` for a message or a number its answer does not have), then checks
it again at each opening: the base no longer readable by the user -> `access_removed`, except
for an Owner or Admin of the organization who is not a member of it: 403
`not_a_knowledge_base_member`, audited (FR-13; decision (a) of 2026-12-09); the passage
gone (document deleted, or no longer indexed) -> `document_deleted`; else `available`, with the
text, the document's name, its address and the name of its base (`shown_sources`) read NOW. Both
refusals carry nothing of the passage.
The access is checked first: a base the user can no longer read tells nothing of its documents.
Only a passage the user was given, and that the answer cited, can ever be opened.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal
from uuid import UUID, uuid4

from sqlalchemy import (
    ColumnElement,
    and_,
    delete,
    exists,
    func,
    insert,
    null,
    or_,
    select,
    text,
    true,
    union_all,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from app.agents.rag.citations import strip_citation_markers
from app.core.authz import OrgContext, agent_not_found
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb
from app.schemas.agents import PartialAccess, RagOutcome
from app.schemas.calculations import KeptCalculation, read_calculations
from app.schemas.conversations import (
    AgentRef,
    ConversationEntry,
    ConversationPage,
    ConversationQuery,
    HistoryCursor,
)
from app.schemas.copilot import PageExcerpt, PageLevel
from app.schemas.drive import DriveOrigin
from app.schemas.origins import ORIGIN
from app.schemas.previews import SourcePreview
from app.schemas.search import Citation, CitationView, PassageAddress
from app.services import (
    configured_agents,
    knowledge_bases,
    organizations,
    previews,
    search,
    shown_sources,
    storage,
)
from app.services.conversation_titles import make_title, title_key
from app.services.storage import OriginalStore

# Spec 040 (ADR-0031): one discussion, whose messages each go to the agent of their mode.
FORGE: Final = "forge"


class ConversationGone(Exception):
    """The owner deleted this conversation while its run was outside a transaction."""


def conversation_not_found() -> ApiError:
    return ApiError(404, "conversation_not_found", "Conversation not found.")


def _owner(db: RequestDb) -> tuple[UUID, UUID]:
    if db.organization_id is None or db.user_id is None:
        raise RuntimeError("conversations need the active organization and the current user")
    return db.organization_id, db.user_id


def owned_and_current(ctx: OrgContext, now: datetime, retention_days: int) -> ColumnElement[bool]:
    c = tables.conversations
    return and_(
        c.c.organization_id == ctx.organization_id,
        c.c.user_id == ctx.principal.user_id,
        c.c.last_message_at > now - timedelta(days=retention_days),
    )


def visible(ctx: OrgContext, now: datetime, retention_days: int) -> ColumnElement[bool]:
    """The author's unexpired conversations for the kinds they can currently use, without the trial
    of a draft (spec 015, FR-12): neither in the history nor open to a file."""
    return and_(readable(ctx, now, retention_days), tables.conversations.c.trial_agent_id.is_(None))


def readable(ctx: OrgContext, now: datetime, retention_days: int) -> ColumnElement[bool]:
    """`visible`, and the trials of the author (spec 015): what a citation may be opened from."""
    kinds: list[str] = []
    if "agents:use" in ctx.permissions:
        kinds.extend(("assistant", "rag", "analyst", "mission", FORGE))
    if "configured_agents:use" in ctx.permissions:
        kinds.append(tables.CONFIGURED_AGENT_NAME)
    return and_(
        owned_and_current(ctx, now, retention_days), tables.conversations.c.agent_name.in_(kinds)
    )


def has_question() -> ColumnElement[bool]:
    """The conversation has a stored exchange or plan, rather than only an empty row."""
    c, m, a, p, t = (
        tables.conversations,
        tables.conversation_messages,
        tables.analyses,
        tables.checkpoints,
        tables.missions,
    )
    answered = exists(
        select(m.c.id).where(
            m.c.conversation_id == c.c.id, m.c.role == "assistant", m.c.discarded.is_(False)
        )
    )
    analyzed = exists(select(a.c.id).where(a.c.conversation_id == c.c.id))
    prepared = exists(select(t.c.id).where(t.c.conversation_id == c.c.id))
    return or_(
        and_(c.c.agent_name.in_(("rag", tables.CONFIGURED_AGENT_NAME)), answered),
        and_(c.c.agent_name == "analyst", analyzed),
        and_(c.c.agent_name == "mission", prepared),
        and_(c.c.agent_name == FORGE, or_(answered, analyzed, prepared)),
        and_(
            c.c.agent_name == "assistant",
            exists(
                select(p.c.checkpoint_id).where(
                    p.c.conversation_id == c.c.id, p.c.checkpoint_ns == ""
                )
            ),
        ),
    )


def listed(ctx: OrgContext, now: datetime, retention_days: int) -> ColumnElement[bool]:
    return and_(visible(ctx, now, retention_days), has_question())


async def find(
    db: RequestDb,
    conversation_id: UUID,
    agent_name: str,
    configured_agent_id: UUID | None = None,
    *,
    trial_agent_id: UUID | None = None,
    from_copilot: bool = False,
    ctx: OrgContext,
    now: datetime,
    retention_days: int,
) -> tuple[UUID, str]:
    """(id, model id) of `conversation_id` if it is one of the current user's conversations with
    `agent_name` (and exactly `configured_agent_id`) in the active organization; 404
    `conversation_not_found` otherwise. Its model is the one fixed at its creation (FR-18): read
    here, never changed (forge_app has no UPDATE on the model column). `trial_agent_id` (spec 015):
    the trial of the draft of this agent, found in no other way. `from_copilot` (spec 042): only one
    started from the browser copilot, whose link opens no other."""
    c = tables.conversations
    statement = (
        select(c.c.id, c.c.model_id)
        .where(c.c.id == conversation_id)
        .where(readable(ctx, now, retention_days))
        .where(c.c.trial_agent_id.is_not_distinct_from(trial_agent_id))
        .where(c.c.agent_name == agent_name)
        .where(c.c.configured_agent_id.is_not_distinct_from(configured_agent_id))
    )
    if from_copilot:
        statement = statement.where(c.c.from_copilot)
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise conversation_not_found()
    return row.id, row.model_id


async def is_automatic(db: RequestDb, conversation_id: UUID) -> bool:
    """Whether Forge chose the model of this conversation of the current user (spec 038)."""
    organization_id, user_id = _owner(db)
    c = tables.conversations
    statement = select(c.c.automatic).where(
        c.c.organization_id == organization_id, c.c.user_id == user_id, c.c.id == conversation_id
    )
    return bool((await db.connection.execute(statement)).scalar_one_or_none())


async def create(
    db: RequestDb,
    agent_name: str,
    model_id: str,
    now: datetime,
    *,
    knowledge_base_ids: Sequence[UUID] = (),
    configured_agent_id: UUID | None = None,
    trial_agent_id: UUID | None = None,
    tool_server_id: UUID | None = None,
    question: str | None = None,
    unasked_until: datetime | None = None,
    from_copilot: bool = False,
    automatic: bool = False,
) -> UUID:
    """A new conversation of the current user with `agent_name` in the active organization, made
    by the server, with `model_id` as its model for its whole life (FR-18). Called only once the
    model is decided (`model_gateway.decide`): a refused run creates nothing (FR-17).

    Spec 004 (FR-46): a RAG conversation records its bases, checked readable by the route, in the
    same transaction; they are fixed for its whole life (`forge_app` has neither UPDATE nor DELETE
    on `conversation_knowledge_bases`).

    Spec 017 (FR-3, FR-4): the first file creates it before any question, without a title, until
    `unasked_until`.

    Spec 009: a conversation with a configured agent records its id and ALL its bases, readable or
    not. If the agent was deleted meanwhile (foreign key), it answers as one that does not
    exist.

    Spec 038: `automatic`, Forge chose its model, and may use those of the other ranks."""
    organization_id, user_id = _owner(db)
    conversation_id = uuid4()
    statement = insert(tables.conversations).values(
        id=conversation_id,
        organization_id=organization_id,
        user_id=user_id,
        agent_name=agent_name,
        created_at=now,
        last_message_at=now,
        title=make_title(question) if question is not None else None,
        title_key=title_key(make_title(question)) if question is not None else None,
        model_id=model_id,
        configured_agent_id=configured_agent_id,
        trial_agent_id=trial_agent_id,
        tool_server_id=tool_server_id,
        had_tool_server=tool_server_id is not None,
        unasked_until=unasked_until,
        from_copilot=from_copilot,
        automatic=automatic,
    )
    try:
        await db.connection.execute(statement)
    except IntegrityError:
        if configured_agent_id is None:
            raise
        raise agent_not_found() from None
    if knowledge_base_ids:
        await db.connection.execute(
            insert(tables.conversation_knowledge_bases),
            [
                {
                    "organization_id": organization_id,
                    "conversation_id": conversation_id,
                    "user_id": user_id,
                    "knowledge_base_id": knowledge_base_id,
                }
                for knowledge_base_id in knowledge_base_ids
            ],
        )
    return conversation_id


async def require_alive(db: RequestDb, conversation_id: UUID) -> None:
    """Hold a key-share lock until this transaction commits, so deletion cannot race a write.
    `OrganizationSuspended` once the deletion of the organization is asked (spec 030)."""
    await organizations.require_open(db)
    organization_id, user_id = _owner(db)
    c = tables.conversations
    found = (
        await db.connection.execute(
            select(c.c.id)
            .where(
                c.c.id == conversation_id,
                c.c.organization_id == organization_id,
                c.c.user_id == user_id,
            )
            .with_for_update(key_share=True)
        )
    ).scalar_one_or_none()
    if found is None:
        raise ConversationGone()


async def touch(db: RequestDb, conversation_id: UUID, now: datetime) -> None:
    organization_id, user_id = _owner(db)
    c = tables.conversations
    changed = await db.connection.execute(
        update(c)
        .where(
            c.c.id == conversation_id,
            c.c.organization_id == organization_id,
            c.c.user_id == user_id,
        )
        .values(last_message_at=func.greatest(c.c.last_message_at, now))
    )
    if changed.rowcount == 0:
        raise conversation_not_found()


async def tool_server_of(db: RequestDb, conversation_id: UUID) -> tuple[UUID | None, bool]:
    organization_id, user_id = _owner(db)
    c = tables.conversations
    row = (
        await db.connection.execute(
            select(c.c.tool_server_id, c.c.had_tool_server).where(
                c.c.organization_id == organization_id,
                c.c.user_id == user_id,
                c.c.id == conversation_id,
            )
        )
    ).one_or_none()
    if row is None:
        raise conversation_not_found()
    return row.tool_server_id, row.had_tool_server


async def knowledge_bases_of(db: RequestDb, conversation_id: UUID) -> list[UUID]:
    """The bases a RAG conversation of the current user was started on (FR-46), fixed for its
    whole life; a base deleted since still counts (« N of M bases », AC-43)."""
    organization_id, user_id = _owner(db)
    b = tables.conversation_knowledge_bases
    statement = (
        select(b.c.knowledge_base_id)
        .where(b.c.conversation_id == conversation_id)
        .where(b.c.organization_id == organization_id)
        .where(b.c.user_id == user_id)
        .order_by(b.c.knowledge_base_id)
    )
    return list((await db.connection.execute(statement)).scalars().all())


@dataclass(frozen=True)
class PageKept:
    """All that Forge keeps of a page shared from a browser (spec 042, FR-23)."""

    site: str
    level: PageLevel


@dataclass(frozen=True)
class ConversationFiles:
    """The files attached to a conversation (spec 017), by their states and levels only: how many,
    how many are not read yet, and whether one is confidential (FR-19). A page shared from a
    browser (spec 042) is not a file, and is not kept, but its answers are: a confidential one makes
    the conversation `confidential` for good, and `pages` says that there was one."""

    total: int = 0
    not_ready: int = 0
    confidential: bool = False
    pages: bool = False
    immediate: int = 0  # read during their upload (spec 047): no vector ever finds them
    from_drive: int = 0  # taken from the person's Drive (spec 053): Google is asked again
    tables: int = 0  # those that Forge can calculate on (spec 048), once they are read

    @property
    def by_vector(self) -> bool:
        """Whether a file has to be searched like the documents of a base."""
        return self.total > self.immediate


NO_FILES: Final = ConversationFiles()


async def files_of(db: RequestDb, conversation_id: UUID) -> ConversationFiles:
    """The files that the current user attached to this conversation, whatever their state."""
    organization_id, user_id = _owner(db)
    d = tables.documents
    waiting = d.c.status.in_(("pending", "processing"))
    statement = (
        select(
            func.count().label("total"),
            func.count().filter(waiting).label("not_ready"),
            func.count().filter(d.c.attachment_level == "confidential").label("confidential"),
            func.count().filter(d.c.reading == "immediate").label("immediate"),
            func.count().filter(~search.not_from_drive()).label("from_drive"),
            func.count()
            .filter(d.c.status == "indexed", d.c.media_type.in_(search.TABLE_MEDIA))
            .label("tables"),
        )
        .select_from(d)
        .where(d.c.organization_id == organization_id)
        .where(d.c.uploaded_by == user_id)
        .where(d.c.conversation_id == conversation_id)
    )
    row = (await db.connection.execute(statement)).one()
    m = tables.conversation_messages
    levels = select(m.c.page_level).where(
        m.c.organization_id == organization_id,
        m.c.user_id == user_id,
        m.c.conversation_id == conversation_id,
        m.c.page_level.is_not(None),
    )
    pages = set((await db.connection.execute(levels.distinct())).scalars())
    return ConversationFiles(
        row.total,
        row.not_ready,
        row.confidential > 0 or "confidential" in pages,
        bool(pages),
        row.immediate,
        row.from_drive,
        row.tables,
    )


@dataclass(frozen=True)
class Discussion:
    """What a conversation with « Forge » holds (spec 040). `active`: its bases, without those that
    the person took out nor those of an agent it asked; `recorded`: all of them, on which what was
    said still depends. `confidential`: something confidential was read here, for good."""

    active: list[UUID]
    recorded: list[UUID]
    confidential: bool


async def discussion_of(db: RequestDb, conversation_id: UUID) -> Discussion | None:
    """None: the conversation is one with a single agent, as before the spec 040."""
    organization_id, user_id = _owner(db)
    c, b = tables.conversations, tables.conversation_knowledge_bases
    row = (
        await db.connection.execute(
            select(c.c.agent_name, c.c.confidential).where(
                c.c.organization_id == organization_id,
                c.c.user_id == user_id,
                c.c.id == conversation_id,
            )
        )
    ).one_or_none()
    if row is None or row.agent_name != FORGE:
        return None
    bases = (
        await db.connection.execute(
            select(b.c.knowledge_base_id, b.c.active)
            .where(
                b.c.organization_id == organization_id,
                b.c.user_id == user_id,
                b.c.conversation_id == conversation_id,
            )
            .order_by(b.c.knowledge_base_id)
        )
    ).all()
    return Discussion(
        [base.knowledge_base_id for base in bases if base.active],
        [base.knowledge_base_id for base in bases],
        row.confidential,
    )


async def holds_confidential(
    db: RequestDb, ctx: OrgContext, conversation_id: UUID, discussion: Discussion
) -> bool:
    """Whether what this discussion holds is confidential now (spec 040, FR-6): it was once, or
    a file is, or a base that it used since the beginning has become so. A base that the person can
    no longer read counts for nothing: what was said from it is not given back to a model."""
    if discussion.confidential or (await files_of(db, conversation_id)).confidential:
        return True
    readable = await knowledge_bases.readable_now(db, ctx, discussion.recorded)
    return knowledge_bases.confidential_scope(readable)


async def keep_scope(
    db: RequestDb,
    conversation_id: UUID,
    *,
    active: Sequence[UUID] | None = None,
    used: Sequence[UUID] = (),
    confidential: bool,
) -> None:
    """What a message changes of the discussion that it goes to (spec 040, FR-5, FR-6), with it, in
    its transaction. `active`: the bases that the person chose, all of them; None: unchanged.
    `used`: those of a shared agent, recorded without being searched by the other messages.
    `confidential`: the scope of this message is; it never goes back."""
    organization_id, user_id = _owner(db)
    c, b = tables.conversations, tables.conversation_knowledge_bases
    if confidential:
        await db.connection.execute(
            update(c)
            .where(
                c.c.id == conversation_id,
                c.c.organization_id == organization_id,
                c.c.user_id == user_id,
                c.c.confidential.is_(False),
            )
            .values(confidential=True)
        )
    chosen = set(active or ())
    rows = [
        {
            "organization_id": organization_id,
            "conversation_id": conversation_id,
            "user_id": user_id,
            "knowledge_base_id": base,
            "active": base in chosen,
        }
        for base in dict.fromkeys([*(active or ()), *used])
    ]
    if rows:
        await db.connection.execute(pg_insert(b).on_conflict_do_nothing(), rows)
    if active is not None:
        await db.connection.execute(
            update(b)
            .where(
                b.c.conversation_id == conversation_id,
                b.c.organization_id == organization_id,
                b.c.user_id == user_id,
                b.c.active != b.c.knowledge_base_id.in_(chosen),
            )
            .values(active=b.c.knowledge_base_id.in_(chosen))
        )


async def requests_of(db: RequestDb, conversation_id: UUID, limit: int) -> list[str]:
    """The last requests of the person in a discussion with « Forge », whatever their mode, the most
    recent first (spec 040): their own words, never an answer."""
    organization_id, user_id = _owner(db)
    question = tables.conversation_messages.alias("question")
    answer = tables.conversation_messages.alias("answer")
    asked = (
        select(question.c.content.label("request"), answer.c.created_at, answer.c.id)
        .join(
            answer,
            and_(
                answer.c.conversation_id == question.c.conversation_id,
                answer.c.seq == question.c.seq + 1,
            ),
        )
        .where(
            question.c.organization_id == organization_id,
            question.c.user_id == user_id,
            question.c.conversation_id == conversation_id,
            question.c.role == "user",
            answer.c.mode.is_not(None),
            answer.c.discarded.is_(False),
        )
    )
    planned = [
        select(plan.c.request, plan.c.created_at, plan.c.id).where(
            plan.c.organization_id == organization_id,
            plan.c.user_id == user_id,
            plan.c.conversation_id == conversation_id,
        )
        for plan in (tables.analyses, tables.missions)
    ]
    every = union_all(asked, *planned).subquery()
    statement = select(every.c.request).order_by(every.c.created_at.desc(), every.c.id).limit(limit)
    return list((await db.connection.execute(statement)).scalars())


async def request_of(db: RequestDb, conversation_id: UUID, answer_id: UUID) -> str:
    """The request that got this answer in a discussion of the person with « Forge », never the
    answer (spec 049, FR-10); 404 for any other."""
    request = await _request(db, conversation_id, answer_id)
    if request is None:
        raise conversation_not_found()
    return request


async def last_request(db: RequestDb, conversation_id: UUID) -> str | None:
    """The last one that got an answer, in the same discussions."""
    return await _request(db, conversation_id, None)


async def _request(db: RequestDb, conversation_id: UUID, answer_id: UUID | None) -> str | None:
    organization_id, user_id = _owner(db)
    question = tables.conversation_messages.alias("question")
    answer = tables.conversation_messages.alias("answer")
    statement = (
        select(question.c.content)
        .join(
            answer,
            and_(
                answer.c.conversation_id == question.c.conversation_id,
                answer.c.seq == question.c.seq + 1,
            ),
        )
        .where(
            question.c.organization_id == organization_id,
            question.c.user_id == user_id,
            question.c.conversation_id == conversation_id,
            question.c.role == "user",
            true() if answer_id is None else answer.c.id == answer_id,
            answer.c.mode.is_not(None),
            answer.c.discarded.is_(False),
        )
        .order_by(answer.c.seq.desc())
        .limit(1)
    )
    request: str | None = (await db.connection.execute(statement)).scalar_one_or_none()
    return request


async def mark_discarded(db: RequestDb, conversation_id: UUID, answer_ids: Sequence[UUID]) -> None:
    if not answer_ids:
        return
    organization_id, user_id = _owner(db)
    m = tables.conversation_messages
    await db.connection.execute(
        update(m)
        .where(
            m.c.organization_id == organization_id,
            m.c.user_id == user_id,
            m.c.conversation_id == conversation_id,
            m.c.role == "assistant",
            m.c.id.in_(answer_ids),
        )
        .values(discarded=True)
    )


async def history(
    db: RequestDb, conversation_id: UUID, turns: int, stopped: Sequence[UUID] = ()
) -> list[tuple[str, str]]:
    """The last `turns` exchanges of a RAG conversation of the current user, oldest first, as
    (question, displayed answer without its citation markers): what the model gets back (FR-62,
    plan « Conversations et mémoire »). An empty answer stays empty here (the prompt sends a fixed
    text instead). No passage, and no passage text exists in the memory anyway.

    `stopped` (spec 025, FR-29) comes from the client: the exchanges whose answer has one of these
    ids are left out, before the turns are counted. It is only one more condition on the rows of
    this conversation: any other id matches nothing."""
    organization_id, user_id = _owner(db)
    m = tables.conversation_messages
    answer = m.alias("stopped_answer")
    in_stopped_exchange = exists().where(
        answer.c.conversation_id == m.c.conversation_id,
        answer.c.organization_id == m.c.organization_id,
        answer.c.user_id == m.c.user_id,
        answer.c.role == "assistant",
        or_(answer.c.discarded.is_(True), answer.c.id.in_(stopped)),
        # The answer itself, or its question, always just before it (`append_exchange`).
        m.c.seq.in_([answer.c.seq, answer.c.seq - 1]),
    )
    statement = (
        select(m.c.seq, m.c.role, m.c.content)
        .where(m.c.conversation_id == conversation_id)
        .where(m.c.organization_id == organization_id)
        .where(m.c.user_id == user_id)
        .where(~in_stopped_exchange)
        .order_by(m.c.seq.desc())
        .limit(2 * turns)
    )
    rows = list(reversed((await db.connection.execute(statement)).all()))
    pairs: list[tuple[str, str]] = []
    for question, answer in zip(rows[::2], rows[1::2], strict=False):
        # Messages are appended by pairs (`append_exchange`): question at an even `seq`.
        if (question.role, answer.role) == ("user", "assistant"):
            pairs.append((question.content, strip_citation_markers(answer.content)))
    return pairs


def citation_reference(citation: Citation) -> dict[str, Any]:
    """What the memory keeps of a citation (FR-62): its number, its passage, document and base,
    and its address; never its text nor its document's name, read again when it is opened."""
    return {
        "n": citation.n,
        "chunk_id": str(citation.chunk_id),
        "document_id": str(citation.document_id),
        # Null: of a file attached to the conversation (spec 017).
        "knowledge_base_id": (
            None if citation.knowledge_base_id is None else str(citation.knowledge_base_id)
        ),
        "address": citation.address.model_dump(mode="json"),
    }


@dataclass(frozen=True)
class GivenBy:
    """Who gave an answer of a discussion with « Forge » (spec 040): its mode, its model and, for a
    shared agent, that agent; or the action that the person opened, in identifiers and closed words,
    without an answer."""

    mode: Literal["direct", "question", "agent", "action"]
    model_id: str | None = None
    agent_id: UUID | None = None
    action: dict[str, str] | None = None


def page_reference(excerpt: PageExcerpt) -> dict[str, Any]:
    """What the memory keeps of a citation of a page (spec 042, FR-23): its number."""
    return {"n": excerpt.n, "page": True}


# Serializes the writers of one conversation (two messages sent at once would take the same `seq`):
# a lock of the transaction, keyed by the conversation id (forge_app may not UPDATE, hence may not
# lock `conversations` FOR UPDATE).
_LOCK_CONVERSATION = text("SELECT pg_advisory_xact_lock(:key)")


def _lock_key(conversation_id: UUID) -> int:
    return int.from_bytes(conversation_id.bytes[:8], "big", signed=True)


async def append_exchange(
    db: RequestDb,
    conversation_id: UUID,
    *,
    question: str,
    answer: str,
    outcome: RagOutcome,
    citations: Sequence[Citation],
    partial_access: PartialAccess | None,
    now: datetime,
    answer_id: UUID | None = None,
    page: PageKept | None = None,
    page_excerpts: Sequence[PageExcerpt] = (),
    given_by: GivenBy | None = None,
    calculations: Sequence[KeptCalculation] = (),
) -> UUID:
    """Append one exchange of a RAG conversation of the current user (FR-61, FR-62): the question
    (`user`), then the displayed answer (`assistant`: verified, "" for `no_source` and
    `no_documents`) with its outcome, the references of its citations and its partial access.
    Returns the id of the answer's message (`RagResult.message_id`): `answer_id`, made by the server
    and told before the answer (spec 025), or a new one. The conversation was found or
    created for this user: RLS and the composite foreign key refuse any other.

    Spec 017 (FR-4): the first question of a conversation started by a file gives it its title, and
    it is no longer deleted after a day.

    Spec 042 (FR-23): of the page shared with the question, `page` (its site and its level) and the
    numbers of `page_excerpts` only.

    Spec 040: `given_by`, in a discussion with « Forge ». The exchange of an analysis or of a
    Mission has none: its plan tells its mode.

    Spec 048: `calculations`, what gives each one again, never a row of a file."""
    organization_id, user_id = _owner(db)
    m = tables.conversation_messages
    await db.connection.execute(_LOCK_CONVERSATION, {"key": _lock_key(conversation_id)})
    await require_alive(db, conversation_id)
    last = (
        await db.connection.execute(
            select(func.max(m.c.seq))
            .where(m.c.conversation_id == conversation_id)
            .where(m.c.organization_id == organization_id)
            .where(m.c.user_id == user_id)
        )
    ).scalar_one()
    seq = 0 if last is None else last + 1
    answer_id = answer_id or uuid4()
    common = {
        "organization_id": organization_id,
        "conversation_id": conversation_id,
        "user_id": user_id,
        "created_at": now,
    }
    await db.connection.execute(
        insert(m),
        [
            {
                **common,
                "id": uuid4(),
                "seq": seq,
                "role": "user",
                "content": question,
                "outcome": None,
                "citations": [],
                "partial_access": null(),  # SQL NULL; None would be the JSON `null`
                "page_site": None if page is None else page.site,
                "page_level": None if page is None else page.level,
                "mode": None,
                "model_id": None,
                "configured_agent_id": None,
                "action": null(),
                "calculations": [],
            },
            {
                **common,
                "id": answer_id,
                "seq": seq + 1,
                "role": "assistant",
                "content": answer,
                "outcome": outcome,
                "citations": sorted(
                    [
                        *map(citation_reference, citations),
                        *map(page_reference, page_excerpts),
                    ],
                    key=lambda reference: reference["n"],
                ),
                "partial_access": (
                    null() if partial_access is None else partial_access.model_dump()
                ),
                "page_site": None,
                "page_level": None,
                "mode": None if given_by is None else given_by.mode,
                "model_id": None if given_by is None else given_by.model_id,
                "configured_agent_id": None if given_by is None else given_by.agent_id,
                "action": null()
                if given_by is None or given_by.action is None
                else given_by.action,
                "calculations": [one.model_dump(mode="json") for one in calculations],
            },
        ],
    )
    await asked(db, conversation_id, question)
    return answer_id


async def asked(db: RequestDb, conversation_id: UUID, question: str) -> None:
    """The first question of a conversation started by a file gives it its title, and it is no
    longer deleted after a day (spec 017, FR-4); nothing for any other."""
    organization_id, user_id = _owner(db)
    c = tables.conversations
    title = make_title(question)
    await db.connection.execute(
        update(c)
        .where(c.c.id == conversation_id)
        .where(c.c.organization_id == organization_id)
        .where(c.c.user_id == user_id)
        .where(c.c.unasked_until.is_not(None))
        .values(
            unasked_until=None,
            title=func.coalesce(c.c.title, title),
            title_key=func.coalesce(c.c.title_key, title_key(title)),
        )
    )


def citation_not_found() -> ApiError:
    return ApiError(404, "citation_not_found", "Citation not found.")


async def _require_own(
    db: RequestDb, ctx: OrgContext, conversation_id: UUID, now: datetime, retention_days: int
) -> None:
    c = tables.conversations
    statement = select(c.c.id).where(c.c.id == conversation_id, readable(ctx, now, retention_days))
    if (await db.connection.execute(statement)).one_or_none() is None:
        raise conversation_not_found()


async def _stored_reference(
    db: RequestDb, conversation_id: UUID, message_id: UUID, n: int
) -> dict[str, Any]:
    """The reference `n` of the answer `message_id` of the current user's conversation
    (`citation_reference`); 404 `citation_not_found` for a message of another conversation, a
    question, a number the answer does not have, or that of a page, which is not kept (spec 042)."""
    organization_id, user_id = _owner(db)
    m = tables.conversation_messages
    statement = (
        select(m.c.citations)
        .where(m.c.id == message_id)
        .where(m.c.conversation_id == conversation_id)
        .where(m.c.organization_id == organization_id)
        .where(m.c.user_id == user_id)
        .where(m.c.role == "assistant")
        .where(m.c.discarded.is_(False))
    )
    citations = (await db.connection.execute(statement)).scalar_one_or_none()
    for reference in citations or []:
        if reference["n"] == n and "page" not in reference:
            found: dict[str, Any] = reference
            return found
    raise citation_not_found()


async def calculations_of(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    message_id: UUID,
    *,
    now: datetime,
    retention_days: int,
) -> list[KeptCalculation]:
    """What gives again the calculations of an answer of the current user (spec 048); none for a
    message of another conversation, or an answer that is not shown any more."""
    await _require_own(db, ctx, conversation_id, now, retention_days)
    organization_id, user_id = _owner(db)
    m = tables.conversation_messages
    statement = (
        select(m.c.calculations)
        .where(m.c.id == message_id)
        .where(m.c.conversation_id == conversation_id)
        .where(m.c.organization_id == organization_id)
        .where(m.c.user_id == user_id)
        .where(m.c.role == "assistant")
        .where(m.c.discarded.is_(False))
    )
    return read_calculations((await db.connection.execute(statement)).scalar_one_or_none() or ())


# Spec 006: whether the person may read a Drive file now (`drive_access.FileAccess`): its
# identifier and the rights copied from Drive; called once the request's connection is released.
DriveCheck = Callable[[str, Sequence[str], bool], Awaitable[bool]]


async def _passage_now(db: RequestDb, reference: dict[str, Any]) -> Any:
    """The referenced passage as it is now, with its document's name, if it still exists in an
    `indexed` document of the same base (the organization's: explicit filter, RLS underneath);
    None otherwise. Of a Drive document, its file, its path and the rights copied from Drive."""
    organization_id, _ = _owner(db)
    c, d, i = tables.chunks, tables.documents, tables.drive_items
    statement = (
        select(
            c.c.text,
            c.c.heading_path,
            c.c.page_start,
            c.c.page_end,
            c.c.location_kind,
            d.c.name,
            i.c.file_id,
            i.c.path,
            i.c.acl_emails,
            i.c.acl_uncertain,
        )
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
        .where(c.c.id == UUID(reference["chunk_id"]))
        .where(c.c.document_id == UUID(reference["document_id"]))
        .where(c.c.knowledge_base_id == UUID(reference["knowledge_base_id"]))
        .where(c.c.organization_id == organization_id)
        .where(d.c.status == "indexed")
    )
    return (await db.connection.execute(statement)).one_or_none()


async def _attachment_passage_now(
    db: RequestDb, conversation_id: UUID, reference: dict[str, Any]
) -> Any:
    """`_passage_now` for a file attached to a conversation (spec 017, FR-18): the passage only if
    it is of an `indexed` file of THIS conversation, attached by the current user."""
    organization_id, user_id = _owner(db)
    c, d = tables.chunks, tables.documents
    statement = (
        select(
            c.c.text,
            c.c.heading_path,
            c.c.page_start,
            c.c.page_end,
            c.c.location_kind,
            d.c.name,
            d.c.origin,
        )
        .select_from(
            c.join(d, and_(d.c.organization_id == c.c.organization_id, d.c.id == c.c.document_id))
        )
        .where(c.c.id == UUID(reference["chunk_id"]))
        .where(d.c.id == UUID(reference["document_id"]))
        .where(d.c.organization_id == organization_id)
        .where(d.c.conversation_id == conversation_id)
        .where(d.c.uploaded_by == user_id)
        .where(d.c.status == "indexed")
    )
    return (await db.connection.execute(statement)).one_or_none()


def _opened(
    n: int,
    reference: dict[str, Any],
    passage: Any,
    base: UUID | None,
    base_name: str | None,
    preview: SourcePreview | None,
) -> CitationView:
    path = getattr(passage, "path", None)
    return CitationView(
        status="available",
        preview=preview,
        citation=Citation(
            n=n,
            chunk_id=UUID(reference["chunk_id"]),
            document_id=UUID(reference["document_id"]),
            document_name=passage.name,
            knowledge_base_id=base,
            attachment=base is None,
            knowledge_base_name=base_name,
            address=PassageAddress.model_validate(
                {
                    "location_kind": passage.location_kind,
                    "page_start": passage.page_start,
                    "page_end": passage.page_end,
                    "heading_path": list(passage.heading_path),
                }
            ),
            text=passage.text,
            drive_path=None if path is None else list(path),
        ),
    )


async def open_citation(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    message_id: UUID,
    n: int,
    *,
    now: datetime,
    retention_days: int,
    drive_check: DriveCheck | None = None,
) -> CitationView:
    """Citation `n` of the answer `message_id` of the current user's conversation, checked again
    now (module docstring: access first, then the passage). Of a Drive document (spec 006,
    FR-48), the person must also be allowed to read its file now (`drive_check`, without it: no):
    `db` is then released before Google may be asked, and the refusal is « access removed ». The
    page of the passage comes with it when the person may see it (spec 028; never of Drive)."""
    await _require_own(db, ctx, conversation_id, now, retention_days)
    reference = await _stored_reference(db, conversation_id, message_id, n)
    if reference["knowledge_base_id"] is None:
        attached = await _attachment_passage_now(db, conversation_id, reference)
        if attached is None:
            return CitationView(status="document_deleted", citation=None)
        page = await previews.of_source(
            db, ctx, UUID(reference["document_id"]), attached.page_start
        )
        opened = _opened(n, reference, attached, None, None, page)
        if opened.citation is None or attached.origin is None:
            return opened
        origin = ORIGIN.validate_python(attached.origin)
        if isinstance(origin, DriveOrigin):  # spec 053: read with the person's own rights, now
            await db.release()
            if drive_check is None or not await drive_check(origin.file_id, (), True):
                return CitationView(status="access_removed", citation=None)
        return opened.model_copy(
            update={"citation": opened.citation.model_copy(update={"origin": origin})}
        )
    knowledge_base_id = UUID(reference["knowledge_base_id"])
    if not await knowledge_bases.readable_now(db, ctx, [knowledge_base_id]):
        await knowledge_bases.refuse_known_non_member(db, ctx, knowledge_base_id, now=now)
        return CitationView(status="access_removed", citation=None)
    passage = await _passage_now(db, reference)
    if passage is None:
        return CitationView(status="document_deleted", citation=None)
    base_name = await shown_sources.base_name(db, knowledge_base_id)
    if passage.file_id is not None:
        await db.release()
        allowed = drive_check is not None and await drive_check(
            passage.file_id, list(passage.acl_emails), passage.acl_uncertain
        )
        if not allowed:
            return CitationView(status="access_removed", citation=None)
        return _opened(n, reference, passage, knowledge_base_id, base_name, None)
    page = await previews.of_source(db, ctx, UUID(reference["document_id"]), passage.page_start)
    return _opened(n, reference, passage, knowledge_base_id, base_name, page)


def checkpoint_key(organization_id: UUID, user_id: UUID, conversation_id: UUID) -> str:
    """The LangGraph `thread_id` of a conversation: defence in depth, a faulty ownership check
    still could not land on the checkpoint of another user or organization."""
    return f"{organization_id}/{user_id}/{conversation_id}"


async def _legacy_titles(
    db: RequestDb,
    ctx: OrgContext,
    now: datetime,
    retention_days: int,
    first_assistant_question: Callable[[UUID], Awaitable[str | None]],
    conversation_id: UUID | None = None,
) -> None:
    c, m, a = tables.conversations, tables.conversation_messages, tables.analyses
    statement = select(c.c.id, c.c.agent_name).where(
        listed(ctx, now, retention_days), c.c.title.is_(None)
    )
    if conversation_id is not None:
        statement = statement.where(c.c.id == conversation_id)
    rows = (await db.connection.execute(statement)).all()
    for row in rows:
        if row.agent_name == "assistant":
            question = await first_assistant_question(row.id)
        elif row.agent_name == "analyst":
            question = (
                await db.connection.execute(
                    select(a.c.request)
                    .where(a.c.conversation_id == row.id)
                    .order_by(a.c.created_at, a.c.id)
                    .limit(1)
                )
            ).scalar_one_or_none()
        else:
            question = (
                await db.connection.execute(
                    select(m.c.content)
                    .where(m.c.conversation_id == row.id, m.c.role == "user")
                    .order_by(m.c.seq)
                    .limit(1)
                )
            ).scalar_one_or_none()
        title = make_title(question or "")
        await db.connection.execute(
            update(c)
            .where(c.c.id == row.id, c.c.title.is_(None), visible(ctx, now, retention_days))
            .values(title=title, title_key=title_key(title))
        )


def _entry(row: Any, agent_names: dict[UUID, str]) -> ConversationEntry:
    return ConversationEntry(
        id=row.id,
        title=row.title or "Sans titre",
        last_message_at=row.last_message_at,
        agent=AgentRef(
            kind=row.agent_name,
            name=agent_names.get(row.configured_agent_id) if row.configured_agent_id else None,
        ),
    )


async def _agent_names(db: RequestDb, ctx: OrgContext, rows: Sequence[Any]) -> dict[UUID, str]:
    if any(row.configured_agent_id is not None for row in rows):
        return {agent.id: agent.name for agent in await configured_agents.list_mine(db, ctx)}
    return {}


async def list_page(
    db: RequestDb,
    ctx: OrgContext,
    now: datetime,
    retention_days: int,
    query: ConversationQuery,
    first_assistant_question: Callable[[UUID], Awaitable[str | None]],
) -> ConversationPage:
    await _legacy_titles(db, ctx, now, retention_days, first_assistant_question)
    c = tables.conversations
    statement = select(
        c.c.id, c.c.title, c.c.agent_name, c.c.configured_agent_id, c.c.last_message_at
    ).where(listed(ctx, now, retention_days))
    for word in title_key(query.words).split():
        statement = statement.where(c.c.title_key.contains(word, autoescape=True))
    if query.after is not None:
        statement = statement.where(
            or_(
                c.c.last_message_at < query.after.last_message_at,
                and_(c.c.last_message_at == query.after.last_message_at, c.c.id < query.after.id),
            )
        )
    rows = (
        await db.connection.execute(
            statement.order_by(c.c.last_message_at.desc(), c.c.id.desc()).limit(51)
        )
    ).all()
    page = rows[:50]
    names = await _agent_names(db, ctx, page)
    entries = [_entry(row, names) for row in page]
    cursor = (
        HistoryCursor(last_message_at=entries[-1].last_message_at, id=entries[-1].id)
        if len(rows) > 50
        else None
    )
    count = (
        await db.connection.execute(
            select(func.count())
            .select_from(c)
            .where(
                owned_and_current(ctx, now, retention_days),
                c.c.trial_agent_id.is_(None),
                has_question(),
            )
        )
    ).scalar_one()
    return ConversationPage(
        entries=entries, next=cursor, retention_days=retention_days, deletable_count=count
    )


async def rename(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    title: str,
    now: datetime,
    retention_days: int,
) -> ConversationEntry:
    c = tables.conversations
    row = (
        await db.connection.execute(
            update(c)
            .where(c.c.id == conversation_id, visible(ctx, now, retention_days))
            .values(title=title, title_key=title_key(title))
            .returning(
                c.c.id, c.c.title, c.c.agent_name, c.c.configured_agent_id, c.c.last_message_at
            )
        )
    ).one_or_none()
    if row is None:
        raise conversation_not_found()
    return _entry(row, await _agent_names(db, ctx, [row]))


async def delete_for_departure(db: RequestDb, user_id: UUID) -> None:
    """Erase this member's conversations in the active organization before membership removal."""
    await db.connection.execute(select(func.app_delete_member_conversations(user_id)))


async def _attached_files(
    db: RequestDb, ctx: OrgContext, *which: ColumnElement[bool]
) -> list[UUID]:
    """The files the person attached to these conversations, which go with them (spec 017)."""
    d = tables.documents
    found = await db.connection.execute(
        select(d.c.id).where(
            d.c.organization_id == ctx.organization_id,
            d.c.uploaded_by == ctx.principal.user_id,
            d.c.conversation_id.is_not(None),
            *which,
        )
    )
    return list(found.scalars().all())


async def delete_one(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    store: OriginalStore,
    now: datetime,
    retention_days: int,
) -> None:
    """The conversation and all it holds, its files included (cascades); once committed, their
    originals (spec 017, FR-21; one still in use is left to the sweep of orphans, FR-22)."""
    c = tables.conversations
    files = await _attached_files(db, ctx, tables.documents.c.conversation_id == conversation_id)
    deleted = (
        await db.connection.execute(
            delete(c)
            .where(c.c.id == conversation_id, visible(ctx, now, retention_days))
            .returning(c.c.id)
        )
    ).scalar_one_or_none()
    if deleted is None:
        raise conversation_not_found()
    await db.release()
    await storage.delete_originals(store, ctx.organization_id, files)


async def delete_all(db: RequestDb, ctx: OrgContext, store: OriginalStore) -> int:
    """All the person's conversations in the organization, as `delete_one` does."""
    c = tables.conversations
    files = await _attached_files(db, ctx)
    deleted = await db.connection.execute(
        delete(c)
        .where(
            c.c.organization_id == ctx.organization_id,
            c.c.user_id == ctx.principal.user_id,
        )
        .returning(c.c.id)
    )
    count = len(deleted.scalars().all())
    await db.release()
    await storage.delete_originals(store, ctx.organization_id, files)
    return count
