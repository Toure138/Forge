"""Opt-in public demonstration MCP server; only a read is sent, action is refused."""

import json
import os

import pytest
from cryptography.fernet import Fernet

from app.core.config import Settings
from app.tool_servers.network import check_url
from tests.agents.test_external_calls import response
from tests.api.test_tool_server_admin import SERVERS
from tests.api.test_tool_server_conversations import STREAM, events
from tests.fakes.models import fake_models

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE") != "1" or os.getenv("RUN_MCP_TRIAL") != "1",
        reason="Requires explicit live MCP trial opt-in and user's agreement.",
    ),
]


def test_public_mcp_read_and_refusal(world):
    url = os.environ["MCP_TRIAL_URL"]
    allowed = Settings().mcp_allowed_hosts
    check_url(url, allowed)
    read = os.environ["MCP_TRIAL_READ"]
    action = os.environ["MCP_TRIAL_ACTION"]
    assert read != action
    read_args = json.loads(os.environ["MCP_TRIAL_READ_ARGS"])
    action_args = json.loads(os.environ["MCP_TRIAL_ACTION_ARGS"])
    assert isinstance(read_args, dict) and isinstance(action_args, dict)
    settings = {
        "mcp_allowed_hosts": allowed,
        "drive_token_encryption_key": Fernet.generate_key().decode(),
    }
    owner = world.client_as(world.alice, world.acme, settings=settings)
    create = owner.post(SERVERS, json={"name": "MCP trial", "url": url, "level": "standard"})
    assert create.status_code == 201
    server = create.json()
    server_path = f"{SERVERS}/{server['id']}"
    try:
        for name, kind in ((read, "read"), (action, "action")):
            tool = next(t for t in server["tools"] if t["name"] == name)
            assert tool["present"] and tool["unusable_reason"] is None
            opened = owner.put(
                f"{server_path}/tools/{name}",
                json={"open": True, "kind": kind, "fingerprint": tool["fingerprint"]},
            )
            assert opened.status_code == 200
        models = fake_models(
            response({"name": f"ext_{read}", "id": "trial-read", "args": read_args}),
            response({"name": f"ext_{action}", "id": "trial-action", "args": action_args}),
            "Trial finished.",
        )
        member = world.client_as(world.carole, world.acme, settings=settings, models=models)
        items = events(
            member.post(
                STREAM,
                json={"message": "Public demonstration trial", "tool_server_id": server["id"]},
            )
        )
        assert any(
            event == "external_call" and data.get("outcome") == "succeeded" for event, data in items
        )
        confirmation = next(data for event, data in items if event == "confirmation")
        assert confirmation["tool"] == action
        assert not any(
            event == "external_call" and data["tool"] == action and data["status"] == "sent"
            for event, data in items
        )
        refused = events(
            member.post(
                f"/api/tool-confirmations/{confirmation['confirmation_id']}",
                json={"decision": "refuse"},
            )
        )
        assert not any(
            event == "external_call" and data["tool"] == action and data["status"] == "sent"
            for event, data in refused
        )
        assert any(event == "token" for event, _ in refused)
    finally:
        assert owner.delete(server_path).status_code == 204
