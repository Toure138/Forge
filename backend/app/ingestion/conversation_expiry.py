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


async def expire_batch(engine: AsyncEngine, *, now: datetime, retention_days: int) -> int:
    cutoff = now - timedelta(days=retention_days)
    async with request_transaction(engine) as db:
        count = await db.connection.scalar(
            _EXPIRE, {"cutoff": cutoff, "now": now, "limit": BATCH_SIZE}
        )
    return int(count or 0)
