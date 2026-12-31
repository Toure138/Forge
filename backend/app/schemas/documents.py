"""Documents of a knowledge base: API contract (spec 004, plan « Schémas Pydantic »).

GET  /api/knowledge-bases/{kb_id}/documents -> `DocumentPage` (`kb:read`)
POST /api/knowledge-bases/{kb_id}/documents -> 201 `Document` (`kb:write`)

The closed lists mirror the CHECK constraints of `documents` (`app/db/tables.py`:
`MEDIA_TYPE_VALUES`, `DOCUMENT_STATUS_VALUES`, `DOCUMENT_ERROR_REASON_VALUES`);
`tests/test_document_schemas.py` keeps them identical. The name of a document is untrusted data
(FR-19): shown as plain text, never a path nor markup.
"""

from datetime import datetime
from typing import Literal, Self, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

# FR-15: the accepted formats (several extensions per type: `.jpg`/`.jpeg`, `.tif`/`.tiff`,
# `.md`/`.markdown`, `.html`/`.htm`).
MediaType = Literal[
    "pdf", "docx", "pptx", "xlsx", "png", "jpeg", "tiff", "txt", "md", "csv", "html"
]
DocumentStatus = Literal["pending", "processing", "indexed", "error"]
# FR-28: the reason of an `error` status, from a closed list; never a technical detail.
DocumentErrorReason = Literal[
    "password_protected",
    "unreadable",
    "no_text",
    "too_long",
    "dangerous_content",
    "timeout",
    "internal_error",
]


class Document(BaseModel):
    id: UUID
    name: str  # untrusted (FR-19): plain text only
    media_type: MediaType
    size_bytes: int = Field(ge=0)
    status: DocumentStatus
    error_reason: DocumentErrorReason | None  # exactly when `status == "error"`
    page_count: int | None = Field(ge=0)
    created_at: datetime
    indexed_at: datetime | None
    # Spec 006 (FR-61): this list holds the uploaded documents only; those of Drive are listed by
    # mounted folder (`DriveFilePage`).
    source: Literal["upload"]

    @model_validator(mode="after")
    def _reason_only_in_error(self) -> Self:
        if (self.status == "error") != (self.error_reason is not None):
            raise ValueError("error_reason is given for the status 'error', and only for it")
        return self


class KeepAttachment(BaseModel):
    """The file of a conversation that its owner puts in a base for good (spec 047, FR-10)."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID
    attachment_id: UUID


class DocumentPage(BaseModel):
    """Newest first. `next_before` is an opaque cursor (null on the last page); `counts` gives
    the number of uploaded documents of the base in every status (not only on this page)."""

    items: list[Document]
    next_before: str | None
    counts: dict[DocumentStatus, int]

    @model_validator(mode="after")
    def _every_status_counted(self) -> Self:
        if set(self.counts) != set(get_args(DocumentStatus)):
            raise ValueError("counts has one entry per document status")
        return self
