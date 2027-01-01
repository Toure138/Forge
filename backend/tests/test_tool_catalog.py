"""MCP tool catalog, fingerprint and reserved Forge names (spec 024 P4)."""

from typing import Any

import pytest
from langchain_core.messages import HumanMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeEntryModel, fake_models

TOOL = {
    "name": "search",
    "description": "Search tickets",
    "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}},
}


@pytest.mark.parametrize(
    "patch,reason",
    [
        ({"description": "a" * 4001}, "description_too_long"),
        ({"inputSchema": {"type": "object", "description": "a" * 20001}}, "schema_too_long"),
        ({"name": "bad name"}, "name_invalid"),
        ({"name": "a" * 61}, "name_invalid"),
        ({"name": "get_current_time"}, "name_reserved"),
        ({"inputSchema": {"type": "object", "$ref": "#/x"}}, "schema_unsupported"),
        (
            {"inputSchema": {"type": "object", "properties": {"x": {"anyOf": []}}}},
            "schema_unsupported",
        ),
        ({"inputSchema": {"type": "array"}}, "schema_unsupported"),
    ],
)
def test_unusable_reason(patch: dict[str, Any], reason: str) -> None:
    from app.tool_servers.catalog import usable

    assert usable({**TOOL, **patch}) == reason


def test_catalog_fingerprint_and_duplicates() -> None:
    from app.tool_servers.catalog import catalog_tools, fingerprint, usable

    assert usable(TOOL) is None
    first = fingerprint(TOOL["name"], TOOL["description"], TOOL["inputSchema"])
    assert first == fingerprint(
        "search", "Search tickets", {"properties": {"q": {"type": "string"}}, "type": "object"}
    )
    assert first != fingerprint("other", TOOL["description"], TOOL["inputSchema"])
    assert first != fingerprint("search", "New description", TOOL["inputSchema"])
    assert first != fingerprint("search", "Search tickets", {"type": "object"})
    (tool,) = catalog_tools(
        [
            {
                **TOOL,
                "annotations": {"readOnlyHint": True},
                "icons": [{"src": "https://evil.example.com/icon"}],
            }
        ]
    )
    assert tool.fingerprint == first
    assert tool.declares_read_only is True
    assert tool.unusable_reason is None
    assert "evil.example.com" not in tool.input_schema_text
    (duplicate,) = catalog_tools([TOOL, TOOL])
    assert duplicate.unusable_reason == "name_reserved"


async def test_forge_names_cover_assistant_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agents.assistant.graph import build
    from app.tool_servers.catalog import FORGE_TOOL_NAMES

    names: set[str] = set()
    original = FakeEntryModel.bind_tools

    def capture(self: FakeEntryModel, tools: Any, **kwargs: Any) -> Any:
        names.update(convert_to_openai_tool(tool)["function"]["name"] for tool in tools)
        return original(self, tools, **kwargs)

    monkeypatch.setattr(FakeEntryModel, "bind_tools", capture)
    model = fake_models("Done")(TEST_CATALOG.require("openai:gpt-test"))
    await build(model).ainvoke({"messages": [HumanMessage("Hello")]})
    assert "task" in names and "get_current_time" in names
    assert names <= FORGE_TOOL_NAMES
