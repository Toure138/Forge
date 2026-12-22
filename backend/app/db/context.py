"""Per-request database access and security context (ADR-0003, decision 4).

One HTTP request = one connection and ONE transaction. The RLS context is set inside that
transaction with `SELECT set_config(name, value, true)` (the parameterized equivalent of
`SET LOCAL`): it disappears at COMMIT or ROLLBACK, so nothing is left on the connection when the
pool hands it to the next request. Never use a session-level `SET`.

Every query is parameterized: values are always bound, never concatenated into SQL.

A refusal raises an exception, which rolls the request transaction back, and any audit entry
written in it with it. `RequestDb.record_denial` therefore writes the `denied` entry in a separate
transaction that it commits itself, before raising (plan, « Refus journalisés sans être annulés »).
"""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, NoReturn
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.errors import ApiError
from app.schemas.audit import AuditAction, AuditDetailValue, AuditTargetType
from app.services import audit

if TYPE_CHECKING:
    from app.auth.dependencies import Principal  # app.auth.dependencies imports this module

_SET_USER = text(
    "SELECT set_config('app.user_id', :user_id, true),"
    " set_config('app.user_email', :user_email, true)"
)
_SET_ORGANIZATION = text("SELECT set_config('app.organization_id', :organization_id, true)")


class RequestDb:
    """The request's connection, inside its transaction, with the context it carries."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.connection = connection
        self.user_id: UUID | None = None
        self.user_email: str | None = None
        self.organization_id: UUID | None = None

    async def set_user(self, user_id: UUID, email_normalized: str) -> None:
        """Current user, for the RLS policies and the self-reader functions.

        Both the id (`app.user_id`: memberships, conversations) and the normalized email
        (`app.user_email`: invitations addressed to the user) are needed.
        """
        await self.connection.execute(
            _SET_USER, {"user_id": str(user_id), "user_email": email_normalized}
        )
        self.user_id, self.user_email = user_id, email_normalized

    async def set_organization(self, organization_id: UUID) -> None:
        """Active organization: the organization tables only show (and accept) its rows."""
        await self.connection.execute(_SET_ORGANIZATION, {"organization_id": str(organization_id)})
        self.organization_id = organization_id

    async def record_denial(
        self,
        error: ApiError,
        *,
        action: AuditAction,
        now: datetime,
        target_type: AuditTargetType | None = None,
        target_id: str | None = None,
        details: Mapping[str, AuditDetailValue] | None = None,
    ) -> NoReturn:
        """Log a refusal in the active organization's audit log, then raise `error`.

        ROLLBACK (the request's writes are undone) -> new transaction -> context set again ->
        INSERT `denied` entry -> COMMIT -> raise. The request transaction's own ROLLBACK, run when
        `error` propagates, then has nothing left to undo.
        """
        user_id, user_email, organization_id = self.user_id, self.user_email, self.organization_id
        if organization_id is None:
            raise RuntimeError("record_denial needs an active organization (set_organization)")
        await self.connection.rollback()
        await self.connection.begin()
        if user_id is not None and user_email is not None:
            await self.set_user(user_id, user_email)
        await self.set_organization(organization_id)
        await audit.record(
            self,
            action=action,
            outcome="denied",
            now=now,
            target_type=target_type,
            target_id=target_id,
            details=details,
        )
        await self.commit_and_raise(error)

    async def release(self) -> None:
        """Commit the request's transaction and give the connection back to the pool, before a long
        wait that needs no database (the model's answer in `invoke`). Nothing stays locked (the
        session row updated by `touch`, a new conversation) and no connection is held meanwhile.
        The request can no longer use the database afterwards: any query raises."""
        await self.connection.commit()
        await self.connection.close()

    async def commit_and_raise(self, error: ApiError) -> NoReturn:
        """Commit what the request wrote so far, then raise `error` (e.g. an invitation marked
        expired on use stays expired although the request answers 410)."""
        await self.connection.commit()
        raise error


@asynccontextmanager
async def request_transaction(engine: AsyncEngine) -> AsyncIterator[RequestDb]:
    """Connect, BEGIN, yield; COMMIT on success, ROLLBACK on exception (then re-raise). After
    `RequestDb.release()`, there is no transaction left: that COMMIT or ROLLBACK does nothing."""
    async with engine.connect() as connection:
        await connection.begin()
        try:
            yield RequestDb(connection)
        except Exception:
            await connection.rollback()
            raise
        await connection.commit()


@asynccontextmanager
async def user_transaction(engine: AsyncEngine, principal: "Principal") -> AsyncIterator[RequestDb]:
    """A short transaction of its own on the person's own data (spec 006: their Drive connection,
    written after Google answered), outside the request's, long committed: the user is set as in
    a request, with no organization. COMMIT at the end, ROLLBACK on exception."""
    async with request_transaction(engine) as db:
        await db.set_user(principal.user_id, principal.email_normalized)
        yield db


@asynccontextmanager
async def organization_transaction(
    engine: AsyncEngine, principal: "Principal", organization_id: UUID
) -> AsyncIterator[RequestDb]:
    """A short transaction of its own, outside the request's (spec 003: the usage log, written
    AFTER the model answered, when the request's transaction is long committed). The context is
    set as in a request (`app.user_id`, `app.user_email`, `app.organization_id`, transaction-
    local): COMMIT at the end, ROLLBACK on exception."""
    async with user_transaction(engine, principal) as db:
        await db.set_organization(organization_id)
        yield db


@asynccontextmanager
async def worker_transaction(
    engine: AsyncEngine, organization_id: UUID
) -> AsyncIterator[RequestDb]:
    """A transaction of the ingestion worker (spec 004, FR-33), on its `forge_worker` engine: set
    on the organization of the job it works on (`app.organization_id`, transaction-local), with
    no user. COMMIT at the end, ROLLBACK on exception. Every query of the worker but the claim
    (`app_claim_ingestion_job`, which needs no context) runs in one of these."""
    async with request_transaction(engine) as db:
        await db.set_organization(organization_id)
        yield db


async def request_db(request: Request) -> AsyncIterator[RequestDb]:
    """FastAPI dependency: the request's transaction, on the application's engine."""
    engine: AsyncEngine = request.app.state.engine
    async with request_transaction(engine) as db:
        yield db


# `scope="function"`: the transaction is committed and the connection released when the route
# function returns, BEFORE the response is sent. A streamed response (SSE) therefore holds no
# connection and never runs before its database work is committed.
RequestDbDep = Annotated[RequestDb, Depends(request_db, scope="function")]
