"""The real state of each application for one person (spec 051, FR-4; plan P4).

Read now, without any call to the network: the rights of the person, the settings of the
organization, those of the installation, and the person's own connections. What their role never
allows is left out.
"""

from dataclasses import dataclass
from typing import Final, Literal, get_args
from urllib.parse import urlsplit

from app.applications.catalog import PLANNED, PLUGGABLE
from app.core.authz import OrganizationPermission, OrgContext
from app.core.config import Settings
from app.db.context import RequestDb
from app.schemas.applications import (
    Application,
    ApplicationKey,
    Applications,
    PluggableApplication,
)
from app.schemas.data_sources import DataSourceKind
from app.services import (
    calendar_connections,
    drive_connections,
    drive_export_connections,
    mail_connections,
    mail_sending_connections,
    web_settings,
)
from app.services.data_sources import DataSourceService
from app.services.tool_servers import ToolServers

DATABASES: Final[tuple[DataSourceKind, ...]] = get_args(DataSourceKind)


@dataclass(frozen=True)
class Installation:
    """What the operator has configured."""

    settings: Settings
    google: bool  # Drive and the authorizations of Google
    web: bool  # the key of a search engine


@dataclass(frozen=True)
class _Mine:
    """A connection of the person: its status as each service names it, and its account."""

    status: Literal["none", "active", "reconnect"]
    account: str | None


async def _connections(db: RequestDb) -> dict[ApplicationKey, _Mine]:
    drive = await drive_connections.read_mine(db)
    found: dict[ApplicationKey, tuple[str, str | None]] = {
        "google_drive": ("none", None) if drive is None else (drive.status, drive.google_email)
    }
    export = drive_export_connections.view(await drive_export_connections.read_mine(db))
    found["google_docs"] = (export.status, export.google_email)
    for key, connection in (
        ("gmail", await mail_connections.read_mine(db)),
        ("google_calendar", await calendar_connections.read_mine(db)),
        ("gmail_send", await mail_sending_connections.read_mine(db)),
    ):
        seen = mail_connections.view(connection, can_connect=True, available=True)
        found[key] = (seen.status, seen.google_email)  # type: ignore[index]
    return {
        key: _Mine(
            "none"
            if status == "none"
            else "reconnect"
            if status == "reconnect_required"
            else "active",
            account,
        )
        for key, (status, account) in found.items()
    }


async def of_person(
    db: RequestDb,
    ctx: OrgContext,
    installation: Installation,
    servers: ToolServers,
    databases: DataSourceService,
) -> Applications:
    may = ctx.permissions
    settings = installation.settings
    mine = await _connections(db)
    web = await web_settings.read(db)
    # The permission of the person, what the installation has, what the organization allows, and
    # the permission to change the latter.
    rules: tuple[
        tuple[ApplicationKey, OrganizationPermission, bool, bool, OrganizationPermission], ...
    ] = (
        ("files", "attachments:add", True, True, "web:manage"),
        (
            "public_data",
            "attachments:add",
            settings.public_data_enabled,
            ctx.public_data,
            "web:manage",
        ),
        (
            "web",
            "web:use",
            installation.web and settings.missions_enabled,
            web.enabled,
            "web:manage",
        ),
        ("google_drive", "drive:connect", installation.google, True, "mail:manage"),
        ("gmail", "mail:connect", installation.google, ctx.mail_access != "off", "mail:manage"),
        (
            "google_calendar",
            "calendar:connect",
            installation.google,
            ctx.calendar_access != "off",
            "calendar:manage",
        ),
        (
            "gmail_send",
            "mail:send",
            installation.google and settings.missions_enabled,
            ctx.mail_sending != "off",
            "mail:manage_sending",
        ),
        (
            "google_docs",
            "results:export",
            installation.google,
            ctx.result_export_enabled,
            "results:manage_export",
        ),
        (
            "result_files",
            "results:download",
            True,
            ctx.result_files_enabled,
            "results:manage_export",
        ),
        ("browser", "copilot:use", True, ctx.copilot_access != "off", "copilot:manage"),
    )
    found = []
    for key, needed, installed, allowed, manages in rules:
        if needed not in may:
            continue
        if not installed or not allowed:
            fix = None if manages not in may else "organization" if installed else "operator"
            found.append(Application.model_validate({"key": key, "state": "ask_admin", "fix": fix}))
            continue
        own = mine.get(key)
        state = (
            "ready"
            if own is None or own.status == "active"
            else "to_connect"
            if own.status == "none"
            else "reconnect"
        )
        found.append(
            Application.model_validate(
                {"key": key, "state": state, "account": own.account if own is not None else None}
            )
        )
    if "attachments:add" in may:
        found += await _databases(db, ctx, databases)
    if "agents:use" in may:
        found += [
            Application(
                key="tool_server",
                state="ready"
                if server.connection in (None, "connected")
                else "to_connect"
                if server.connection == "none"
                else "reconnect",
                server_id=server.id,
                server_name=server.name,
                server_host=server.host,
                own_account=server.connection is not None,
            )
            for server in (await servers.list_choices(db)).servers
        ]
    is_manager = "tool_servers:manage" in may
    return Applications(
        applications=found,
        pluggable=await _pluggable(db, settings, servers) if is_manager else None,
        planned=list(PLANNED) if is_manager else None,
    )


async def _pluggable(
    db: RequestDb, settings: Settings, servers: ToolServers
) -> list[PluggableApplication]:
    mine = await servers.states(db, [one.url for one in PLUGGABLE if one.url is not None])
    found = []
    for one in PLUGGABLE:
        host = None if one.url is None else urlsplit(one.url).hostname
        found.append(
            PluggableApplication(
                name=one.name,
                family=one.family,
                url=one.url,
                host=host,
                example=one.example,
                sign_ins=list(one.sign_ins),
                key_guide=one.key_guide,
                app_guide=one.app_guide,
                state=None
                if one.url is None
                else mine.get(
                    one.url, "verified" if host in settings.mcp_allowed_hosts else "discovered"
                ),
            )
        )
    return found


async def _databases(
    db: RequestDb, ctx: OrgContext, databases: DataSourceService
) -> list[Application]:
    """Those open to the person; for a kind without any, what is missing (spec 052, FR-8)."""
    open_ones = (await databases.list_mine(db, ctx)).sources
    fix = None
    if "data_sources:manage" in ctx.permissions:
        fix = "databases" if databases.available else "operator"
    found = []
    for kind in DATABASES:
        mine = [one for one in open_ones if one.kind == kind]
        found += [
            Application(key=kind, state="ready", source_id=one.id, source_name=one.name)
            for one in mine
        ]
        if not mine:
            found.append(
                Application.model_validate({"key": kind, "state": "ask_admin", "fix": fix})
            )
    return found
