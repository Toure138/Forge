"""Pure catalog checks and fingerprints of the version the administrator approves (P4)."""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from app.schemas.tool_servers import ToolUnusableReason
from app.tool_servers.limits import ToolLimits

FORGE_TOOL_NAMES: Final = frozenset(
    {
        "get_current_time",
        "write_todos",
        "ls",
        "glob",
        "grep",
        "read_file",
        "write_file",
        "edit_file",
        "delete",
        "task",
    }
)
SCHEMA_KEYS: Final = frozenset(
    {
        "type",
        "properties",
        "required",
        "description",
        "title",
        "items",
        "enum",
        "default",
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "format",
        "additionalProperties",
    }
)
JSON_TYPES: Final = frozenset({"object", "array", "string", "number", "integer", "boolean", "null"})
DEFAULT_LIMITS = ToolLimits()


def canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def fingerprint(name: str, description: str, input_schema: Any) -> str:
    version = canonical_json(
        {"name": name, "description": description, "inputSchema": input_schema}
    )
    return hashlib.sha256(version.encode("utf-8")).hexdigest()


def _supported_schema(schema: Any) -> bool:
    if not isinstance(schema, dict) or not schema.keys() <= SCHEMA_KEYS:
        return False
    if "type" in schema and (
        not isinstance(schema["type"], str) or schema["type"] not in JSON_TYPES
    ):
        return False
    if "properties" in schema:
        properties = schema["properties"]
        if not isinstance(properties, dict) or not all(
            _supported_schema(value) for value in properties.values()
        ):
            return False
    if "items" in schema and not _supported_schema(schema["items"]):
        return False
    additional = schema.get("additionalProperties", True)
    if not isinstance(additional, bool) and not _supported_schema(additional):
        return False
    required = schema.get("required", [])
    if not isinstance(required, list) or not all(isinstance(value, str) for value in required):
        return False
    for key in ("description", "title", "format"):
        if key in schema and not isinstance(schema[key], str):
            return False
    for key in ("minLength", "maxLength", "minItems", "maxItems"):
        if key in schema and (type(schema[key]) is not int or schema[key] < 0):
            return False
    for key in ("minimum", "maximum"):
        if key in schema and type(schema[key]) not in (int, float):
            return False
    return "enum" not in schema or isinstance(schema["enum"], list)


def usable(
    tool: Mapping[str, Any], *, duplicate: bool = False, limits: ToolLimits = DEFAULT_LIMITS
) -> ToolUnusableReason | None:
    name = tool.get("name")
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]+", name)
        or len(name) > limits.max_name_chars
    ):
        return "name_invalid"
    if duplicate or name in FORGE_TOOL_NAMES:
        return "name_reserved"
    description = tool.get("description", "")
    if not isinstance(description, str):
        return "schema_unsupported"
    if len(description) > limits.max_description_chars:
        return "description_too_long"
    schema = tool.get("inputSchema")
    try:
        if len(canonical_json(schema)) > limits.max_schema_chars:
            return "schema_too_long"
        if (
            not isinstance(schema, dict)
            or schema.get("type") != "object"
            or not _supported_schema(schema)
        ):
            return "schema_unsupported"
    except (ValueError, TypeError, RecursionError):
        return "schema_unsupported"
    return None


@dataclass(frozen=True)
class CatalogTool:
    name: str
    description: str = field(repr=False)
    input_schema_text: str = field(repr=False)
    declares_read_only: bool | None
    fingerprint: str
    unusable_reason: ToolUnusableReason | None


def _name(tool: Mapping[str, Any]) -> str:
    value = tool.get("name")
    return value if isinstance(value, str) else ""


def _db_text(value: str) -> str:
    # PostgreSQL text cannot hold NUL; preserve it as a visible escape in the non-executable view.
    return value.replace("\x00", "\\u0000")


def catalog_tools(
    tools: Sequence[Mapping[str, Any]], limits: ToolLimits = DEFAULT_LIMITS
) -> list[CatalogTool]:
    names = Counter(_db_text(_name(tool)) for tool in tools)
    catalog: dict[str, CatalogTool] = {}
    for tool in tools:
        name = _name(tool)
        stored_name = _db_text(name)
        if stored_name in catalog:
            continue
        description = tool.get("description", "")
        description = description if isinstance(description, str) else ""
        schema = tool.get("inputSchema")
        annotations = tool.get("annotations")
        hint = annotations.get("readOnlyHint") if isinstance(annotations, dict) else None
        reason = usable(tool, duplicate=names[stored_name] > 1, limits=limits)
        catalog[stored_name] = CatalogTool(
            name=stored_name,
            description=_db_text(description),
            input_schema_text=canonical_json(schema),
            declares_read_only=hint if isinstance(hint, bool) else None,
            fingerprint=fingerprint(name, description, schema),
            unusable_reason=reason,
        )
    return list(catalog.values())
