"""My Drive connection (spec 006, plan « Contrat API »; FR-1 to FR-9, FR-59, FR-60).

GET    /drive/connection      -> DriveConnection, mine only (`drive:manage_own`)
DELETE /drive/connection      -> 204 (`drive:manage_own`)
POST   /drive/authorizations  -> 204 + cookie `forge_drive_auth` (`drive:connect` in at least one
                                 organization); 503 `drive_unavailable`
GET    /drive/authorize       -> 302 to Google's consent page (`drive:manage_own`)
GET    /drive/callback        -> 302 to the application, `?drive=<DriveCallbackResult>`, or
                                 `?drive_export=<DriveCallbackResult>` for an authorization to
                                 send (spec 022): it follows the purpose of the request

GET    /drive/folders         -> DriveFolderList, my own folders (`drive:connect` somewhere); 409
                                 `drive_not_connected`, `drive_reconnect_required`, 404
                                 `drive_folder_not_found`, 503 `drive_unavailable`,
                                 `drive_unreachable`

GET    /drive/files           -> DriveFiles, my own folders and files (spec 053), like the folders

A browser cannot send the CSRF header when it navigates: the interface first POSTs (CSRF), then
navigates to the fixed address `/api/drive/authorize`, which redirects; it never navigates to an
address given by an answer. The browser never receives a Google token nor the code's exchange
(FR-4). No route keeps a database connection while it talks to Google: the request's transaction
is committed and released first.

Spec 022 (plan P2, ADR-0018), the authorization to send a result to Google (`drive.file`), apart
from the Drive connection and never mixed with it (FR-19); every route `drive:manage_own`:

GET    /drive/export-connection     -> DriveExportConnection, mine only
DELETE /drive/export-connection     -> 204; 503 `drive_unreachable` when Google could not revoke
                                       it (removed here all the same, FR-20)
POST   /drive/export-authorizations -> 204 + the same cookie; 503 `drive_unavailable`
GET    /drive/export-authorize      -> 302 to Google's consent page (`drive.file`)

The same four routes exist for reading one's mail (`mail-`, spec 023), one's calendar (`calendar-`,
spec 029) and for sending an email (`mail-sending-`, spec 041, `?mail_sending=`).

Nothing of it reaches the organization's audit log (FR-25).

These routes belong to the person: none reads `X-Organization-Id`.
"""

import hmac
from collections.abc import Mapping
from typing import Annotated, Final

from fastapi import APIRouter, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse

from app.api.dependencies import (
    CalendarDep,
    ClockDep,
    DriveDep,
    DriveExportDep,
    MailDep,
    MailSendingDep,
    SettingsDep,
)
from app.auth.people import SessionPrincipal
from app.core.authz import (
    OrganizationPermission,
    holds_somewhere,
    require_authenticated,
    require_somewhere,
)
from app.core.clock import Clock
from app.core.config import Settings
from app.core.security_log import SecurityEventName, security_event
from app.db.context import RequestDb, RequestDbDep
from app.drive.client import DriveError
from app.drive.oauth import DrivePurpose
from app.schemas.calendar import CalendarConnection
from app.schemas.drive import (
    DriveCallbackResult,
    DriveConnection,
    DriveExportConnection,
    DriveFileLocation,
    DriveFiles,
    DriveFolderList,
    DriveFolderLocation,
    DriveId,
    DriveSearchedName,
)
from app.schemas.emails import MailSendingConnection
from app.schemas.mail import MailConnection
from app.services import (
    calendar_connections,
    drive_connections,
    drive_export_connections,
    drive_files,
    email_rules,
    mail_connections,
    mail_sending_connections,
    organizations,
)
from app.services.drive_connections import (
    AUTHORIZATION_TTL,
    DriveConnections,
    PendingAuthorization,
    drive_unreachable,
)
from app.services.google_grants import GoogleGrants

router = APIRouter(prefix="/drive", tags=["drive"])

AUTH_COOKIE = "forge_drive_auth"
AUTH_COOKIE_PATH = "/api/drive"
# The errors of Google that have their own result; any other one is « error ».
_GOOGLE_ERRORS: Final[dict[str, DriveCallbackResult]] = {
    "access_denied": "denied",
    "admin_policy_enforced": "blocked",
}


# What the person must still hold when Google answers, and the event of a refusal.
_TO_CONNECT: Final[dict[DrivePurpose, tuple[OrganizationPermission, SecurityEventName]]] = {
    "read": ("drive:connect", "drive_connect_denied"),
    "mail": ("mail:connect", "mail_connect_denied"),
    "calendar": ("calendar:connect", "calendar_connect_denied"),
    "send": ("mail:send", "mail_send_connect_denied"),
}


OwnDrive = Annotated[SessionPrincipal, require_authenticated("drive:manage_own")]


# The parameter that brings the result back to the interface, by purpose of the request.
_RESULT_PARAMETERS: Final[dict[DrivePurpose, str]] = {
    "read": "drive",
    "export": "drive_export",
    "mail": "mail",
    "calendar": "calendar",
    "send": "mail_sending",
}


def _to_application(
    settings: Settings, result: DriveCallbackResult, purpose: DrivePurpose = "read"
) -> RedirectResponse:
    """Back to the interface, with a result of the closed list and nothing of Google's answer."""
    base = (settings.app_base_url or "").rstrip("/")
    return RedirectResponse(f"{base}/?{_RESULT_PARAMETERS[purpose]}={result}", status_code=302)


def _set_authorization_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        AUTH_COOKIE,
        token,
        max_age=int(AUTHORIZATION_TTL.total_seconds()),
        path=AUTH_COOKIE_PATH,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )


def _same_secret(received: str, expected: str) -> bool:
    return hmac.compare_digest(received.encode("utf-8"), expected.encode("utf-8"))


@router.get("/connection", name="get_drive_connection", response_model=DriveConnection)
async def get_drive_connection(
    principal: OwnDrive, db: RequestDbDep, drive: DriveDep
) -> DriveConnection:
    mine = await drive_connections.read_mine(db)
    return DriveConnection.model_validate(
        {
            "state": "not_connected" if mine is None else mine.status,
            "email": None if mine is None else mine.google_email,
            "can_connect": await holds_somewhere(db, "drive:connect"),
            "drive_available": drive.available,
        }
    )


@router.delete("/connection", name="disconnect_drive", status_code=204, response_class=Response)
async def disconnect_drive(principal: OwnDrive, db: RequestDbDep, drive: DriveDep) -> Response:
    """Disconnect my Drive (FR-9): always allowed, to a Guest too, and idempotent."""
    await drive.disconnect(db, principal)
    return Response(status_code=204)


@router.post(
    "/authorizations", name="start_drive_authorization", status_code=204, response_class=Response
)
async def start_drive_authorization(
    principal: Annotated[SessionPrincipal, require_somewhere("drive:connect")],
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Response:
    """« Connect my Drive » (FR-1): nothing is asked of Google yet."""
    drive.require_available()
    token = await drive_connections.start_authorization(db, principal, now=clock.now())
    response = Response(status_code=204)
    _set_authorization_cookie(response, settings, token)
    return response


@router.get("/authorize", name="authorize_drive", response_class=RedirectResponse, status_code=302)
async def authorize_drive(
    request: Request,
    principal: OwnDrive,
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> RedirectResponse:
    """Send the browser that started the authorization to Google."""
    return await _to_consent_page(request, principal, db, drive, settings, clock, "read")


async def _to_consent_page(
    request: Request,
    principal: SessionPrincipal,
    db: RequestDb,
    drive: DriveConnections,
    settings: Settings,
    clock: Clock,
    purpose: DrivePurpose,
) -> RedirectResponse:
    """Google's consent page for the request of this browser started for `purpose`; a request
    of the other purpose serves nobody here."""
    pending = await drive_connections.pending_authorization(
        db, principal, request.cookies.get(AUTH_COOKIE), now=clock.now(), purpose=purpose
    )
    await db.release()
    if pending is None:
        return _to_application(settings, "expired", purpose)
    if not drive.available:
        return _to_application(settings, "error", purpose)
    try:
        url = await drive.consent_url(pending, login_hint=principal.email)
    except DriveError:
        return _to_application(settings, "error", purpose)
    return RedirectResponse(url, status_code=302)


def _refused_by(
    pending: PendingAuthorization | None, state: str | None, error: str | None
) -> DriveCallbackResult | None:
    """Why the answer is refused before any code is exchanged, or None. An answer that this
    session did not start, forged, replayed or too late is one and the same refusal (FR-4);
    then what Google says in `error`, reduced to the closed list."""
    if pending is None or state is None or not _same_secret(state, pending.state):
        return "expired"
    if error is None:
        return None
    return _GOOGLE_ERRORS.get(error, "error")


async def _complete(
    request: Request,
    principal: SessionPrincipal,
    db: RequestDb,
    drive: DriveConnections,
    personal: Mapping[DrivePurpose, GoogleGrants],
    clock: Clock,
    code: str | None,
    state: str | None,
    error: str | None,
) -> tuple[DriveCallbackResult, DrivePurpose]:
    """The result of Google's answer, and the purpose of the request it answers."""
    pending, purpose = await drive_connections.consume_authorization(
        db, principal, request.cookies.get(AUTH_COOKIE), now=clock.now()
    )
    permission, denied_event = _TO_CONNECT.get(purpose, _TO_CONNECT["read"])
    may_connect = await holds_somewhere(db, permission)
    google_sub = await drive_connections.my_google_sub(db)
    await db.release()  # the request is consumed before anything is asked of Google
    refusal = _refused_by(pending, state, error)
    if refusal is None and (not code or not drive.available):
        refusal = "error"
    if refusal is not None:
        drive_connections.log_rejection(principal.user_id, refusal)
        return refusal, purpose
    assert pending is not None and code  # no refusal
    if pending.purpose == "export":  # spec 022: `drive:manage_own`, held by everyone signed in
        exports = personal["export"]
        return await exports.complete(principal, pending, code=code, google_sub=google_sub), purpose
    if not may_connect:  # no longer, since the departure (FR-1, constitution XI)
        security_event(denied_event, user_id=principal.user_id)
        return "error", purpose
    grant = personal.get(pending.purpose)
    if grant is not None:
        return await grant.complete(principal, pending, code=code, google_sub=google_sub), purpose
    return await drive.complete(principal, pending, code=code, google_sub=google_sub), purpose


@router.get("/callback", name="drive_callback", response_class=RedirectResponse, status_code=302)
async def drive_callback(
    request: Request,
    principal: OwnDrive,
    db: RequestDbDep,
    drive: DriveDep,
    exports: DriveExportDep,
    mail: MailDep,
    calendar: CalendarDep,
    sending: MailSendingDep,
    settings: SettingsDep,
    clock: ClockDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """Google's answer, then the interface with its closed result; the cookie is cleared. An
    answer to an authorization to send goes back with `?drive_export=` (spec 022), `?mail=`
    for the mail grant (spec 023), `?calendar=` for that of the calendar (spec 029) or
    `?mail_sending=` for that of the emails (spec 041)."""
    personal: dict[DrivePurpose, GoogleGrants] = {
        "export": exports,
        "mail": mail,
        "calendar": calendar,
        "send": sending,
    }
    result, purpose = await _complete(
        request, principal, db, drive, personal, clock, code, state, error
    )
    response = _to_application(settings, result, purpose)
    response.delete_cookie(
        AUTH_COOKIE,
        path=AUTH_COOKIE_PATH,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return response


@router.get("/folders", name="list_drive_folders", response_model=DriveFolderList)
async def list_drive_folders(
    principal: Annotated[SessionPrincipal, require_somewhere("drive:connect")],
    db: RequestDbDep,
    drive: DriveDep,
    location: DriveFolderLocation,
    folder_id: Annotated[DriveId | None, Query(alias="id")] = None,
) -> DriveFolderList:
    """The folders I can choose from, read in Drive with my own token (FR-60). `id` goes with the
    location « folder »; any other location ignores it."""
    if location == "folder" and folder_id is None:
        raise RequestValidationError(
            [{"type": "missing", "loc": ("query", "id"), "msg": "Field required", "input": None}]
        )
    drive.require_available()
    connection = await drive_connections.read_mine(db)
    await db.release()
    folders = await drive.list_folders(principal, connection, location, folder_id)
    return DriveFolderList(folders=folders)


@router.get("/files", name="browse_drive_files", response_model=DriveFiles)
async def browse_drive_files(
    principal: Annotated[SessionPrincipal, require_somewhere("drive:connect")],
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    location: DriveFileLocation,
    folder_id: Annotated[DriveId | None, Query(alias="id")] = None,
    name: Annotated[DriveSearchedName | None, Query()] = None,
) -> DriveFiles:
    """What I can open there, to take a file into a discussion (spec 053, FR-2). `id` goes with
    « folder », `name` with « search »; any other location ignores them."""
    missing = {"folder": folder_id is None and "id", "search": name is None and "name"}
    if field := missing.get(location):
        raise RequestValidationError(
            [{"type": "missing", "loc": ("query", field), "msg": "Field required", "input": None}]
        )
    drive.require_available()
    connection = await drive_connections.read_mine(db)
    await db.release()
    return await drive_files.browse(
        drive,
        principal,
        connection,
        location,
        folder_id=folder_id,
        name=name,
        max_file_bytes=settings.attachment_max_file_bytes,
    )


# --- the authorization to send a result to Google (spec 022) ---


@router.get(
    "/export-connection", name="get_drive_export_connection", response_model=DriveExportConnection
)
async def get_drive_export_connection(
    principal: OwnDrive, db: RequestDbDep
) -> DriveExportConnection:
    """My authorization to send (FR-19, FR-20): mine only, never anyone else's."""
    return drive_export_connections.view(await drive_export_connections.read_mine(db))


@router.delete(
    "/export-connection",
    name="remove_drive_export_connection",
    status_code=204,
    response_class=Response,
)
async def remove_drive_export_connection(
    principal: OwnDrive, db: RequestDbDep, exports: DriveExportDep
) -> Response:
    """Remove my authorization to send, here and at Google (FR-20); the Drive connection stays
    (FR-19). Idempotent."""
    if not await exports.remove(db, principal):
        raise drive_unreachable()
    return Response(status_code=204)


@router.post(
    "/export-authorizations",
    name="start_drive_export_authorization",
    status_code=204,
    response_class=Response,
)
async def start_drive_export_authorization(
    principal: OwnDrive,
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Response:
    """« Authorize the sending » (FR-17): nothing is asked of Google yet."""
    drive.require_available()
    token = await drive_connections.start_authorization(
        db, principal, now=clock.now(), purpose="export"
    )
    response = Response(status_code=204)
    _set_authorization_cookie(response, settings, token)
    return response


@router.get(
    "/export-authorize",
    name="authorize_drive_export",
    response_class=RedirectResponse,
    status_code=302,
)
async def authorize_drive_export(
    request: Request,
    principal: OwnDrive,
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> RedirectResponse:
    """Send the browser that started the authorization to send to Google (`drive.file`)."""
    return await _to_consent_page(request, principal, db, drive, settings, clock, "export")


# --- authorization to read one's Gmail (spec 023) ---


@router.get("/mail-connection", name="get_mail_connection", response_model=MailConnection)
async def get_mail_connection(
    principal: OwnDrive, db: RequestDbDep, mail: MailDep
) -> MailConnection:
    return mail_connections.view(
        await mail_connections.read_mine(db),
        can_connect=await holds_somewhere(db, "mail:connect"),
        available=mail.available,
    )


@router.delete(
    "/mail-connection", name="remove_mail_connection", status_code=204, response_class=Response
)
async def remove_mail_connection(principal: OwnDrive, db: RequestDbDep, mail: MailDep) -> Response:
    if not await mail.remove(db, principal):
        raise drive_unreachable()
    return Response(status_code=204)


@router.post(
    "/mail-authorizations",
    name="start_mail_authorization",
    status_code=204,
    response_class=Response,
)
async def start_mail_authorization(
    principal: Annotated[SessionPrincipal, require_somewhere("mail:connect")],
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Response:
    drive.require_available()
    token = await drive_connections.start_authorization(
        db, principal, now=clock.now(), purpose="mail"
    )
    response = Response(status_code=204)
    _set_authorization_cookie(response, settings, token)
    return response


@router.get(
    "/mail-authorize", name="authorize_mail", response_class=RedirectResponse, status_code=302
)
async def authorize_mail(
    request: Request,
    principal: OwnDrive,
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> RedirectResponse:
    return await _to_consent_page(request, principal, db, drive, settings, clock, "mail")


# --- authorization to read one's calendar (spec 029) ---


@router.get(
    "/calendar-connection", name="get_calendar_connection", response_model=CalendarConnection
)
async def get_calendar_connection(
    principal: OwnDrive, db: RequestDbDep, calendar: CalendarDep
) -> CalendarConnection:
    return calendar_connections.view(
        await calendar_connections.read_mine(db),
        can_connect=await holds_somewhere(db, "calendar:connect"),
        available=calendar.available,
    )


@router.delete(
    "/calendar-connection",
    name="remove_calendar_connection",
    status_code=204,
    response_class=Response,
)
async def remove_calendar_connection(
    principal: OwnDrive, db: RequestDbDep, calendar: CalendarDep
) -> Response:
    if not await calendar.remove(db, principal):
        raise drive_unreachable()
    return Response(status_code=204)


@router.post(
    "/calendar-authorizations",
    name="start_calendar_authorization",
    status_code=204,
    response_class=Response,
)
async def start_calendar_authorization(
    principal: Annotated[SessionPrincipal, require_somewhere("calendar:connect")],
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Response:
    drive.require_available()
    token = await drive_connections.start_authorization(
        db, principal, now=clock.now(), purpose="calendar"
    )
    response = Response(status_code=204)
    _set_authorization_cookie(response, settings, token)
    return response


@router.get(
    "/calendar-authorize",
    name="authorize_calendar",
    response_class=RedirectResponse,
    status_code=302,
)
async def authorize_calendar(
    request: Request,
    principal: OwnDrive,
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> RedirectResponse:
    return await _to_consent_page(request, principal, db, drive, settings, clock, "calendar")


# --- authorization to send an email in one's own name (spec 041) ---


@router.get(
    "/mail-sending-connection",
    name="get_mail_sending_connection",
    response_model=MailSendingConnection,
)
async def get_mail_sending_connection(
    principal: OwnDrive, db: RequestDbDep, sending: MailSendingDep
) -> MailSendingConnection:
    return mail_sending_connections.view(
        await mail_sending_connections.read_mine(db),
        can_connect=await holds_somewhere(db, "mail:send"),
        available=sending.available,
    )


@router.delete(
    "/mail-sending-connection",
    name="remove_mail_sending_connection",
    status_code=204,
    response_class=Response,
)
async def remove_mail_sending_connection(
    principal: OwnDrive, db: RequestDbDep, sending: MailSendingDep, request: Request
) -> Response:
    """The rules by which emails leave without a click end with it, everywhere (spec 045)."""
    memberships = await organizations.list_mine(db)
    revoked = await sending.remove(db, principal)
    state = request.app.state
    for one in memberships:
        await email_rules.end_without_authorization(state, principal, one.id)
    if not revoked:
        raise drive_unreachable()
    return Response(status_code=204)


@router.post(
    "/mail-sending-authorizations",
    name="start_mail_sending_authorization",
    status_code=204,
    response_class=Response,
)
async def start_mail_sending_authorization(
    principal: Annotated[SessionPrincipal, require_somewhere("mail:send")],
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Response:
    drive.require_available()
    token = await drive_connections.start_authorization(
        db, principal, now=clock.now(), purpose="send"
    )
    response = Response(status_code=204)
    _set_authorization_cookie(response, settings, token)
    return response


@router.get(
    "/mail-sending-authorize",
    name="authorize_mail_sending",
    response_class=RedirectResponse,
    status_code=302,
)
async def authorize_mail_sending(
    request: Request,
    principal: OwnDrive,
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> RedirectResponse:
    return await _to_consent_page(request, principal, db, drive, settings, clock, "send")
