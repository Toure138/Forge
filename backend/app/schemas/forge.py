"""A discussion with « Forge »: API contract (spec 040, plan P4).

GET /api/forge  -> `ForgeStart` (`agents:use`)
"""

from pydantic import BaseModel

from app.schemas.agents import NamedBase


class ForgeStart(BaseModel):
    """What a new discussion starts with: the standard bases of the last one that the person can
    still read. A confidential base is never there: it is only added by hand (FR-6)."""

    knowledge_bases: list[NamedBase]
