"""Delete expired conversations in bounded worker transactions (spec 014): those left alone for the
retention time, and those a file started and that got no question within a day (spec 017, FR-4),
hence a pass every hour. Their files go with them (cascades); the originals are left to the sweep of
orphans (FR-22)."""

from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.context import request_transaction

BATCH_SIZE = 500
EXPIRY_EVERY = timedelta(hours=1)
_EXPIRE = text("SELECT app_expire_conversations(:cutoff, :now, :limit)")
_EXPIRE_FILES = text("SELECT app_expire_attachments(:limit)")
_EXPIRE_GUIDES = text("SELECT app_expire_agent_guides()")


async def expire_batch(engine: AsyncEngine, *, now: datetime, retention_days: int) -> int:
    cutoff = now - timedelta(days=retention_days)
    async with request_transaction(engine) as db:
        count = await db.connection.scalar(
            _EXPIRE, {"cutoff": cutoff, "now": now, "limit": BATCH_SIZE}
        )
    return int(count or 0)


async def expire_files(engine: AsyncEngine) -> int:
    """Delete the files read at once that are past their end (spec 047, FR-7), by the clock of the
    database, like the policy that already hides them. Their originals: the sweep of orphans."""
    async with request_transaction(engine) as db:
        count = await db.connection.scalar(_EXPIRE_FILES, {"limit": BATCH_SIZE})
    return int(count or 0)


async def expire_guides(engine: AsyncEngine) -> int:
    """Delete the assistants left unfinished (spec 049, FR-4), by the clock of the database too."""
    async with request_transaction(engine) as db:
        count = await db.connection.scalar(_EXPIRE_GUIDES)
    return int(count or 0)
