"""Authorization to read one's Google Calendar, personal and independent of the other grants
(spec 029, ADR-0032)."""

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import Clock
from app.core.config import Settings
from app.drive.oauth import DriveOAuth
from app.schemas.calendar import CalendarConnection
from app.services.google_grants import GoogleGrants, GrantConnection, PersonalGrantStore, status_of

_store = PersonalGrantStore("calendar")
read_mine = _store.read_mine


def view(
    connection: GrantConnection | None, *, can_connect: bool, available: bool
) -> CalendarConnection:
    return CalendarConnection(
        status=status_of(connection),
        google_email=connection.google_email if connection else None,
        can_connect=can_connect,
        available=available,
    )


class CalendarConnections(GoogleGrants):
    def __init__(
        self, engine: AsyncEngine, settings: Settings, oauth: DriveOAuth, clock: Clock
    ) -> None:
        super().__init__(engine, settings, oauth, clock, _store)
