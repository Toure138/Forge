"""The bases of a discussion with « Forge » (spec 040, FR-5 to FR-7).

Everything is limited in SQL to the bases that the person is a member of. What is proposed is one of
them, standard, by its name; nothing is ever added without the person, and nothing says that other
bases exist."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select

from app.core.authz import OrgContext
from app.core.config import Settings
from app.db import tables
from app.db.context import RequestDb
from app.schemas.agents import NamedBase
from app.services import conversations, knowledge_bases, search


async def last_bases(
    db: RequestDb, ctx: OrgContext, *, now: datetime, retention_days: int
) -> list[NamedBase]:
    """The standard bases of the last discussion, those that the person can read now."""
    c = tables.conversations
    statement = (
        select(c.c.id)
        .where(
            c.c.agent_name == conversations.FORGE,
            conversations.listed(ctx, now, retention_days),
        )
        .order_by(c.c.last_message_at.desc(), c.c.id.desc())
        .limit(1)
    )
    last = (await db.connection.execute(statement)).scalar_one_or_none()
    discussion = None if last is None else await conversations.discussion_of(db, last)
    if discussion is None:
        return []
    readable = await knowledge_bases.readable_now(db, ctx, discussion.active)
    return sorted(
        (
            NamedBase(id=base.knowledge_base_id, name=base.name)
            for base in readable
            if base.level == "standard"
        ),
        key=lambda base: base.name.casefold(),
    )


async def elsewhere(
    db: RequestDb,
    ctx: OrgContext,
    settings: Settings,
    *,
    question: str,
    vector: Sequence[float],
    model_id: str,
    searched: Sequence[UUID],
    found: Sequence[search.Passage],
) -> NamedBase | None:
    """Another standard base of the person where the answer may be (FR-7), when the bases `searched`
    gave none: the one whose best passage has a word of the question and is closer to it than the
    best of what was `found`. The search has no threshold: without this comparison, any question
    would name a base. Neither a new vector, a model nor Google: a Drive document counts for
    nothing here."""
    others = [
        base
        for base in await knowledge_bases.list_mine(db, ctx)
        if base.level == "standard" and base.id not in searched
    ][: knowledge_bases.max_per_request(settings)]
    ids = [base.id for base in others]
    best = await search.search(
        db, ctx.principal.user_id, ids, vector, model_id, 1, query_text=question
    )
    if not best or best[0].word_rank is None:
        return None
    if found and best[0].score <= max(passage.score for passage in found):
        return None
    [chosen] = [base for base in others if base.id == best[0].knowledge_base_id]
    return NamedBase(id=chosen.id, name=chosen.name)
