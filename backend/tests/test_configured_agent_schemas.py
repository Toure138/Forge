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
    ConfiguredAgentDraftSave,
    ConfiguredAgentOwnerUpdate,
    ConfiguredAgentShareAdd,
    ConfiguredAgentSummary,
    ConfiguredAgentUpdate,
    ConfiguredRunRequest,
)

BASE = str(uuid4())
VALID: dict[str, Any] = {"kind": "rag", "name": "Juridique", "knowledge_base_ids": [BASE]}
MODEL = "anthropic:claude-opus-5-5"
DRAFT: dict[str, Any] = {
    "version": 1,
    "revision": None,
    "name": "Juridique",
    "description": "",
    "instructions": "",
    "default_model_id": None,
    "knowledge_base_ids": [BASE],
    "suggested_questions": [],
}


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
        "suggested_questions": [],
    }
    assert get_args(schemas.ConfiguredAgentKind) == tables.CONFIGURED_AGENT_KIND_VALUES


# AC-2, on the creation and on the draft alike: (field, value, error type).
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
    # Spec 015, AC-12.
    "five_questions": ("suggested_questions", ["a", "b", "c", "d", "e"], "too_long"),
    "blank_question": ("suggested_questions", ["  "], "string_too_short"),
    "question_too_long": ("suggested_questions", ["x" * 151], "string_too_long"),
    "question_on_two_lines": ("suggested_questions", ["Quel\npréavis ?"], "value_error"),
    "question_with_a_control": ("suggested_questions", ["Quel\x07 ?"], "value_error"),
    "same_question_twice": ("suggested_questions", ["Quoi ?", " Quoi ? "], "value_error"),
}


@pytest.mark.parametrize("schema", [ConfiguredAgentCreate, ConfiguredAgentDraftSave])
@pytest.mark.parametrize("case", sorted(INVALID_VALUES))
def test_invalid_configuration_is_refused(schema: type[BaseModel], case: str) -> None:
    field, value, error = INVALID_VALUES[case]
    body = VALID if schema is ConfiguredAgentCreate else DRAFT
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
        "suggested_questions": [f"{n}" + "é" * 149 for n in range(4)],
    }
    for schema, body in ((ConfiguredAgentCreate, VALID), (ConfiguredAgentDraftSave, DRAFT)):
        parsed = schema.model_validate(body | longest).model_dump(mode="json")
        assert {field: parsed[field] for field in longest} == longest


def test_update_only_shares() -> None:
    """Spec 015: what a version holds goes through the draft, never through the update."""
    assert ConfiguredAgentUpdate.model_validate({"shared_with_organization": True})
    assert refusal(ConfiguredAgentUpdate, {}) == [("shared_with_organization", "missing")]
    for field in ("kind", "name", "knowledge_base_ids", "suggested_questions"):
        body = {"shared_with_organization": True, field: "rag"}
        assert refusal(ConfiguredAgentUpdate, body) == [(field, "extra_forbidden")]


def test_a_draft_is_saved_whole_from_a_known_state() -> None:
    """Spec 015, FR-6: nothing is left out, neither the content nor the state it was made from."""
    for field in DRAFT:
        body = {name: value for name, value in DRAFT.items() if name != field}
        assert refusal(ConfiguredAgentDraftSave, body) == [(field, "missing")]
    assert refusal(ConfiguredAgentDraftSave, DRAFT | {"kind": "rag"}) == [
        ("kind", "extra_forbidden")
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
        "forge": False,  # spec 040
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
        "suggested_questions",
        "has_draft",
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
        "suggested_questions",
        "version",
        "draft",
        "shared_with_organization",
        "shares",
    }
