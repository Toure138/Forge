"""The closed API contract for conversation attachments (spec 017, T004)."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.agents import AttachmentsNotReady
from app.schemas.attachments import Attachment, AttachmentAdded, AttachmentList
from app.schemas.errors import ErrorBody
from app.schemas.search import CitedSource


def attachment(**changes: object) -> Attachment:
    values = {
        "id": uuid4(),
        "name": "Proposal.pdf",
        "media_type": "pdf",
        "size_bytes": 42,
        "level": "standard",
        "status": "pending",
        "error_reason": None,
        "page_count": None,
        "created_at": datetime.now(UTC),
    }
    return Attachment.model_validate(values | changes)


def test_attachment_and_added_contract() -> None:
    item = attachment()
    page = AttachmentList(attachments=[item], volume={"used_bytes": 42, "limit_bytes": 100})
    added = AttachmentAdded(
        conversation={
            "id": uuid4(),
            "model": {
                "id": "anthropic:claude-test",
                "display_name": "Test",
                "provider": "anthropic",
            },
        },
        attachment=item,
    )
    assert page.attachments == [added.attachment]
    assert page.volume.used_bytes == 42
    assert added.conversation.id


def test_attachment_level_status_and_volume_are_closed() -> None:
    for level in ("private", "", None):
        with pytest.raises(ValidationError):
            attachment(level=level)
    with pytest.raises(ValidationError):
        attachment(status="ready")
    with pytest.raises(ValidationError):
        attachment(status="error", error_reason=None)
    with pytest.raises(ValidationError):
        attachment(status="pending", error_reason="timeout")
    with pytest.raises(ValidationError):
        AttachmentList(attachments=[], volume={"used_bytes": -1, "limit_bytes": 100})


def test_citation_attachment_has_no_knowledge_base() -> None:
    values = {
        "n": 1,
        "chunk_id": uuid4(),
        "document_id": uuid4(),
        "document_name": "Proposal.pdf",
        "address": {"location_kind": "page", "page_start": 1, "page_end": 1, "heading_path": []},
        "drive_path": None,
    }
    base = uuid4()
    assert not CitedSource.model_validate(values | {"knowledge_base_id": base}).attachment
    cited = CitedSource.model_validate(
        values
        | {
            "knowledge_base_id": None,
            "knowledge_base_name": None,
            "attachment": True,
        }
    )
    assert cited.attachment and cited.knowledge_base_id is None
    for changes in (
        {"knowledge_base_id": base, "attachment": True},
        {"knowledge_base_id": None, "attachment": False},
        {"knowledge_base_id": None, "knowledge_base_name": "Secret", "attachment": True},
    ):
        with pytest.raises(ValidationError):
            CitedSource.model_validate(values | changes)


def test_attachment_notice_and_quota_error() -> None:
    assert AttachmentsNotReady(count=2).model_dump() == {
        "code": "attachments_not_ready",
        "count": 2,
    }
    with pytest.raises(ValidationError):
        AttachmentsNotReady(count=0)
    error = ErrorBody(
        code="attachment_quota_full", message="Quota reached.", used_bytes=20, limit_bytes=20
    )
    assert error.model_dump(exclude_none=True)["used_bytes"] == 20
    assert error.model_dump(exclude_none=True)["limit_bytes"] == 20
