"""API errors rendered as `ErrorBody {code, message}` (plan, « Contrat API »).

Raise `ApiError(status, code, message)` from a route, a dependency or a service; `create_app`
registers the handler with `add_error_handlers`. FastAPI's 422 validation errors keep their own
format, `{detail: [{loc, msg, type}]}`, without the value received. Spec 004: `existing_document=`
adds that field next to `code` and `message` (`duplicate_content`); an error without it has exactly
`{code, message}`. Spec 006: `reason=` (a value of a closed list, e.g. the reason of a suspended
Drive mount) and `retry_after_seconds=` (a whole number of seconds, never negative) are added the
same way, only when set. Spec 013: so is `spending=` (`spending_limit_reached`). Spec 018: so is
`workflow=` (`invalid_workflow`), and spec 039 `method=` (`invalid_method`). Spec 030: so is
`deletion_due_at=` (`organization_suspended`).
"""

import json
from datetime import datetime

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.schemas.errors import ErrorBody, ExistingDocument
from app.schemas.methods import MethodRefusal
from app.schemas.spending import SpendingRefusal
from app.schemas.workflows import WorkflowRefusal


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        existing_document: ExistingDocument | None = None,
        reason: str | None = None,
        retry_after_seconds: int | None = None,
        spending: SpendingRefusal | None = None,
        workflow: WorkflowRefusal | None = None,
        method: MethodRefusal | None = None,
        used_bytes: int | None = None,
        limit_bytes: int | None = None,
        deletion_due_at: datetime | None = None,
        slides: int | None = None,
    ) -> None:
        if retry_after_seconds is not None and (
            type(retry_after_seconds) is not int or retry_after_seconds < 0
        ):
            raise ValueError("retry_after_seconds must be a non-negative whole number of seconds")
        super().__init__(f"{status_code} {code}: {message}")
        self.status_code = status_code
        self.code = code
        self.message = message
        self.existing_document = existing_document
        self.reason = reason
        self.retry_after_seconds = retry_after_seconds
        self.spending = spending
        self.workflow = workflow
        self.method = method
        self.used_bytes = used_bytes
        self.limit_bytes = limit_bytes
        self.deletion_due_at = deletion_due_at
        self.slides = slides


async def api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)  # registered for ApiError only
    body = ErrorBody(
        code=exc.code,
        message=exc.message,
        existing_document=exc.existing_document,
        reason=exc.reason,
        retry_after_seconds=exc.retry_after_seconds,
        spending=exc.spending,
        workflow=exc.workflow,
        method=exc.method,
        used_bytes=exc.used_bytes,
        limit_bytes=exc.limit_bytes,
        deletion_due_at=exc.deletion_due_at,
        slides=exc.slides,
    )
    content = body.model_dump(mode="json", exclude_none=True)
    return JSONResponse(status_code=exc.status_code, content=content)


async def validation_error_handler(request: Request, exc: Exception) -> Response:
    """FastAPI's 422 without `input` nor `ctx`: what was sent is not sent back. Written in ASCII:
    the name of an unknown field (`loc`) may hold a character that UTF-8 cannot carry (half a
    surrogate pair), which made the answer itself fail."""
    assert isinstance(exc, RequestValidationError)  # registered for RequestValidationError only
    detail = [{key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()]
    return Response(json.dumps({"detail": detail}), 422, media_type="application/json")


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(ApiError, api_error_handler)
