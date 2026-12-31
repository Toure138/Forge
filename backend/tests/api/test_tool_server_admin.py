"""MCP administration routes, permissions and safe responses (spec 024 T011)."""

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from tests.conftest import TEST_BASE_URL
from tests.factories import Person, World
from tests.fakes.mcp_server import HOST, URL, FakeMcpServer
from tests.fakes.models import FakeModels
from tests.fakes.resolver import FakeResolver

ADMIN = "/api/tool-servers/manage"
SERVERS = "/api/tool-servers"
INPUT = {"name": "Tools", "url": URL, "level": "standard"}
KEY = Fernet.generate_key().decode()


def browser(
    world: World,
    person: Person,
    fake: FakeMcpServer,
    *,
    allowed: bool = True,
    org=None,
    models: FakeModels | None = None,
) -> TestClient:
    client = world.client_as(
        person,
        org or world.acme,
        models=models,
        settings={
            "mcp_allowed_hosts": [HOST] if allowed else [],
            "drive_token_encryption_key": KEY,
        },
    )
    service = client.app.state.tool_servers
    service.resolver = FakeResolver()
    service.transport_factory = fake.transport
    return client


def test_unavailable_without_platform_list(world: World) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake, allowed=False)
    assert owner.get(ADMIN).json() == {
        "available": False,
        "allowed_hosts": [],
        "max_servers": 10,
        "redirect_uri": f"{TEST_BASE_URL}/api/tool-servers/callback",
        "servers": [],
    }
    response = owner.post(SERVERS, json=INPUT)
    assert response.status_code == 409 and response.json()["code"] == "tool_servers_unavailable"
    assert not fake.requests


def test_add_refusals_then_created(world: World) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    for payload in (
        {**INPUT, "url": "http://tools.example.com"},
        {**INPUT, "url": "https://elsewhere.example.com"},
        {**INPUT, "url": "https://user@tools.example.com"},
        {"name": "Tools", "url": URL},
        {**INPUT, "secret": "private-secret marker"},
    ):
        response = owner.post(SERVERS, json=payload)
        assert response.status_code == 422
        assert "private-secret marker" not in response.text
        assert owner.get(ADMIN).json()["servers"] == []
    assert not fake.requests
    for n in range(10):
        response = owner.post(
            SERVERS, json={**INPUT, "name": f"Tool {n}", "secret": "private-secret"}
        )
        assert response.status_code == 201, response.text
        assert response.json()["secret_set"] is True
        assert "private-secret" not in response.text
    rejected = owner.post(SERVERS, json=INPUT)
    assert rejected.status_code == 409 and rejected.json()["code"] == "tool_server_limit_reached"
    assert len(owner.get(ADMIN).json()["servers"]) == 10
    entries = [
        event for event in world.audit(world.acme) if event["action"] == "tool_server.created"
    ]
    assert len(entries) == 10
    assert URL not in str(entries) and "private-secret" not in str(entries)


@pytest.mark.parametrize(
    "person,allowed", [("alice", True), ("bob", True), ("carole", False), ("dave", False)]
)
def test_each_role(world: World, person: str, allowed: bool) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    made = owner.post(SERVERS, json=INPUT).json()
    client = browser(world, getattr(world, person), fake)
    server = f"{SERVERS}/{made['id']}"
    tool = made["tools"][0]
    actions = [
        ("GET", ADMIN, None),
        ("POST", SERVERS, INPUT),
        ("PATCH", server, {"name": "Changed"}),
        ("PUT", f"{server}/secret", {"secret": "private-secret"}),
        ("DELETE", f"{server}/secret", None),
        ("POST", f"{server}/refresh", None),
        (
            "PUT",
            f"{server}/tools/{tool['name']}",
            {"open": True, "kind": "read", "fingerprint": tool["fingerprint"]},
        ),
        ("DELETE", server, None),
    ]
    previous_calls = len(fake.requests)
    for method, path, body in actions:
        response = (
            client.request(method, path, json=body)
            if body is not None
            else client.request(method, path)
        )
        if allowed:
            assert 200 <= response.status_code < 300, response.text
            assert "private-secret" not in response.text
        else:
            assert response.status_code == 403 and response.json()["code"] == "permission_denied", (
                response.text
            )
    if not allowed:
        assert len(fake.requests) == previous_calls
        denied = [
            event for event in world.audit(world.acme) if event["action"] == "permission.denied"
        ]
        assert len(denied) == len(actions)
        assert all(event["details"]["permission"] == "tool_servers:manage" for event in denied)
