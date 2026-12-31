"""The use of the month, by mode and by models (spec 038, plan P6; FR-15): API contract.

GET /api/organization/usage  -> `OrganizationUsage` (`spending:manage`)

Totals only: neither a person, a conversation, an agent of the organization nor a request.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.choices import Mode

# « configured »: every agent that the organization configured, together. « choice »: the calls that
# record the facts of a request.
UsageMode = Mode | Literal["configured", "choice", "photo", "guide"]


class ModeUse(BaseModel):
    """`runs`: the preparation of a plan is one, its run another. `automatic`: those whose model
    Forge chose."""

    mode: UsageMode
    runs: int = Field(ge=0)
    automatic: int = Field(ge=0)
    cost_usd: float = Field(ge=0)


class ModelsUse(BaseModel):
    """`models`: their names, all of those that a run called."""

    models: list[str] = Field(min_length=1)
    runs: int = Field(ge=0)
    cost_usd: float = Field(ge=0)


class OrganizationUsage(BaseModel):
    month: date  # its first day, in Paris time
    by_mode: list[ModeUse]
    by_models: list[ModelsUse]  # the costliest first
