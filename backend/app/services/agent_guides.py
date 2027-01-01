"""The assistant that a person is making (spec 049, ADR-0039): one row, theirs alone.

RLS hides it from everyone else, administrators included, and past its end. Every writing gives it
a new `revision` and needs the one that the page showed: no two tabs overwrite one another. The
assistant itself is made by `configured_agents.create`, with the rights of now, once: `agent_id`
stays on the row, that the creation locks.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID, uuid4

from sqlalchemy import delete, func, insert, select, update

from app.agents.guide.agent import FIRST_QUESTION
from app.core.authz import OrgContext
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import Catalog
from app.db import tables
from app.db.context import RequestDb
from app.schemas.agent_guides import AgentGuide, GuideDraft, GuideQuestion, GuideTurn
from app.schemas.configured_agents import ConfiguredAgentCreate
from app.services import configured_agents, knowledge_bases

KEPT_FOR: Final = timedelta(days=30)


def guide_not_found() -> ApiError:
    return ApiError(404, "guide_not_found", "No assistant is being made.")


def guide_changed() -> ApiError:
    return ApiError(409, "guide_changed", "The assistant being made was changed elsewhere.")


def guide_exists() -> ApiError:
    return ApiError(409, "guide_exists", "Another assistant is being made.")


@dataclass(frozen=True)
class Guide:
    id: UUID
    revision: UUID
    confidential: bool
    turns: tuple[GuideTurn, ...]
    draft: GuideDraft | None
    agent_id: UUID | None
    knowledge_base_ids: tuple[UUID, ...] = ()  # chosen with the request (spec 060)

    @property
    def view(self) -> AgentGuide:
        return AgentGuide(
            id=self.id,
            revision=self.revision,
            turns=list(self.turns),
            can_go_back=self.agent_id is None and self.before() is not None,
            draft=self.draft,
            agent_id=self.agent_id,
        )

    def answered(self, answer: str) -> tuple[GuideTurn, ...]:
        """The turns once the waiting question is answered; 409 without one."""
        if self.draft is not None or not self.turns or self.turns[-1].answer is not None:
            raise guide_changed()
        return (*self.turns[:-1], GuideTurn(question=self.turns[-1].question, answer=answer))

    def before(self) -> tuple[GuideTurn, ...] | None:
        """The turns up to the question before what is shown, waiting again (FR-4). None: there is
        none, the request that the person started with being no question."""
        past = self.turns if self.draft is not None else self.turns[:-1]
        if not past or past[-1].question is None:
            return None
        return (*past[:-1], GuideTurn(question=past[-1].question, answer=None))


def _mine(db: RequestDb) -> tuple[Any, Any]:
    g = tables.agent_guides
    return g.c.organization_id == db.organization_id, g.c.user_id == db.user_id


async def find(db: RequestDb, *, lock: bool = False) -> Guide | None:
    g = tables.agent_guides
    statement = select(
        g.c.id,
        g.c.revision,
        g.c.confidential,
        g.c.turns,
        g.c.draft,
        g.c.agent_id,
        g.c.knowledge_base_ids,
    ).where(*_mine(db))
    if lock:
        statement = statement.with_for_update()
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        return None
    return Guide(
        row.id,
        row.revision,
        row.confidential,
        tuple(GuideTurn.model_validate(turn) for turn in row.turns),
        None if row.draft is None else GuideDraft.model_validate(row.draft),
        row.agent_id,
        tuple(row.knowledge_base_ids),
    )


async def shown(db: RequestDb, revision: UUID, *, lock: bool = False) -> Guide:
    """The one that the page shows, not over yet."""
    guide = await find(db, lock=lock)
    if guide is None:
        raise guide_not_found()
    if guide.revision != revision or guide.agent_id is not None:
        raise guide_changed()
    return guide


async def require_free(db: RequestDb, *, replace: bool) -> None:
    guide = await find(db)
    if guide is not None and guide.agent_id is None and not replace:
        raise guide_exists()


# « Fais-en un assistant », « un agent pour faire ça »: the request before it says of what.
_REFERS: Final = re.compile(
    r"\b(?:fais|faites|faire|cr[ée]er?|transforme[rz]?)[- ]?en\b|\ben (?:faire|cr[ée]er)\b"
    r"|\b(?:pour|avec|de|comme) (?:faire )?(?:ça|ca|cela|ceci)\b"
    r"|\b(?:from|of|for|into|like|do) (?:this|that|it)\b",
    re.IGNORECASE,
)


def refers(request: str) -> bool:
    """Whether a request to make an assistant speaks of what comes before it in the discussion."""
    return _REFERS.search(request) is not None


def first() -> tuple[GuideTurn, ...]:
    return (GuideTurn(question=FIRST_QUESTION, answer=None),)


def after(
    turns: Sequence[GuideTurn], found: GuideQuestion | GuideDraft, bases: Sequence[UUID] = ()
) -> tuple[tuple[GuideTurn, ...], GuideDraft | None]:
    """`bases`: those that the person chose and can read now; the card then has them."""
    if isinstance(found, GuideDraft):
        if bases:
            chosen = {"source": "knowledge_bases", "knowledge_base_ids": list(bases)}
            found = found.model_copy(update=chosen)
        return tuple(turns), found
    return (*turns, GuideTurn(question=found, answer=None)), None


async def start(
    db: RequestDb,
    turns: Sequence[GuideTurn],
    draft: GuideDraft | None,
    *,
    confidential: bool,
    now: datetime,
    knowledge_base_ids: Sequence[UUID] = (),
) -> Guide:
    """In the place of the one before, if any: `require_free` was asked first."""
    g = tables.agent_guides
    await db.connection.execute(select(func.app_expire_agent_guides()))  # hidden, but there
    await db.connection.execute(delete(g).where(*_mine(db)))
    bases = tuple(knowledge_base_ids)
    guide = Guide(uuid4(), uuid4(), confidential, tuple(turns), draft, None, bases)
    await db.connection.execute(
        insert(g).values(
            organization_id=db.organization_id,
            user_id=db.user_id,
            id=guide.id,
            created_at=now,
            expires_at=now + KEPT_FOR,
            knowledge_base_ids=list(bases),
            **_written(guide),
        )
    )
    return guide


def _written(guide: Guide) -> dict[str, Any]:
    return {
        "revision": guide.revision,
        "confidential": guide.confidential,
        "turns": [turn.model_dump(mode="json") for turn in guide.turns],
        "draft": None if guide.draft is None else guide.draft.model_dump(mode="json"),
    }


async def write(
    db: RequestDb,
    before: Guide,
    turns: Sequence[GuideTurn],
    draft: GuideDraft | None,
    *,
    confidential: bool | None = None,
) -> Guide:
    """409 `guide_changed` if it is no longer `before`: a call to the model stands between."""
    g = tables.agent_guides
    level = before.confidential if confidential is None else confidential
    guide = Guide(before.id, uuid4(), level, tuple(turns), draft, None, before.knowledge_base_ids)
    written = await db.connection.execute(
        update(g)
        .where(*_mine(db))
        .where(g.c.id == before.id, g.c.revision == before.revision, g.c.agent_id.is_(None))
        .values(**_written(guide))
    )
    if written.rowcount != 1:
        raise guide_changed()
    return guide


async def cancel(db: RequestDb) -> None:
    await db.connection.execute(delete(tables.agent_guides).where(*_mine(db)))


async def make(
    db: RequestDb,
    ctx: OrgContext,
    revision: UUID,
    *,
    catalog: Catalog,
    settings: Settings,
    now: datetime,
) -> Guide:
    """FR-8: a private assistant, by the only way there is to make one. A second click, or a request
    sent again, waits for the first one, then finds what it made."""
    guide = await find(db, lock=True)
    if guide is None:
        raise guide_not_found()
    if guide.agent_id is not None:
        return guide
    if guide.revision != revision or guide.draft is None:
        raise guide_changed()
    draft = guide.draft
    if draft.source == "knowledge_bases" and not draft.knowledge_base_ids:
        raise knowledge_bases.knowledge_bases_required(settings)
    made = await configured_agents.create(
        db,
        ctx,
        ConfiguredAgentCreate(
            kind="rag",
            name=draft.name,
            description=draft.description,
            instructions=draft.instructions,
            knowledge_base_ids=draft.knowledge_base_ids,
            suggested_questions=draft.suggested_questions,
        ),
        catalog=catalog,
        settings=settings,
        now=now,
    )
    await db.connection.execute(
        update(tables.agent_guides).where(*_mine(db)).values(agent_id=made.id)
    )
    return Guide(guide.id, guide.revision, guide.confidential, guide.turns, draft, made.id)
