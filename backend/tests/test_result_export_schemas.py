"""API contract of the sending of a result to Google (spec 022, plan « Contrat API »):
`app/schemas/result_exports.py`, mirrored by `frontend/src/lib/api.ts`."""

from typing import Any, get_args
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.db import tables
from app.schemas import result_exports
from app.schemas.drive import DriveExportConnection
from app.schemas.organizations import ActiveOrganization
from app.schemas.result_exports import (
    ResultExportCheck,
    ResultExportDone,
    ResultExportRequest,
    ResultExportSetting,
)
from app.schemas.workflows import WorkflowFinal

FINAL: dict[str, Any] = {
    "text": "| Contrat | Préavis |\n|---|---|\n| Dupont | 3 mois |",
    "outcome": "answered",
    "citations": [],
    "readings": [],
    "limits": [],
    "incomplete": False,
    "truncated": False,
    "failed_step": None,
    "cost_usd": 0.4,
    "seal": "c2VhbA",
}
REQUEST: dict[str, Any] = {
    "kind": "document",
    "title": "Comparer des contrats — 26 décembre 2026",
    "with_sources": True,
    "confirmation_id": str(uuid4()),
    "result": FINAL,
}


def test_request_title_kind_and_nothing_else() -> None:
    """FR-3: a title of 1 to 200 characters, never blank; a closed kind; nothing the server did
    not ask for (the titles of the sources come from the database, never from the browser)."""
    sent = ResultExportRequest.model_validate(REQUEST)
    assert sent.result.seal == "c2VhbA"
    for kind in ("document", "spreadsheet"):
        assert ResultExportRequest.model_validate({**REQUEST, "kind": kind}).kind == kind
    assert ResultExportRequest.model_validate({**REQUEST, "title": "x" * 200}).title == "x" * 200
    assert ResultExportRequest.model_validate({**REQUEST, "title": " Bilan "}).title == "Bilan"

    refused: list[tuple[dict[str, Any], str]] = [
        ({**REQUEST, "title": ""}, "too_short"),
        ({**REQUEST, "title": " \n\t "}, "too_short"),
        ({**REQUEST, "title": "x" * 201}, "too_long"),
        ({**REQUEST, "title": "Bilan\nsecret"}, "control"),
        ({**REQUEST, "kind": "pdf"}, "literal_error"),
        ({**REQUEST, "sources": [{"title": "Contrat Dupont"}]}, "extra_forbidden"),
        ({**REQUEST, "confirmation_id": "1"}, "uuid"),
        ({k: v for k, v in REQUEST.items() if k != "result"}, "missing"),
    ]
    for body, error in refused:
        with pytest.raises(ValidationError, match=error):
            ResultExportRequest.model_validate(body)


def test_answers_and_setting() -> None:
    """The answers: the link and the kind once created (AC-1); why sending is not possible before
    the confirmation opens; the setting of the organization (FR-14); my authorization to send, a
    status and an address only (FR-19)."""
    done = ResultExportDone(url="https://docs.google.com/document/d/abc/edit", kind="document")
    assert done.kind == "document"
    with pytest.raises(ValidationError):
        ResultExportDone.model_validate({"url": "javascript:alert(1)", "kind": "document"})
    ResultExportCheck(allowed=False, reason="result_confidential", authorized=True)
    ResultExportCheck(allowed=True, reason=None, authorized=False)
    with pytest.raises(ValidationError):
        ResultExportCheck.model_validate({"allowed": False, "reason": "other", "authorized": True})
    assert ResultExportSetting.model_validate({"enabled": False}).enabled is False
    with pytest.raises(ValidationError, match="extra_forbidden"):
        ResultExportSetting.model_validate({"enabled": True, "organization_id": str(uuid4())})
    DriveExportConnection(status="none", google_email=None)
    for status in ("active", "reconnect_required"):
        DriveExportConnection(status=status, google_email="carole@example.com")
    for refused in (
        {"status": "connected", "google_email": "carole@example.com"},
        {"status": "active", "google_email": None},
        {"status": "none", "google_email": "carole@example.com"},
    ):
        with pytest.raises(ValidationError):
            DriveExportConnection.model_validate(refused)
    assert "result_export_enabled" in ActiveOrganization.model_fields


def test_seal_and_closed_lists() -> None:
    """The result carries its seal, or none when sending is unavailable (plan P1); the kinds and
    outcomes are those of the database; every refusal has its code."""
    assert WorkflowFinal.model_validate({**FINAL, "seal": None}).seal is None
    assert (
        WorkflowFinal.model_validate({k: v for k, v in FINAL.items() if k != "seal"}).seal is None
    )
    assert get_args(result_exports.ResultExportKind) == tables.RESULT_EXPORT_KIND_VALUES
    assert get_args(result_exports.ResultExportOutcome) == tables.RESULT_EXPORT_OUTCOME_VALUES
    assert set(get_args(result_exports.ResultExportErrorCode)) == {
        "workflow_run_not_found",
        "conversation_not_found",  # spec 044: the result of a Mission
        "result_not_recognized",
        "result_export_disabled",
        "result_has_no_table",
        "result_confidential",
        "result_access_lost",
        "export_not_authorized",
        "export_reconnect_required",
        "result_export_in_progress",
        "result_too_large",
        "export_refused",
        "export_unreachable",
        "export_uncertain",
    }
