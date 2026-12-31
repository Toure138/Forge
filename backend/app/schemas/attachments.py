"""Private conversation attachments (spec 017)."""

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.schemas.documents import DocumentErrorReason, DocumentStatus, MediaType
from app.schemas.models import ModelRef
from app.schemas.origins import Origin
from app.schemas.previews import AttachmentPreview

AttachmentLevel = Literal["standard", "confidential"]
# Spec 047. `immediate`: read during its upload, without any index, and forgotten at `expires_at`.
AttachmentReading = Literal["immediate", "indexed"]


class Attachment(BaseModel):
    id: UUID
    name: str
    media_type: MediaType
    size_bytes: int = Field(ge=0)
    level: AttachmentLevel
    status: DocumentStatus
    error_reason: DocumentErrorReason | None
    page_count: int | None = Field(ge=0)
    created_at: datetime
    reading: AttachmentReading = "indexed"
    expires_at: datetime | None = None  # exactly for an immediate one
    preview: AttachmentPreview | None = None  # a ready image (spec 028, FR-15)
    origin: Origin | None = None  # specs 051 to 053

    @model_validator(mode="after")
    def _reason_only_in_error(self) -> Self:
        if (self.status == "error") != (self.error_reason is not None):
            raise ValueError("error_reason is given for the status 'error', and only for it")
        if (self.reading == "immediate") != (self.expires_at is not None):
            raise ValueError("expires_at is given for an immediate reading, and only for it")
        return self


class AttachmentVolume(BaseModel):
    used_bytes: int = Field(ge=0)
    limit_bytes: int = Field(gt=0)


class AttachmentList(BaseModel):
    attachments: list[Attachment]
    volume: AttachmentVolume


class AttachmentConversation(BaseModel):
    id: UUID
    model: ModelRef


class AttachmentAdded(BaseModel):
    conversation: AttachmentConversation
    attachment: Attachment


class AttachmentRefreshed(BaseModel):
    """Its source read again (spec 053): the same file when nothing changed, or the one that took
    its place."""

    changed: bool
    attachment: Attachment
