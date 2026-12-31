"""The Drive connection of a person (spec 006, plan « Connexion Drive »; FR-1 to FR-9, FR-54).

The connection belongs to the person, to no organization: `drive_connections` and
`drive_authorization_requests` are personal tables (RLS forced on the current user, ADR-0007), and
every query also filters on that user explicitly.

Authorization, in three requests of the browser:
1. `start_authorization`: an authorization request (`state`, `nonce`, PKCE verifier) bound to the
   person and to their session, valid `AUTHORIZATION_TTL`; its token goes in a cookie, the
   database keeps hashes of both tokens only.
2. `pending_authorization`: read again to send the browser to Google.
3. `consume_authorization`: deleted when Google answers, whatever the answer, BEFORE any call to
   Google: an answer never serves twice.
Spec 022: a request carries its `purpose`, « read » (this connection) or « export » (the
authorization to send a result, `services/drive_export_connections.py`): the same three steps, the
same cookie and the same callback, which follows the purpose of the request it consumes.

`DriveConnections` is what the application keeps for its whole life: the OAuth client, the access
tokens in memory and the cipher. None of its calls to Google happens inside a transaction: the
routes commit and release theirs first, and a result is written in a short transaction of its
own (`user_transaction`).

The mounts follow the connection of their holder, in each of their organizations (FR-17): suspended
once it is destroyed, to be synchronized once it is renewed. One transaction per organization
(RLS): the failure of one neither stops the others nor undoes what was done to the connection.
"""

import hmac
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final, Literal
from uuid import UUID, uuid4

import httpx
from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.dependencies import Principal, SessionPrincipal
from app.auth.provider import code_challenge_s256, new_code_verifier
from app.auth.sessions import hash_token, new_token
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.security_log import security_event
from app.db import tables
from app.db.context import RequestDb, organization_transaction, user_transaction
from app.drive.client import (
    FOLDER_FIELDS,
    FOLDER_TYPE,
    MY_DRIVE_ROOT,
    DriveClient,
    DriveError,
    is_drive_id,
    is_refusal,
)
from app.drive.log import log_event
from app.drive.oauth import (
    AccessToken,
    DriveAuthorizationRefused,
    DriveGrant,
    DriveOAuth,
    DrivePurpose,
    RefusalReason,
)
from app.drive.tokens import (
    AccessTokens,
    ConnectionGone,
    ReconnectRequired,
    TokenCipher,
    UndecryptableToken,
)
from app.schemas.drive import (
    MAX_FOLDERS,
    DriveCallbackResult,
    DriveFolder,
    DriveFolderLocation,
)
from app.services import drive_suspensions, organizations

AUTHORIZATION_TTL: Final = timedelta(minutes=10)
# What the person is told of each refusal of `DriveOAuth.exchange_code`. Without offline access
# (U2), the authorization is as incomplete as with Drive unticked.
REFUSAL_RESULTS: Final[dict[RefusalReason, DriveCallbackResult]] = {
    "wrong_account": "wrong_account",
    "partial": "partial",
    "no_refresh_token": "partial",
    "invalid_id_token": "error",
    "provider_error": "error",
}


def drive_unavailable() -> ApiError:
    """Drive is not configured on this installation (FR-6): the same answer everywhere."""
    return ApiError(503, "drive_unavailable", "Drive is not available.")


def drive_unreachable() -> ApiError:
    """Google did not give a usable answer now: never why (FR-58)."""
    return ApiError(503, "drive_unreachable", "Drive cannot be reached.")


def drive_not_connected() -> ApiError:
    return ApiError(409, "drive_not_connected", "Connect your Drive first.")


def drive_reconnect_required() -> ApiError:
    return ApiError(409, "drive_reconnect_required", "Your Drive connection must be renewed.")


def drive_folder_not_found() -> ApiError:
    """Unknown, not accessible, in the trash, or not a folder: one answer (FR-11)."""
    return ApiError(404, "drive_folder_not_found", "Folder not found or not accessible.")


@dataclass(frozen=True)
class Connection:
    """The current user's connection: its generation, its address and its status
    (`connected`, `reconnect_required`)."""

    connection_id: UUID
    google_email: str
    status: str
    refresh_token_ciphertext: bytes = field(repr=False)


@dataclass(frozen=True)
class PendingAuthorization:
    """An authorization in progress, read with the cookie of the browser that started it, and
    what it is for (spec 022)."""

    state: str = field(repr=False)
    nonce: str = field(repr=False)
    code_verifier: str = field(repr=False)
    purpose: DrivePurpose = "read"


def log_rejection(user_id: UUID, result: DriveCallbackResult) -> None:
    """A refused answer of Google on the platform's security log (FR-56): the person and the
    closed result only."""
    if result == "wrong_account":
        security_event("drive_wrong_account", user_id=user_id)
    elif result != "connected":
        security_event("drive_callback_rejected", user_id=user_id, reason=result)


def _current_user(db: RequestDb) -> UUID:
    if db.user_id is None:
        raise RuntimeError("a Drive connection needs the current user (set_user)")
    return db.user_id


def _connection(row: Any) -> Connection | None:
    if row is None:
        return None
    return Connection(
        row.connection_id, row.google_email, row.status, bytes(row.refresh_token_ciphertext)
    )


async def read_mine(db: RequestDb, *, lock: bool = False) -> Connection | None:
    """The current user's connection, or None. `lock`: `FOR SHARE`, so that it can be neither
    deleted nor replaced before the end of the transaction."""
    c = tables.drive_connections
    statement = select(
        c.c.connection_id, c.c.google_email, c.c.status, c.c.refresh_token_ciphertext
    ).where(c.c.user_id == _current_user(db))
    if lock:
        statement = statement.with_for_update(read=True)
    return _connection((await db.connection.execute(statement)).one_or_none())


def check_usable(connection: Connection | None) -> Connection:
    """409 `drive_not_connected` or `drive_reconnect_required` unless `connection` can be used."""
    if connection is None:
        raise drive_not_connected()
    if connection.status != "connected":
        raise drive_reconnect_required()
    return connection


async def delete_mine(db: RequestDb) -> Connection | None:
    """Delete the current user's connection; returns what it was, or None."""
    c = tables.drive_connections
    statement = (
        delete(c)
        .where(c.c.user_id == _current_user(db))
        .returning(c.c.connection_id, c.c.google_email, c.c.status, c.c.refresh_token_ciphertext)
    )
    return _connection((await db.connection.execute(statement)).one_or_none())


# --- the authorization in progress ---


async def start_authorization(
    db: RequestDb, principal: SessionPrincipal, *, now: datetime, purpose: DrivePurpose = "read"
) -> str:
    """Purge the user's expired requests, store a new one for `purpose` bound to this session,
    and return its token (the cookie's value; stored hashed)."""
    r = tables.drive_authorization_requests
    user_id = _current_user(db)
    await db.connection.execute(
        delete(r).where(r.c.user_id == user_id).where(r.c.expires_at <= now)
    )
    token = new_token()
    await db.connection.execute(
        insert(r).values(
            token_hash=hash_token(token),
            user_id=user_id,
            session_token_hash=principal.session_token_hash,
            state=new_token(),
            nonce=new_token(),
            code_verifier=new_code_verifier(),
            created_at=now,
            expires_at=now + AUTHORIZATION_TTL,
            purpose=purpose,
        )
    )
    return token


async def pending_authorization(
    db: RequestDb,
    principal: SessionPrincipal,
    token: str | None,
    *,
    now: datetime,
    purpose: DrivePurpose = "read",
) -> PendingAuthorization | None:
    """The request of `token`, if this session of this user started it for `purpose` less than
    `AUTHORIZATION_TTL` ago. It stays usable: only Google's answer consumes it."""
    if not token:
        return None
    r = tables.drive_authorization_requests
    statement = (
        select(r.c.state, r.c.nonce, r.c.code_verifier)
        .where(r.c.token_hash == hash_token(token))
        .where(r.c.user_id == _current_user(db))
        .where(r.c.session_token_hash == principal.session_token_hash)
        .where(r.c.expires_at > now)
        .where(r.c.purpose == purpose)
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        return None
    return PendingAuthorization(row.state, row.nonce, row.code_verifier, purpose)


async def consume_authorization(
    db: RequestDb, principal: SessionPrincipal, token: str | None, *, now: datetime
) -> tuple[PendingAuthorization | None, DrivePurpose]:
    """Delete the request of `token`, then return it if it may serve: started by this session,
    not expired. A request presented by another session of the same user, or too late, is
    deleted too and serves nobody. One DELETE: two concurrent answers cannot both get it.

    Also returned, the purpose of the request deleted, even one that serves nobody, so that the
    browser goes back to the screen that started it (« read » when there is none)."""
    if not token:
        return None, "read"
    r = tables.drive_authorization_requests
    statement = (
        delete(r)
        .where(r.c.token_hash == hash_token(token))
        .where(r.c.user_id == _current_user(db))
        .returning(
            r.c.state,
            r.c.nonce,
            r.c.code_verifier,
            r.c.session_token_hash,
            r.c.expires_at,
            r.c.purpose,
        )
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        return None, "read"
    purpose: DrivePurpose = "read"
    if row.purpose == "export":
        purpose = "export"
    elif row.purpose == "mail":
        purpose = "mail"
    elif row.purpose == "calendar":
        purpose = "calendar"
    elif row.purpose == "send":
        purpose = "send"
    if row.expires_at <= now:
        return None, purpose
    if not hmac.compare_digest(bytes(row.session_token_hash), principal.session_token_hash):
        return None, purpose
    return PendingAuthorization(row.state, row.nonce, row.code_verifier, purpose), purpose


async def my_google_sub(db: RequestDb) -> str:
    """The stable Google identifier the user signs in to Forge with (FR-3)."""
    u = tables.users
    statement = select(u.c.google_sub).where(u.c.id == _current_user(db))
    sub: str = (await db.connection.execute(statement)).scalar_one()
    return sub


async def _replace(db: RequestDb, grant: DriveGrant, ciphertext: bytes, now: datetime) -> UUID:
    """Write the user's connection, replacing theirs, with a new `connection_id`: no access token
    of the previous generation serves again. The previous refresh token is not revoked: Google
    revokes the authorization as a whole, the one just given included."""
    c = tables.drive_connections
    values = {
        "connection_id": uuid4(),
        "google_sub": grant.google_sub,
        "google_email": grant.google_email,
        "refresh_token_ciphertext": ciphertext,
        "status": "connected",
        "granted_at": now,
        "updated_at": now,
    }
    statement = upsert(c).values(user_id=_current_user(db), **values)
    await db.connection.execute(
        statement.on_conflict_do_update(index_elements=[c.c.user_id], set_=values)
    )
    connection_id = values["connection_id"]
    assert isinstance(connection_id, UUID)
    return connection_id


async def mark_reconnect_required(db: RequestDb, connection_id: UUID, *, now: datetime) -> bool:
    """The current user's connection becomes « to be renewed » (FR-8), if it is still this
    generation and still « connected »; True when it changed."""
    c = tables.drive_connections
    changed = await db.connection.execute(
        update(c)
        .where(c.c.user_id == _current_user(db))
        .where(c.c.connection_id == connection_id)
        .where(c.c.status == "connected")
        .values(status="reconnect_required", updated_at=now)
    )
    return changed.rowcount == 1


def _folders(
    entries: list[dict[str, Any]], kind: Literal["folder", "shared_drive"]
) -> list[DriveFolder]:
    """Google's entries (untrusted: one without a valid identifier or a text name is left out),
    sorted by name whatever the case."""
    folders = [
        DriveFolder(id=e["id"], name=e["name"], kind=kind)
        for e in entries
        if is_drive_id(e["id"]) and isinstance(e["name"], str)
    ]
    return sorted(folders, key=lambda f: (f.name.casefold(), f.id))


def folders_shown(entries: list[dict[str, Any]]) -> list[DriveFolder]:
    """Folders that Google listed with other things (spec 053)."""
    return _folders(entries, "folder")


async def open_folder(
    drive: DriveClient, folder_id: str, *, fields: str = FOLDER_FIELDS
) -> dict[str, Any]:
    """The folder `folder_id` as Drive shows it to the person; `drive_folder_not_found` when it is
    unknown, not accessible, in the trash, or not a folder (FR-11). `fields` holds at least
    `id,mimeType,trashed`."""
    try:
        folder = await drive.get_file(folder_id, fields=fields)
    except DriveError as error:
        if is_refusal(error):
            raise drive_folder_not_found() from None
        raise
    if folder.get("id") != folder_id or "mimeType" not in folder or "trashed" not in folder:
        raise DriveError("files.get", "unexpected", 200)
    if folder["mimeType"] != FOLDER_TYPE or folder["trashed"] is not False:
        raise drive_folder_not_found()
    return folder


async def _folders_in(drive: DriveClient, folder_id: str) -> list[DriveFolder]:
    """The folders of a folder the person can open; otherwise `drive_folder_not_found`."""
    drive_id = (await open_folder(drive, folder_id)).get("driveId")
    try:
        entries = await drive.list_folders(
            folder_id, limit=MAX_FOLDERS, drive_id=drive_id if is_drive_id(drive_id) else None
        )
    except DriveError as error:
        if is_refusal(error):
            raise drive_folder_not_found() from None
        raise
    return _folders(entries, "folder")


class DriveConnections:
    """The application's side of everyone's Drive connection. `http` is an `httpx.AsyncClient`
    on `GoogleOnlyTransport`. Built at startup whether Drive is available or not (FR-6): only
    `require_available` and the status depend on the configuration."""

    def __init__(
        self, engine: AsyncEngine, settings: Settings, http: httpx.AsyncClient, clock: Clock
    ) -> None:
        self._engine = engine
        self._settings = settings
        self._clock = clock
        self._http = http
        self._cipher = TokenCipher.from_settings(settings)
        self.oauth = DriveOAuth(settings, http, clock)
        self.tokens = AccessTokens(self.oauth, clock)

    @property
    def available(self) -> bool:
        return self._settings.drive_available()

    def require_available(self) -> None:
        """503 `drive_unavailable` when Drive is not configured here (FR-6, AC-8)."""
        if not self.available:
            raise drive_unavailable()

    async def consent_url(self, pending: PendingAuthorization, *, login_hint: str) -> str:
        """The address of Google's consent page for `pending` (`DriveError` when Google's
        configuration cannot be read)."""
        return await self.oauth.consent_url(
            state=pending.state,
            nonce=pending.nonce,
            code_challenge=code_challenge_s256(pending.code_verifier),
            login_hint=login_hint,
            purpose=pending.purpose,
        )

    async def complete(
        self, principal: Principal, pending: PendingAuthorization, *, code: str, google_sub: str
    ) -> DriveCallbackResult:
        """Exchange the code of a consumed request, then write the connection. The caller holds
        no database connection. A refused authorization leaves nothing (the token received is
        already revoked by `exchange_code`)."""
        if self._cipher is None:
            return "error"
        try:
            grant = await self.oauth.exchange_code(
                code=code,
                code_verifier=pending.code_verifier,
                nonce=pending.nonce,
                expected_sub=google_sub,
            )
        except DriveAuthorizationRefused as refused:
            result = REFUSAL_RESULTS[refused.reason]
            log_rejection(principal.user_id, result)
            # `provider_error`: Google gave no token, there was nothing to revoke.
            if not refused.revoked and refused.reason != "provider_error":
                security_event("drive_revocation_failed", user_id=principal.user_id)
            return result
        ciphertext = self._cipher.encrypt(principal.user_id, grant.refresh_token)
        async with user_transaction(self._engine, principal) as db:
            connection_id = await _replace(db, grant, ciphertext, self._clock.now())
        self.tokens.remember(
            principal.user_id,
            connection_id,
            AccessToken(grant.access_token, grant.access_expires_at),
        )
        security_event("drive_connected", user_id=principal.user_id)
        await self._in_each_organization(principal, self._synchronize_again)
        return "connected"

    async def disconnect(self, db: RequestDb, principal: Principal) -> None:
        """Destroy the person's connection now, then suspend the mounts the person holds (FR-17),
        then ask Google to revoke the authorization (FR-9): Google may take its whole time limit
        to answer, and nothing waits for it. The row and the token in memory go first,
        committed: a failure of what follows never keeps them. Without a connection, only the
        mounts a previous disconnection could not suspend are left to do. `db` is released."""
        user_id = principal.user_id
        connection = await delete_mine(db)
        self.tokens.forget(user_id)
        await db.release()
        if connection is not None:
            # Once more, after the commit: a request that read the row before it gets no token.
            self.tokens.disconnect(user_id, connection.connection_id)
            security_event("drive_disconnected", user_id=user_id)
        await self._in_each_organization(principal, self._stop_mounts)
        if connection is not None and not await self._revoke(user_id, connection):
            security_event("drive_revocation_failed", user_id=user_id)

    async def _in_each_organization(
        self, principal: Principal, act: Callable[[RequestDb, UUID], Awaitable[None]]
    ) -> None:
        """`act(db, user id)` in a transaction of its own per organization of the person. A
        failure of the database is logged, without its text, and the next organization is done.
        An organization the person has left is not among them: their mounts there were suspended
        by the departure."""
        user_id = principal.user_id
        try:
            async with user_transaction(self._engine, principal) as db:
                mine = [organization.id for organization in await organizations.list_mine(db)]
        except SQLAlchemyError:
            log_event("mounts_not_updated", level=logging.ERROR, user_id=user_id)
            return
        for organization_id in mine:
            try:
                async with organization_transaction(self._engine, principal, organization_id) as db:
                    await act(db, user_id)
            except SQLAlchemyError:
                log_event(
                    "mounts_not_updated",
                    level=logging.ERROR,
                    organization_id=organization_id,
                    user_id=user_id,
                )

    async def _stop_mounts(self, db: RequestDb, user_id: UUID) -> None:
        """The mounts of a destroyed connection are suspended and the person's access checks in
        the organization forgotten (FR-39); unless the person has connected again meanwhile."""
        if await read_mine(db, lock=True) is not None:
            return
        await drive_suspensions.suspend(
            db,
            holder_id=user_id,
            reason="holder_connection_unusable",
            settings=self._settings,
            now=self._clock.now(),
        )
        k = tables.drive_access_checks
        await db.connection.execute(
            delete(k).where(k.c.organization_id == db.organization_id).where(k.c.user_id == user_id)
        )

    async def _synchronize_again(self, db: RequestDb, user_id: UUID) -> None:
        await drive_suspensions.request_sync_of_suspended(
            db, holder_id=user_id, now=self._clock.now()
        )

    async def _revoke(self, user_id: UUID, connection: Connection) -> bool:
        """Ask Google to revoke the refresh token of a destroyed connection; False when it could
        not be done (Google does not answer, or the stored token cannot be read)."""
        if self._cipher is None:
            return False
        try:
            token = self._cipher.decrypt(user_id, connection.refresh_token_ciphertext)
            await self.oauth.revoke(token)
        except (UndecryptableToken, DriveError):
            return False
        return True

    # --- using a connection (its own person's only, FR-7) ---

    async def access_token(self, principal: Principal, connection: Connection) -> str:
        """An access token of the person's own `connection`, read in their own transaction (which
        is released: Google may be asked). The first use that finds the connection unusable
        marks it « to be renewed » (FR-8, AC-7, AC-8): `ReconnectRequired`. `ConnectionGone`:
        disconnected meanwhile. `DriveError`: Google cannot be reached."""
        if self._cipher is None:
            raise drive_unavailable()
        if connection.status != "connected":
            raise ReconnectRequired()
        user_id = principal.user_id
        try:
            refresh_token = self._cipher.decrypt(user_id, connection.refresh_token_ciphertext)
        except UndecryptableToken:
            log_event("connection_unusable", level=logging.WARNING, user_id=user_id)
            await self._to_be_renewed(principal, connection)
            raise ReconnectRequired() from None
        try:
            return await self.tokens.get(user_id, connection.connection_id, refresh_token)
        except ReconnectRequired:
            log_event(
                "connection_unusable",
                level=logging.WARNING,
                user_id=user_id,
                category="invalid_grant",
            )
            await self._to_be_renewed(principal, connection)
            raise

    def client_for(
        self, access_token: str, *, user_id: UUID, organization_id: UUID | None = None
    ) -> DriveClient:
        """A client on `access_token`, which `access_token()` gave for this person's own
        connection."""
        return DriveClient(
            self._http,
            access_token,
            timeout=self._settings.drive_request_timeout_seconds,
            organization_id=organization_id,
            user_id=user_id,
        )

    async def _to_be_renewed(self, principal: Principal, connection: Connection) -> None:
        async with user_transaction(self._engine, principal) as db:
            changed = await mark_reconnect_required(
                db, connection.connection_id, now=self._clock.now()
            )
        if changed:
            security_event("drive_reconnect_required", user_id=principal.user_id)

    async def read[T](
        self,
        principal: Principal,
        connection: Connection,
        use: Callable[[DriveClient], Awaitable[T]],
    ) -> T:
        """`use` with a client on the person's own access token. Drive refuses a token still in
        memory (401: the person withdrew the access at Google): it is dropped and renewed once,
        which tells whether the connection is « to be renewed »."""
        renewed = False
        while True:
            token = await self.access_token(principal, connection)
            client = DriveClient(
                self._http,
                token,
                timeout=self._settings.drive_request_timeout_seconds,
                user_id=principal.user_id,
            )
            try:
                return await use(client)
            except DriveError as error:
                if error.http_status != 401 or renewed:
                    raise
                self.tokens.forget(principal.user_id, token)
                renewed = True

    async def answer[T](
        self,
        principal: Principal,
        connection: Connection | None,
        use: Callable[[DriveClient], Awaitable[T]],
    ) -> T:
        """`read`, for a route: what prevents it is the API's refusal (409 `drive_not_connected`,
        `drive_reconnect_required`, 503 `drive_unreachable`), never what Google said."""
        if connection is None:
            raise drive_not_connected()
        try:
            return await self.read(principal, connection, use)
        except ReconnectRequired:
            raise drive_reconnect_required() from None
        except ConnectionGone:
            raise drive_not_connected() from None
        except DriveError:
            raise drive_unreachable() from None

    async def list_folders(
        self,
        principal: Principal,
        connection: Connection | None,
        location: DriveFolderLocation,
        folder_id: str | None,
    ) -> list[DriveFolder]:
        """The folder picker (FR-60): the person's own folders, at most `MAX_FOLDERS`."""

        async def use(drive: DriveClient) -> list[DriveFolder]:
            if location == "shared_drives":
                return _folders(await drive.list_shared_drives(limit=MAX_FOLDERS), "shared_drive")
            if location == "shared_with_me":
                return _folders(await drive.list_folders(None, limit=MAX_FOLDERS), "folder")
            if location == "my_drive":
                root = await drive.get_file(MY_DRIVE_ROOT, fields="id")
                if not is_drive_id(root.get("id")):
                    raise DriveError("files.get", "unexpected", 200)
                return _folders(await drive.list_folders(root["id"], limit=MAX_FOLDERS), "folder")
            if folder_id is None:
                raise ValueError("the location « folder » needs an identifier")
            return await _folders_in(drive, folder_id)

        return await self.answer(principal, connection, use)
