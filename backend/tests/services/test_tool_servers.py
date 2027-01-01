"""Organization MCP administration, short transactions and version approval (spec 024 P6)."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.dependencies import Principal
from app.core.authz import OrgContext, Role, permissions_for
from app.core.config import Settings
from app.core.errors import ApiError
from app.db import tables
from app.db.context import organization_transaction
from app.schemas.tool_servers import ToolServerInput, ToolServerUpdate, ToolSetting, ToolView
from app.tool_servers.secrets import SecretCipher
from tests.conftest import connect_test_database, create_test_engine
from tests.db.conftest import NOW, insert, insert_user, org_row, set_context
from tests.fakes.clock import FakeClock
from tests.fakes.mcp_server import HOST, SEARCH, URL, FakeMcpServer
from tests.fakes.resolver import FakeResolver

if TYPE_CHECKING:
    from app.services.tool_servers import ToolServers


@dataclass
class Setup:
    engine: AsyncEngine
    ctx: OrgContext
    service: "ToolServers"
    fake: FakeMcpServer

    def transaction(self):
        return organization_transaction(self.engine, self.ctx.principal, self.ctx.organization_id)

    async def create(self, name: str = "Tools", secret: SecretStr | None = None):
        async with self.transaction() as db:
            return await self.service.create(
                db, self.ctx, ToolServerInput(name=name, url=URL, level="standard", secret=secret)
            )

    async def audit(self):
        async with self.transaction() as db:
            return (
                await db.connection.execute(
                    select(tables.audit_events.c.action, tables.audit_events.c.details)
                    .where(tables.audit_events.c.organization_id == self.ctx.organization_id)
                    .order_by(tables.audit_events.c.id)
                )
            ).all()


@pytest.fixture
async def setup(clean_db: None) -> AsyncIterator[Setup]:
    from app.services.tool_servers import ToolServers

    org = uuid4()
    with connect_test_database("TEST_DATABASE_URL") as conn:
        admin = insert_user(conn, "Alice")
        set_context(conn, org=org, user=admin)
        insert(conn, "organizations", org_row("organizations", org, admin))
        insert(conn, "memberships", org_row("memberships", org, admin))
    principal = Principal(admin, "alice@example.com", "alice@example.com", "Alice", None)
    ctx = OrgContext(principal, org, "Org", Role.OWNER, permissions_for(Role.OWNER))
    engine = create_test_engine()
    fake = FakeMcpServer()
    settings = Settings(
        _env_file=None,
        mcp_allowed_hosts=[HOST],
        drive_token_encryption_key=SecretStr(Fernet.generate_key().decode()),
    )
    service = ToolServers(
        engine,
        settings,
        FakeClock(NOW),
        cipher=SecretCipher.from_settings(settings),
        resolver=FakeResolver(),
        transport_factory=fake.transport,
    )
    try:
        yield Setup(engine, ctx, service, fake)
    finally:
        await engine.dispose()


async def test_read_tools_none_open(setup: Setup) -> None:
    setup.fake.pages = [[SEARCH, {**SEARCH, "name": "bad name"}]]
    created = await setup.create()
    assert created.host == HOST and not created.secret_set
    assert len(created.tools) == 2
    assert all(not tool.open and tool.kind == "action" for tool in created.tools)
    assert (
        next(tool for tool in created.tools if tool.name == "bad name").unusable_reason
        == "name_invalid"
    )
    async with setup.transaction() as db:
        assert (await setup.service.list_admin(db)).servers == [created]
        assert (await setup.service.list_choices(db)).servers == []
    assert [row.action for row in await setup.audit()] == ["tool_server.created"]


async def test_eleventh_server_refused(setup: Setup) -> None:
    for i in range(10):
        await setup.create(f"Server {i}")
    calls = len(setup.fake.requests)
    with pytest.raises(ApiError, match="tool_server_limit_reached"):
        await setup.create("Extra")
    assert len(setup.fake.requests) == calls


async def test_twenty_first_tool_refused(setup: Setup) -> None:
    setup.fake.pages = [[{**SEARCH, "name": f"tool_{i:02}"} for i in range(21)]]
    server = await setup.create()
    for tool in server.tools[:20]:
        async with setup.transaction() as db:
            await setup.service.set_tool(
                db,
                server.id,
                tool.name,
                ToolSetting(open=True, kind="read", fingerprint=tool.fingerprint),
            )
    last = server.tools[-1]
    async with setup.transaction() as db:
        with pytest.raises(ApiError, match="too_many_open_tools"):
            await setup.service.set_tool(
                db,
                server.id,
                last.name,
                ToolSetting(open=True, kind="read", fingerprint=last.fingerprint),
            )


async def test_open_tools_are_bounded_together(setup: Setup) -> None:
    """Spec 057: each may be long, not all of them."""
    long = {**SEARCH["inputSchema"], "description": "a" * 19_000}
    setup.fake.pages = [[{**SEARCH, "name": f"tool_{i}", "inputSchema": long} for i in range(6)]]
    server = await setup.create()

    async def open_(tool: ToolView) -> None:
        async with setup.transaction() as db:
            await setup.service.set_tool(
                db,
                server.id,
                tool.name,
                ToolSetting(open=True, kind="read", fingerprint=tool.fingerprint),
            )

    for tool in server.tools[:5]:
        await open_(tool)
    with pytest.raises(ApiError, match="open_tools_too_long"):
        await open_(server.tools[5])


async def test_open_needs_seen_fingerprint(setup: Setup) -> None:
    server = await setup.create()
    tool = server.tools[0]
    async with setup.transaction() as db:
        with pytest.raises(ApiError, match="tool_changed"):
            await setup.service.set_tool(
                db, server.id, tool.name, ToolSetting(open=True, kind="read", fingerprint="0" * 64)
            )
    async with setup.transaction() as db:
        opened = await setup.service.set_tool(
            db,
            server.id,
            tool.name,
            ToolSetting(open=True, kind="read", fingerprint=tool.fingerprint),
        )
        assert opened.tools[0].open
        choices = await setup.service.list_choices(db)
        assert choices.servers[0].tools[0].name == "search"
        assert "url" not in choices.servers[0].model_dump()


async def test_address_change_clears_secret_and_closes(setup: Setup) -> None:
    server = await setup.create(secret=SecretStr("private-secret"))
    tool = server.tools[0]
    async with setup.transaction() as db:
        await setup.service.set_tool(
            db,
            server.id,
            tool.name,
            ToolSetting(open=True, kind="read", fingerprint=tool.fingerprint),
        )
    async with setup.transaction() as db:
        changed = await setup.service.update(
            db, setup.ctx, server.id, ToolServerUpdate(url=URL + "-new")
        )
    assert not changed.secret_set and not changed.tools[0].open
    assert "Authorization" not in setup.fake.requests[-1][0]
    entries = await setup.audit()
    assert entries[-1].action == "tool_server.updated"
    assert entries[-1].details["address_changed"] is True
    assert URL not in str(entries) and "private-secret" not in str(entries)


async def test_changed_marked_once_then_reopened(setup: Setup) -> None:
    server = await setup.create()
    first = server.tools[0]
    async with setup.transaction() as db:
        await setup.service.set_tool(
            db,
            server.id,
            first.name,
            ToolSetting(open=True, kind="read", fingerprint=first.fingerprint),
        )
    setup.fake.pages = [[{**SEARCH, "description": "Changed"}]]
    for _ in range(2):
        async with setup.transaction() as db:
            refreshed = await setup.service.refresh(db, setup.ctx, server.id)
        assert refreshed.tools[0].changed and not refreshed.tools[0].open
        assert refreshed.tools[0].approved is not None
        assert refreshed.tools[0].approved.fingerprint == first.fingerprint
    assert [row.action for row in await setup.audit()].count("tool_server.tool_changed") == 1
    latest = refreshed.tools[0]
    async with setup.transaction() as db:
        reopened = await setup.service.set_tool(
            db,
            server.id,
            latest.name,
            ToolSetting(open=True, kind="read", fingerprint=latest.fingerprint),
        )
    assert reopened.tools[0].open and not reopened.tools[0].changed


async def test_read_failure_creates_nothing(setup: Setup) -> None:
    setup.fake.failures["tools/list"] = "network"
    with pytest.raises(ApiError, match="tool_server_unreachable"):
        await setup.create()
    async with setup.transaction() as db:
        assert (await setup.service.list_admin(db)).servers == []
    assert await setup.audit() == []


async def test_network_releases_request_and_stale_refresh_refused(setup: Setup) -> None:
    server = await setup.create()
    async with setup.transaction() as request_db:

        async def resolve(host: str) -> list[str]:
            assert request_db.connection.closed
            async with setup.transaction() as db:
                await db.connection.execute(
                    update(tables.tool_servers)
                    .where(
                        tables.tool_servers.c.organization_id == setup.ctx.organization_id,
                        tables.tool_servers.c.id == server.id,
                    )
                    .values(name="Concurrent rename", updated_at=NOW.replace(second=1))
                )
            return ["8.8.8.8"]

        setup.service.resolver = resolve
        with pytest.raises(ApiError, match="tool_changed"):
            await setup.service.refresh(request_db, setup.ctx, server.id)
    async with setup.transaction() as db:
        assert (await setup.service.list_admin(db)).servers[0].name == "Concurrent rename"


async def test_disappeared_approved_tool_stays_closed(setup: Setup) -> None:
    setup.fake.pages = [[SEARCH, {**SEARCH, "name": "unused"}]]
    server = await setup.create()
    search = server.tools[0]
    async with setup.transaction() as db:
        await setup.service.set_tool(
            db,
            server.id,
            search.name,
            ToolSetting(open=True, kind="read", fingerprint=search.fingerprint),
        )
    setup.fake.pages = [[]]
    async with setup.transaction() as db:
        refreshed = await setup.service.refresh(db, setup.ctx, server.id)
    assert (
        len(refreshed.tools) == 1 and not refreshed.tools[0].present and not refreshed.tools[0].open
    )
    setup.fake.pages = [[{**SEARCH, "description": "Changed while absent"}]]
    async with setup.transaction() as db:
        refreshed = await setup.service.refresh(db, setup.ctx, server.id)
    tool = refreshed.tools[0]
    assert tool.present and not tool.open and tool.changed
    assert tool.approved is not None and tool.approved.fingerprint == search.fingerprint
