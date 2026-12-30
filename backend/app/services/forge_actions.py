"""What « Forge » finds for an action (spec 040, FR-8, FR-11, FR-14; plan P5).

By the words of the request, never with a model: what the person may launch, ask or open is read by
the lists of their own screens, with the rights of now, then compared with it. Three at most, and
nothing says that there are others. What is reserved to a screen is only opened there."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select

from app.agents.capabilities.actions import ACTIONS, SCREENS
from app.agents.choice.rules import Asked
from app.core.authz import OrgContext, permission_denied
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb
from app.schemas.forge import (
    MAX_CANDIDATES,
    Candidate,
    ForgeAction,
    FoundKind,
    OpenedAction,
)
from app.schemas.workflows import WorkflowSummary
from app.services import configured_agents, conversations, knowledge_bases, workflow_runs, workflows
from app.services.conversation_titles import title_key

# The most recent ones that are compared: two columns each.
MOST_CONVERSATIONS: Final = 500
MOST_DOCUMENTS: Final = 2_000
_NAME_WEIGHT: Final = 3
_LEAST: Final = 2  # one word of a name, or two of a description

# Words that say what to do, or nothing: they find nothing.
_SAID: Final = """
a ai ainsi alors ancien ancienne apres au aucun aussi autre aux avant avec avoir ce cela celle celui
ces cet cette chez comme comment dans de demande demander depuis derniere dernier des donne donner
du elle en encore entre est et etait etre executer execute faire fais fait faut il ils je la lance
lancer le les leur lui ma mais me merci mes moi mon ne nos notre nous nouveau nouvelle on ou ouvre
ouvrir par parle pas peux plus pose pour pourquoi prepare preparer puis quand que quel quelle qui
quoi retrouve retrouver sa sans se ses si son sont stp sur svp ta te tes toi ton toujours tout toute
trouve trouver tu un une veux voir vos votre vous voudrais
an and ask do find for get in it launch my of on open please run start the this to with
"""
_EMPTY: Final = frozenset(_SAID.split())
_OF_KIND: Final[dict[str, frozenset[FoundKind]]] = {
    "agent": frozenset({"agent"}),
    "workflow": frozenset({"workflow", "method"}),
    "automatisation": frozenset({"workflow", "method"}),
    "methode": frozenset({"workflow", "method"}),
    "document": frozenset({"document"}),
    "fichier": frozenset({"document"}),
    "file": frozenset({"document"}),
    "conversation": frozenset({"conversation"}),
    "discussion": frozenset({"conversation"}),
}


@dataclass(frozen=True)
class _Ranked:
    score: int
    share: float  # of the words of its name that are in the request
    candidate: Candidate


async def propose(
    db: RequestDb,
    ctx: OrgContext,
    asked: Asked,
    message: str,
    *,
    thread_id: UUID | None,
    now: datetime,
    retention_days: int,
) -> ForgeAction:
    """What the person may open for `asked`. Nothing is looked for when they may not."""
    if asked.screen is not None:
        allowed = SCREENS[asked.screen] in ctx.permissions
        return ForgeAction(kind=asked.kind, allowed=allowed, screen=asked.screen)
    if ACTIONS[asked.kind].permission not in ctx.permissions:
        return ForgeAction(kind=asked.kind, allowed=False)
    words = _words(message)
    candidates: list[Candidate] = []
    if asked.kind == "launch":
        candidates = _best(words - _OF_KIND.keys(), await _workflows(db, ctx))
    elif asked.kind == "ask_agent":
        accepted = set() if thread_id is None else await _agents_asked(db, ctx, thread_id)
        agents = await _agents(db, ctx, accepted)
        candidates = _best(words - _OF_KIND.keys(), agents)
    elif asked.kind == "find":
        candidates = await _find(db, ctx, words, thread_id, now, retention_days)
    return ForgeAction(kind=asked.kind, allowed=True, candidates=candidates)


async def questions_of(db: RequestDb, ctx: OrgContext, workflow_id: UUID) -> list[str]:
    """Those asked before the launch; 404 for a workflow that the person may not launch."""
    for one in await workflows.list_mine(db, ctx):
        if one.id == workflow_id:
            return [question.text for question in one.questions]
    raise workflow_runs.not_found()


async def require_open(
    db: RequestDb,
    ctx: OrgContext,
    opened: OpenedAction,
    *,
    now: datetime,
    retention_days: int,
) -> None:
    """The refusal that the screen itself would give (FR-11); the screen checks again."""
    permission = (
        ACTIONS[opened.kind].permission if opened.screen is None else SCREENS[opened.screen]
    )
    if permission not in ctx.permissions:
        await db.record_denial(
            permission_denied(),
            action="permission.denied",
            now=now,
            target_type="organization",
            target_id=str(ctx.organization_id),
            details={"permission": permission},
        )
    if opened.target_id is None:
        return
    match opened.target:
        case "workflow" | "method":
            if "workflows:use" not in ctx.permissions:
                raise workflow_runs.not_found()
            await workflows.authorize(db, ctx, opened.target_id, "workflow:launch", now=now)
        case "agent":
            if "configured_agents:use" not in ctx.permissions:
                raise configured_agents.agent_not_found()
            await configured_agents.authorize(db, ctx, opened.target_id, "agent:run", now=now)
        case "document":
            found = await _documents(db, ctx, only=opened.target_id)
            if not found:
                raise _document_not_found()
        case "conversation":
            c = tables.conversations
            mine = conversations.listed(ctx, now, retention_days)
            statement = select(c.c.id).where(c.c.id == opened.target_id, mine)
            if (await db.connection.execute(statement)).scalar_one_or_none() is None:
                raise conversations.conversation_not_found()


def _document_not_found() -> ApiError:
    return ApiError(404, "document_not_found", "Document not found.")


# --- what may be found ---


async def _workflows(db: RequestDb, ctx: OrgContext) -> list[Candidate]:
    return [_workflow(one) for one in await workflows.list_mine(db, ctx)]


def _workflow(one: WorkflowSummary) -> Candidate:
    kind: FoundKind = "workflow" if one.method is None else "method"
    return Candidate(kind=kind, id=one.id, name=one.name, detail=one.description)


async def _agents(db: RequestDb, ctx: OrgContext, accepted: set[UUID]) -> list[Candidate]:
    return [
        Candidate(
            kind="agent",
            id=one.id,
            name=one.name,
            detail=one.description,
            accepted=one.id in accepted,
        )
        for one in await configured_agents.list_mine(db, ctx)
    ]


async def _agents_asked(db: RequestDb, ctx: OrgContext, thread_id: UUID) -> set[UUID]:
    m = tables.conversation_messages
    statement = select(m.c.configured_agent_id).where(
        m.c.organization_id == ctx.organization_id,
        m.c.user_id == ctx.principal.user_id,
        m.c.conversation_id == thread_id,
        m.c.configured_agent_id.is_not(None),
        m.c.discarded.is_(False),
    )
    return set((await db.connection.execute(statement)).scalars())


async def _documents(db: RequestDb, ctx: OrgContext, only: UUID | None = None) -> list[Candidate]:
    """The uploaded documents of the bases of the person. Never one of Drive: its name would show
    before the rights of Drive are checked."""
    if "knowledge_bases:use" not in ctx.permissions:
        return []
    names = {base.id: base.name for base in await knowledge_bases.list_mine(db, ctx)}
    d = tables.documents
    statement = (
        select(d.c.id, d.c.name, d.c.knowledge_base_id)
        .where(
            d.c.organization_id == ctx.organization_id,
            d.c.knowledge_base_id.in_(names),
            d.c.drive_item_id.is_(None),
        )
        .order_by(d.c.created_at.desc(), d.c.id)
        .limit(MOST_DOCUMENTS)
    )
    if only is not None:
        statement = statement.where(d.c.id == only)
    return [
        Candidate(
            kind="document",
            id=row.id,
            name=row.name,
            detail=names[row.knowledge_base_id],
            knowledge_base_id=row.knowledge_base_id,
        )
        for row in await db.connection.execute(statement)
    ]


async def _conversations(
    db: RequestDb, ctx: OrgContext, but: UUID | None, now: datetime, retention_days: int
) -> list[Candidate]:
    c = tables.conversations
    statement = (
        select(c.c.id, c.c.title)
        .where(conversations.listed(ctx, now, retention_days), c.c.title.is_not(None))
        .order_by(c.c.last_message_at.desc(), c.c.id.desc())
        .limit(MOST_CONVERSATIONS)
    )
    return [
        Candidate(kind="conversation", id=row.id, name=row.title, detail="")
        for row in await db.connection.execute(statement)
        if row.id != but
    ]


async def _find(
    db: RequestDb,
    ctx: OrgContext,
    words: frozenset[str],
    thread_id: UUID | None,
    now: datetime,
    retention_days: int,
) -> list[Candidate]:
    named = [_OF_KIND[word] for word in words if word in _OF_KIND]
    kinds = frozenset().union(*named) if named else None

    def wanted(*some: FoundKind) -> bool:
        return kinds is None or not kinds.isdisjoint(some)

    found: list[Candidate] = []
    if wanted("workflow", "method") and "workflows:use" in ctx.permissions:
        found += await _workflows(db, ctx)
    if wanted("agent") and "configured_agents:use" in ctx.permissions:
        found += await _agents(db, ctx, set())
    if wanted("document"):
        found += await _documents(db, ctx)
    if wanted("conversation") and "conversations:manage_own" in ctx.permissions:
        found += await _conversations(db, ctx, thread_id, now, retention_days)
    # What has no description is found by its name alone.
    return _best(words - _OF_KIND.keys(), found)


# --- the comparison ---


def _words(text: str) -> frozenset[str]:
    """Without accents, case nor plural; without the words that say nothing."""
    words = re.findall(r"\w+", title_key(text).replace("_", " "))
    kept = (word for word in words if word not in _EMPTY and (len(word) > 2 or word.isdigit()))
    return frozenset(_singular(word) for word in kept)


def _singular(word: str) -> str:
    return word[:-1] if len(word) > 3 and word[-1] in "sx" else word


def _best(words: frozenset[str], found: Iterable[Candidate]) -> list[Candidate]:
    """The closest ones, `MAX_CANDIDATES` at most."""
    ranked: list[_Ranked] = []
    for one in found:
        name = _words(one.name)
        in_name = len(words & name)
        described = _words(one.detail) - name if one.kind != "document" else frozenset[str]()
        score = _NAME_WEIGHT * in_name + len(words & described)
        if score >= _LEAST:
            ranked.append(_Ranked(score, in_name / len(name) if name else 0, one))
    ranked.sort(key=lambda one: (-one.score, -one.share))  # else as the lists give them
    return [one.candidate for one in ranked[:MAX_CANDIDATES]]


def named_in(message: str, found: Sequence[Candidate]) -> list[Candidate]:
    """Those whose whole name, of two words or more, is written in the request: what is left to
    find when no fact could be recorded."""
    said = f" {' '.join(re.findall(r'\w+', title_key(message)))} "
    return [
        one
        for one in found
        if len(name := re.findall(r"\w+", title_key(one.name))) > 1
        and f" {' '.join(name)} " in said
    ][:MAX_CANDIDATES]


async def named(db: RequestDb, ctx: OrgContext, message: str) -> ForgeAction | None:
    """The workflow named in the request, without any fact (plan P5)."""
    if ACTIONS["launch"].permission not in ctx.permissions:
        return None
    candidates = named_in(message, await _workflows(db, ctx))
    return ForgeAction(kind="launch", allowed=True, candidates=candidates) if candidates else None
