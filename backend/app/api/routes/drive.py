"""My Drive connection (spec 006, plan « Contrat API »; FR-1 to FR-9, FR-59, FR-60).

GET    /drive/connection      -> DriveConnection, mine only (`drive:manage_own`)
DELETE /drive/connection      -> 204 (`drive:manage_own`)
POST   /drive/authorizations  -> 204 + cookie `forge_drive_auth` (`drive:connect` in at least one
                                 organization); 503 `drive_unavailable`
GET    /drive/authorize       -> 302 to Google's consent page (`drive:manage_own`)
GET    /drive/callback        -> 302 to the application, `?drive=<DriveCallbackResult>`

GET    /drive/folders         -> DriveFolderList, my own folders (`drive:connect` somewhere); 409
                                 `drive_not_connected`, `drive_reconnect_required`, 404
                                 `drive_folder_not_found`, 503 `drive_unavailable`,
                                 `drive_unreachable`

A browser cannot send the CSRF header when it navigates: the interface first POSTs (CSRF), then
navigates to the fixed address `/api/drive/authorize`, which redirects; it never navigates to an
address given by an answer. The browser never receives a Google token nor the code's exchange
(FR-4). No route keeps a database connection while it talks to Google: the request's transaction
is committed and released first.

These routes belong to the person: none reads `X-Organization-Id`.
"""

import hmac
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse

from app.api.dependencies import ClockDep, SettingsDep
from app.auth.dependencies import Principal
from app.core.authz import holds_somewhere, require_authenticated, require_somewhere
from app.core.clock import Clock
from app.core.config import Settings
from app.core.security_log import security_event
from app.db.context import RequestDb, RequestDbDep
from app.drive.client import DriveError
from app.schemas.drive import (
    DriveCallbackResult,
    DriveConnection,
    DriveFolderList,
    DriveFolderLocation,
    DriveId,
)
from app.services import drive_connections
from app.services.drive_connections import (
    AUTHORIZATION_TTL,
    DriveConnections,
    PendingAuthorization,
)

router = APIRouter(prefix="/drive", tags=["drive"])

AUTH_COOKIE = "forge_drive_auth"
AUTH_COOKIE_PATH = "/api/drive"
# The errors of Google that have their own result; any other one is « error ».
_GOOGLE_ERRORS: Final[dict[str, DriveCallbackResult]] = {
    "access_denied": "denied",
    "admin_policy_enforced": "blocked",
}


def _drive(request: Request) -> DriveConnections:
    drive: DriveConnections = request.app.state.drive
    return drive


DriveDep = Annotated[DriveConnections, Depends(_drive)]
OwnDrive = Annotated[Principal, require_authenticated("drive:manage_own")]


def _to_application(settings: Settings, result: DriveCallbackResult) -> RedirectResponse:
    """Back to the interface, with a result of the closed list and nothing of Google's answer."""
    base = (settings.app_base_url or "").rstrip("/")
    return RedirectResponse(f"{base}/?drive={result}", status_code=302)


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
    principal: Annotated[Principal, require_somewhere("drive:connect")],
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Response:
    """« Connect my Drive » (FR-1): nothing is asked of Google yet."""
    drive.require_available()
    token = await drive_connections.start_authorization(db, principal, now=clock.now())
    response = Response(status_code=204)
    response.set_cookie(
        AUTH_COOKIE,
        token,
        max_age=int(AUTHORIZATION_TTL.total_seconds()),
        path=AUTH_COOKIE_PATH,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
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
    pending = await drive_connections.pending_authorization(
        db, principal, request.cookies.get(AUTH_COOKIE), now=clock.now()
    )
    await db.release()
    if pending is None:
        return _to_application(settings, "expired")
    if not drive.available:
        return _to_application(settings, "error")
    try:
        url = await drive.consent_url(pending, login_hint=principal.email)
    except DriveError:
        return _to_application(settings, "error")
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
    principal: Principal,
    db: RequestDb,
    drive: DriveConnections,
    clock: Clock,
    code: str | None,
    state: str | None,
    error: str | None,
) -> DriveCallbackResult:
    pending = await drive_connections.consume_authorization(
        db, principal, request.cookies.get(AUTH_COOKIE), now=clock.now()
    )
    may_connect = await holds_somewhere(db, "drive:connect")
    google_sub = await drive_connections.my_google_sub(db)
    await db.release()  # the request is consumed before anything is asked of Google
    refusal = _refused_by(pending, state, error)
    if refusal is None and (not code or not drive.available):
        refusal = "error"
    if refusal is not None:
        drive_connections.log_rejection(principal.user_id, refusal)
        return refusal
    assert pending is not None and code  # no refusal
    if not may_connect:  # no longer, since the departure (FR-1, constitution XI)
        security_event("drive_connect_denied", user_id=principal.user_id)
        return "error"
    return await drive.complete(principal, pending, code=code, google_sub=google_sub)


@router.get("/callback", name="drive_callback", response_class=RedirectResponse, status_code=302)
async def drive_callback(
    request: Request,
    principal: OwnDrive,
    db: RequestDbDep,
    drive: DriveDep,
    settings: SettingsDep,
    clock: ClockDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """Google's answer, then the interface with its closed result; the cookie is cleared."""
    result = await _complete(request, principal, db, drive, clock, code, state, error)
    response = _to_application(settings, result)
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
    principal: Annotated[Principal, require_somewhere("drive:connect")],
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
