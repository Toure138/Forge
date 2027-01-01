"""What Forge does, will do, and waits for, for the current person (spec 064): API contract.

GET /api/activity -> `Activity` (`agents:use`)

A request and the name of a workflow are written by people: shown as text. Nothing comes from a
document, nor from a result.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.schemas.regular_tasks import RegularTaskView


class MissionAtWork(BaseModel):
    """`asks`: it waits for an agreement that no page of its person shows."""

    mission_id: UUID
    conversation_id: UUID
    request: str
    asks: bool


class MissionOver(BaseModel):
    """Ended without its person (spec 059), until they know."""

    mission_id: UUID
    conversation_id: UUID
    request: str
    completed: bool  # it gave a result


class MissionWaiting(BaseModel):
    """A plan to approve, or questions to answer, until `expires_at`."""

    mission_id: UUID
    conversation_id: UUID
    request: str
    asks_questions: bool
    expires_at: datetime


class RunWaiting(BaseModel):
    """A run of a workflow that waits for an approval, until `deadline`."""

    run_id: UUID
    workflow_id: UUID
    name: str
    deadline: datetime


class Activity(BaseModel):
    """`waiting`, `runs`: the first to expire first. `unseen`: the last first. `regular`: the next
    one first, the paused ones last (spec 063)."""

    running: MissionAtWork | None = None
    unseen: list[MissionOver] = []
    waiting: list[MissionWaiting] = []
    runs: list[RunWaiting] = []
    regular: list[RegularTaskView] = []
