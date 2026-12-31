"""The connection of a person to a tool server, with their own account (spec 056, ADR-0044).

As for Drive (`drive_connections`): a request bound to the person, their session and the server,
valid ten minutes, whose token goes in a cookie and which is deleted by the first answer of the
publisher, before anything is asked of it. The cookie says the organization, which that answer does
not give: a forged one leads to no row.

The tokens are encrypted, for one row only. A publisher often takes a refresh token once: a short
lease in the row lets one process renew it, and the others wait for what it brings. No network
inside a transaction.
"""

import asyncio
import hmac
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID, uuid4

import httpx
from pydantic import SecretStr
from sqlalchemy import delete, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncEngine

from app.applications.catalog import SIGN_INS, SignIn
from app.auth.dependencies import SessionPrincipal
from app.auth.provider import new_code_verifier
from app.auth.sessions import hash_token, new_token
from app.core.authz import OrgContext, permissions_now
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.security_log import security_event
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.schemas.tool_servers import ToolConnection, ToolConnectionResult
from app.tool_servers.network import Resolver
from app.tool_servers.oauth import (
    ClientApp,
    LoginClient,
    LoginError,
    Terms,
    Tokens,
    app_of,
    consent_url,
)
from app.tool_servers.secrets import AppSecretCipher, TokensCipher, UndecryptableSecret

SERVERS = tables.tool_servers
LOGINS = tables.tool_server_logins
CONNECTIONS = tables.tool_server_connections
REQUESTS = tables.tool_server_authorizations

AUTHORIZATION_TTL: Final = timedelta(minutes=10)
MIN_VALIDITY: Final = timedelta(minutes=2)
LEASE: Final = timedelta(seconds=30)
_WAIT_SECONDS: Final = 0.5
_CALLBACK: Final = "/api/tool-servers/callback"


class NotConnected(Exception):
    """The person has no connection, or must connect again."""


class PublisherUnreachable(Exception):
    """The connection may still be good: the publisher did not answer."""


@dataclass(frozen=True)
class _Login:
    """What is needed to speak to the publisher of a server."""

    server_id: UUID
    terms: Terms
    app: ClientApp
    hosts: tuple[str, ...]


@dataclass(frozen=True)
class _Pending:
    organization_id: UUID
    server_id: UUID
    state: str = field(repr=False)
    code_verifier: str = field(repr=False)


def _org(db: RequestDb) -> UUID:
    assert db.organization_id is not None
    return db.organization_id


def _person(db: RequestDb) -> UUID:
    assert db.user_id is not None
    return db.user_id


def _is_same(received: str | None, expected: str) -> bool:
    return received is not None and hmac.compare_digest(received.encode(), expected.encode())


def _known(host: str) -> SignIn:
    return SIGN_INS.get(host, SignIn(()))


def _organization_of(cookie: str) -> tuple[UUID, str] | None:
    given, _, token = cookie.partition(".")
    try:
        return UUID(given), token
    except ValueError:
        return None


class ToolConnections:
    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        clock: Clock,
        *,
        resolver: Resolver,
        transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._engine = engine
        self._settings = settings
        self._clock = clock
        self._sleep = sleep
        self._secrets = AppSecretCipher.from_settings(settings)
        self._tokens = TokensCipher.from_settings(settings)
        self.client = LoginClient(resolver, transport_factory)

    @property
    def redirect_uri(self) -> str | None:
        """Where the publisher sends the person back; None without `APP_BASE_URL`."""
        base = self._settings.app_base_url
        return None if not base else base.rstrip("/") + _CALLBACK

    def hosts_of(self, host: str) -> tuple[str, ...]:
        """Where Forge may speak, and send a person, to connect to the server at `host` (FR-9)."""
        return (host, *_known(host).hosts, *self._settings.mcp_allowed_hosts)

    # --- when an administrator adds the server ---

    async def agree(
        self, url: str, host: str, client_id: str | None, secret: SecretStr | None
    ) -> tuple[Terms, ClientApp]:
        """What the publisher says, and Forge as it knows it; no transaction is open."""
        if self.redirect_uri is None:
            raise ApiError(409, "tool_server_login_unsupported", "No address to come back to.")
        hosts = self.hosts_of(host)
        try:
            terms = await self.client.discover(url, hosts, _known(host).scopes)
            if query := _known(host).query:
                terms = replace(terms, authorization_url=f"{terms.authorization_url}?{query}")
            if client_id is not None:
                return terms, app_of(terms, client_id, secret)
            return terms, await self.client.register(terms, hosts, self.redirect_uri)
        except LoginError as error:
            raise _said(error) from None

    async def record_login(
        self, db: RequestDb, server_id: UUID, terms: Terms, app: ClientApp, now: datetime
    ) -> None:
        assert self._secrets is not None
        await db.connection.execute(
            insert(LOGINS).values(
                organization_id=_org(db),
                server_id=server_id,
                issuer=terms.issuer,
                resource=terms.resource,
                authorization_url=terms.authorization_url,
                token_url=terms.token_url,
                revocation_url=terms.revocation_url,
                scopes=" ".join(terms.scopes),
                says_issuer=terms.says_issuer,
                client_id=app.client_id,
                client_secret_ciphertext=None
                if app.secret is None
                else self._secrets.encrypt(_org(db), server_id, app.secret),
                auth_method=app.auth_method,
                created_at=now,
            )
        )

    # --- what is shown ---

    async def mine(self, db: RequestDb, server_ids: Sequence[UUID]) -> dict[UUID, ToolConnection]:
        """The state of my connections; a server that is absent has none."""
        rows = await db.connection.execute(
            select(CONNECTIONS.c.server_id, CONNECTIONS.c.status).where(
                CONNECTIONS.c.organization_id == _org(db),
                CONNECTIONS.c.user_id == _person(db),
                CONNECTIONS.c.server_id.in_(server_ids),
            )
        )
        return {
            row.server_id: "connected" if row.status == "connected" else "reconnect" for row in rows
        }

    async def scopes(self, db: RequestDb, server_id: UUID) -> list[str]:
        query = select(LOGINS.c.scopes).where(
            LOGINS.c.organization_id == _org(db), LOGINS.c.server_id == server_id
        )
        found = (await db.connection.execute(query)).scalar_one_or_none()
        return (found or "").split()

    # --- the agreement of the person ---

    async def start(self, db: RequestDb, principal: SessionPrincipal, server_id: UUID) -> str:
        """The value of the cookie; the caller checked the server."""
        now, token = self._clock.now(), new_token()
        await db.connection.execute(
            delete(REQUESTS).where(REQUESTS.c.user_id == _person(db), REQUESTS.c.expires_at <= now)
        )
        await db.connection.execute(
            insert(REQUESTS).values(
                token_hash=hash_token(token),
                user_id=_person(db),
                organization_id=_org(db),
                server_id=server_id,
                session_token_hash=principal.session_token_hash,
                state=new_token(),
                code_verifier=new_code_verifier(),
                created_at=now,
                expires_at=now + AUTHORIZATION_TTL,
            )
        )
        return f"{_org(db)}.{token}"

    async def consent(self, principal: SessionPrincipal, cookie: str | None) -> str | None:
        """The page of the publisher, for the browser that started; None: too late."""
        named = _organization_of(cookie or "")
        if named is None or self.redirect_uri is None:
            return None
        organization_id, token = named
        async with organization_transaction(self._engine, principal, organization_id) as db:
            row = (
                await db.connection.execute(
                    select(REQUESTS).where(
                        REQUESTS.c.token_hash == hash_token(token),
                        REQUESTS.c.user_id == principal.user_id,
                        REQUESTS.c.session_token_hash == principal.session_token_hash,
                        REQUESTS.c.expires_at > self._clock.now(),
                    )
                )
            ).one_or_none()
            login = None if row is None else await self._login(db, row.server_id)
        if row is None or login is None:
            return None
        return consent_url(
            login.terms,
            login.app,
            redirect_uri=self.redirect_uri,
            state=row.state,
            code_verifier=row.code_verifier,
        )

    async def complete(
        self,
        principal: SessionPrincipal,
        cookie: str | None,
        *,
        code: str | None,
        state: str | None,
        issuer: str | None,
        error: str | None,
    ) -> ToolConnectionResult:
        """A request serves once, whatever the answer."""
        pending, login = await self._consume(principal, cookie)
        result: ToolConnectionResult
        if pending is None or login is None or not _is_same(state, pending.state):
            result = "expired"
        elif (issuer is not None or login.terms.says_issuer) and issuer != login.terms.issuer:
            result = "error"  # the answer of another publisher (RFC 9207)
        elif error is not None:
            result = "denied" if error == "access_denied" else "error"
        elif not code or self.redirect_uri is None:
            result = "error"
        else:
            result = await self._exchange(principal, pending, login, code, self.redirect_uri)
        if result != "connected":
            security_event("tool_callback_rejected", user_id=principal.user_id, reason=result)
        return result

    async def _consume(
        self, principal: SessionPrincipal, cookie: str | None
    ) -> tuple[_Pending | None, _Login | None]:
        named = _organization_of(cookie or "")
        if named is None:
            return None, None
        organization_id, token = named
        async with organization_transaction(self._engine, principal, organization_id) as db:
            row = (
                await db.connection.execute(
                    delete(REQUESTS)
                    .where(
                        REQUESTS.c.token_hash == hash_token(token),
                        REQUESTS.c.user_id == principal.user_id,
                    )
                    .returning(REQUESTS)
                )
            ).one_or_none()
            if (
                row is None
                or row.expires_at <= self._clock.now()
                or not hmac.compare_digest(
                    bytes(row.session_token_hash), principal.session_token_hash
                )
                or "agents:use" not in await permissions_now(db, organization_id, principal.user_id)
            ):
                return None, None
            login = await self._login(db, row.server_id)
        return _Pending(organization_id, row.server_id, row.state, row.code_verifier), login

    async def _exchange(
        self,
        principal: SessionPrincipal,
        pending: _Pending,
        login: _Login,
        code: str,
        redirect_uri: str,
    ) -> ToolConnectionResult:
        assert self._tokens is not None
        try:
            tokens = await self.client.exchange(
                login.terms,
                login.app,
                login.hosts,
                code=code,
                code_verifier=pending.code_verifier,
                redirect_uri=redirect_uri,
                now=self._clock.now(),
            )
        except LoginError:
            return "error"
        connection_id, now = uuid4(), self._clock.now()
        values = {
            "connection_id": connection_id,
            "tokens_ciphertext": self._tokens.encrypt(
                pending.organization_id, pending.server_id, principal.user_id, connection_id, tokens
            ),
            "status": "connected",
            "lease_until": None,
            "granted_at": now,
            "updated_at": now,
        }
        async with organization_transaction(self._engine, principal, pending.organization_id) as db:
            still = await db.connection.execute(
                select(SERVERS.c.id)
                .where(
                    SERVERS.c.organization_id == _org(db),
                    SERVERS.c.id == pending.server_id,
                )
                .with_for_update(key_share=True, read=True)
            )
            if still.one_or_none() is None or "agents:use" not in await permissions_now(
                db, pending.organization_id, principal.user_id
            ):
                return "error"
            key = [CONNECTIONS.c.organization_id, CONNECTIONS.c.server_id, CONNECTIONS.c.user_id]
            await db.connection.execute(
                upsert(CONNECTIONS)
                .values(
                    organization_id=pending.organization_id,
                    server_id=pending.server_id,
                    user_id=principal.user_id,
                    **values,
                )
                .on_conflict_do_update(index_elements=key, set_=values)
            )
        security_event(
            "tool_connected", user_id=principal.user_id, organization_id=pending.organization_id
        )
        return "connected"

    # --- its use ---

    async def access(self, ctx: OrgContext, server_id: UUID) -> SecretStr:
        """The token of the person, renewed when it is about to end; no transaction is open."""
        for _ in range(int(LEASE.total_seconds() / _WAIT_SECONDS) + 1):
            now = self._clock.now()
            async with organization_transaction(
                self._engine, ctx.principal, ctx.organization_id
            ) as db:
                row = await self._row(db, server_id)
                tokens = None if row is None else self._opened(row)
                if row is None or row["status"] != "connected" or tokens is None:
                    raise NotConnected
                if tokens.expires_at is None or tokens.expires_at - now > MIN_VALIDITY:
                    return tokens.access
                if tokens.refresh is None:
                    if tokens.expires_at > now:
                        return tokens.access
                    await self._to_be_renewed(db, row["connection_id"], now)
                    login = None
                else:
                    login = await self._login(db, server_id)
                    held = await self._leased(db, row, now)
            if login is None or tokens.refresh is None:
                raise NotConnected
            if held:
                return await self._renewed(ctx, login, row, tokens.refresh)
            await self._sleep(_WAIT_SECONDS)
        raise PublisherUnreachable

    async def _leased(self, db: RequestDb, row: RowMapping, now: datetime) -> bool:
        """Only for the tokens that were read: another process may just have renewed them, and the
        old refresh token would then be refused."""
        taken = await db.connection.execute(
            update(CONNECTIONS)
            .where(
                CONNECTIONS.c.organization_id == _org(db),
                CONNECTIONS.c.user_id == _person(db),
                CONNECTIONS.c.connection_id == row["connection_id"],
                CONNECTIONS.c.tokens_ciphertext == row["tokens_ciphertext"],
                or_(CONNECTIONS.c.lease_until.is_(None), CONNECTIONS.c.lease_until <= now),
            )
            .values(lease_until=now + LEASE)
        )
        return taken.rowcount == 1

    async def _renewed(
        self, ctx: OrgContext, login: _Login, row: RowMapping, refresh: SecretStr
    ) -> SecretStr:
        assert self._tokens is not None
        tokens, refused = None, False
        try:
            tokens = await self.client.refresh(
                login.terms, login.app, login.hosts, refresh, self._clock.now()
            )
        except LoginError as error:
            refused = error.problem == "refused"
        now = self._clock.now()
        async with organization_transaction(self._engine, ctx.principal, ctx.organization_id) as db:
            if refused:
                await self._to_be_renewed(db, row["connection_id"], now)
            else:
                values: dict[str, Any] = {"lease_until": None}
                if tokens is not None:
                    values |= {
                        "tokens_ciphertext": self._tokens.encrypt(
                            row["organization_id"],
                            row["server_id"],
                            row["user_id"],
                            row["connection_id"],
                            tokens,
                        ),
                        "updated_at": now,
                    }
                await db.connection.execute(
                    update(CONNECTIONS)
                    .where(
                        CONNECTIONS.c.organization_id == _org(db),
                        CONNECTIONS.c.user_id == _person(db),
                        CONNECTIONS.c.connection_id == row["connection_id"],
                    )
                    .values(**values)
                )
        if tokens is not None:
            return tokens.access
        raise NotConnected if refused else PublisherUnreachable

    async def refused(self, ctx: OrgContext, server_id: UUID, token: SecretStr) -> None:
        """The server did not take `token`: the person must connect again, unless they did."""
        async with organization_transaction(self._engine, ctx.principal, ctx.organization_id) as db:
            row = await self._row(db, server_id)
            tokens = None if row is None else self._opened(row)
            if row is not None and tokens is not None and tokens.access == token:
                await self._to_be_renewed(db, row["connection_id"], self._clock.now())

    async def _to_be_renewed(self, db: RequestDb, connection_id: UUID, now: datetime) -> None:
        await db.connection.execute(
            update(CONNECTIONS)
            .where(
                CONNECTIONS.c.organization_id == _org(db),
                CONNECTIONS.c.user_id == _person(db),
                CONNECTIONS.c.connection_id == connection_id,
            )
            .values(status="reconnect_required", lease_until=None, updated_at=now)
        )

    async def remove(self, db: RequestDb, server_id: UUID) -> None:
        """Erased here first, committed; then the publisher is asked to forget it (FR-8)."""
        organization_id, user_id = _org(db), _person(db)
        row = (
            (
                await db.connection.execute(
                    delete(CONNECTIONS)
                    .where(
                        CONNECTIONS.c.organization_id == organization_id,
                        CONNECTIONS.c.server_id == server_id,
                        CONNECTIONS.c.user_id == user_id,
                    )
                    .returning(CONNECTIONS)
                )
            )
            .mappings()
            .one_or_none()
        )
        login = None if row is None else await self._login(db, server_id)
        await db.release()
        if row is None:
            return
        security_event("tool_disconnected", user_id=user_id, organization_id=organization_id)
        tokens = self._opened(row)
        if (
            login is None
            or tokens is None
            or not await self.client.revoke(login.terms, login.app, login.hosts, tokens)
        ):
            security_event("tool_revocation_failed", user_id=user_id)

    # --- rows ---

    async def _row(self, db: RequestDb, server_id: UUID) -> RowMapping | None:
        query = select(CONNECTIONS).where(
            CONNECTIONS.c.organization_id == _org(db),
            CONNECTIONS.c.server_id == server_id,
            CONNECTIONS.c.user_id == _person(db),
        )
        return (await db.connection.execute(query)).mappings().one_or_none()

    def _opened(self, row: RowMapping) -> Tokens | None:
        """None: the key changed, or the row is not the one it was made for."""
        if self._tokens is None:
            return None
        try:
            return self._tokens.decrypt(
                row["organization_id"],
                row["server_id"],
                row["user_id"],
                row["connection_id"],
                row["tokens_ciphertext"],
            )
        except UndecryptableSecret:
            return None

    async def _login(self, db: RequestDb, server_id: UUID) -> _Login | None:
        """None: the server is gone, off, or its host was taken back by the operator."""
        query = (
            select(LOGINS, SERVERS.c.host, SERVERS.c.disabled)
            .join(
                SERVERS,
                (SERVERS.c.organization_id == LOGINS.c.organization_id)
                & (SERVERS.c.id == LOGINS.c.server_id),
            )
            .where(LOGINS.c.organization_id == _org(db), LOGINS.c.server_id == server_id)
        )
        row = (await db.connection.execute(query)).mappings().one_or_none()
        if row is None or row["disabled"] or row["host"] not in self._settings.mcp_allowed_hosts:
            return None
        secret = None
        if row["client_secret_ciphertext"] is not None:
            if self._secrets is None:
                return None
            try:
                secret = self._secrets.decrypt(
                    row["organization_id"], server_id, row["client_secret_ciphertext"]
                )
            except UndecryptableSecret:
                return None
        terms = Terms(
            issuer=row["issuer"],
            resource=row["resource"],
            authorization_url=row["authorization_url"],
            token_url=row["token_url"],
            revocation_url=row["revocation_url"],
            registration_url=None,
            scopes=tuple(row["scopes"].split()),
            auth_methods=(),
            says_issuer=row["says_issuer"],
        )
        app = ClientApp(row["client_id"], secret, row["auth_method"])
        return _Login(server_id, terms, app, self.hosts_of(row["host"]))


def _said(error: LoginError) -> ApiError:
    match error.problem:
        case "app_needed":
            return ApiError(409, "tool_server_app_needed", "The publisher needs an application.")
        case "host":
            return ApiError(
                422, "tool_server_login_host_not_allowed", "A sign-in host is not allowed."
            )
        case "unreachable":
            return ApiError(502, "tool_server_unreachable", "Could not reach the tool server.")
        case _:
            return ApiError(
                409, "tool_server_login_unsupported", "This server cannot sign people in."
            )
