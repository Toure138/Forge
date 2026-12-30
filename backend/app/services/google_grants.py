"""Storage and service common to the independent Google grants of specs 022, 023, 029 and 041.

Each purpose uses its own personal table, encrypted refresh tokens and in-memory access tokens.
The original Drive connection (006) has its own lifecycle because mounts depend on it.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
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
from app.schemas.drive import DriveCallbackResult, DriveExportConnectionStatus
from app.services.drive_connections import (
    REFUSAL_RESULTS,
    PendingAuthorization,
    drive_unavailable,
    log_rejection,
)

GrantPurpose = Literal["export", "mail", "calendar", "send"]


@dataclass(frozen=True)
class GrantConnection:
    connection_id: UUID
    google_email: str
    status: str
    refresh_token_ciphertext: bytes = field(repr=False)


def status_of(connection: GrantConnection | None) -> DriveExportConnectionStatus:
    if connection is None:
        return "none"
    return "active" if connection.status == "connected" else "reconnect_required"


def _current_user(db: RequestDb) -> UUID:
    if db.user_id is None:
        raise RuntimeError("a personal grant needs the current user (set_user)")
    return db.user_id


def _connection(row: Any) -> GrantConnection | None:
    if row is None:
        return None
    return GrantConnection(
        row.connection_id, row.google_email, row.status, bytes(row.refresh_token_ciphertext)
    )


class PersonalGrantStore:
    """Selects the allowlisted table for one purpose; every operation names the current user."""

    def __init__(self, purpose: GrantPurpose) -> None:
        self.purpose = purpose
        self._table = {
            "export": tables.drive_export_connections,
            "mail": tables.gmail_connections,
            "calendar": tables.calendar_connections,
            "send": tables.gmail_send_connections,
        }[purpose]
        c = self._table.c
        self._columns = (c.connection_id, c.google_email, c.status, c.refresh_token_ciphertext)

    async def read_mine(self, db: RequestDb, *, lock: bool = False) -> GrantConnection | None:
        """The current user's grant, or None; a shared lock when requested."""
        statement = select(*self._columns).where(self._table.c.user_id == _current_user(db))
        if lock:
            statement = statement.with_for_update(read=True)
        return _connection((await db.connection.execute(statement)).one_or_none())

    async def delete_mine(self, db: RequestDb) -> GrantConnection | None:
        statement = (
            delete(self._table)
            .where(self._table.c.user_id == _current_user(db))
            .returning(*self._columns)
        )
        return _connection((await db.connection.execute(statement)).one_or_none())

    async def replace(
        self, db: RequestDb, grant: DriveGrant, ciphertext: bytes, *, now: datetime
    ) -> UUID:
        connection_id = uuid4()
        values = {
            "connection_id": connection_id,
            "google_sub": grant.google_sub,
            "google_email": grant.google_email,
            "refresh_token_ciphertext": ciphertext,
            "status": "connected",
            "granted_at": now,
            "updated_at": now,
        }
        statement = upsert(self._table).values(user_id=_current_user(db), **values)
        await db.connection.execute(
            statement.on_conflict_do_update(index_elements=[self._table.c.user_id], set_=values)
        )
        return connection_id

    async def mark_reconnect_required(
        self, db: RequestDb, connection_id: UUID, *, now: datetime
    ) -> bool:
        c = self._table.c
        changed = await db.connection.execute(
            update(self._table)
            .where(c.user_id == _current_user(db))
            .where(c.connection_id == connection_id)
            .where(c.status == "connected")
            .values(status="reconnect_required", updated_at=now)
        )
        return changed.rowcount == 1


class GoogleGrants:
    """Personal grants for one purpose, with independent storage and access-token cache."""

    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        oauth: DriveOAuth,
        clock: Clock,
        store: PersonalGrantStore,
    ) -> None:
        self._store = store
        self._engine = engine
        self._settings = settings
        self._clock = clock
        self._cipher = TokenCipher.from_settings(settings)
        self.oauth = oauth
        self.tokens = AccessTokens(oauth, clock, purpose=self._store.purpose)

    async def current(self, principal: Principal) -> GrantConnection | None:
        async with user_transaction(self._engine, principal) as db:
            return await self._store.read_mine(db)

    @property
    def available(self) -> bool:
        return self._settings.drive_available()

    async def complete(
        self, principal: Principal, pending: PendingAuthorization, *, code: str, google_sub: str
    ) -> DriveCallbackResult:
        """Exchange the code of a consumed request (its own scope and the person's own
        account required), then write the authorization. The caller holds no
        database connection. A refused authorization leaves nothing: the token received is
        already revoked by `exchange_code`."""
        if pending.purpose != self._store.purpose:
            log_rejection(principal.user_id, "error")
            return "error"
        if self._cipher is None:
            return "error"
        try:
            grant = await self.oauth.exchange_code(
                code=code,
                code_verifier=pending.code_verifier,
                nonce=pending.nonce,
                expected_sub=google_sub,
                purpose=self._store.purpose,
            )
        except DriveAuthorizationRefused as refused:
            result = REFUSAL_RESULTS[refused.reason]
            log_rejection(principal.user_id, result)
            if not refused.revoked and refused.reason != "provider_error":
                security_event("drive_revocation_failed", user_id=principal.user_id)
            return result
        ciphertext = self._cipher.encrypt(
            principal.user_id, grant.refresh_token, self._store.purpose
        )
        async with user_transaction(self._engine, principal) as db:
            connection_id = await self._store.replace(db, grant, ciphertext, now=self._clock.now())
        self.tokens.remember(
            principal.user_id,
            connection_id,
            AccessToken(grant.access_token, grant.access_expires_at),
        )
        return "connected"

    async def remove(self, db: RequestDb, principal: Principal) -> bool:
        """Remove the person's authorization for this purpose: the row and the token in memory go
        first, committed (`db` is released), then Google is asked to revoke it. False when it
        could not be revoked at Google (unreachable, or the stored token cannot be read): it is
        removed here all the same. The other personal grants are independent."""
        user_id = principal.user_id
        connection = await self._store.delete_mine(db)
        self.tokens.forget(user_id)
        await db.release()
        if connection is None:
            return True
        self.tokens.disconnect(user_id, connection.connection_id)
        if self._cipher is None:
            return False
        try:
            token = self._cipher.decrypt(
                user_id, connection.refresh_token_ciphertext, self._store.purpose
            )
            await self.oauth.revoke(token)
        except (UndecryptableToken, DriveError):
            security_event("drive_revocation_failed", user_id=user_id)
            return False
        return True

    async def refresh_token(self, principal: Principal, connection: GrantConnection) -> str:
        """The refresh token of the person's own authorization for this purpose. One that cannot be
        read (key changed, ciphertext of another purpose or person) becomes « to be renewed »:
        `ReconnectRequired`, as when it already is."""
        if self._cipher is None:
            raise drive_unavailable()
        if connection.status != "connected":
            raise ReconnectRequired()
        try:
            return self._cipher.decrypt(
                principal.user_id, connection.refresh_token_ciphertext, self._store.purpose
            )
        except UndecryptableToken:
            log_event("connection_unusable", level=logging.WARNING, user_id=principal.user_id)
            await self.to_be_renewed(principal, connection)
            raise ReconnectRequired() from None

    async def to_be_renewed(self, principal: Principal, connection: GrantConnection) -> None:
        """Mark it « to be renewed » in a short transaction of its own (FR-22)."""
        async with user_transaction(self._engine, principal) as db:
            await self._store.mark_reconnect_required(
                db, connection.connection_id, now=self._clock.now()
            )
