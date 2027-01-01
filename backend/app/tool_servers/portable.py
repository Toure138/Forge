"""The parameters of an external tool, in the form that every provider of models reads (spec 057).

What real servers announce goes beyond it: `$schema`, `$ref`, `oneOf`, lists of types, patterns.
A tool is not refused for that. Its parameters are rewritten: what has a portable form takes it,
what only narrows a value is left out, since the server remains the judge of what it receives.
The administrator sees, and approves by its fingerprint, what the server wrote.
"""

import json
from collections.abc import Mapping
from typing import Any, Final

JSON_TYPES: Final = frozenset({"object", "array", "string", "number", "integer", "boolean", "null"})
_TEXTS: Final = ("description", "title", "format")
_LENGTHS: Final = ("minLength", "maxLength", "minItems", "maxItems")
_BOUNDS: Final = ("minimum", "maximum")
_MAX_NODES: Final = 2_000
"""References are written out where they stand: a few of them could grow without end."""


class NotPortable(ValueError):
    """Nothing that a model can follow."""


def portable_schema(schema: Any) -> dict[str, Any]:
    """`schema` rewritten, or `NotPortable`. What is already portable comes out as it is."""
    if not isinstance(schema, dict):
        raise NotPortable
    found = _Rewriting(schema).of(_without_root_choice(schema), ())
    if found.get("type") != "object":
        raise NotPortable
    return found


def portable_text(schema_text: str) -> str:
    """The same, from the stored text of a tool that was found usable."""
    schema = portable_schema(json.loads(schema_text))
    return json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _without_root_choice(schema: dict[str, Any]) -> dict[str, Any]:
    """No provider takes a choice at the root. With properties beside it, they say enough."""
    choices = {"anyOf", "oneOf", "allOf"} & schema.keys()
    if choices and not schema.get("properties"):
        raise NotPortable
    return {name: value for name, value in schema.items() if name not in choices}


class _Rewriting:
    def __init__(self, root: dict[str, Any]) -> None:
        self._root = root
        self._nodes = 0

    def of(self, schema: Any, inside: tuple[str, ...]) -> dict[str, Any]:
        """`inside`: the references being written out, none of which may come back."""
        self._nodes += 1
        if self._nodes > _MAX_NODES:
            raise NotPortable
        if schema is True:
            return {}
        if not isinstance(schema, dict):
            raise NotPortable
        if "$ref" in schema:
            name = schema["$ref"]
            if name in inside:
                raise NotPortable
            beside = {key: value for key, value in schema.items() if key != "$ref"}
            target = self._target(name)
            if not isinstance(target, dict):
                raise NotPortable
            return self.of({**target, **beside}, (*inside, name))
        if "allOf" in schema:
            parts = _listed(schema["allOf"])
            own = {key: value for key, value in schema.items() if key != "allOf"}
            found = self.of(own, inside)
            for part in parts:
                found = _both(found, self.of(part, inside))
            return found
        for choice in ("anyOf", "oneOf"):
            if choice in schema:
                own = {key: value for key, value in schema.items() if key != choice}
                options = [self.of(one, inside) for one in _listed(schema[choice])]
                return _one_of(self.of(own, inside), options)
        if isinstance(schema.get("type"), list):
            own = {key: value for key, value in schema.items() if key != "type"}
            kinds = _listed(schema["type"])
            if len(kinds) == 1:
                return self.of({**own, "type": kinds[0]}, inside)
            said = {key: own.pop(key) for key in ("description", "title") if key in own}
            options = [
                self.of({"type": kind} if kind == "null" else {**own, "type": kind}, inside)
                for kind in kinds
            ]
            return _one_of(self.of(said, inside), options)
        return self._plain(schema, inside)

    def _target(self, name: Any) -> Any:
        if not isinstance(name, str) or not name.startswith("#/"):
            raise NotPortable  # elsewhere: nothing is fetched
        found: Any = self._root
        for step in name[2:].split("/"):
            key = step.replace("~1", "/").replace("~0", "~")
            if not isinstance(found, dict) or key not in found:
                raise NotPortable
            found = found[key]
        return found

    def _plain(self, schema: Mapping[str, Any], inside: tuple[str, ...]) -> dict[str, Any]:
        found: dict[str, Any] = {}
        if "type" in schema:
            kind = schema["type"]
            if not isinstance(kind, str) or kind not in JSON_TYPES:
                raise NotPortable
            found["type"] = kind
        for key in _TEXTS:
            if key in schema:
                found[key] = _checked(schema[key], isinstance(schema[key], str))
        for key in _LENGTHS:
            if key in schema:
                value = schema[key]
                found[key] = _checked(value, type(value) is int and value >= 0)
        for key in _BOUNDS:
            if key in schema:
                found[key] = _checked(schema[key], type(schema[key]) in (int, float))
        if "const" in schema:
            found["enum"] = [schema["const"]]
        elif "enum" in schema:
            found["enum"] = _listed(schema["enum"])
        if "default" in schema:
            found["default"] = schema["default"]
        if "properties" in schema:
            properties = schema["properties"]
            if not isinstance(properties, dict):
                raise NotPortable
            found["properties"] = {
                name: self.of(value, inside) for name, value in properties.items()
            }
        if "required" in schema:
            required = schema["required"]
            if not isinstance(required, list) or not all(isinstance(one, str) for one in required):
                raise NotPortable
            found["required"] = [one for one in required if one in found.get("properties", {})]
        if "items" in schema:
            found["items"] = self.of(schema["items"], inside)
        if "additionalProperties" in schema:
            more = schema["additionalProperties"]
            # `{}` says the same as `true`, which every provider reads.
            found["additionalProperties"] = (
                more if isinstance(more, bool) else self.of(more, inside) or True
            )
        return found


def _checked(value: Any, right: bool) -> Any:
    if not right:
        raise NotPortable
    return value


def _listed(value: Any) -> list[Any]:
    if not isinstance(value, list) or not value:
        raise NotPortable
    return value


def _both(one: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """What follows the two. A choice stays outermost: beside it, providers read nothing else."""
    for left, right in ((one, other), (other, one)):
        if "anyOf" in left:
            own = {key: value for key, value in left.items() if key != "anyOf"}
            return _one_of(_both(own, right), left["anyOf"])
    if one.get("type", other.get("type")) != other.get("type", one.get("type")):
        raise NotPortable
    found = {**other, **one}
    if "properties" in one and "properties" in other:
        found["properties"] = {**other["properties"], **one["properties"]}
    if "required" in one and "required" in other:
        found["required"] = list(dict.fromkeys([*one["required"], *other["required"]]))
    if one.get("additionalProperties") is False or other.get("additionalProperties") is False:
        # Each part only knows its own properties: together, they would refuse each other.
        found.pop("additionalProperties")
    return found


def _one_of(own: dict[str, Any], options: list[dict[str, Any]]) -> dict[str, Any]:
    """A choice between `options`, each completed by what stood beside the choice."""
    said: dict[str, Any] = {k: own[k] for k in ("description", "title", "default") if k in own}
    shared = {key: value for key, value in own.items() if key not in said}
    full = [_both(option, shared) if shared else option for option in options]
    flat = [inner for one in full for inner in (one["anyOf"] if set(one) == {"anyOf"} else [one])]
    different = [one for n, one in enumerate(flat) if one not in flat[:n]]
    if len(different) == 1:
        return {**different[0], **said}
    return {**said, "anyOf": different}
