"""Reduce untrusted MCP output to bounded, escaped text (spec 024 P9)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from app.agents.rag.prompts import escape_attribute, escape_text
from app.tool_servers.catalog import canonical_json
from app.tool_servers.limits import ToolLimits


@dataclass(frozen=True)
class ReducedResult:
    text: str = field(repr=False)
    truncated: bool
    is_error: bool


def reduce_result(
    server: str, tool: str, result: Mapping[str, Any], limits: ToolLimits | None = None
) -> ReducedResult:
    limits = limits if limits is not None else ToolLimits()
    texts: list[str] = []
    omitted = False
    content = result.get("content")
    if isinstance(content, list):
        for block in content:
            if (
                isinstance(block, dict)
                and block.get("type") == "text"
                and isinstance(block.get("text"), str)
            ):
                texts.append(block["text"])
            else:
                omitted = True
    if not texts and "structuredContent" in result:
        texts.append(canonical_json(result["structuredContent"]))
    text = "\n\n".join(texts)
    truncated = len(text) > limits.max_result_chars
    text = text[: limits.max_result_chars]
    if omitted:
        text += "\n[contenu non textuel écarté]"
    if truncated:
        text += "\n[réponse coupée]"
    is_error = result.get("isError") is True
    if is_error:
        text += "\n[l'outil signale une erreur]"
    wrapped = (
        f'<external_tool_result server="{escape_attribute(server)}" '
        f'tool="{escape_attribute(tool)}">{escape_text(text)}</external_tool_result>'
    )
    return ReducedResult(wrapped, truncated, is_error)
