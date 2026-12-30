"""Authorization to send an email in one's own name, personal and independent of the other grants
(spec 041, ADR-0034): it reads nothing, and neither reading sends."""

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import Clock
from app.core.config import Settings
from app.drive.oauth import DriveOAuth
from app.schemas.emails import MailSendingConnection
from app.services.google_grants import GoogleGrants, GrantConnection, PersonalGrantStore, status_of

_store = PersonalGrantStore("send")
read_mine = _store.read_mine


def view(
    connection: GrantConnection | None, *, can_connect: bool, available: bool
) -> MailSendingConnection:
    return MailSendingConnection(
        status=status_of(connection),
        google_email=connection.google_email if connection else None,
        can_connect=can_connect,
        available=available,
    )


class MailSendingConnections(GoogleGrants):
    def __init__(
        self, engine: AsyncEngine, settings: Settings, oauth: DriveOAuth, clock: Clock
    ) -> None:
        super().__init__(engine, settings, oauth, clock, _store)
