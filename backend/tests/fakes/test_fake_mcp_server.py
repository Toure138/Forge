"""The fake is deterministic and records every request, including failures."""

import httpx
import pytest

from tests.fakes.mcp_server import URL, FakeMcpServer
from tests.fakes.resolver import FakeResolver


async def test_fake_mcp_server() -> None:
    fake = FakeMcpServer()
    payload = {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
    async with httpx.AsyncClient(transport=fake.transport()) as client:
        assert (await client.post(URL, json=payload)).json()["result"][
            "protocolVersion"
        ] == fake.protocol_version
        fake.stream = True
        fake.server_requests = True
        assert "sampling/createMessage" in (await client.post(URL, json=payload)).text
        fake.failures["initialize"] = "redirect"
        assert (await client.post(URL, json=payload)).status_code == 302
        fake.failures["initialize"] = "large"
        assert len((await client.post(URL, json=payload)).content) > 2 * 1024 * 1024
    assert len(fake.requests) == 4
    resolver = FakeResolver()
    assert await resolver("tools.example.com") == ["8.8.8.8"]
    with pytest.raises(OSError):
        await resolver("absent.example.com")
