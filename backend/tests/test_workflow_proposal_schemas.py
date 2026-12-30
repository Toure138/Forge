"""API contract of the workflow proposals (spec 021, plan « Contrat API »):
`app/schemas/workflow_proposals.py`, mirrored by `frontend/src/lib/api.ts`."""

from typing import Any
from uuid import uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas.workflow_proposals import ProposalFinal, ProposalOptions, ProposalRequest
from tests.test_workflow_schemas import CONTRACTS, MODEL, approve, read, search, write

FINAL: TypeAdapter[Any] = TypeAdapter(ProposalFinal)
REQUEST = {"need": "Comparer nos contrats.", "model_id": MODEL["id"], "max_cost_usd": 0.34}
PROPOSAL: dict[str, Any] = {
    "outcome": "proposal",
    "name": "Comparer des contrats",
    "description": "",
    "steps": CONTRACTS,
    # Forge added « Faire valider »: its sentence is not the model's.
    "why": ["Pour cibler.", "Pour les trouver.", None, "Pour relever.", "Pour comparer."],
    "suited_base": "des contrats",
    "to_check": ["Douze documents au plus."],
    "not_done": [],
}
PRECISIONS: dict[str, Any] = {"outcome": "precisions", "precisions": ["Quels documents ?"]}
IMPOSSIBLE: dict[str, Any] = {"outcome": "impossible", "reason": "Forge ne réserve pas de train."}


def test_no_personal_source_in_proposal() -> None:
    for personal in (search(mode="mail", recent_days=7), search(mode="calendar", period="next_7")):
        steps = [personal, approve(), read(), write()]
        with pytest.raises(ValidationError, match="personal source"):
            FINAL.validate_python({**PROPOSAL, "steps": steps, "why": ["x", None, "x", "x"]})


def test_request_and_outcomes() -> None:
    """AC-1, AC-5 (FR-2, FR-10): a need of 1 to 4,000 characters, one outcome out of three, and
    nothing else on either side."""
    assert ProposalRequest.model_validate({**REQUEST, "need": f" {'x' * 4_000}\n"}).need[0] == "x"
    offer = {"model": MODEL, "max_cost_usd": 0.34}
    ProposalOptions.model_validate({"models": [offer], "default_model_id": MODEL["id"]})
    ProposalOptions.model_validate({"models": [], "default_model_id": None})
    for told in (PROPOSAL, PRECISIONS, IMPOSSIBLE):
        assert FINAL.validate_python(told).outcome == told["outcome"]
    FINAL.validate_python({**PRECISIONS, "precisions": ["p" * 300] * 3})

    refused: list[tuple[Any, dict[str, Any], str]] = [
        (ProposalRequest, {**REQUEST, "need": " \n"}, "too_short"),
        (ProposalRequest, {**REQUEST, "need": "x" * 4_001}, "too_long"),
        (ProposalRequest, {**REQUEST, "need": "a\x00b"}, "NUL"),
        (ProposalRequest, {**REQUEST, "model_id": "gemini"}, "string_pattern_mismatch"),
        (ProposalRequest, {**REQUEST, "max_cost_usd": -1}, "greater_than_equal"),
        (ProposalRequest, {**REQUEST, "max_cost_usd": float("nan")}, "finite_number"),
        (ProposalRequest, {"need": "x", "model_id": MODEL["id"]}, "missing"),
        (ProposalRequest, {**REQUEST, "knowledge_base_ids": [str(uuid4())]}, "extra_forbidden"),
        # The default is one of the models offered, or none: no other takes its place (FR-4).
        (ProposalOptions, {"models": [], "default_model_id": MODEL["id"]}, "default"),
        (FINAL, {"outcome": "other"}, "union_tag_invalid"),
        # Outcomes are never mixed, and a proposal is a whole workflow without base nor model.
        (FINAL, {**PRECISIONS, "reason": "x"}, "extra_forbidden"),
        (FINAL, {**PRECISIONS, "precisions": []}, "too_short"),
        (FINAL, {**PRECISIONS, "precisions": ["x"] * 4}, "too_long"),
        (FINAL, {**IMPOSSIBLE, "reason": " "}, "too_short"),
        (FINAL, {**PROPOSAL, "default_model_id": MODEL["id"]}, "extra_forbidden"),
        (FINAL, {**PROPOSAL, "knowledge_base_ids": [str(uuid4())]}, "extra_forbidden"),
        (FINAL, {**PROPOSAL, "steps": [read(), write()], "why": ["x", "x"]}, "search_once"),
        # The explanations: short, few, and one for each step the model wrote (FR-6).
        (FINAL, {**PROPOSAL, "suited_base": ""}, "too_short"),
        (FINAL, {**PROPOSAL, "to_check": ["x" * 301]}, "too_long"),
        (FINAL, {**PROPOSAL, "not_done": ["x"] * 6}, "too_long"),
        (FINAL, {**PROPOSAL, "why": PROPOSAL["why"][:-1]}, "one reason per step"),
        (FINAL, {**PROPOSAL, "why": [None, *PROPOSAL["why"][1:]]}, "added by Forge"),
    ]
    for schema, sent, error in refused:
        check = schema.validate_python if schema is FINAL else schema.model_validate
        with pytest.raises(ValidationError, match=error):
            check(sent)

    # Forge adds « Faire valider » just before « Lire », nowhere else (FR-16).
    steps = [search(), write(), approve(), write()]
    with pytest.raises(ValidationError, match="added by Forge"):
        FINAL.validate_python({**PROPOSAL, "steps": steps, "why": ["x", "x", None, "x"]})
