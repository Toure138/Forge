"""Authorization to read Gmail, personal and independent of the other grants (spec 023)."""

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import Clock
from app.core.config import Settings
from app.drive.oauth import DriveOAuth
from app.schemas.mail import MailConnection
from app.services.google_grants import GoogleGrants, GrantConnection, PersonalGrantStore, status_of

_store = PersonalGrantStore("mail")
read_mine = _store.read_mine
delete_mine = _store.delete_mine
replace = _store.replace
mark_reconnect_required = _store.mark_reconnect_required


def view(
    connection: GrantConnection | None, *, can_connect: bool, available: bool
) -> MailConnection:
    return MailConnection(
        status=status_of(connection),
        google_email=connection.google_email if connection else None,
        can_connect=can_connect,
        available=available,
    )


class MailConnections(GoogleGrants):
    def __init__(
        self, engine: AsyncEngine, settings: Settings, oauth: DriveOAuth, clock: Clock
    ) -> None:
        super().__init__(engine, settings, oauth, clock, _store)
