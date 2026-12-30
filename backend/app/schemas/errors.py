from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.methods import MethodRefusal
from app.schemas.spending import SpendingRefusal
from app.schemas.workflows import WorkflowRefusal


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
    document already in the base. For an attachment (spec 017, FR-8), also on `duplicate_name`:
    the file already attached to the conversation.

    Spec 006 (plan « Codes d'erreur nouveaux »), present only when set (never null): `reason`, a
    value of a closed list that refines the code (the reason of a suspended Drive mount,
    `drive_mount_suspended`), and `retry_after_seconds`, the whole seconds left before the action
    is allowed again (`drive_sync_too_soon`).

    Spec 013 (FR-11), on `spending_limit_reached` only: `spending`, which limit is reached, when it
    renews and whether a free model would do.

    Spec 018 (FR-5), on `invalid_workflow` only: `workflow`, the rule broken and the step to change.

    Spec 030 (FR-4), on `organization_suspended` only: `deletion_due_at`, when it is erased.

    Spec 039 (FR-5), on `invalid_method` only: `method`, what is wrong with it.

    Spec 036 (FR-6), on `presentation_too_long` only: `slides`, how many there would be.
    """

    code: str
    message: str
    existing_document: ExistingDocument | None = None
    reason: str | None = None
    retry_after_seconds: Annotated[int, Field(ge=0, strict=True)] | None = None
    spending: SpendingRefusal | None = None
    workflow: WorkflowRefusal | None = None
    method: MethodRefusal | None = None
    used_bytes: Annotated[int, Field(ge=0, strict=True)] | None = None
    limit_bytes: Annotated[int, Field(gt=0, strict=True)] | None = None
    deletion_due_at: datetime | None = None
    slides: Annotated[int, Field(gt=0, strict=True)] | None = None
