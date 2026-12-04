from uuid import UUID

from pydantic import BaseModel


class ExistingDocument(BaseModel):
    """The document a refused upload duplicates (spec 004, `duplicate_content`, AC-28). Its name
    is untrusted data (FR-19): shown as plain text only."""

    id: UUID
    name: str


class ErrorBody(BaseModel):
    """Error response of every API error (except FastAPI's 422 validation format).

    `code` is stable and machine-readable (the frontend translates it, FR-47); `message` is a
    short generic English text that never carries internal details. `existing_document` is only
    present (never null) on `duplicate_content` (spec 004): the interface needs the name of the
    document already in the base.
    """

    code: str
    message: str
    existing_document: ExistingDocument | None = None
