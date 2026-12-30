"""The web: API contract (spec 037, plan P6 to P8).

GET /api/organization/web  -> `WebSettings` (`web:manage`)
PUT /api/organization/web  -> body `WebSetting`, the same

What a Mission took from the web comes with its result: `schemas/missions.py`.
"""

from datetime import datetime
from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.copilot import ForbiddenSite

MAX_WEB_SITES: Final = 200


class WebSetting(BaseModel):
    """`sites`: those that are refused or, with `only_listed`, the only ones; each one stands for
    its sub-domains."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    enabled: bool
    only_listed: bool
    sites: Annotated[list[ForbiddenSite], Field(max_length=MAX_WEB_SITES)]


class WebSettings(WebSetting):
    """`available`: the operator gave the key of a search engine."""

    available: bool


class WebSource(BaseModel):
    """A page cited by a result: untrusted, shown as text. Its address is only opened once the
    person confirms (spec 025)."""

    n: int = Field(ge=1)
    site: str
    title: str
    address: str
    read_at: datetime
    extract: str


class WebUse(BaseModel):
    """What a Mission sent to the web and what it cites of it, for its author alone (FR-9).
    `not_sent`: what the person, their silence or a confidential source kept from leaving."""

    searches: list[str]
    sites: list[str]
    not_sent: int = Field(ge=0)
    sources: list[WebSource]
