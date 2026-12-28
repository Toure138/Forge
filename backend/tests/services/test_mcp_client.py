"""Minimal MCP protocol client, all responses delivered by the fake transport."""

from dataclasses import replace

import pytest
from pydantic import SecretStr

from app.tool_servers.limits import ToolLimits
from tests.fakes.mcp_server import HOST, SEARCH, URL, FakeMcpServer
from tests.fakes.resolver import FakeResolver


@pytest.mark.parametrize("version", ["2025-03-26", "2025-06-18", "2025-11-25"])
@pytest.mark.parametrize("stream", [False, True])
async def test_handshake_list_and_call(version: str, stream: bool) -> None:
    from app.tool_servers.client import ToolServerSession

    fake = FakeMcpServer(protocol_version=version, stream=stream, server_requests=True)
    resolver = FakeResolver()
    async with ToolServerSession(
        URL, [HOST], secret=SecretStr("fake-bearer"), resolver=resolver, inner=fake.transport()
    ) as session:
        assert await session.list_tools() == [SEARCH]
        assert await session.call_tool("search", {"q": "test"}) == fake.tool_result
    assert resolver.calls == [HOST]
    assert [payload["method"] for _, payload in fake.requests] == [
        "initialize",
        "notifications/initialized",
        "tools/list",
        "tools/call",
    ]
    assert fake.requests[0][1] == {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "Forge", "version": "1"},
        },
    }
    assert fake.requests[-1][1] == {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "search", "arguments": {"q": "test"}},
    }
    for index, (headers, _) in enumerate(fake.requests):
        assert headers["Authorization"] == "Bearer fake-bearer"
        assert headers["Accept"] == "application/json, text/event-stream"
        assert headers["User-Agent"] == "Forge"
        assert set(headers) <= {
            "host",
            "content-length",
            "content-type",
            "accept",
            "user-agent",
            "authorization",
            "mcp-protocol-version",
            "mcp-session-id",
        }
        if index:
            assert headers["Mcp-Session-Id"] == fake.session_id
            assert headers["MCP-Protocol-Version"] == version


async def test_list_bounded_pages_and_tools() -> None:
    from app.tool_servers.client import ToolServerSession

    fake = FakeMcpServer(
        pages=[[{**SEARCH, "name": f"tool_{page}_{i}"} for i in range(60)] for page in range(4)]
    )
    async with ToolServerSession(
        URL, [HOST], resolver=FakeResolver(), inner=fake.transport()
    ) as session:
        assert len(await session.list_tools()) == 100
    assert sum(payload["method"] == "tools/list" for _, payload in fake.requests) == 2
    fake = FakeMcpServer(pages=[[SEARCH] for _ in range(12)])
    async with ToolServerSession(
        URL, [HOST], resolver=FakeResolver(), inner=fake.transport()
    ) as session:
        assert len(await session.list_tools()) == 10


@pytest.mark.parametrize(
    "failure,kind",
    [
        ("network", "unreachable"),
        ("redirect", "refused"),
        ("unauthorized", "unauthorized"),
        ("unreadable", "unreadable"),
        ("large", "too_large"),
        ("slow", "timeout"),
    ],
)
async def test_closed_failures_no_retry(failure: str, kind: str) -> None:
    from app.tool_servers.client import ToolServerSession
    from app.tool_servers.network import ToolServerError

    fake = FakeMcpServer()
    fake.failures["tools/list"] = failure
    limits = replace(ToolLimits(), list_timeout=0.1, call_timeout=0.1)
    async with ToolServerSession(
        URL, [HOST], limits=limits, resolver=FakeResolver(), inner=fake.transport()
    ) as session:
        with pytest.raises(ToolServerError, match=kind):
            await session.list_tools()
    assert sum(payload["method"] == "tools/list" for _, payload in fake.requests) == 1


async def test_incompatible_and_call_timeout() -> None:
    from app.tool_servers.client import ToolServerSession
    from app.tool_servers.network import ToolServerError

    fake = FakeMcpServer(protocol_version="unknown")
    async with ToolServerSession(
        URL, [HOST], resolver=FakeResolver(), inner=fake.transport()
    ) as session:
        with pytest.raises(ToolServerError, match="incompatible"):
            await session.list_tools()
    assert len(fake.requests) == 1
    fake = FakeMcpServer()
    async with ToolServerSession(
        URL,
        [HOST],
        resolver=FakeResolver(),
        inner=fake.transport(),
        limits=replace(ToolLimits(), call_timeout=0.05),
    ) as session:
        await session.list_tools()
        fake.failures["tools/call"] = "slow"
        with pytest.raises(ToolServerError, match="timeout"):
            await session.call_tool("search", {})
    assert sum(payload["method"] == "tools/call" for _, payload in fake.requests) == 1
