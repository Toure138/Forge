"""The arguments of the calls to an external tool, written by a model or in a plan (spec 044, plan
P3 and P8).

Forge holds them to what the schema of the tool says: the required names, the known ones, the types,
the closed lists. The server remains the judge of the rest. What is checked, shown to the person and
sent is one and the same text: a JSON object in its canonical form.
"""

import json
from collections.abc import Mapping, Sequence
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.missions import MAX_CALLS_LENGTH, MAX_TOOL_CALLS
from app.schemas.tool_servers import ExternalArgument
from app.tool_servers.catalog import canonical_json
from app.tool_servers.limits import ToolLimits

_TYPES: Final[Mapping[str, tuple[type, ...]]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "number": (int, float),
    "integer": (int,),
    "boolean": (bool,),
    "null": (type(None),),
}
CallsProblem = Literal["unreadable", "too_many", "too_long", "wrong_arguments"]


class ProposedCalls(BaseModel):
    """The calls to make to the tool, from what the task received."""

    model_config = ConfigDict(extra="ignore")

    calls: list[str] | None = Field(
        default=None,
        description="Each one holds the arguments of one call, as a JSON object that follows the "
        "schema of the tool. Empty when what was received does not say what to ask.",
    )


def checked_calls(calls: Sequence[str], schema_text: str, most: int) -> list[str] | CallsProblem:
    """The calls as they would leave, each once, in their order, or what is wrong with them."""
    schema = json.loads(schema_text)
    found: list[str] = []
    for call in calls:
        try:
            arguments = json.loads(call, parse_constant=_refused)
            canonical = canonical_json(arguments)
        except (ValueError, TypeError, RecursionError):
            return "unreadable"
        if len(canonical) > ToolLimits().max_argument_chars:
            return "too_long"
        if "\x00" in canonical or "\\u0000" in canonical or not _follows(arguments, schema):
            return "wrong_arguments"
        found.append(canonical)
    found = list(dict.fromkeys(found))
    if len(found) > min(most, MAX_TOOL_CALLS):
        return "too_many"
    return "too_long" if sum(map(len, found)) > MAX_CALLS_LENGTH else found


def _refused(name: str) -> None:
    raise ValueError("not a value of JSON")


def _follows(value: Any, schema: Any) -> bool:
    if not isinstance(schema, dict):
        return True
    if "anyOf" in schema:
        return any(_follows(value, one) for one in schema["anyOf"])
    kind = schema.get("type")
    if kind is not None and not _is(value, kind):
        return False
    if "enum" in schema and value not in schema["enum"]:
        return False
    if isinstance(value, dict):
        known = schema.get("properties", {})
        more = schema.get("additionalProperties", not known)
        if any(name not in value for name in schema.get("required", [])):
            return False
        for name, given in value.items():
            if name not in known and more is False:
                return False
            if not _follows(given, known.get(name, more)):
                return False
    if isinstance(value, list):
        return all(_follows(one, schema.get("items")) for one in value)
    return True


def _is(value: Any, kind: str) -> bool:
    if isinstance(value, bool) and kind != "boolean":
        return False
    return isinstance(value, _TYPES[kind])


def shown_arguments(call: str) -> list[ExternalArgument]:
    """A call as a person reads it: every argument, whole."""
    arguments = json.loads(call)
    return [
        ExternalArgument(
            name=name, value=value if isinstance(value, str) else canonical_json(value)
        )
        for name, value in sorted(arguments.items())
    ]
