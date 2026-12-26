"""Configured agents: API contract (spec 009, T003; plan « Schémas »).

AC-2 (FR-2, FR-3): an unknown kind, a tool, no base, a text too long are refused as invalid. FR-16:
the administration view carries nothing but its closed list of fields.
"""

from typing import Any, get_args
from uuid import uuid4

import pytest
from pydantic import BaseModel, ValidationError

from app.db import tables
from app.schemas import configured_agents as schemas
from app.schemas.configured_agents import (
    ConfiguredAgentAdminItem,
    ConfiguredAgentCreate,
    ConfiguredAgentDetail,
    ConfiguredAgentOwnerUpdate,
    ConfiguredAgentShareAdd,
    ConfiguredAgentSummary,
    ConfiguredAgentUpdate,
    ConfiguredRunRequest,
)

BASE = str(uuid4())
VALID: dict[str, Any] = {"kind": "rag", "name": "Juridique", "knowledge_base_ids": [BASE]}
MODEL = "anthropic:claude-opus-5-5"


def refusal(schema: type[BaseModel], body: dict[str, Any]) -> list[tuple[Any, str]]:
    """(first element of the location, type) of each validation error."""
    with pytest.raises(ValidationError) as caught:
        schema.model_validate(body)
    return [(error["loc"][0], error["type"]) for error in caught.value.errors()]


def test_create_defaults_and_strips() -> None:
    created = ConfiguredAgentCreate.model_validate(
        VALID | {"name": "  Juridique ", "instructions": "\n Sois bref.\nCite. \n"}
    )
    assert created.model_dump(mode="json") == {
        "kind": "rag",
        "name": "Juridique",
        "description": "",
        "instructions": "Sois bref.\nCite.",
        "default_model_id": None,
        "knowledge_base_ids": [BASE],
    }
    assert get_args(schemas.ConfiguredAgentKind) == tables.CONFIGURED_AGENT_KIND_VALUES


# AC-2, on the creation and on the update alike: (field, value, error type).
INVALID_VALUES = {
    "no_base": ("knowledge_base_ids", [], "too_short"),
    "eleven_bases": ("knowledge_base_ids", [str(uuid4()) for _ in range(11)], "too_long"),
    "same_base_twice": ("knowledge_base_ids", [BASE, BASE.upper()], "value_error"),
    "blank_name": ("name", " \n ", "string_too_short"),
    "name_too_long": ("name", "x" * 81, "string_too_long"),
    "description_too_long": ("description", "x" * 301, "string_too_long"),
    "instructions_too_long": ("instructions", "x" * 4001, "string_too_long"),
    "nul_in_name": ("name", "Juri\x00dique", "value_error"),
    "nul_in_description": ("description", "\x00", "value_error"),
    "nul_in_instructions": ("instructions", "Sois\x00 bref", "value_error"),
    "malformed_model": ("default_model_id", "claude", "string_pattern_mismatch"),
    "tool": ("tools", ["web_search"], "extra_forbidden"),
    "owner": ("owner_user_id", BASE, "extra_forbidden"),
}


@pytest.mark.parametrize("schema", [ConfiguredAgentCreate, ConfiguredAgentUpdate])
@pytest.mark.parametrize("case", sorted(INVALID_VALUES))
def test_invalid_configuration_is_refused(schema: type[BaseModel], case: str) -> None:
    field, value, error = INVALID_VALUES[case]
    body = VALID if schema is ConfiguredAgentCreate else {}
    assert refusal(schema, body | {field: value}) == [(field, error)]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (VALID | {"kind": "assistant"}, ("kind", "literal_error")),
        ({k: v for k, v in VALID.items() if k != "kind"}, ("kind", "missing")),
        (
            {k: v for k, v in VALID.items() if k != "knowledge_base_ids"},
            ("knowledge_base_ids", "missing"),
        ),
        # An agent is private at first (FR-1): shared by a later update only.
        (
            VALID | {"shared_with_organization": True},
            ("shared_with_organization", "extra_forbidden"),
        ),
    ],
    ids=["unknown_kind", "missing_kind", "missing_bases", "shared_at_creation"],
)
def test_create_refuses(body: dict[str, Any], expected: tuple[str, str]) -> None:
    assert refusal(ConfiguredAgentCreate, body) == [expected]


def test_longest_values_are_accepted() -> None:
    longest = {
        "name": "é" * 80,
        "description": "é" * 300,
        "instructions": "é" * 4000,
        "knowledge_base_ids": [str(uuid4()) for _ in range(10)],
    }
    for schema, body in ((ConfiguredAgentCreate, VALID), (ConfiguredAgentUpdate, {})):
        parsed = schema.model_validate(body | longest).model_dump(mode="json")
        assert {field: parsed[field] for field in longest} == longest


def test_update_changes_only_what_it_names() -> None:
    """FR-3: the kind never changes. An absent field is left alone; `null` only takes away the
    default model."""
    assert refusal(ConfiguredAgentUpdate, {"kind": "rag"}) == [("kind", "extra_forbidden")]
    assert ConfiguredAgentUpdate.model_validate({}).model_fields_set == set()
    cleared = ConfiguredAgentUpdate.model_validate({"default_model_id": None})
    assert cleared.model_dump(exclude_unset=True) == {"default_model_id": None}
    for field in ("name", "description", "instructions", "knowledge_base_ids"):
        assert refusal(ConfiguredAgentUpdate, {field: None}) == [(field, "value_error")]
    assert refusal(ConfiguredAgentUpdate, {"shared_with_organization": None}) == [
        ("shared_with_organization", "value_error")
    ]


@pytest.mark.parametrize(
    ("schema", "body", "expected"),
    [
        (ConfiguredAgentShareAdd, {"email": "eve"}, ("email", "string_pattern_mismatch")),
        (ConfiguredAgentShareAdd, {"email": "e\x00@acme.example"}, ("email", "value_error")),
        (
            ConfiguredAgentShareAdd,
            {"email": "eve@acme.example", "role": "reader"},
            ("role", "extra_forbidden"),
        ),
        (
            ConfiguredAgentOwnerUpdate,
            {"user_id": BASE, "reason": "x"},
            ("reason", "extra_forbidden"),
        ),
        (ConfiguredRunRequest, {"message": "  "}, ("message", "string_too_short")),
        (ConfiguredRunRequest, {"message": "x" * 2001}, ("message", "string_too_long")),
        (ConfiguredRunRequest, {"message": "a\x00b"}, ("message", "value_error")),
        # The bases come from the agent, never from the request.
        (
            ConfiguredRunRequest,
            {"message": "Quel préavis ?", "knowledge_base_ids": [BASE]},
            ("knowledge_base_ids", "extra_forbidden"),
        ),
    ],
)
def test_other_requests_refuse(
    schema: type[BaseModel], body: dict[str, Any], expected: tuple[str, str]
) -> None:
    assert refusal(schema, body) == [expected]


def test_run_request_accepts_a_model_and_a_conversation() -> None:
    body = {"message": " Quel préavis ? ", "thread_id": BASE, "model_id": MODEL}
    parsed = ConfiguredRunRequest.model_validate(body)
    assert parsed.model_dump(mode="json") == body | {
        "message": "Quel préavis ?",
        "stopped_answer_ids": None,  # spec 025
        "as_table": False,  # spec 027
    }


def test_answers_have_exactly_the_planned_fields() -> None:
    """FR-11, FR-16: two numbers for the partial access; neither the list of the agents shared
    with me nor the administration view carries the instructions or a base."""
    assert set(ConfiguredAgentSummary.model_fields) == {
        "id",
        "name",
        "description",
        "kind",
        "owner_name",
        "is_owner",
        "readable_knowledge_bases",
        "total_knowledge_bases",
    }
    assert set(ConfiguredAgentAdminItem.model_fields) == {
        "id",
        "name",
        "kind",
        "owner",
        "scope",
        "created_at",
    }
    assert set(ConfiguredAgentDetail.model_fields) == {
        "id",
        "kind",
        "name",
        "description",
        "instructions",
        "default_model_id",
        "knowledge_bases",
        "shared_with_organization",
        "shares",
    }
