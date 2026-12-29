"""Delete expired conversations in bounded worker transactions (spec 014)."""

from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.context import request_transaction

BATCH_SIZE = 500
EXPIRY_EVERY = timedelta(days=1)
_EXPIRE = text("SELECT app_expire_conversations(:cutoff, :now, :limit)")


async def expire_batch(engine: AsyncEngine, *, now: datetime, retention_days: int) -> int:
    cutoff = now - timedelta(days=retention_days)
    async with request_transaction(engine) as db:
        count = await db.connection.scalar(
            _EXPIRE, {"cutoff": cutoff, "now": now, "limit": BATCH_SIZE}
        )
    return int(count or 0)
