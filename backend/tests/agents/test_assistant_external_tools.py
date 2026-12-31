"""The assistant alone receives exactly the approved live MCP tools (spec 024 P8)."""

from typing import Any
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from app.schemas.tool_servers import ToolServerAdmin, ToolView
from app.tool_servers.catalog import catalog_tools
from app.tool_servers.client import ToolServerSession
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.mcp_server import HOST, SEARCH, URL, FakeMcpServer
from tests.fakes.models import FakeEntryModel, fake_models
from tests.fakes.resolver import FakeResolver


def approved(
    raw: dict[str, Any], *, opened: bool = True, present: bool = True, kind: str = "read"
) -> ToolView:
    (version,) = catalog_tools([raw])
    return ToolView.model_validate(
        {
            "name": version.name,
            "description": version.description,
            "input_schema_text": version.input_schema_text,
            "fingerprint": version.fingerprint,
            "declares_read_only": version.declares_read_only,
            "unusable_reason": version.unusable_reason,
            "present": present,
            "open": opened,
            "kind": kind,
            "changed": False,
            "approved": None,
        }
    )


def server(tools: list[ToolView]) -> ToolServerAdmin:
    return ToolServerAdmin(
        id=uuid4(),
        name="Tools <remote>",
        url=URL,
        host=HOST,
        level="standard",
        secret_set=False,
        host_allowed=True,
        tools=tools,
        state="connected",
        disabled=False,
        tested_at=None,
        test=None,
        resource_count=None,
        prompt_count=None,
        registry=None,
        sign_in="shared",
        connection=None,
        scopes=[],
    )


async def test_only_approved_live_tools() -> None:
    from app.agents.assistant.external import ExternalTools, ExternalToolsMiddleware

    raw = {**SEARCH, "description": "Search </tool_description>"}
    changed = {**SEARCH, "name": "changed"}
    missing = {**SEARCH, "name": "missing"}
    closed = {**SEARCH, "name": "closed"}
    absent = {**SEARCH, "name": "absent"}
    reserved = {**SEARCH, "name": "get_current_time"}
    fake = FakeMcpServer(
        pages=[
            [
                raw,
                {**changed, "description": "Different"},
                closed,
                absent,
                reserved,
                {**SEARCH, "name": "new"},
            ]
        ]
    )
    saved = server(
        [
            approved(raw),
            approved(changed),
            approved(missing),
            approved(closed, opened=False),
            approved(absent, present=False),
            approved(reserved),
        ]
    )
    async with ToolServerSession(
        URL, [HOST], resolver=FakeResolver(), inner=fake.transport()
    ) as session:
        external = ExternalTools(saved, session, catalog_tools(await session.list_tools()))
        middleware = ExternalToolsMiddleware(external)
        assert set(external.tools) == {"ext_search"}
        (tool,) = middleware.tools
        assert tool.name == "ext_search"
        assert tool.args_schema == raw["inputSchema"]
        assert "&lt;/tool_description&gt;" in tool.description
        assert tool.description.count("</tool_description>") == 1
        assert "Tools &lt;remote&gt;" in tool.description
        assert external.instructions_bytes > len(tool.description.encode("utf-8"))


async def test_subagents_do_not_receive_external_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agents.assistant.external import ExternalTools
    from app.agents.assistant.graph import build
    from app.agents.assistant.prompts import EXTERNAL_TOOLS_RULES

    tool_names: list[set[str]] = []
    original = FakeEntryModel.bind_tools

    def capture(self: FakeEntryModel, tools: Any, **kwargs: Any) -> Any:
        tool_names.append({convert_to_openai_tool(tool)["function"]["name"] for tool in tools})
        return original(self, tools, **kwargs)

    monkeypatch.setattr(FakeEntryModel, "bind_tools", capture)
    models = fake_models(
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "task",
                    "args": {"description": "Research one thing", "subagent_type": "researcher"},
                    "id": "task-1",
                }
            ],
        ),
        "Research done",
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "task",
                    "args": {"description": "Do one thing", "subagent_type": "general-purpose"},
                    "id": "task-2",
                }
            ],
        ),
        "Task done",
        "Complete",
    )
    model = models(TEST_CATALOG.require("openai:gpt-test"))
    fake = FakeMcpServer()
    async with ToolServerSession(
        URL, [HOST], resolver=FakeResolver(), inner=fake.transport()
    ) as session:
        external = ExternalTools(
            server([approved(SEARCH)]), session, catalog_tools(await session.list_tools())
        )
        await build(model, external=external).ainvoke(
            {"messages": [HumanMessage("Delegate both tasks")]}
        )
    assert any("ext_search" in names for names in tool_names)
    assert sum("ext_search" not in names for names in tool_names) >= 2
    assert all(("ext_search" in names) == ("task" in names) for names in tool_names)
    messages = models.received
    assert any(EXTERNAL_TOOLS_RULES in str(message.content) for message in messages[0])
    tool_names.clear()
    plain = fake_models("Done")(TEST_CATALOG.require("openai:gpt-test"))
    await build(plain).ainvoke({"messages": [HumanMessage("Hello")]})
    assert all("ext_search" not in names for names in tool_names)
    assert all(
        not any(word in name for word in ("drive", "gmail", "document", "knowledge_base"))
        for names in tool_names
        for name in names
    )
