"""Small FastAPI dependencies shared by the routes: the application's clock, settings (spec 001),
model catalog (spec 003), store of the originals and embedder of the questions (spec 004),
everyone's Drive connection and the check of a Drive file (spec 006), everyone's authorization to
send a result to Google (spec 022), from `app.state`."""

from typing import Annotated

from fastapi import Depends, Request

from app.core.clock import Clock
from app.core.config import Settings
from app.core.llm import Catalog
from app.ingestion.embedder import Embedder
from app.services.calendar_connections import CalendarConnections
from app.services.drive_access import FileAccess
from app.services.drive_connections import DriveConnections
from app.services.drive_export_connections import DriveExportConnections
from app.services.mail_connections import MailConnections
from app.services.mail_sending_connections import MailSendingConnections
from app.services.storage import OriginalStore


def _clock(request: Request) -> Clock:
    clock: Clock = request.app.state.clock
    return clock


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _catalog(request: Request) -> Catalog:
    catalog: Catalog = request.app.state.catalog
    return catalog


def _store(request: Request) -> OriginalStore:
    store: OriginalStore = request.app.state.store
    return store


def _embedder(request: Request) -> Embedder:
    embedder: Embedder = request.app.state.embedder
    return embedder


def _drive(request: Request) -> DriveConnections:
    drive: DriveConnections = request.app.state.drive
    return drive


def _drive_export(request: Request) -> DriveExportConnections:
    exports: DriveExportConnections = request.app.state.drive_export
    return exports


def _mail(request: Request) -> MailConnections:
    mail: MailConnections = request.app.state.mail
    return mail


def _calendar(request: Request) -> CalendarConnections:
    calendar: CalendarConnections = request.app.state.calendar
    return calendar


def _mail_sending(request: Request) -> MailSendingConnections:
    sending: MailSendingConnections = request.app.state.mail_sending
    return sending


def _file_access(request: Request) -> FileAccess:
    state = request.app.state
    return FileAccess(state.engine, state.drive, state.settings, state.clock)


ClockDep = Annotated[Clock, Depends(_clock)]
CatalogDep = Annotated[Catalog, Depends(_catalog)]
SettingsDep = Annotated[Settings, Depends(_settings)]
StoreDep = Annotated[OriginalStore, Depends(_store)]
EmbedderDep = Annotated[Embedder, Depends(_embedder)]
DriveDep = Annotated[DriveConnections, Depends(_drive)]
DriveExportDep = Annotated[DriveExportConnections, Depends(_drive_export)]
MailDep = Annotated[MailConnections, Depends(_mail)]
CalendarDep = Annotated[CalendarConnections, Depends(_calendar)]
MailSendingDep = Annotated[MailSendingConnections, Depends(_mail_sending)]
FileAccessDep = Annotated[FileAccess, Depends(_file_access)]
