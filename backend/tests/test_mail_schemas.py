"""Contracts of mail workflows (spec 023, plan P1, P2, P9 and P10)."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.mail import EmailSourceView, MailAccessSetting, MailConnection
from app.schemas.workflows import LaunchPreview, WorkflowFinal, WorkflowRun
from tests.test_workflow_schemas import MODEL, waiting_run

DATE = datetime(2026, 12, 26, 12, tzinfo=UTC)
EMAIL = {"email_id": str(uuid4()), "sender": "a@example.test", "subject": "Hello", "date": DATE}


def test_connection_and_setting_are_closed() -> None:
    connection = {
        "status": "active",
        "google_email": "a@example.test",
        "can_connect": True,
        "available": True,
    }
    assert MailConnection.model_validate(connection).status == "active"
    MailConnection.model_validate({**connection, "status": "none", "google_email": None})
    for wrong in ({"status": "connected"}, {"status": "none"}, {"token": "secret"}):
        with pytest.raises(ValidationError):
            MailConnection.model_validate(connection | wrong)
    for mode in ("off", "standard", "confidential"):
        assert MailAccessSetting.model_validate({"mode": mode}).mode == mode
    for wrong in ({"mode": "on"}, {"mode": "off", "extra": True}):
        with pytest.raises(ValidationError):
            MailAccessSetting.model_validate(wrong)


def test_mail_launch_approval_and_sources() -> None:
    launch = {
        "workflow_id": str(uuid4()),
        "name": "Mail",
        "steps": [],
        "questions": [],
        "knowledge_bases": [],
        "total_knowledge_bases": 0,
        "max_documents": 12,
        "model": MODEL,
        "max_cost_usd": 1,
        "reads_without_approval": False,
        "drive_notice": None,
        "fingerprint": "a" * 64,
        "mail": {
            "days": 7,
            "words": "",
            "question_indexes": [],
            "max_emails": 12,
            "level": "standard",
            "authorization": "active",
        },
    }
    assert LaunchPreview.model_validate(launch).mail is not None
    for wrong in ({"mail": None}, {"reads_without_approval": True}, {"total_knowledge_bases": 1}):
        with pytest.raises(ValidationError):
            LaunchPreview.model_validate(launch | wrong)
    approval = {"kind": "emails", "documents": [], "emails": [EMAIL]}
    assert WorkflowRun.model_validate(waiting_run(**approval)).approval is not None
    with pytest.raises(ValidationError):
        WorkflowRun.model_validate(waiting_run(**(approval | {"text": "not the list"})))
    with pytest.raises(ValidationError):
        WorkflowRun.model_validate(waiting_run(**(approval | {"kind": "text"})))
    final = {
        "text": "Answer [1]",
        "outcome": "answered",
        "citations": [],
        "readings": [],
        "limits": [],
        "incomplete": False,
        "truncated": False,
        "failed_step": None,
        "cost_usd": 0.1,
        "source": "mail",
        "email_sources": [{**EMAIL, "n": 1}],
    }
    assert WorkflowFinal.model_validate(final).source == "mail"
    cited = {
        "n": 1,
        "chunk_id": str(uuid4()),
        "document_id": str(uuid4()),
        "document_name": "x",
        "knowledge_base_id": str(uuid4()),
        "address": {"location_kind": "none"},
        "drive_path": None,
    }
    for wrong in ({"source": "bases"}, {"citations": [cited]}):
        with pytest.raises(ValidationError):
            WorkflowFinal.model_validate(final | wrong)
    source = {key: value for key, value in EMAIL.items() if key != "email_id"} | {"text": "Passage"}
    assert EmailSourceView.model_validate({"status": "available", "source": source}).source
    assert EmailSourceView.model_validate({"status": "unavailable", "source": None}).source is None
    for wrong in (
        {"status": "unavailable", "source": source},
        {"status": "available", "source": None},
        {"status": "available", "source": {**source, "ref": "secret"}},
    ):
        with pytest.raises(ValidationError):
            EmailSourceView.model_validate(wrong)
