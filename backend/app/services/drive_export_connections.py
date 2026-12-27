"""Authorization to send a result to Google, with its own grant store (spec 022)."""

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import Clock
from app.core.config import Settings
from app.drive.oauth import DriveOAuth
from app.schemas.drive import DriveExportConnection
from app.services.google_grants import (
    GoogleGrants,
    PersonalGrantStore,
    status_of,
)
from app.services.google_grants import (
    GrantConnection as ExportConnection,
)

_store = PersonalGrantStore("export")
read_mine = _store.read_mine
delete_mine = _store.delete_mine
replace = _store.replace
mark_reconnect_required = _store.mark_reconnect_required


def view(connection: ExportConnection | None) -> DriveExportConnection:
    return DriveExportConnection(
        status=status_of(connection), google_email=connection.google_email if connection else None
    )


class DriveExportConnections(GoogleGrants):
    def __init__(
        self, engine: AsyncEngine, settings: Settings, oauth: DriveOAuth, clock: Clock
    ) -> None:
        super().__init__(engine, settings, oauth, clock, _store)
