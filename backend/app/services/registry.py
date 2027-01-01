"""The local copy of the official MCP registry, for an administrator (spec 054, FR-1 to FR-5).

To search it calls nobody: the copy is read, that the worker writes (`app.registry.sync`). To see a
server adds nothing: `ToolServers.create` checks its address again, and its host.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import ColumnElement, and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import insert

from app.core.config import Settings
from app.db import tables
from app.db.context import RequestDb
from app.registry.discovery import Found
from app.schemas.registry import (
    DiscoveredServer,
    DiscoveredServers,
    RegistryServer,
    RegistryServers,
    RegistryServerState,
    RegistryUpdate,
)
from app.tool_servers.state import state_of

SERVERS = tables.registry_servers
STATE = tables.registry_state
MINE = tables.tool_servers
PAGE_SIZE: Final = 20
# The registry asks for no more than that (its documentation, « Aggregators »).
AT_MOST_EVERY: Final = timedelta(hours=1)
_MAX_WORDS: Final = 6


async def ask_update(db: RequestDb, now: datetime) -> None:
    """The worker does it; nothing if the copy has less than an hour."""
    recent = func.coalesce(STATE.c.succeeded_at > now - AT_MOST_EVERY, False)
    asked = insert(STATE).values(requested_at=now)
    await db.connection.execute(
        asked.on_conflict_do_update(
            index_elements=[STATE.c.id],
            set_={"requested_at": now},
            where=and_(STATE.c.requested_at.is_(None), ~recent),
        )
    )


async def _update(db: RequestDb) -> RegistryUpdate:
    row = (await db.connection.execute(select(STATE))).mappings().one_or_none()
    kept = select(func.count()).select_from(SERVERS).where(SERVERS.c.status != "deleted")
    return RegistryUpdate(
        updated_at=None if row is None else row["succeeded_at"],
        running=row is not None and row["requested_at"] is not None,
        problem=None if row is None else row["problem"],
        servers=(await db.connection.execute(kept)).scalar_one(),
        left_out=0 if row is None else row["left_out"],
    )


def _found(words: str) -> list[ColumnElement[bool]]:
    """Every word, wherever it is. `icontains` protects what LIKE reads as a pattern."""
    return [
        or_(
            *(
                column.icontains(word, autoescape=True)
                for column in (SERVERS.c.name, SERVERS.c.title, SERVERS.c.description)
            )
        )
        for word in words.split()[:_MAX_WORDS]
    ]


async def _mine(db: RequestDb, urls: Sequence[str]) -> dict[str, Any]:
    """By address, the servers that this organization has added."""
    mine = select(MINE).where(MINE.c.organization_id == db.organization_id, MINE.c.url.in_(urls))
    return {row["url"]: row for row in (await db.connection.execute(mine)).mappings()}


def _state(own: Any, host: str, allowed: Sequence[str], now: datetime) -> RegistryServerState:
    if own is not None:
        return state_of(own, allowed, now)
    return "verified" if host in allowed else "discovered"


async def found_online(
    db: RequestDb, settings: Settings, found: Sequence[Found], now: datetime
) -> DiscoveredServers:
    """The tools that Hugging Face gave (spec 062), and what each one is here."""
    mine, allowed = await _mine(db, [one.url for one in found]), settings.mcp_allowed_hosts
    return DiscoveredServers(
        servers=[
            DiscoveredServer(
                name=one.name,
                title=one.title,
                description=one.description,
                url=one.url,
                host=one.host,
                state=_state(own, one.host, allowed, now),
                server_id=None if own is None else own["id"],
            )
            for one in found
            for own in [mine.get(one.url)]
        ]
    )


async def search(
    db: RequestDb, settings: Settings, words: str, page: int, now: datetime
) -> RegistryServers:
    allowed: Sequence[str] = settings.mcp_allowed_hosts
    conditions = [SERVERS.c.status != "deleted", *_found(words)]
    total = (
        await db.connection.execute(select(func.count()).select_from(SERVERS).where(*conditions))
    ).scalar_one()
    query = (
        select(SERVERS)
        .where(*conditions)
        .order_by(
            case((SERVERS.c.host.in_(allowed), 0), else_=1),
            case((SERVERS.c.title.icontains(words.strip(), autoescape=True), 0), else_=1),
            SERVERS.c.name,
        )
        .limit(PAGE_SIZE)
        .offset((page - 1) * PAGE_SIZE)
    )
    rows = (await db.connection.execute(query)).mappings().all()
    urls = [row["url"] for row in rows]
    same: dict[str, list[str]] = {}
    for name, url in await db.connection.execute(
        select(SERVERS.c.name, SERVERS.c.url)
        .where(SERVERS.c.url.in_(urls), SERVERS.c.status != "deleted")
        .order_by(SERVERS.c.name)
    ):
        same.setdefault(url, []).append(name)
    mine = await _mine(db, urls)
    servers = []
    for row in rows:
        own = mine.get(row["url"])
        state = _state(own, row["host"], allowed, now)
        servers.append(
            RegistryServer(
                name=row["name"],
                title=row["title"],
                description=row["description"],
                version=row["version"],
                url=row["url"],
                host=row["host"],
                needs_secret=row["needs_secret"],
                deprecated=row["status"] == "deprecated",
                published_at=row["published_at"],
                state=state,
                server_id=None if own is None else own["id"],
                same_address=[name for name in same[row["url"]] if name != row["name"]][:5],
            )
        )
    return RegistryServers(
        available=settings.mcp_registry_enabled,
        update=await _update(db),
        servers=servers,
        total=total,
        page=page,
        has_more=page * PAGE_SIZE < total,
    )
