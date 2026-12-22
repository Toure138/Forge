"""API errors rendered as `ErrorBody {code, message}` (plan, « Contrat API »).

Raise `ApiError(status, code, message)` from a route, a dependency or a service; `create_app`
registers the handler with `add_error_handlers`. FastAPI's 422 validation errors keep their own
format. Spec 004: `existing_document=` adds that field next to `code` and `message`
(`duplicate_content`); an error without it has exactly `{code, message}`. Spec 006: `reason=` (a
value of a closed list, e.g. the reason of a suspended Drive mount) and `retry_after_seconds=` (a
whole number of seconds, never negative) are added the same way, only when set.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.schemas.errors import ErrorBody, ExistingDocument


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


async def api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)  # registered for ApiError only
    body = ErrorBody(
        code=exc.code,
        message=exc.message,
        existing_document=exc.existing_document,
        reason=exc.reason,
        retry_after_seconds=exc.retry_after_seconds,
    )
    content = body.model_dump(mode="json", exclude_none=True)
    return JSONResponse(status_code=exc.status_code, content=content)


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, api_error_handler)
