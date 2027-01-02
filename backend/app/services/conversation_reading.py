"""Reconstruct the visible exchanges without exposing checkpoint internals (spec 014)."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from sqlalchemy import and_, func, literal, select, true, union_all

from app.agents.checkpoints import conversation_checkpointer, kept_messages
from app.agents.rag.citations import strip_citation_markers
from app.agents.registry import AgentRegistry
from app.core.authz import OrgContext
from app.core.config import Settings
from app.core.llm import stopped_by_maximum
from app.core.llm.catalog import Catalog, ModelEntry
from app.db import tables
from app.db.context import RequestDb
from app.schemas.analyses import AnalysisLimit
from app.schemas.calculations import KeptCalculation, read_calculations
from app.schemas.conversations import (
    AskedAgent,
    Continuation,
    ConversationBases,
    ConversationView,
    Exchange,
    ExchangePage,
    MessageMode,
    PastAction,
    ShownPastAnswer,
    UnavailablePastAnswer,
)
from app.schemas.missions import MissionView
from app.schemas.models import ModelRef
from app.schemas.outside import KeptOutside, OutsideItem, OutsideUse
from app.schemas.search import CitedSource
from app.schemas.web import WebUse
from app.services import (
    analyses,
    configured_agents,
    conversations,
    galleries,
    knowledge_bases,
    missions,
    regular_tasks,
)
from app.services.answer_access import AnswerReferences, CitationRef, SourceKey, check_answers
from app.services.answer_blocks import blocks_of, direct_blocks
from app.services.calculations import refs_of
from app.services.drive_access import CheckBounds, CheckBudget, FileAccess
from app.services.model_gateway import ModelChooser


def _assistant_exchange(
    position: int, question: HumanMessage, replies: list[BaseMessage], before: Sequence[Exchange]
) -> Exchange:
    last = replies[-1] if replies else None
    if isinstance(last, AIMessage) and not last.tool_calls and not last.invalid_tool_calls:
        text = "".join(str(message.text) for message in replies if isinstance(message, AIMessage))
        asked = "\n".join([*(one.question or "" for one in before), str(question.text)])
        answer = ShownPastAnswer(
            text=text,
            outcome=None,
            citations=[],
            message_id=None,
            blocks=[*direct_blocks(text, asked, stopped_by_maximum(last))],
            limits=[],
        )
        return Exchange(position=position, question=str(question.text), answer=answer)
    return Exchange(
        position=position,
        question=str(question.text),
        answer=UnavailablePastAnswer(status="stopped"),
    )


def assistant_turns(messages: Sequence[BaseMessage]) -> list[Exchange]:
    """A turn starts with a real user question; only a completed answer supplies text."""
    exchanges: list[Exchange] = []
    question: HumanMessage | None = None
    replies: list[BaseMessage] = []
    for message in messages:
        if message.additional_kwargs.get("lc_source") == "summarization":
            continue
        if isinstance(message, HumanMessage):
            if question is not None:
                exchanges.append(_assistant_exchange(len(exchanges), question, replies, exchanges))
            question = message
            replies = []
        elif question is not None:
            replies.append(message)
    if question is not None:
        exchanges.append(_assistant_exchange(len(exchanges), question, replies, exchanges))
    return exchanges


async def read_assistant(
    settings: Settings,
    registry: AgentRegistry,
    organization_id: UUID,
    user_id: UUID,
    conversation_id: UUID,
) -> list[Exchange]:
    graph = registry.reader("assistant")
    config = {"configurable": {"thread_id": f"{organization_id}/{user_id}/{conversation_id}"}}
    async with conversation_checkpointer(settings, organization_id, user_id) as saver:
        messages = await kept_messages(graph.copy(update={"checkpointer": saver}), config)
    return assistant_turns(messages)


async def first_assistant_question(
    settings: Settings,
    registry: AgentRegistry,
    organization_id: UUID,
    user_id: UUID,
    conversation_id: UUID,
) -> str | None:
    exchanges = await read_assistant(settings, registry, organization_id, user_id, conversation_id)
    return exchanges[0].question if exchanges else None


PAGE_SIZE = 20


@dataclass(frozen=True)
class StoredExchange:
    position: int
    question: str
    answer: Any | None
    references: AnswerReferences | None  # None: the answer is not shown any more
    limits: Sequence[AnalysisLimit]
    page_site: str | None = None  # spec 042
    mission: MissionView | None = None  # spec 033
    calculations: Sequence[KeptCalculation] = ()  # spec 035
    web: WebUse | None = None  # spec 037
    outside: KeptOutside | None = None  # spec 044
    confidential: bool = False  # spec 044: the mark that the result was kept with
    given: "Given | None" = None  # spec 040


@dataclass(frozen=True)
class Given:
    """How a message of a discussion with « Forge » was answered (spec 040)."""

    mode: MessageMode
    model_id: str | None
    agent_id: UUID | None = None
    action: dict[str, str] | None = None


def _source(reference: dict[str, Any], conversation_id: UUID) -> SourceKey:
    """The source of a stored reference: of a base or, without one, of a file attached to the
    conversation of the answer (spec 017)."""
    document_id, chunk_id = UUID(reference["document_id"]), UUID(reference["chunk_id"])
    if reference["knowledge_base_id"] is None:
        return SourceKey(None, document_id, chunk_id, conversation_id)
    return SourceKey(UUID(reference["knowledge_base_id"]), document_id, chunk_id)


def _references(
    citations: list[dict[str, Any]],
    conversation_id: UUID,
    documents: tuple[SourceKey, ...] = (),
) -> AnswerReferences | None:
    try:
        refs = tuple(
            CitationRef(ref["n"], _source(ref, conversation_id))
            for ref in citations
            if "page" not in ref
        )
    except (ValueError, KeyError, TypeError):
        return None
    return AnswerReferences(refs, documents)


async def _rag_page(
    db: RequestDb,
    conversation_id: UUID,
    before: int | None,
    limit: int = PAGE_SIZE + 1,
    stopped: Sequence[UUID] = (),
    only: Sequence[UUID] | None = None,
) -> list[StoredExchange]:
    """`only`: the exchanges of these answers."""
    m = tables.conversation_messages
    question, answer = m.alias("question"), m.alias("answer")
    statement = (
        select(
            question.c.seq.label("position"),
            question.c.content.label("question"),
            question.c.page_site,
            answer.c.id,
            answer.c.content,
            answer.c.outcome,
            answer.c.citations,
            answer.c.mode,
            answer.c.model_id,
            answer.c.configured_agent_id,
            answer.c.action,
            answer.c.calculations,
        )
        .select_from(
            question.join(
                answer,
                and_(
                    answer.c.conversation_id == question.c.conversation_id,
                    answer.c.seq == question.c.seq + 1,
                    answer.c.role == "assistant",
                    answer.c.discarded.is_(False),
                    answer.c.id.not_in(stopped),
                ),
            )
        )
        .where(question.c.conversation_id == conversation_id, question.c.role == "user")
    )
    if before is not None:
        statement = statement.where(question.c.seq < before)
    if only is not None:
        statement = statement.where(answer.c.id.in_(only))
    rows = (
        await db.connection.execute(statement.order_by(question.c.seq.desc()).limit(limit))
    ).all()
    return [
        StoredExchange(
            row.position,
            row.question,
            row,
            _references(row.citations, conversation_id),
            [],
            row.page_site,
            calculations=read_calculations(row.calculations),
            given=None
            if row.mode is None
            else Given(row.mode, row.model_id, row.configured_agent_id, row.action),
        )
        for row in rows
    ]


async def _shown_rag_page(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    before: int | None,
    limit: int = PAGE_SIZE + 1,
    stopped: Sequence[UUID] = (),
    only: Sequence[UUID] | None = None,
) -> list[StoredExchange]:
    """`_rag_page`, without the text of an answer with no citation, written from a page (spec 042)
    or directly after other answers (spec 040), once a base of the conversation is out of reach:
    nothing says what it took from it."""
    stored = await _rag_page(db, conversation_id, before, limit, stopped, only)
    if not any(turn.answer.outcome == "unsourced" for turn in stored if turn.answer is not None):
        return stored
    recorded = await conversations.knowledge_bases_of(db, conversation_id)
    if len(await knowledge_bases.readable_now(db, ctx, recorded)) == len(recorded):
        return stored
    return [
        replace(turn, references=None)
        if turn.answer is not None
        and turn.answer.outcome == "unsourced"
        and turn.answer.mode != "action"
        else turn
        for turn in stored
    ]


async def _analyst_page(
    db: RequestDb,
    conversation_id: UUID,
    before: int | None,
    limit: int = PAGE_SIZE + 1,
    only: UUID | None = None,
    which: Sequence[UUID] | None = None,
) -> list[StoredExchange]:
    """`only`: the exchange of this answer alone. `which`: those of these analyses."""
    a, m, d = tables.analyses, tables.conversation_messages, tables.analysis_documents
    ranked = (
        select(
            a.c.id,
            a.c.request,
            a.c.status,
            a.c.message_id,
            a.c.limits,
            a.c.model_id,
            (func.row_number().over(order_by=(a.c.created_at, a.c.id)) - 1).label("position"),
        )
        .where(a.c.conversation_id == conversation_id)
        .subquery()
    )
    statement = select(
        ranked.c.id.label("analysis_id"),
        ranked.c.request.label("question"),
        ranked.c.position,
        ranked.c.limits,
        ranked.c.model_id,
        m.c.id,
        m.c.content,
        m.c.outcome,
        m.c.citations,
    ).select_from(
        ranked.outerjoin(
            m,
            and_(
                ranked.c.status.in_(("completed", "empty")),
                m.c.id == ranked.c.message_id,
                m.c.conversation_id == conversation_id,
                m.c.role == "assistant",
                m.c.discarded.is_(False),
            ),
        )
    )
    if before is not None:
        statement = statement.where(ranked.c.position < before)
    if only is not None:
        statement = statement.where(ranked.c.message_id == only)
    if which is not None:
        statement = statement.where(ranked.c.id.in_(which))
    rows = (
        await db.connection.execute(statement.order_by(ranked.c.position.desc()).limit(limit))
    ).all()
    ids = [row.analysis_id for row in rows if row.id is not None]
    by_analysis: dict[UUID, list[SourceKey]] = {}
    if ids:
        for doc in await db.connection.execute(
            select(d.c.analysis_id, d.c.knowledge_base_id, d.c.document_id).where(
                d.c.analysis_id.in_(ids), d.c.reading.in_(("full", "partial"))
            )
        ):
            by_analysis.setdefault(doc.analysis_id, []).append(
                SourceKey(doc.knowledge_base_id, doc.document_id)
            )
    return [
        StoredExchange(
            row.position,
            row.question,
            row if row.id is not None else None,
            _references(row.citations, conversation_id, tuple(by_analysis.get(row.analysis_id, [])))
            if row.id is not None
            else None,
            list(row.limits),
            given=Given("analysis", row.model_id),
        )
        for row in rows
    ]


async def _mission_page(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    before: int | None,
    now: datetime,
    only: UUID | None = None,
    which: Sequence[UUID] | None = None,
    limit: int = PAGE_SIZE + 1,
) -> list[StoredExchange]:
    """One exchange for each message that prepared something (spec 033). The result is shown only
    if every document read is still readable, as for an analysis. `only`: that of this answer;
    `which`: those of these Missions."""
    t, m, c = tables.missions, tables.conversation_messages, tables.conversations
    position = (func.row_number().over(order_by=(t.c.created_at, t.c.id)) - 1).label("position")
    ranked = select(t, position).where(t.c.conversation_id == conversation_id).subquery()
    statement = (
        select(
            ranked,
            *missions.model_of(ranked),
            m.c.id.label("answer_id"),
            m.c.content,
            m.c.outcome,
            m.c.citations,
        )
        .select_from(ranked.join(c, c.c.id == ranked.c.conversation_id))
        .outerjoin(
            m,
            and_(
                ranked.c.status == "completed",
                m.c.id == ranked.c.message_id,
                m.c.conversation_id == conversation_id,
                m.c.role == "assistant",
                m.c.discarded.is_(False),
            ),
        )
        .order_by(ranked.c.position.desc())
        .limit(limit)
    )
    if before is not None:
        statement = statement.where(ranked.c.position < before)
    if only is not None:
        statement = statement.where(ranked.c.message_id == only)
    if which is not None:
        statement = statement.where(ranked.c.id.in_(which))
    rows = (await db.connection.execute(statement)).all()
    recorded = await conversations.knowledge_bases_of(db, conversation_id)
    readable = await knowledge_bases.readable_now(db, ctx, recorded)
    names = {base.knowledge_base_id: base.name for base in readable}
    origins = await regular_tasks.origins(db, [row.id for row in rows])
    stored = []
    for row in rows:
        answer = None if row.answer_id is None else _Answer(row)
        read = tuple(
            SourceKey(UUID(one["knowledge_base_id"]), UUID(one["document_id"]))
            for one in row.readings
            if one["reading"] != "unread"
        )
        stored.append(
            StoredExchange(
                row.position,
                row.request,
                answer,
                None if answer is None else _references(row.citations, conversation_id, read),
                row.limits,
                mission=missions.view(
                    missions.from_row(row), names, now=now, is_regular=row.id in origins
                ),
                calculations=read_calculations(row.calculations),
                web=missions.read_web(row.web),
                outside=missions.read_outside(row.outside),
                confidential=row.label == "private_confidential",
                given=Given("mission", row.used_model_id),
            )
        )
    return stored


class _Answer:
    """The answer of a Mission, as `_checked_page` reads those of the other agents."""

    def __init__(self, row: Any) -> None:
        self.id, self.content = row.answer_id, row.content
        self.outcome, self.citations = row.outcome, row.citations


async def _forge_page(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    before: int | None,
    now: datetime,
    limit: int = PAGE_SIZE + 1,
    stopped: Sequence[UUID] = (),
    actions: bool = True,
) -> list[StoredExchange]:
    """The exchanges of a discussion with « Forge » (spec 040, FR-1), whatever their mode, the most
    recent first: their order comes from one query, and each kind is then read, and checked, as in
    a conversation of its own. An answer that was discarded keeps its place.
    `actions`: with the screens that were opened, which answered nothing."""
    m, a, t = tables.conversation_messages, tables.analyses, tables.missions
    every = union_all(
        select(
            literal("message").label("kind"),
            m.c.id,
            m.c.created_at,
            and_(
                m.c.discarded.is_(False),
                m.c.id.not_in(stopped),
                true() if actions else m.c.mode != "action",
            ).label("kept"),
        ).where(m.c.conversation_id == conversation_id, m.c.mode.is_not(None)),
        *(
            select(literal(kind), plan.c.id, plan.c.created_at, true()).where(
                plan.c.conversation_id == conversation_id
            )
            for kind, plan in (("analysis", a), ("mission", t))
        ),
    ).subquery()
    position = (func.row_number().over(order_by=(every.c.created_at, every.c.id)) - 1).label(
        "position"
    )
    ranked = select(every, position).subquery()
    statement = select(ranked).where(ranked.c.kept).order_by(ranked.c.position.desc()).limit(limit)
    if before is not None:
        statement = statement.where(ranked.c.position < before)
    rows = (await db.connection.execute(statement)).all()
    ids = {
        kind: [row.id for row in rows if row.kind == kind]
        for kind in ("message", "analysis", "mission")
    }
    found: dict[UUID, StoredExchange] = {}
    # Each reader gives its exchanges the most recent first, as `ids` are.
    if ids["message"]:
        turns = await _shown_rag_page(
            db, ctx, conversation_id, None, len(rows), only=ids["message"]
        )
        found |= {turn.answer.id: turn for turn in turns if turn.answer is not None}
    if ids["analysis"]:
        turns = await _analyst_page(db, conversation_id, None, len(rows), which=ids["analysis"])
        found |= dict(zip(ids["analysis"], turns, strict=True))
    if ids["mission"]:
        turns = await _mission_page(
            db, ctx, conversation_id, None, now, which=ids["mission"], limit=len(rows)
        )
        found |= dict(zip(ids["mission"], turns, strict=True))
    return [replace(found[row.id], position=row.position) for row in rows]


async def unchecked_history(
    db: RequestDb, ctx: OrgContext, conversation_id: UUID, turns: int, now: datetime
) -> list[tuple[str, str]]:
    """What `checked_history` would give of a discussion with « Forge », at the most: without the
    live checks of Drive, hence for a size only. Never shown, nor given to a model."""
    stored = await _forge_page(db, ctx, conversation_id, None, now, turns, actions=False)
    return [
        (turn.question, "" if turn.answer is None else turn.answer.content)
        for turn in reversed(stored)
    ]


async def checked_history(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    turns: int,
    access: FileAccess,
    budget: CheckBudget,
    *,
    analyst: bool = False,
    forge: datetime | None = None,
    bounds: CheckBounds | None = None,
    stopped: Sequence[UUID] = (),
) -> list[tuple[str, str | None]]:
    """The last `turns` exchanges, oldest first, each answer checked again as if the person opened
    it. `forge`: now, for a discussion with « Forge », whose modes are mixed (spec 040)."""
    if forge is not None:
        stored = await _forge_page(
            db, ctx, conversation_id, None, forge, turns, stopped, actions=False
        )
    elif analyst:
        stored = await _analyst_page(db, conversation_id, None, turns)
    else:
        stored = await _shown_rag_page(db, ctx, conversation_id, None, turns, stopped)
    sources = await check_answers(
        db,
        ctx,
        [turn.references or AnswerReferences() for turn in stored],
        access,
        budget=budget,
        bounds=bounds,
    )
    return list(
        reversed(
            [
                (
                    turn.question,
                    strip_citation_markers(turn.answer.content)
                    if turn.answer is not None
                    and turn.references is not None
                    and citations is not None
                    else None,
                )
                for turn, citations in zip(stored, sources, strict=True)
            ]
        )
    )


def _answered_pages(turn: StoredExchange) -> list[galleries.CitedPage]:
    if turn.answer is None or turn.references is None or turn.answer.outcome != "answered":
        return []
    return galleries.stored_pages(turn.answer.citations)


async def _agents_asked(
    db: RequestDb, ctx: OrgContext, turns: Sequence[StoredExchange]
) -> dict[UUID, str]:
    """The names of the shared agents that answered, those that the person may still use."""
    if all(turn.given is None or turn.given.agent_id is None for turn in turns):
        return {}
    return {agent.id: agent.name for agent in await configured_agents.list_mine(db, ctx)}


async def _checked_page(
    db: RequestDb,
    ctx: OrgContext,
    stored: list[StoredExchange],
    access: FileAccess,
    catalog: Catalog | None = None,
) -> ExchangePage:
    """`catalog`: of a discussion with « Forge », each exchange then says how it was answered."""
    subset = stored[:PAGE_SIZE]
    agents = {} if catalog is None else await _agents_asked(db, ctx, subset)
    # Before the live checks of Drive, which release the connection.
    images = await galleries.of_answers(db, ctx, [_answered_pages(turn) for turn in subset])
    sources = await check_answers(
        db, ctx, [turn.references or AnswerReferences() for turn in subset], access
    )
    result: list[Exchange] = []
    for turn, citations, gallery in zip(subset, sources, images, strict=True):
        opened = turn.given is not None and turn.given.mode == "action"
        if turn.answer is None or opened:
            answer: ShownPastAnswer | UnavailablePastAnswer = UnavailablePastAnswer(status="none")
        elif turn.references is None or citations is None:
            answer = UnavailablePastAnswer(status="hidden")
        else:
            answer = ShownPastAnswer(
                text=turn.answer.content,
                outcome=turn.answer.outcome,
                message_id=turn.answer.id,
                limits=list(turn.limits),
                citations=[
                    CitedSource.model_validate(citation.model_dump(exclude={"text"}))
                    for citation in citations
                ],
                blocks=[
                    *blocks_of(
                        turn.answer.content,
                        citations,
                        turn.answer.outcome,
                        False,
                        {one.n: one.right for one in turn.calculations},
                        _extracts(turn),
                    ),
                    *(
                        direct_blocks(turn.answer.content, _asked(subset, turn), False)
                        if turn.given is not None and turn.given.mode == "direct"
                        else []
                    ),
                    *gallery,
                ],
                page_sources=[ref["n"] for ref in turn.answer.citations if "page" in ref],
                calculations=refs_of(turn.calculations),
                web=turn.web,
                outside=_outside(turn.outside),
            )
        result.append(
            Exchange(
                position=turn.position,
                question=turn.question,
                answer=answer,
                page_site=turn.page_site,
                mission=turn.mission,
                **_given(turn.given, catalog, agents),
            )
        )
    return ExchangePage(exchanges=list(reversed(result)), has_older=len(stored) > PAGE_SIZE)


def _asked(turns: Sequence[StoredExchange], turn: StoredExchange) -> str:
    """What the person wrote until then, in the page that is read."""
    return "\n".join(one.question or "" for one in turns if one.position <= turn.position)


def _extracts(turn: StoredExchange) -> dict[int, str]:
    """What the pages of the web and the external tools said, by their number."""
    pages = [] if turn.web is None else turn.web.sources
    tools = [] if turn.outside is None else turn.outside.tools
    return {one.n: one.extract for one in pages} | {one.n: one.extract for one in tools}


def _outside(kept: KeptOutside | None) -> OutsideUse | None:
    """Neither a subject nor a title: they are read at Google, when the person opens the source."""
    if kept is None:
        return None
    return OutsideUse(
        items=[OutsideItem(n=one.n, source=one.source, item_id=one.item_id) for one in kept.items],
        tools=kept.tools,
        not_sent=kept.not_sent,
    )


def _given(given: Given | None, catalog: Catalog | None, agents: dict[UUID, str]) -> dict[str, Any]:
    if given is None or catalog is None:
        return {}
    agent = given.agent_id if given.agent_id in agents else None
    return {
        "mode": given.mode,
        "model": None if given.model_id is None else _model_ref(catalog, given.model_id),
        "agent": AskedAgent(id=agent, name=None if agent is None else agents[agent])
        if given.mode == "agent"
        else None,
        "action": None
        if given.action is None
        else PastAction(kind=given.action["kind"], screen=given.action.get("screen")),  # type: ignore[arg-type]
    }


def _model_ref(catalog: Catalog, model_id: str) -> ModelRef:
    model = catalog.require(model_id)
    return ModelRef(id=model.id, display_name=model.display_name, provider=model.provider)


async def _history_row(
    db: RequestDb, ctx: OrgContext, conversation_id: UUID, now: datetime, retention_days: int
) -> Any:
    c = tables.conversations
    row = (
        await db.connection.execute(
            select(c).where(
                c.c.id == conversation_id, conversations.listed(ctx, now, retention_days)
            )
        )
    ).one_or_none()
    if row is None:
        raise conversations.conversation_not_found()
    return row


@dataclass(frozen=True)
class PastResult:
    """A result of the Analyst or of a Mission, read again with the rights of the moment. `answer`:
    None when something that it says is out of reach. `slides`: its plan is a presentation."""

    agent_name: str
    answer: ShownPastAnswer | None
    incomplete: bool
    slides: bool
    knowledge_base_ids: Sequence[UUID]
    confidential: bool = False  # spec 044: its mark, once a Mission is over


async def read_result(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    message_id: UUID,
    now: datetime,
    retention_days: int,
    access: FileAccess,
) -> PastResult:
    """The result that the current person got with this answer (spec 036, FR-13); 404
    `conversation_not_found` for anything else. Gives the connection back."""
    row = await _history_row(db, ctx, conversation_id, now, retention_days)
    stored: list[StoredExchange] = []
    if row.agent_name in (analyses.AGENT_NAME, conversations.FORGE):
        stored = await _analyst_page(db, row.id, None, only=message_id)
    if row.agent_name in (missions.AGENT_NAME, conversations.FORGE) and not stored:
        stored = await _mission_page(db, ctx, row.id, None, now, only=message_id)
    turn = stored[0] if stored else None
    if turn is None or turn.answer is None or turn.answer.outcome != "answered":
        raise conversations.conversation_not_found()
    recorded = await conversations.knowledge_bases_of(db, row.id)
    incomplete = (
        await analyses.is_incomplete(db, message_id)
        if turn.mission is None
        else turn.mission.ending != "complete"
    )
    (shown,) = (await _checked_page(db, ctx, [turn], access)).exchanges
    if not db.connection.closed:
        await db.release()
    return PastResult(
        agent_name=analyses.AGENT_NAME if turn.mission is None else missions.AGENT_NAME,
        answer=shown.answer if isinstance(shown.answer, ShownPastAnswer) else None,
        incomplete=incomplete,
        slides=turn.mission is not None and turn.mission.slides,
        knowledge_base_ids=recorded,
        confidential=turn.confidential,
    )


async def _exchanges(
    db: RequestDb,
    ctx: OrgContext,
    row: Any,
    before: int | None,
    now: datetime,
    settings: Settings,
    registry: AgentRegistry,
    access: FileAccess,
    catalog: Catalog,
) -> ExchangePage:
    if row.agent_name == conversations.FORGE:
        page = await _forge_page(db, ctx, row.id, before, now)
        return await _checked_page(db, ctx, page, access, catalog)
    if row.agent_name == missions.AGENT_NAME:
        return await _checked_page(
            db, ctx, await _mission_page(db, ctx, row.id, before, now), access
        )
    if row.agent_name == "assistant":
        turns = await read_assistant(
            settings, registry, ctx.organization_id, ctx.principal.user_id, row.id
        )
        eligible = [turn for turn in turns if before is None or turn.position < before]
        return ExchangePage(exchanges=eligible[-PAGE_SIZE:], has_older=len(eligible) > PAGE_SIZE)
    stored = (
        await _analyst_page(db, row.id, before)
        if row.agent_name == "analyst"
        else await _shown_rag_page(db, ctx, row.id, before)
    )
    return await _checked_page(db, ctx, stored, access)


async def _forge_bases(db: RequestDb, ctx: OrgContext, conversation_id: UUID) -> ConversationBases:
    """The bases that a discussion with « Forge » searches now (spec 040, FR-5)."""
    discussion = await conversations.discussion_of(db, conversation_id)
    active = [] if discussion is None else discussion.active
    readable = await knowledge_bases.readable_now(db, ctx, active)
    shown = "knowledge_bases:use" in ctx.permissions
    return ConversationBases(
        readable=len(readable),
        total=len(active),
        names=[base.name for base in readable] if shown else None,
        ids=[base.knowledge_base_id for base in readable] if shown else None,
    )


def _forge_continues(registry: AgentRegistry) -> Continuation:
    """Each message chooses its own model: that of the first one closes nothing (spec 040, FR-2)."""
    possible = registry.spec("assistant") is not None
    return Continuation(possible=possible, reason=None if possible else "agent_unavailable")


async def _header(
    db: RequestDb,
    ctx: OrgContext,
    row: Any,
    catalog: Catalog,
    registry: AgentRegistry,
    choose: ModelChooser,
) -> tuple[ModelRef, ConversationBases | None, Continuation]:
    reference = _model_ref(catalog, row.model_id)
    if row.agent_name == conversations.FORGE:
        return reference, await _forge_bases(db, ctx, row.id), _forge_continues(registry)
    bases = None
    confidential = False
    agent_id = row.configured_agent_id
    name = row.agent_name
    if name in ("rag", "configured"):
        recorded = await conversations.knowledge_bases_of(db, row.id)
        readable = await knowledge_bases.readable_now(db, ctx, recorded)
        bases = ConversationBases(
            readable=len(readable),
            total=len(recorded),
            names=[base.name for base in readable]
            if "knowledge_bases:use" in ctx.permissions
            else None,
        )
        if name == "configured":
            names = await conversations._agent_names(db, ctx, [row])
            if agent_id is None or agent_id not in names:
                return reference, bases, Continuation(possible=False, reason="agent_unavailable")
            # A configured agent's current scope excludes unplugged bases.
            configuration = await configured_agents.run_configuration(db, ctx, agent_id)
            scope = set(configuration.knowledge_base_ids)
            readable = [base for base in readable if base.knowledge_base_id in scope]
            name = configuration.kind
        files = await conversations.files_of(db, row.id)
        if row.from_copilot and not recorded and not files.total:
            # Spec 042: about the pages of a browser alone, which Forge does not have.
            return reference, bases, Continuation(possible=False, reason="page_only")
        confidential = files.confidential or any(base.level == "confidential" for base in readable)
    elif name == "assistant" and row.tool_server_id is not None:
        server = tables.tool_servers
        level = (
            await db.connection.execute(
                select(server.c.level).where(
                    server.c.id == row.tool_server_id,
                    server.c.organization_id == ctx.organization_id,
                )
            )
        ).scalar_one_or_none()
        confidential = level == "confidential"
    if registry.spec(name) is None:
        return reference, bases, Continuation(possible=False, reason="agent_unavailable")
    decision = await choose(db, name, row.model_id, confidential=confidential)
    possible = isinstance(decision, ModelEntry)
    return (
        reference,
        bases,
        Continuation(possible=possible, reason=None if possible else "model_unavailable"),
    )


async def open_history(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    now: datetime,
    settings: Settings,
    registry: AgentRegistry,
    catalog: Catalog,
    access: FileAccess,
    choose: ModelChooser,
) -> ConversationView:
    """`choose`: the decision of the model, given by the agent routes, its only callers."""
    row = await _history_row(db, ctx, conversation_id, now, settings.conversation_retention_days)
    if row.title is None:

        async def first_question(thread: UUID) -> str | None:
            return await first_assistant_question(
                settings, registry, ctx.organization_id, ctx.principal.user_id, thread
            )

        await conversations._legacy_titles(
            db, ctx, now, settings.conversation_retention_days, first_question, conversation_id
        )
        row = await _history_row(
            db, ctx, conversation_id, now, settings.conversation_retention_days
        )
    entry = conversations._entry(row, await conversations._agent_names(db, ctx, [row]))
    model, bases, continuation = await _header(db, ctx, row, catalog, registry, choose)
    page = await _exchanges(db, ctx, row, None, now, settings, registry, access, catalog)
    return ConversationView(
        **entry.model_dump(),
        configured_agent_id=row.configured_agent_id if continuation.possible else None,
        model=model,
        automatic=row.automatic,
        knowledge_bases=bases,
        confidential=row.confidential,
        continuation=continuation,
        exchanges=page.exchanges,
        has_older=page.has_older,
    )


async def older_exchanges(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    before: int,
    now: datetime,
    settings: Settings,
    registry: AgentRegistry,
    access: FileAccess,
    catalog: Catalog,
) -> ExchangePage:
    row = await _history_row(db, ctx, conversation_id, now, settings.conversation_retention_days)
    return await _exchanges(db, ctx, row, before, now, settings, registry, access, catalog)
