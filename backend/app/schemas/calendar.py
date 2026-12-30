"""Personal calendar authorization and calendar workflow views (spec 029, plan P1 to P3 and P9).

Titles, places and passages are untrusted text. Only opaque event IDs are sent to the browser.
Dates and times are those that the calendar shows, in its own time zone: nothing to convert.
"""

import datetime as dt
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

from app.schemas.mail import MailAccessMode, MailConnection, MailConnectionStatus

CalendarAccessMode = MailAccessMode
CalendarPeriod = Literal["today_tomorrow", "next_7", "next_30", "last_7", "last_30", "last_90"]
LocalTime = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class CalendarConnection(MailConnection):
    """The same view as the authorization to read one's mail, which it never depends on."""


class CalendarAccessSetting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: CalendarAccessMode


class CalendarLaunch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: CalendarPeriod
    words: str = Field(max_length=300)
    question_indexes: list[Annotated[int, Field(ge=0, strict=True)]] = Field(max_length=5)
    max_events: int = Field(ge=1, le=20, strict=True)
    level: Literal["standard", "confidential"]
    authorization: MailConnectionStatus


class EventTime(BaseModel):
    """When an event is. `end_date`: its last day, included. No time: it lasts whole days."""

    model_config = ConfigDict(extra="forbid")

    start_date: dt.date
    start_time: LocalTime | None
    end_date: dt.date
    end_time: LocalTime | None

    @model_validator(mode="after")
    def _both_times_or_none(self) -> Self:
        if (self.start_time is None) != (self.end_time is None):
            raise ValueError("an event has both times, or none")
        return self


class ApprovalEvent(EventTime):
    event_id: UUID
    title: str
    private: StrictBool


class EventSource(ApprovalEvent):
    n: int = Field(ge=1, strict=True)


class EventPassage(EventTime):
    title: str
    text: str


class EventSourceView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["available", "unavailable"]
    source: EventPassage | None

    @model_validator(mode="after")
    def _source_when_available(self) -> Self:
        if (self.status == "available") != (self.source is not None):
            raise ValueError("a source exactly when available")
        return self
