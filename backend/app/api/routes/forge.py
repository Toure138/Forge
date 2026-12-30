"""A discussion with « Forge » (spec 040; ADR-0031). Its messages go through the routes of the
agents (`forge: true`), and its mode through `POST /choices`.

GET /forge  -> `ForgeStart`: the bases that a new discussion starts with (`agents:use`)
"""

from fastapi import APIRouter

from app.api.dependencies import ClockDep, SettingsDep
from app.api.routes.agents import AgentsUse
from app.db.context import RequestDbDep
from app.schemas.forge import ForgeStart
from app.services import forge

router = APIRouter(prefix="/forge", tags=["forge"])


@router.get("", name="forge_start", response_model=ForgeStart)
async def forge_start(
    ctx: AgentsUse, db: RequestDbDep, clock: ClockDep, settings: SettingsDep
) -> ForgeStart:
    bases = await forge.last_bases(
        db, ctx, now=clock.now(), retention_days=settings.conversation_retention_days
    )
    return ForgeStart(knowledge_bases=bases)
