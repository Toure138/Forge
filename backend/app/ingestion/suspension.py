"""Whether the organization that the worker works for is about to be deleted (spec 030, FR-5). The
claims already pass over it; this is asked again by the work that was going on."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import tables

_o = tables.organizations


async def suspended(connection: AsyncConnection, organization_id: UUID) -> bool:
    asked = await connection.execute(
        select(_o.c.id).where(_o.c.id == organization_id, _o.c.deletion_due_at.is_not(None))
    )
    return asked.first() is not None
