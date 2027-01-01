"""Who may search a tool at Hugging Face, what they see, and what is kept of it: nothing (spec 062,
T002; AC-1, AC-4, AC-5)."""

import json
import logging
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.registry.discovery import HOST
from tests.factories import Person, World
from tests.fakes.mcp_server import FakeMcpServer
from tests.fakes.resolver import FakeResolver
from tests.registry.test_discovery import URL, Service, entry, page

SEARCH = "/api/tool-servers/discovery"
WORDS = "traduire un texte confidentiel ZORGLUB"
ALLOWED = "someone-translate.hf.space"
OTHER = "https://other-tool.hf.space/mcp"


def browser(world: World, person: Person, service: Service, **settings: Any) -> TestClient:
    settings = {
        "mcp_allowed_hosts": [ALLOWED],
        "drive_token_encryption_key": Fernet.generate_key().decode(),
    } | settings
    client = world.client_as(person, world.acme, settings=settings)
    servers = client.app.state.tool_servers  # type: ignore[attr-defined]
    servers.resolver = FakeResolver({HOST: ["8.8.8.8"], ALLOWED: ["8.8.8.8"]})
    servers.transport_factory = service.transport
    return client


def test_what_is_found_has_its_state_here(world: World) -> None:
    """AC-1: and nothing is added by a search."""
    service = Service(content=page(entry(), entry(OTHER, spaceId="other/tool")))
    owner = browser(world, world.alice, service)
    response = owner.post(SEARCH, json={"words": WORDS})
    assert response.status_code == 200, response.text
    assert [(one["name"], one["state"]) for one in response.json()["servers"]] == [
        ("someone/translate", "verified"),
        ("other/tool", "discovered"),
    ]
    assert owner.get("/api/tool-servers/manage").json()["servers"] == []
    servers = owner.app.state.tool_servers  # type: ignore[attr-defined]
    servers.transport_factory = FakeMcpServer().transport
    added = owner.post(
        "/api/tool-servers", json={"name": "Traduire", "url": URL, "level": "standard"}
    )
    assert added.status_code == 201, added.text
    servers.transport_factory = service.transport
    [mine, _] = owner.post(SEARCH, json={"words": WORDS}).json()["servers"]
    assert (mine["state"], mine["server_id"]) == ("connected", added.json()["id"])


def test_a_member_cannot_search(world: World) -> None:
    """AC-4: nothing leaves."""
    service = Service()
    response = browser(world, world.carole, service).post(SEARCH, json={"words": WORDS})
    assert response.status_code == 403 and service.requests == []


def test_a_failure_tells_nothing_more(world: World) -> None:
    """AC-5."""
    down = browser(world, world.alice, Service(500, b"secret detail"))
    response = down.post(SEARCH, json={"words": WORDS})
    assert (response.status_code, response.json()["code"]) == (503, "discovery_unavailable")
    assert "secret detail" not in response.text
    service = Service()
    off = browser(world, world.alice, service, mcp_discovery_enabled=False)
    refused = off.post(SEARCH, json={"words": WORDS})
    assert (refused.status_code, refused.json()["code"]) == (409, "discovery_disabled")
    assert service.requests == []


def test_the_words_are_in_no_log(world: World, caplog: pytest.LogCaptureFixture) -> None:
    """FR-8: nor in the journal of the organization."""
    caplog.set_level(logging.DEBUG)
    owner = browser(world, world.alice, Service())
    assert owner.post(SEARCH, json={"words": WORDS}).status_code == 200
    assert owner.post(SEARCH, json={"words": WORDS, "more": 1}).status_code == 422
    written = json.dumps(world.query(world.acme, "SELECT details FROM audit_events"), default=str)
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "ZORGLUB" not in written and "ZORGLUB" not in logged
