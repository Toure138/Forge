"""The parameters of real tool servers, made readable by every provider (spec 057)."""

import json
from typing import Any

import pytest

from app.tool_servers.arguments import checked_calls
from app.tool_servers.catalog import catalog_tools, usable
from app.tool_servers.portable import NotPortable, portable_schema, portable_text

DRAFT = "https://json-schema.org/draft/2020-12/schema"
TEXT: dict[str, Any] = {"type": "string"}
# Everything met on a real server on 2027-01-01, in one fictional tool.
REAL: dict[str, Any] = {
    "$schema": DRAFT,
    "type": "object",
    "additionalProperties": {},
    "required": ["query"],
    "$defs": {
        "Range": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "start": {"type": "string", "format": "date", "pattern": "^[0-9-]+$"},
                "end": TEXT,
            },
            "required": ["start"],
        }
    },
    "properties": {
        "query": {"type": "string", "minLength": 1},
        "size": {"type": "integer", "exclusiveMinimum": 0, "maximum": 25},
        "filters": {
            "type": "object",
            "properties": {
                "created": {"$ref": "#/$defs/Range", "description": "When"},
                "status": {"const": "open"},
            },
        },
        "parent": {"oneOf": [{"type": "object", "properties": {"id": TEXT}}, {"type": "null"}]},
        "title": {"type": ["string", "null"], "description": "Its title"},
        "values": {
            "type": "object",
            "propertyNames": TEXT,
            "additionalProperties": {"anyOf": [TEXT, {"type": "number"}]},
        },
        "text": {
            "type": "array",
            "items": {
                "allOf": [
                    {"type": "object", "properties": {"bold": {"type": "boolean"}}},
                    {
                        "anyOf": [
                            {"type": "object", "properties": {"text": TEXT}, "required": ["text"]},
                            {"type": "object", "properties": {"link": TEXT}, "required": ["link"]},
                        ]
                    },
                ]
            },
        },
    },
}


def in_properties(schema: Any) -> dict[str, Any]:
    return {"type": "object", "properties": {"x": schema}}


def test_what_a_real_server_writes_is_usable() -> None:
    tool = {"name": "search", "description": "a" * 4000, "inputSchema": REAL}
    assert usable(tool) is None
    (found,) = catalog_tools([tool])
    assert json.loads(found.input_schema_text) == REAL  # the administrator reads what was written


def test_each_word_takes_its_portable_form() -> None:
    found = portable_schema(REAL)
    shown = json.dumps(found)
    for word in ("$schema", "$ref", "$defs", "oneOf", "allOf", "const", "pattern", "exclusive"):
        assert word not in shown
    assert found["additionalProperties"] is True and found["required"] == ["query"]
    values = found["properties"]
    created = values["filters"]["properties"]["created"]
    assert created["description"] == "When" and created["required"] == ["start"]
    assert values["filters"]["properties"]["status"] == {"enum": ["open"]}
    assert values["title"] == {
        "description": "Its title",
        "anyOf": [{"type": "string"}, {"type": "null"}],
    }
    bold = {"type": "boolean"}
    assert [one["properties"] for one in values["text"]["items"]["anyOf"]] == [
        {"bold": bold, "text": TEXT},
        {"bold": bold, "link": TEXT},
    ]
    assert portable_schema(found) == found


def test_what_was_portable_does_not_change() -> None:
    plain = in_properties({"type": "array", "items": TEXT, "maxItems": 3, "default": []})
    assert portable_schema(plain) == plain


@pytest.mark.parametrize(
    "schema",
    [
        in_properties({"$ref": "https://elsewhere.example.com/schema"}),  # nothing is fetched
        in_properties({"$ref": "#/$defs/none"}),
        {
            **in_properties({"$ref": "#/$defs/a"}),
            "$defs": {"a": in_properties({"$ref": "#/$defs/a"})},
        },
        in_properties({"allOf": [{"type": "string"}, {"type": "number"}]}),
        in_properties({"anyOf": []}),
        in_properties({"type": "date"}),
        in_properties(False),
        {"type": "object", "anyOf": [in_properties(TEXT)]},  # nothing but a choice at the root
        {"properties": {}},
        [],
    ],
)
def test_what_no_model_can_follow(schema: Any) -> None:
    with pytest.raises(NotPortable):
        portable_schema(schema)


def test_references_that_multiply_are_refused() -> None:
    """Twenty levels of two references each would write a million of them."""
    definitions: dict[str, Any] = {"d0": TEXT}
    for n in range(1, 21):
        one = {"$ref": f"#/$defs/d{n - 1}"}
        definitions[f"d{n}"] = {"type": "object", "properties": {"a": one, "b": one}}
    schema = {**in_properties({"$ref": "#/$defs/d20"}), "$defs": definitions}
    assert usable({"name": "bomb", "inputSchema": schema}) == "schema_unsupported"


def test_arguments_are_held_to_a_choice() -> None:
    text = portable_text(json.dumps(REAL))
    right = '{"query":"a","text":[{"bold":true,"link":"b"}],"title":null}'
    assert isinstance(checked_calls([right], text, 1), list)
    assert checked_calls(['{"query":"a","text":[{"bold":true}]}'], text, 1) == "wrong_arguments"
    assert checked_calls(['{"query":"a","title":3}'], text, 1) == "wrong_arguments"
