"""Organization MCP administration (spec 024 P6).

Network reads happen outside transactions. After each, recheck administration rights,
lock the current row and compare the snapshot before writing. The organization row
serializes server creation; each server row serializes its catalog and approvals.
"""

from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID, uuid4

import httpx
from pydantic import SecretStr
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncEngine

from app.agents.assistant.external import ExternalTools
from app.auth.dependencies import SessionPrincipal
from app.core.authz import (
    OrgContext,
    Role,
    organization_not_found,
    permission_denied,
    permissions_for,
    permissions_now,
)
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.schemas.audit import AuditAction, AuditDetailValue
from app.schemas.tool_servers import (
    ToolChoice,
    ToolConnection,
    ToolServerAdmin,
    ToolServerChoice,
    ToolServerChoices,
    ToolServerEntry,
    ToolServerInput,
    ToolServersAdmin,
    ToolServerState,
    ToolServerTest,
    ToolServerUpdate,
    ToolSetting,
    ToolVersion,
    ToolView,
)
from app.services import audit
from app.services.tool_connections import NotConnected, PublisherUnreachable, ToolConnections
from app.tool_servers.catalog import CatalogTool, catalog_tools, shown_length
from app.tool_servers.client import ToolServerSession
from app.tool_servers.limits import ToolLimits
from app.tool_servers.network import (
    Resolver,
    ToolServerError,
    ToolServerErrorKind,
    check_url,
    resolve_host,
)
from app.tool_servers.secrets import SecretCipher, UndecryptableSecret
from app.tool_servers.state import state_of

SERVERS = tables.tool_servers
TOOLS = tables.tool_server_tools
REGISTRY = tables.registry_servers
# A use of a server proves it too; written at most once an hour (spec 054, FR-11).
_PROVED_AGAIN_AFTER: Final = timedelta(hours=1)


@dataclass(frozen=True)
class _Read:
    """What a server answered to a real test."""

    tools: list[CatalogTool]
    resources: int | None
    prompts: int | None

    def values(self, now: datetime) -> dict[str, Any]:
        return {
            "tested_at": now,
            "test_outcome": "connected",
            "resource_count": self.resources,
            "prompt_count": self.prompts,
        }


def _outcome(kind: ToolServerErrorKind) -> ToolServerTest:
    if kind == "unauthorized":
        return "unauthorized"
    if kind in ("incompatible", "unreadable", "too_large"):
        return "incompatible"
    return "unreachable"


def _org(db: RequestDb) -> UUID:
    assert db.organization_id is not None
    return db.organization_id


def _not_found() -> ApiError:
    return ApiError(404, "tool_server_not_found", "Tool server not found.")


def _changed() -> ApiError:
    return ApiError(409, "tool_changed", "The tool server or tool has changed.")


def not_connected() -> ApiError:
    """The person has not connected to it with their account (spec 056, FR-7)."""
    return ApiError(409, "tool_server_not_connected", "Connect to this server first.")


def _next_update(row: RowMapping, now: datetime) -> datetime:
    return max(now, row["updated_at"] + timedelta(microseconds=1))


def _version_view(row: RowMapping) -> ToolView:
    approved = None
    if row["changed"] and row["approved_fingerprint"] is not None:
        approved = ToolVersion(
            description=row["approved_description"],
            input_schema_text=row["approved_input_schema_text"],
            fingerprint=row["approved_fingerprint"],
        )
    return ToolView.model_validate({**row, "approved": approved})


async def _server_row(db: RequestDb, server_id: UUID, *, lock: bool = False) -> RowMapping:
    query = select(SERVERS).where(SERVERS.c.organization_id == _org(db), SERVERS.c.id == server_id)
    if lock:
        query = query.with_for_update()
    row = (await db.connection.execute(query)).mappings().one_or_none()
    if row is None:
        raise _not_found()
    return row


async def _tool_rows(db: RequestDb, server_id: UUID) -> list[RowMapping]:
    query = (
        select(TOOLS)
        .where(TOOLS.c.organization_id == _org(db), TOOLS.c.server_id == server_id)
        .order_by(TOOLS.c.name)
    )
    return list((await db.connection.execute(query)).mappings())


async def _record(
    db: RequestDb,
    action: AuditAction,
    server_id: UUID,
    now: datetime,
    details: Mapping[str, AuditDetailValue],
    *,
    without_author: bool = False,
) -> None:
    await audit.record(
        db,
        action=action,
        outcome="success",
        now=now,
        target_type="tool_server",
        target_id=str(server_id),
        details=details,
        without_author=without_author,
    )


class ToolServers:
    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        clock: Clock,
        *,
        cipher: SecretCipher | None,
        limits: ToolLimits | None = None,
        resolver: Resolver = resolve_host,
        transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
    ) -> None:
        self.engine = engine
        self.settings = settings
        self.clock = clock
        self.cipher = cipher
        self.limits = limits if limits is not None else ToolLimits()
        self.resolver = resolver
        self.transport_factory = transport_factory
        self.connections = ToolConnections(
            engine, settings, clock, resolver=resolver, transport_factory=transport_factory
        )

    @property
    def available(self) -> bool:
        return self.settings.tool_servers_available() and self.cipher is not None

    def _require_available(self) -> SecretCipher:
        if not self.available or self.cipher is None:
            raise ApiError(409, "tool_servers_unavailable", "External tools are not available.")
        return self.cipher

    async def _require_admin(self, db: RequestDb) -> None:
        m = tables.memberships
        query = (
            select(m.c.role)
            .where(m.c.organization_id == _org(db), m.c.user_id == db.user_id)
            .with_for_update(read=True)
        )
        role = (await db.connection.execute(query)).scalar_one_or_none()
        if role is None:
            raise organization_not_found()
        if "tool_servers:manage" not in permissions_for(Role(role)):
            await db.record_denial(
                permission_denied(),
                action="permission.denied",
                now=self.clock.now(),
                target_type="organization",
                target_id=str(_org(db)),
                details={"permission": "tool_servers:manage"},
            )

    async def _count_servers(self, db: RequestDb, *, lock: bool = False) -> None:
        if lock:
            await db.connection.execute(
                select(tables.organizations.c.id)
                .where(tables.organizations.c.id == _org(db))
                .with_for_update(key_share=True)
            )
        count = (
            await db.connection.execute(
                select(func.count())
                .select_from(SERVERS)
                .where(SERVERS.c.organization_id == _org(db))
            )
        ).scalar_one()
        if count >= self.limits.max_servers:
            raise ApiError(409, "tool_server_limit_reached", "Too many tool servers.")

    async def _read_catalog(self, url: str, secret: SecretStr | None) -> _Read:
        try:
            async with ToolServerSession(
                url,
                self.settings.mcp_allowed_hosts,
                secret=secret,
                resolver=self.resolver,
                limits=self.limits,
                inner=self.transport_factory() if self.transport_factory else None,
            ) as session:
                return _Read(
                    catalog_tools(await session.list_tools(), self.limits),
                    await session.count("resources"),
                    await session.count("prompts"),
                )
        except ToolServerError as error:
            if error.kind == "incompatible":
                raise ApiError(
                    502, "tool_server_incompatible", "Incompatible tool server."
                ) from None
            if error.kind == "unauthorized":
                raise ApiError(
                    502, "tool_server_unauthorized", "Tool server authorization refused."
                ) from None
            raise ApiError(
                502, "tool_server_unreachable", "Could not reach the tool server."
            ) from None

    @staticmethod
    def _require_shared(row: RowMapping) -> None:
        """What a person agreed to never moves to another address, nor to one key for everyone."""
        if row["sign_in"] != "shared":
            raise ApiError(409, "tool_server_signs_in", "Add another server instead.")

    def _secret(self, row: RowMapping) -> SecretStr | None:
        if row["secret_ciphertext"] is None:
            return None
        try:
            return self._require_available().decrypt(
                row["organization_id"], row["id"], row["secret_ciphertext"]
            )
        except UndecryptableSecret:
            raise ApiError(
                502, "tool_server_unauthorized", "Tool server authorization refused."
            ) from None

    async def _view(self, db: RequestDb, row: RowMapping) -> ToolServerAdmin:
        entry = None
        if row["registry_name"] is not None:
            found = await self._entry(db, row["registry_name"])
            entry = ToolServerEntry(
                name=row["registry_name"],
                version_added=row["registry_version"],
                version=None if found is None else found["version"],
                withdrawn=found is None or found["status"] == "deleted",
            )
        by_person = row["sign_in"] == "person"
        connection: ToolConnection | None = None
        if by_person:
            connection = (await self.connections.mine(db, [row["id"]])).get(row["id"], "none")
        return ToolServerAdmin(
            id=row["id"],
            name=row["name"],
            url=row["url"],
            host=row["host"],
            level=row["level"],
            secret_set=row["secret_ciphertext"] is not None,
            host_allowed=row["host"] in self.settings.mcp_allowed_hosts,
            tools=[_version_view(tool) for tool in await _tool_rows(db, row["id"])],
            state=state_of(row, self.settings.mcp_allowed_hosts, self.clock.now()),
            disabled=row["disabled"],
            tested_at=row["tested_at"],
            test=row["test_outcome"],
            resource_count=row["resource_count"],
            prompt_count=row["prompt_count"],
            registry=entry,
            sign_in=row["sign_in"],
            connection=connection,
            scopes=await self.connections.scopes(db, row["id"]) if by_person else [],
        )

    @staticmethod
    async def _entry(db: RequestDb, name: str) -> RowMapping | None:
        query = select(REGISTRY).where(REGISTRY.c.name == name)
        return (await db.connection.execute(query)).mappings().one_or_none()

    async def _tested(self, ctx: OrgContext, row: RowMapping, outcome: ToolServerTest) -> None:
        """A test that failed, written on its own: what was read before it stays."""
        async with organization_transaction(self.engine, ctx.principal, ctx.organization_id) as db:
            await db.connection.execute(
                update(SERVERS)
                .where(
                    SERVERS.c.organization_id == _org(db),
                    SERVERS.c.id == row["id"],
                    SERVERS.c.updated_at == row["updated_at"],
                )
                .values(tested_at=self.clock.now(), test_outcome=outcome)
            )

    async def list_admin(self, db: RequestDb) -> ToolServersAdmin:
        rows = (
            await db.connection.execute(
                select(SERVERS)
                .where(SERVERS.c.organization_id == _org(db))
                .order_by(SERVERS.c.name, SERVERS.c.id)
            )
        ).mappings()
        return ToolServersAdmin(
            available=self.available,
            allowed_hosts=self.settings.mcp_allowed_hosts,
            max_servers=self.limits.max_servers,
            redirect_uri=self.connections.redirect_uri,
            servers=[await self._view(db, row) for row in rows],
        )

    async def for_run(
        self, db: RequestDb, server_id: UUID, *, lock: bool = True
    ) -> ToolServerAdmin:
        return await self._view(db, await _server_row(db, server_id, lock=lock))

    @asynccontextmanager
    async def external_run(
        self, ctx: OrgContext, expected: ToolServerAdmin
    ) -> AsyncIterator[ExternalTools | None]:
        """Check the live catalog outside a transaction; keep the pinned session for the run."""
        try:
            async with organization_transaction(
                self.engine, ctx.principal, ctx.organization_id
            ) as db:
                if "agents:use" not in await permissions_now(
                    db, ctx.organization_id, ctx.principal.user_id
                ):
                    raise permission_denied()
                first = await _server_row(db, expected.id)
                if first["level"] != expected.level:
                    raise ApiError(
                        409, "conversation_model_not_confidential", "Tool server level changed."
                    )
                if not self.available or not self._is_on(first):
                    raise ToolServerError("refused")
                secret = self._secret(first)
        except ToolServerError:
            yield None
            return
        except ApiError as error:
            if error.code not in {
                "tool_server_not_found",
                "tool_server_unauthorized",
                "tool_servers_unavailable",
            }:
                raise
            yield None
            return
        by_person = first["sign_in"] == "person"
        if by_person:
            try:
                secret = await self.connections.access(ctx, expected.id)
            except (NotConnected, PublisherUnreachable):
                yield None
                return
        async with ToolServerSession(
            first["url"],
            self.settings.mcp_allowed_hosts,
            secret=secret,
            resolver=self.resolver,
            limits=self.limits,
            inner=self.transport_factory() if self.transport_factory else None,
        ) as session:
            try:
                live = catalog_tools(await session.list_tools(), self.limits)
            except ToolServerError as error:
                if by_person and error.kind == "unauthorized":
                    assert secret is not None
                    await self.connections.refused(ctx, expected.id, secret)
                else:
                    await self._tested(ctx, first, _outcome(error.kind))
                yield None
                return
            try:
                async with organization_transaction(
                    self.engine, ctx.principal, ctx.organization_id
                ) as db:
                    if "agents:use" not in await permissions_now(
                        db, ctx.organization_id, ctx.principal.user_id
                    ):
                        raise permission_denied()
                    current = await _server_row(db, expected.id, lock=True)
                    if current["level"] != expected.level:
                        raise ApiError(
                            409, "conversation_model_not_confidential", "Tool server level changed."
                        )
                    if current["updated_at"] != first["updated_at"] or not self._is_on(current):
                        raise ToolServerError("refused")
                    now = self.clock.now()
                    if (
                        current["test_outcome"] != "connected"
                        or now - current["tested_at"] >= _PROVED_AGAIN_AFTER
                    ):
                        await db.connection.execute(
                            update(SERVERS)
                            .where(
                                SERVERS.c.organization_id == _org(db), SERVERS.c.id == expected.id
                            )
                            .values(tested_at=now, test_outcome="connected")
                        )
                    # What the account of a person does not see is closed to nobody else (FR-10).
                    changed = not by_person and await self._merge_catalog(
                        db, expected.id, live, now, opened_only=True
                    )
                    if changed:
                        await db.connection.execute(
                            update(SERVERS)
                            .where(
                                SERVERS.c.organization_id == _org(db), SERVERS.c.id == expected.id
                            )
                            .values(updated_at=_next_update(current, now))
                        )
                    selected = await self._view(db, current)
            except ToolServerError:
                yield None
                return
            except ApiError as error:
                if error.code != "tool_server_not_found":
                    raise
                yield None
                return
            # A change made after preparation must never turn a paused action into an
            # automatically sent read, nor introduce an unannounced tool into this execution.
            seen = {tool.name: tool.fingerprint for tool in live if tool.unusable_reason is None}
            expected_versions = {
                tool.name: (tool.fingerprint, tool.kind)
                for tool in expected.tools
                if tool.open and (not by_person or seen.get(tool.name) == tool.fingerprint)
            }
            selected = selected.model_copy(
                update={
                    "tools": [
                        tool
                        for tool in selected.tools
                        if tool.open
                        and expected_versions.get(tool.name) == (tool.fingerprint, tool.kind)
                    ]
                }
            )
            yield ExternalTools(selected, session, live, limits=self.limits)

    def _is_on(self, row: RowMapping) -> bool:
        return not row["disabled"] and row["host"] in self.settings.mcp_allowed_hosts

    async def start_connection(
        self, db: RequestDb, principal: SessionPrincipal, server_id: UUID
    ) -> str:
        """The value of the cookie of a person who goes to the publisher."""
        self._require_available()
        row = await _server_row(db, server_id)
        if row["sign_in"] != "person" or not self._is_on(row):
            raise ApiError(409, "tool_server_unavailable", "Tool server is not available.")
        return await self.connections.start(db, principal, server_id)

    async def disconnect(self, db: RequestDb, server_id: UUID) -> None:
        await _server_row(db, server_id)
        await self.connections.remove(db, server_id)

    async def is_confidential(self, db: RequestDb, server_id: UUID) -> bool:
        row = await _server_row(db, server_id)
        return row["level"] == "confidential"

    async def states(self, db: RequestDb, urls: Sequence[str]) -> dict[str, ToolServerState]:
        """Of the servers of the organization at these addresses (spec 055)."""
        rows = await db.connection.execute(
            select(SERVERS)
            .where(SERVERS.c.organization_id == _org(db), SERVERS.c.url.in_(urls))
            .order_by(SERVERS.c.created_at)
        )
        now = self.clock.now()
        return {
            row["url"]: state_of(row, self.settings.mcp_allowed_hosts, now)
            for row in rows.mappings()
        }

    async def list_choices(self, db: RequestDb) -> ToolServerChoices:
        if not self.available:
            return ToolServerChoices(available=False, servers=[])
        rows = (
            (
                await db.connection.execute(
                    select(SERVERS)
                    .where(
                        SERVERS.c.organization_id == _org(db),
                        SERVERS.c.host.in_(self.settings.mcp_allowed_hosts),
                        SERVERS.c.disabled.is_(False),
                        # Its secret is refused: nothing of it would answer (spec 054, FR-14).
                        SERVERS.c.test_outcome.is_distinct_from("unauthorized"),
                    )
                    .order_by(SERVERS.c.name, SERVERS.c.id)
                )
            )
            .mappings()
            .all()
        )
        mine = await self.connections.mine(db, [r["id"] for r in rows if r["sign_in"] == "person"])
        choices = []
        for row in rows:
            tools = [
                ToolChoice(name=t["name"], description=t["approved_description"], kind=t["kind"])
                for t in await _tool_rows(db, row["id"])
                if t["open"]
            ]
            if tools:
                choices.append(
                    ToolServerChoice(
                        id=row["id"],
                        name=row["name"],
                        host=row["host"],
                        level=row["level"],
                        tools=tools,
                        connection=None
                        if row["sign_in"] == "shared"
                        else mine.get(row["id"], "none"),
                    )
                )
        return ToolServerChoices(available=True, servers=choices)

    async def create(
        self, db: RequestDb, ctx: OrgContext, payload: ToolServerInput
    ) -> ToolServerAdmin:
        cipher = self._require_available()
        checked = check_url(payload.url, self.settings.mcp_allowed_hosts)
        url, host = str(checked), checked.raw_host.decode("ascii")
        await self._count_servers(db)
        entry = None
        if payload.registry_name is not None:
            entry = await self._entry(db, payload.registry_name)
            if entry is None or entry["status"] == "deleted" or entry["url"] != url:
                raise ApiError(409, "registry_changed", "The entry of the registry has changed.")
        await db.release()
        read, login = None, None
        if payload.sign_in == "person":
            login = await self.connections.agree(
                url, host, payload.client_id, payload.client_secret
            )
        else:
            read = await self._read_catalog(url, payload.secret)
        async with organization_transaction(
            self.engine, ctx.principal, ctx.organization_id
        ) as write_db:
            await self._require_admin(write_db)
            await self._count_servers(write_db, lock=True)
            server_id, now = uuid4(), self.clock.now()
            encrypted = (
                cipher.encrypt(_org(write_db), server_id, payload.secret)
                if payload.secret
                else None
            )
            await write_db.connection.execute(
                insert(SERVERS).values(
                    id=server_id,
                    organization_id=_org(write_db),
                    name=payload.name,
                    url=url,
                    host=host,
                    level=payload.level,
                    secret_ciphertext=encrypted,
                    created_at=now,
                    updated_at=now,
                    registry_name=None if entry is None else entry["name"],
                    registry_version=None if entry is None else entry["version"],
                    sign_in=payload.sign_in,
                    **({} if read is None else read.values(now)),
                )
            )
            if read is not None:
                await self._merge_catalog(write_db, server_id, read.tools, now)
            if login is not None:  # its tools are read with the account of an administrator
                await self.connections.record_login(write_db, server_id, *login, now)
            await _record(
                write_db,
                "tool_server.created",
                server_id,
                now,
                {
                    "name": payload.name,
                    "host": host,
                    "level": payload.level,
                    **({} if payload.sign_in == "shared" else {"sign_in": payload.sign_in}),
                },
            )
            return await self._view(write_db, await _server_row(write_db, server_id))

    async def update(
        self, db: RequestDb, ctx: OrgContext, server_id: UUID, payload: ToolServerUpdate
    ) -> ToolServerAdmin:
        row = await _server_row(db, server_id)
        url, host = row["url"], row["host"]
        if payload.url is not None:
            checked = check_url(payload.url, self.settings.mcp_allowed_hosts)
            url, host = str(checked), checked.raw_host.decode("ascii")
        if url != row["url"]:
            self._require_shared(row)
            self._require_available()
            await db.release()
            read = await self._read_catalog(url, None)
            async with organization_transaction(
                self.engine, ctx.principal, ctx.organization_id
            ) as write_db:
                await self._require_admin(write_db)
                current = await _server_row(write_db, server_id, lock=True)
                if current["updated_at"] != row["updated_at"]:
                    raise _changed()
                return await self._update_row(write_db, current, payload, url, host, read)
        await self._require_admin(db)
        current = await _server_row(db, server_id, lock=True)
        if current["updated_at"] != row["updated_at"]:
            raise _changed()
        return await self._update_row(db, current, payload, url, host, None)

    async def _update_row(
        self,
        db: RequestDb,
        row: RowMapping,
        payload: ToolServerUpdate,
        url: str,
        host: str,
        read: _Read | None,
    ) -> ToolServerAdmin:
        server_id = row["id"]
        name = payload.name if payload.name is not None else row["name"]
        level = payload.level if payload.level is not None else row["level"]
        disabled = payload.disabled if payload.disabled is not None else row["disabled"]
        if (name, level, url, disabled) == (row["name"], row["level"], row["url"], row["disabled"]):
            return await self._view(db, row)
        now = self.clock.now()
        values: dict[str, Any] = {
            "disabled": disabled,
            "name": name,
            "level": level,
            "url": url,
            "host": host,
            "updated_at": _next_update(row, now),
        }
        if read is not None:  # another server: neither its secret nor its entry
            values |= {
                "secret_ciphertext": None,
                "registry_name": None,
                "registry_version": None,
                **read.values(now),
            }
            await db.connection.execute(
                delete(TOOLS).where(
                    TOOLS.c.organization_id == _org(db), TOOLS.c.server_id == server_id
                )
            )
            await self._merge_catalog(db, server_id, read.tools, now)
        await db.connection.execute(
            update(SERVERS)
            .where(SERVERS.c.organization_id == _org(db), SERVERS.c.id == server_id)
            .values(**values)
        )
        await _record(
            db,
            "tool_server.updated",
            server_id,
            now,
            {
                "name_before": row["name"],
                "name_after": name,
                "host_before": row["host"],
                "host_after": host,
                "level_before": row["level"],
                "level_after": level,
                "address_changed": read is not None,
                **({} if disabled == row["disabled"] else {"disabled": disabled}),
            },
        )
        return await self._view(db, await _server_row(db, server_id))

    async def delete(self, db: RequestDb, server_id: UUID) -> None:
        await self._require_admin(db)
        row = await _server_row(db, server_id, lock=True)
        await db.connection.execute(
            delete(SERVERS).where(SERVERS.c.organization_id == _org(db), SERVERS.c.id == server_id)
        )
        await _record(
            db,
            "tool_server.deleted",
            server_id,
            self.clock.now(),
            {"name": row["name"], "host": row["host"], "level": row["level"]},
        )

    async def replace_secret(self, db: RequestDb, server_id: UUID, secret: SecretStr) -> None:
        cipher = self._require_available()
        await self._set_secret(db, server_id, cipher.encrypt(_org(db), server_id, secret))

    async def clear_secret(self, db: RequestDb, server_id: UUID) -> None:
        await self._set_secret(db, server_id, None)

    async def _set_secret(self, db: RequestDb, server_id: UUID, ciphertext: bytes | None) -> None:
        await self._require_admin(db)
        row = await _server_row(db, server_id, lock=True)
        self._require_shared(row)
        if ciphertext is None and row["secret_ciphertext"] is None:
            return
        now = self.clock.now()
        await db.connection.execute(
            update(SERVERS)
            .where(SERVERS.c.organization_id == _org(db), SERVERS.c.id == server_id)
            .values(
                secret_ciphertext=ciphertext,
                updated_at=_next_update(row, now),
                # Another secret proves nothing yet (spec 054, FR-11).
                tested_at=None,
                test_outcome=None,
            )
        )
        action: AuditAction = (
            "tool_server.secret_replaced"
            if ciphertext is not None
            else "tool_server.secret_cleared"
        )
        await _record(
            db,
            action,
            server_id,
            now,
            {"name": row["name"], "host": row["host"], "level": row["level"]},
        )

    async def refresh(self, db: RequestDb, ctx: OrgContext, server_id: UUID) -> ToolServerAdmin:
        self._require_available()
        row = await _server_row(db, server_id)
        if row["host"] not in self.settings.mcp_allowed_hosts:
            raise ApiError(409, "tool_server_unavailable", "Tool server is not available.")
        secret, by_person = self._secret(row), row["sign_in"] == "person"
        await db.release()
        if by_person:
            try:
                secret = await self.connections.access(ctx, server_id)
            except NotConnected:
                raise not_connected() from None
            except PublisherUnreachable:
                raise ApiError(
                    502, "tool_server_unreachable", "Could not reach the tool server."
                ) from None
        try:
            read = await self._read_catalog(row["url"], secret)
        except ApiError as error:
            if by_person and error.code == "tool_server_unauthorized":
                assert secret is not None
                await self.connections.refused(ctx, server_id, secret)
                raise not_connected() from None
            failed: dict[str, ToolServerTest] = {
                "tool_server_unauthorized": "unauthorized",
                "tool_server_incompatible": "incompatible",
            }
            await self._tested(ctx, row, failed.get(error.code, "unreachable"))
            raise
        async with organization_transaction(
            self.engine, ctx.principal, ctx.organization_id
        ) as write_db:
            await self._require_admin(write_db)
            current = await _server_row(write_db, server_id, lock=True)
            if current["updated_at"] != row["updated_at"]:
                raise _changed()
            now = self.clock.now()
            await self._merge_catalog(write_db, server_id, read.tools, now)
            await write_db.connection.execute(
                update(SERVERS)
                .where(SERVERS.c.organization_id == _org(write_db), SERVERS.c.id == server_id)
                .values(updated_at=_next_update(current, now), **read.values(now))
            )
            return await self._view(write_db, await _server_row(write_db, server_id))

    async def _merge_catalog(
        self,
        db: RequestDb,
        server_id: UUID,
        catalog: list[CatalogTool],
        now: datetime,
        *,
        opened_only: bool = False,
    ) -> bool:
        existing = {row["name"]: row for row in await _tool_rows(db, server_id)}
        changed = False
        for tool in catalog:
            previous = existing.pop(tool.name, None)
            values: dict[str, Any] = {
                "description": tool.description,
                "input_schema_text": tool.input_schema_text,
                "declares_read_only": tool.declares_read_only,
                "fingerprint": tool.fingerprint,
                "present": True,
                "unusable_reason": tool.unusable_reason,
                "read_at": now,
            }
            if previous is None:
                if opened_only:
                    continue
                await db.connection.execute(
                    insert(TOOLS).values(
                        organization_id=_org(db),
                        server_id=server_id,
                        name=tool.name,
                        open=False,
                        kind="action",
                        changed=False,
                        **values,
                    )
                )
                continue
            if opened_only and not previous["open"] and not previous["changed"]:
                continue
            review_previous = (
                previous["open"]
                or previous["changed"]
                or (not previous["present"] and previous["approved_fingerprint"] is not None)
            )
            if review_previous and (
                tool.fingerprint != previous["approved_fingerprint"]
                or tool.unusable_reason is not None
            ):
                changed = (
                    changed
                    or previous["open"]
                    or previous["changed_fingerprint"] != tool.fingerprint
                )
                values.update(open=False, changed=True, changed_fingerprint=tool.fingerprint)
                if previous["changed_fingerprint"] != tool.fingerprint:
                    await _record(
                        db,
                        "tool_server.tool_changed",
                        server_id,
                        now,
                        {"tool": tool.name},
                        without_author=True,
                    )
            await db.connection.execute(
                update(TOOLS)
                .where(
                    TOOLS.c.organization_id == _org(db),
                    TOOLS.c.server_id == server_id,
                    TOOLS.c.name == tool.name,
                )
                .values(**values)
            )
        for name, previous in existing.items():
            if opened_only and not previous["open"] and not previous["changed"]:
                continue
            changed = changed or bool(previous["open"])
            predicate = (
                TOOLS.c.organization_id == _org(db),
                TOOLS.c.server_id == server_id,
                TOOLS.c.name == name,
            )
            if previous["approved_fingerprint"] is None:
                await db.connection.execute(delete(TOOLS).where(*predicate))
            else:
                await db.connection.execute(
                    update(TOOLS).where(*predicate).values(present=False, open=False, read_at=now)
                )

        return changed

    async def set_tool(
        self, db: RequestDb, server_id: UUID, tool_name: str, setting: ToolSetting
    ) -> ToolServerAdmin:
        await self._require_admin(db)
        server = await _server_row(db, server_id, lock=True)
        rows = await _tool_rows(db, server_id)
        tool = next((row for row in rows if row["name"] == tool_name), None)
        if tool is None:
            raise ApiError(404, "tool_not_found", "Tool not found.")
        if tool["fingerprint"] != setting.fingerprint:
            raise _changed()
        if setting.kind != tool["kind"] and tool["unusable_reason"] is not None:
            raise ApiError(409, "tool_not_usable", "Tool is not usable.")
        if setting.open:
            if not tool["present"] or tool["unusable_reason"] is not None:
                raise ApiError(409, "tool_not_usable", "Tool is not usable.")
            if (
                not tool["open"]
                and sum(bool(row["open"]) for row in rows) >= self.limits.max_open_tools
            ):
                raise ApiError(409, "too_many_open_tools", "Too many open tools.")
            together = sum(
                shown_length(row["description"], row["input_schema_text"])
                for row in rows
                if row["open"] or row["name"] == tool_name
            )
            if not tool["open"] and together > self.limits.max_open_chars:
                raise ApiError(409, "open_tools_too_long", "The open tools are too long.")
        if (tool["open"], tool["kind"]) == (setting.open, setting.kind):
            return await self._view(db, server)
        now = self.clock.now()
        values: dict[str, Any] = {"open": setting.open, "kind": setting.kind}
        if setting.open:
            values.update(
                approved_description=tool["description"],
                approved_input_schema_text=tool["input_schema_text"],
                approved_fingerprint=tool["fingerprint"],
                changed=False,
                changed_fingerprint=None,
            )
        await db.connection.execute(
            update(TOOLS)
            .where(
                TOOLS.c.organization_id == _org(db),
                TOOLS.c.server_id == server_id,
                TOOLS.c.name == tool_name,
            )
            .values(**values)
        )
        await db.connection.execute(
            update(SERVERS)
            .where(SERVERS.c.organization_id == _org(db), SERVERS.c.id == server_id)
            .values(updated_at=_next_update(server, now))
        )
        if tool["open"] != setting.open:
            await _record(
                db,
                "tool_server.tool_opened" if setting.open else "tool_server.tool_closed",
                server_id,
                now,
                {"tool": tool_name},
            )
        if tool["kind"] != setting.kind:
            await _record(
                db,
                "tool_server.tool_kind_changed",
                server_id,
                now,
                {"tool": tool_name, "kind_before": tool["kind"], "kind_after": setting.kind},
            )
        return await self._view(db, await _server_row(db, server_id))
