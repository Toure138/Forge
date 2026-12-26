"""The authorization to send a result to Google (spec 022, plan P2, ADR-0018; FR-17 to FR-22,
FR-25, FR-26).

A copy of the Drive connection of 006 (`services/drive_connections.py`), never mixed with it
(FR-19): its own personal table, `drive_export_connections` (RLS forced on the current user, no
organization, nothing for `forge_worker`), the scope `drive.file` only, and a refresh token
encrypted with its purpose (`TokenCipher`, « export »): a ciphertext of the Drive connection never
opens here, nor the reverse. No mount follows it: nothing else depends on it.

The authorization starts and comes back like the Drive connection (same request table, cookie and
callback), the request carrying `purpose = "export"`. In the database the status is `connected`
or `reconnect_required`; the API says `active` for the first (`view`).

Nothing of it reaches the organization's audit log (FR-25): it belongs to the person. No token,
code, address nor `sub` is ever logged. No call to Google happens inside a transaction.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.dependencies import Principal
from app.core.clock import Clock
from app.core.config import Settings
from app.core.security_log import security_event
from app.db import tables
from app.db.context import RequestDb, user_transaction
from app.drive.client import DriveError
from app.drive.log import log_event
from app.drive.oauth import AccessToken, DriveAuthorizationRefused, DriveGrant, DriveOAuth
from app.drive.tokens import AccessTokens, ReconnectRequired, TokenCipher, UndecryptableToken
from app.schemas.drive import (
    DriveCallbackResult,
    DriveExportConnection,
    DriveExportConnectionStatus,
)
from app.services.drive_connections import (
    REFUSAL_RESULTS,
    PendingAuthorization,
    drive_unavailable,
    log_rejection,
)


@dataclass(frozen=True)
class ExportConnection:
    """The current user's authorization to send: its generation, its address and its status in
    the database (`connected`, `reconnect_required`)."""

    connection_id: UUID
    google_email: str
    status: str
    refresh_token_ciphertext: bytes = field(repr=False)


def view(connection: ExportConnection | None) -> DriveExportConnection:
    """What the API says of it: `none`, `active` or `reconnect_required`."""
    if connection is None:
        return DriveExportConnection(status="none", google_email=None)
    status: DriveExportConnectionStatus = (
        "active" if connection.status == "connected" else "reconnect_required"
    )
    return DriveExportConnection(status=status, google_email=connection.google_email)


def _current_user(db: RequestDb) -> UUID:
    if db.user_id is None:
        raise RuntimeError("an authorization to send needs the current user (set_user)")
    return db.user_id


def _connection(row: Any) -> ExportConnection | None:
    if row is None:
        return None
    return ExportConnection(
        row.connection_id, row.google_email, row.status, bytes(row.refresh_token_ciphertext)
    )


_t = tables.drive_export_connections
_COLUMNS = (_t.c.connection_id, _t.c.google_email, _t.c.status, _t.c.refresh_token_ciphertext)


async def read_mine(db: RequestDb, *, lock: bool = False) -> ExportConnection | None:
    """The current user's authorization to send, or None. `lock`: `FOR SHARE`."""
    statement = select(*_COLUMNS).where(_t.c.user_id == _current_user(db))
    if lock:
        statement = statement.with_for_update(read=True)
    return _connection((await db.connection.execute(statement)).one_or_none())


async def delete_mine(db: RequestDb) -> ExportConnection | None:
    """Delete the current user's authorization to send; returns what it was, or None."""
    statement = delete(_t).where(_t.c.user_id == _current_user(db)).returning(*_COLUMNS)
    return _connection((await db.connection.execute(statement)).one_or_none())


async def replace(db: RequestDb, grant: DriveGrant, ciphertext: bytes, *, now: datetime) -> UUID:
    """Write the user's authorization to send, replacing theirs, with a new `connection_id`."""
    values = {
        "connection_id": uuid4(),
        "google_sub": grant.google_sub,
        "google_email": grant.google_email,
        "refresh_token_ciphertext": ciphertext,
        "status": "connected",
        "granted_at": now,
        "updated_at": now,
    }
    statement = upsert(_t).values(user_id=_current_user(db), **values)
    await db.connection.execute(
        statement.on_conflict_do_update(index_elements=[_t.c.user_id], set_=values)
    )
    connection_id = values["connection_id"]
    assert isinstance(connection_id, UUID)
    return connection_id


async def mark_reconnect_required(db: RequestDb, connection_id: UUID, *, now: datetime) -> bool:
    """The current user's authorization to send becomes « to be renewed » (FR-22), if it is still
    this generation and still `connected`; True when it changed."""
    changed = await db.connection.execute(
        update(_t)
        .where(_t.c.user_id == _current_user(db))
        .where(_t.c.connection_id == connection_id)
        .where(_t.c.status == "connected")
        .values(status="reconnect_required", updated_at=now)
    )
    return changed.rowcount == 1


class DriveExportConnections:
    """The application's side of everyone's authorization to send. `oauth` is the Drive
    connection's (same client, same transport limited to Google's hosts)."""

    def __init__(
        self, engine: AsyncEngine, settings: Settings, oauth: DriveOAuth, clock: Clock
    ) -> None:
        self._engine = engine
        self._settings = settings
        self._clock = clock
        self._cipher = TokenCipher.from_settings(settings)
        self.oauth = oauth
        self.tokens = AccessTokens(oauth, clock, purpose="export")

    @property
    def available(self) -> bool:
        return self._settings.drive_available()

    async def complete(
        self, principal: Principal, pending: PendingAuthorization, *, code: str, google_sub: str
    ) -> DriveCallbackResult:
        """Exchange the code of a consumed « export » request (`drive.file` and the person's own
        account required, FR-17, FR-18), then write the authorization. The caller holds no
        database connection. A refused authorization leaves nothing: the token received is
        already revoked by `exchange_code`."""
        if self._cipher is None:
            return "error"
        try:
            grant = await self.oauth.exchange_code(
                code=code,
                code_verifier=pending.code_verifier,
                nonce=pending.nonce,
                expected_sub=google_sub,
                purpose="export",
            )
        except DriveAuthorizationRefused as refused:
            result = REFUSAL_RESULTS[refused.reason]
            log_rejection(principal.user_id, result)
            if not refused.revoked and refused.reason != "provider_error":
                security_event("drive_revocation_failed", user_id=principal.user_id)
            return result
        ciphertext = self._cipher.encrypt(principal.user_id, grant.refresh_token, "export")
        async with user_transaction(self._engine, principal) as db:
            connection_id = await replace(db, grant, ciphertext, now=self._clock.now())
        self.tokens.remember(
            principal.user_id,
            connection_id,
            AccessToken(grant.access_token, grant.access_expires_at),
        )
        return "connected"

    async def remove(self, db: RequestDb, principal: Principal) -> bool:
        """Remove the person's authorization to send (FR-20): the row and the token in memory go
        first, committed (`db` is released), then Google is asked to revoke it. False when it
        could not be revoked at Google (unreachable, or the stored token cannot be read): it is
        removed here all the same. The Drive connection is not touched (FR-19)."""
        user_id = principal.user_id
        connection = await delete_mine(db)
        self.tokens.forget(user_id)
        await db.release()
        if connection is None:
            return True
        self.tokens.disconnect(user_id, connection.connection_id)
        if self._cipher is None:
            return False
        try:
            token = self._cipher.decrypt(user_id, connection.refresh_token_ciphertext, "export")
            await self.oauth.revoke(token)
        except (UndecryptableToken, DriveError):
            security_event("drive_revocation_failed", user_id=user_id)
            return False
        return True

    async def refresh_token(self, principal: Principal, connection: ExportConnection) -> str:
        """The refresh token of the person's own authorization to send. One that cannot be
        read (key changed, ciphertext of another purpose or person) becomes « to be renewed »:
        `ReconnectRequired`, as when it already is."""
        if self._cipher is None:
            raise drive_unavailable()
        if connection.status != "connected":
            raise ReconnectRequired()
        try:
            return self._cipher.decrypt(
                principal.user_id, connection.refresh_token_ciphertext, "export"
            )
        except UndecryptableToken:
            log_event("connection_unusable", level=logging.WARNING, user_id=principal.user_id)
            await self.to_be_renewed(principal, connection)
            raise ReconnectRequired() from None

    async def to_be_renewed(self, principal: Principal, connection: ExportConnection) -> None:
        """Mark it « to be renewed » in a short transaction of its own (FR-22)."""
        async with user_transaction(self._engine, principal) as db:
            await mark_reconnect_required(db, connection.connection_id, now=self._clock.now())
