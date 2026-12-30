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


def plain_result(result: Mapping[str, Any], limits: ToolLimits | None = None) -> ReducedResult:
    """What a tool answered, as a text of bounded length: untrusted, nothing escaped yet."""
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
    return ReducedResult(text, truncated, is_error)


def reduce_result(
    server: str, tool: str, result: Mapping[str, Any], limits: ToolLimits | None = None
) -> ReducedResult:
    plain = plain_result(result, limits)
    wrapped = (
        f'<external_tool_result server="{escape_attribute(server)}" '
        f'tool="{escape_attribute(tool)}">{escape_text(plain.text)}</external_tool_result>'
    )
    return ReducedResult(wrapped, plain.truncated, plain.is_error)
