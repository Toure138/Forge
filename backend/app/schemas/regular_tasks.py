"""Regular tasks: API contract (spec 063, ADR-0048).

GET    /api/regular-tasks        -> `RegularTaskView[]`, the next one first (`agents:use`)
GET    /api/regular-tasks/offer  -> `RegularOffer`: what doing a Mission again would agree to
POST   /api/regular-tasks        -> body `RegularTaskCreate`: a Mission at work or over, done again
PATCH  /api/regular-tasks/{id}   -> body `RegularTaskChange`: its schedule, or a pause
DELETE /api/regular-tasks/{id}   -> 204: it stops; its results and a Mission at work stay

The literals mirror the CHECK constraints of migration 0052. A request is what the person wrote:
shown as text.
"""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.schemas.models import ModelRef

Cadence = Literal["daily", "weekdays", "weekly", "monthly"]
RegularTaskStatus = Literal["active", "paused"]
# Why it is paused: « person », or what Forge found before a run.
PauseReason = Literal["person", "unread", "bases", "rights", "model", "changed"]


def _known_zone(name: str) -> str:
    try:
        ZoneInfo(name)  # refuses a path by itself
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError("unknown time zone") from None
    return name


TimeZone = Annotated[
    str, StringConstraints(min_length=1, max_length=64), AfterValidator(_known_zone)
]


class Rhythm(BaseModel):
    """`weekday`: 0 for Monday, of « weekly » only. `month_day`: of « monthly » only; the last day
    of a shorter month stands for it. `at_minute`: of the day, from midnight."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    cadence: Cadence
    weekday: int | None = Field(default=None, ge=0, le=6)
    month_day: int | None = Field(default=None, ge=1, le=31)
    at_minute: int = Field(ge=0, lt=24 * 60)

    @model_validator(mode="after")
    def _its_own_day(self) -> Self:
        if (self.weekday is not None) != (self.cadence == "weekly"):
            raise ValueError("a weekday is for « weekly », and only then")
        if (self.month_day is not None) != (self.cadence == "monthly"):
            raise ValueError("a day of the month is for « monthly », and only then")
        return self


class Schedule(Rhythm):
    timezone: TimeZone

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


class RegularOffer(BaseModel):
    """Of a Mission that was approved: each time, its plan, at most at this cost, on these bases,
    with these models. `terms` stands for all of it: a creation that names others is refused."""

    terms: str
    rhythm: Rhythm  # proposed
    knowledge_bases: list[str]  # names, untrusted
    models: list[ModelRef]
    max_cost_usd: float


class RegularTaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mission_id: UUID
    terms: Annotated[str, StringConstraints(min_length=64, max_length=64)]
    schedule: Schedule


class RegularTaskChange(BaseModel):
    """At least one of them. To start again is to agree once more to what was agreed: what changed
    since then pauses it again."""

    model_config = ConfigDict(extra="forbid")

    schedule: Schedule | None = None
    status: RegularTaskStatus | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.schedule is None and self.status is None:
            raise ValueError("nothing to change")
        return self


class RegularTaskView(BaseModel):
    """`conversation_id`: where its results go; null once that one is gone, until the next run.
    `next_at`: null while it is paused."""

    id: UUID
    request: str
    schedule: Schedule
    status: RegularTaskStatus
    reason: PauseReason | None
    next_at: datetime | None
    last_at: datetime | None
    conversation_id: UUID | None
    max_cost_usd: float
