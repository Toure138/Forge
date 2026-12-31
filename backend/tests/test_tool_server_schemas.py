"""MCP administration contract (spec 024, P12)."""

from uuid import uuid4

import pytest
from pydantic import ValidationError


def test_administration_contract() -> None:
    from app.schemas.tool_servers import (
        ToolServerAdmin,
        ToolServerChoice,
        ToolServerInput,
        ToolSetting,
    )

    server = {"name": "Tools", "url": "https://tools.example.com/mcp", "level": "standard"}
    for invalid in (
        {"name": "Tools", "url": server["url"]},
        {**server, "name": "x" * 81},
        {**server, "name": "   "},
        {**server, "extra": True},
        {**server, "secret": "bad secret"},
        {**server, "secret": "bad\nsecret"},
    ):
        with pytest.raises(ValidationError):
            ToolServerInput.model_validate(invalid)
    assert ToolServerInput.model_validate({**server, "secret": "valid-token"}).secret is not None
    with pytest.raises(ValidationError):
        ToolSetting.model_validate({"open": True, "kind": "read"})
    view = ToolServerAdmin.model_validate(
        {
            **server,
            "id": uuid4(),
            "host": "tools.example.com",
            "secret_set": True,
            "host_allowed": True,
            "tools": [],
            "state": "connected",
            "disabled": False,
            "tested_at": None,
            "test": None,
            "resource_count": None,
            "prompt_count": None,
            "registry": None,
            "sign_in": "shared",
            "connection": None,
            "scopes": [],
        }
    )
    assert "secret" not in view.model_dump()
    choice = ToolServerChoice.model_validate(
        {
            "id": uuid4(),
            "name": "Tools",
            "host": "tools.example.com",
            "level": "standard",
            "tools": [],
            "connection": None,
        }
    )
    assert "url" not in choice.model_dump()
    assert "secret_set" not in choice.model_dump()


def test_run_and_events() -> None:
    from typing import get_args

    from app.schemas.agents import RunRequest
    from app.schemas.tool_servers import (
        ConfirmationDecision,
        ConfirmationEvent,
        ExternalCallEvent,
        ExternalToolsNotice,
    )
    from app.services.model_gateway import RUN_OUTCOMES, RunMode, RunResult

    server_id = uuid4()
    assert RunRequest(message="Hello", tool_server_id=server_id).tool_server_id == server_id
    assert ConfirmationDecision(decision="approve").decision == "approve"
    with pytest.raises(ValidationError):
        ConfirmationDecision.model_validate({"decision": "always"})
    with pytest.raises(ValidationError):
        ConfirmationDecision.model_validate({"decision": "approve", "arguments": {}})
    arguments = [{"name": "text", "value": "complete value"}]
    call = {"call_id": "call-1", "tool": "search", "kind": "read", "arguments": arguments}
    assert ExternalCallEvent.model_validate({**call, "status": "sent"}).outcome is None
    assert (
        ExternalCallEvent.model_validate(
            {**call, "status": "ended", "outcome": "succeeded"}
        ).outcome
        == "succeeded"
    )
    with pytest.raises(ValidationError):
        ExternalCallEvent.model_validate({**call, "status": "ended", "outcome": "unknown"})
    confirmation = ConfirmationEvent.model_validate(
        {
            "confirmation_id": uuid4(),
            "server": {"name": "Tools", "host": "tools.example.com"},
            "tool": "create",
            "description": "Create a ticket",
            "arguments": arguments,
            "expires_at": "2027-01-01T10:00:00Z",
        }
    )
    assert confirmation.arguments[0].value == "complete value"
    assert (
        ExternalToolsNotice(code="external_tools_unavailable", reason="removed").reason == "removed"
    )
    assert "confirmation" in get_args(RunMode)
    assert "awaiting_confirmation" in get_args(RunResult)
    assert RUN_OUTCOMES["awaiting_confirmation"] == "success"
