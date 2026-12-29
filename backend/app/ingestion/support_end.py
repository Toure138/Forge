"""The end of the support accesses (spec 031, FR-6, FR-8, FR-13; plan P3): those whose time is over
and those of an operator who is not designated any more. Nothing waits for it, since the sheet
checks the date and the operator at each reading: this closes the rows and tells the logs."""

from collections.abc import Set
from datetime import datetime
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

_END: Final = text("SELECT app_end_support_accesses(:now, CAST(:operators AS text[]))")


async def end_support_accesses(engine: AsyncEngine, *, now: datetime, operators: Set[str]) -> int:
    """How many requests ended, at the date they were to end."""
    async with engine.begin() as connection:
        ended: int = (
            await connection.execute(_END, {"now": now, "operators": sorted(operators)})
        ).scalar_one()
    return ended
