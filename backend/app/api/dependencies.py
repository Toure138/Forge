"""Small FastAPI dependencies shared by the routes: the application's clock, settings (spec 001),
model catalog (spec 003), store of the originals and embedder of the questions (spec 004),
everyone's Drive connection (spec 006), from `app.state`."""

from typing import Annotated

from fastapi import Depends, Request

from app.core.clock import Clock
from app.core.config import Settings
from app.core.llm import Catalog
from app.ingestion.embedder import Embedder
from app.services.drive_connections import DriveConnections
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


ClockDep = Annotated[Clock, Depends(_clock)]
CatalogDep = Annotated[Catalog, Depends(_catalog)]
SettingsDep = Annotated[Settings, Depends(_settings)]
StoreDep = Annotated[OriginalStore, Depends(_store)]
EmbedderDep = Annotated[Embedder, Depends(_embedder)]
DriveDep = Annotated[DriveConnections, Depends(_drive)]
