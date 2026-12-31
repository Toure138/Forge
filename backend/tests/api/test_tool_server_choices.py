"""MCP choices and model filtering in the Discussion (spec 024 T012)."""

from fastapi.testclient import TestClient

from tests.api.test_model_rules import CLAUDE, LOCAL, NO_TOOLS, set_rules
from tests.api.test_tool_server_admin import INPUT, SERVERS, browser
from tests.factories import World
from tests.fakes.mcp_server import FakeMcpServer


def opened(owner: TestClient, payload: dict[str, str]) -> dict:
    response = owner.post(SERVERS, json=payload)
    assert response.status_code == 201, response.text
    server = response.json()
    tool = server["tools"][0]
    response = owner.put(
        f"{SERVERS}/{server['id']}/tools/{tool['name']}",
        json={"open": True, "kind": "read", "fingerprint": tool["fingerprint"]},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_choices(world: World) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    allowed = opened(owner, {**INPUT, "secret": "private-secret"})
    response = owner.post(SERVERS, json={**INPUT, "name": "Closed"})
    assert response.status_code == 201
    service = owner.app.state.tool_servers
    service.settings.mcp_allowed_hosts.append("other.example.com")
    service.resolver.addresses["other.example.com"] = ["8.8.8.8"]
    opened(owner, {**INPUT, "name": "Withdrawn", "url": "https://other.example.com/mcp"})
    member = browser(world, world.carole, fake)
    before = len(fake.requests)
    response = member.get(SERVERS)
    assert response.status_code == 200
    assert response.json() == {
        "available": True,
        "servers": [
            {
                "id": allowed["id"],
                "name": allowed["name"],
                "host": allowed["host"],
                "level": "standard",
                "tools": [{"name": "search", "description": "Search tickets", "kind": "read"}],
                "connection": None,
            }
        ],
    }
    assert (
        "private-secret" not in response.text
        and "url" not in response.text
        and "secret_set" not in response.text
    )
    assert len(fake.requests) == before


def test_guest_sees_none(world: World) -> None:
    guest = browser(world, world.dave, FakeMcpServer())
    response = guest.get(SERVERS)
    assert response.status_code == 403
    assert world.audit(world.acme)[-1]["details"] == {"permission": "agents:use"}


def test_models_for_confidential(world: World) -> None:
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    server = opened(owner, {**INPUT, "level": "confidential"})
    set_rules(world, world.acme, [CLAUDE, LOCAL, NO_TOOLS], CLAUDE)
    world.execute(
        world.acme,
        "UPDATE organizations SET confidential_model_ids = %s WHERE id = %s",
        [LOCAL, NO_TOOLS],
        world.acme,
    )
    member = browser(world, world.carole, fake)
    response = member.get("/api/agents/assistant/models", params={"tool_server_id": server["id"]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["confidential_scope"] is True
    assert [model["id"] for model in body["models"]] == [LOCAL]
    assert body["default_model_id"] is None
    foreign = browser(world, world.gina, fake, org=world.globex)
    refused = foreign.get("/api/agents/assistant/models", params={"tool_server_id": server["id"]})
    assert refused.status_code == 404 and refused.json()["code"] == "tool_server_not_found"
    assert (
        member.get("/api/agents/rag/models", params={"tool_server_id": server["id"]}).status_code
        == 422
    )
