"""API contract of the Analyst (spec 012, plan « Contrat API »): `app/schemas/analyses.py`.

The schemas are the contract (`frontend/src/lib/api.ts` mirrors them). Their literals and bounds
mirror the CHECK constraints of migration 0011 (`app/db/tables.py`).
"""

from datetime import UTC, datetime
from typing import Any, get_args
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import CheckConstraint

from app.db import tables
from app.schemas import analyses
from app.schemas.agents import RagOutcome
from app.schemas.analyses import AnalysisPlan, AnalysisProgress, ApproveRequest


def _ids(count: int) -> list[str]:
    return [str(uuid4()) for _ in range(count)]


def test_approve_request_bounds() -> None:
    """FR-5: 1 to 20 distinct documents of the plan, and nothing else."""
    for count in (1, 20):
        assert len(ApproveRequest.model_validate({"document_ids": _ids(count)}).document_ids) == (
            count
        )
    twice = _ids(1) * 2
    refused: list[tuple[dict[str, Any], str]] = [
        ({"document_ids": []}, "too_short"),
        ({"document_ids": _ids(21)}, "too_long"),
        ({"document_ids": twice}, "duplicate"),
        # Also a duplicate once read as a UUID.
        ({"document_ids": [twice[0], twice[0].upper()]}, "duplicate"),
        ({"document_ids": ["RH.pdf"]}, "uuid_parsing"),
        ({}, "missing"),
        ({"document_ids": _ids(1), "max_cost_usd": 50}, "extra_forbidden"),
    ]
    for body, error in refused:
        with pytest.raises(ValidationError, match=error):
            ApproveRequest.model_validate(body)


def test_literals_mirror_the_database() -> None:
    assert get_args(analyses.AnalysisStatus) == tables.ANALYSIS_STATUS_VALUES
    assert get_args(analyses.AnalysisLimit) == tables.ANALYSIS_LIMIT_VALUES
    assert get_args(analyses.AnalysisReading) == tables.ANALYSIS_READING_VALUES
    # A finished analysis tells how each document it had to read was read, never why (FR-9).
    assert set(get_args(analyses.DocumentReading)) == (
        set(tables.ANALYSIS_READING_VALUES) - {"planned", "removed"}
    )
    assert get_args(RagOutcome) == tables.RAG_OUTCOME_VALUES
    checks = {
        str(c.name): str(c.sqltext)
        for c in tables.analyses.constraints
        if isinstance(c, CheckConstraint)
    }
    for name, bound in (
        ("ck_analyses_request_length", analyses.MAX_REQUEST_CHARACTERS),
        ("ck_analyses_understanding_length", analyses.MAX_UNDERSTANDING_CHARACTERS),
    ):
        assert str(bound) in checks[name], name


def _plan(**overrides: Any) -> dict[str, Any]:
    return {
        "analysis_id": str(uuid4()),
        "understanding": "Comparer le préavis de chaque contrat.",
        "documents": [
            {
                "document_id": str(uuid4()),
                "name": "Contrat Nord.pdf",
                "pages": 400,
                "planned_pages": 210,
                "partial": True,
            }
        ],
        "model": {
            "id": "google_genai:gemini-test",
            "display_name": "Gemini",
            "provider": "google_genai",
        },
        "max_cost_usd": 0.71,
        "limits": ["volume"],
        "may_stop_early": False,
        "listing_incomplete": False,
        "expires_at": datetime(2026, 12, 23, 13, tzinfo=UTC).isoformat(),
    } | overrides


def test_events_refuse_what_the_screen_could_not_show() -> None:
    """AC-1: a plan has at least one document, never more pages planned than pages, and a maximum
    within the platform's; a `read` step, and it alone, counts its documents (FR-14)."""
    AnalysisPlan.model_validate(_plan())
    document = _plan()["documents"][0]
    for overrides in (
        {"documents": []},
        {"documents": [document | {"planned_pages": 401}]},
        {"max_cost_usd": 5.01},
        {"limits": ["attempts"]},  # never named (FR-12)
    ):
        with pytest.raises(ValidationError):
            AnalysisPlan.model_validate(_plan(**overrides))

    read = AnalysisProgress(step="read", documents_read=3, documents_total=12)
    assert read.model_dump(exclude_none=True) == {
        "step": "read",
        "documents_read": 3,
        "documents_total": 12,
    }
    assert AnalysisProgress(step="write").model_dump(exclude_none=True) == {"step": "write"}
    for wrong in (
        {"step": "read"},
        {"step": "read", "documents_read": 2, "documents_total": 1},
        {"step": "write", "documents_read": 1, "documents_total": 1},
    ):
        with pytest.raises(ValidationError):
            AnalysisProgress.model_validate(wrong)
