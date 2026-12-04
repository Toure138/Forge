"""API errors rendered as `ErrorBody {code, message}` (plan, « Contrat API »).

Raise `ApiError(status, code, message)` from a route, a dependency or a service; `create_app`
registers the handler with `add_error_handlers`. FastAPI's 422 validation errors keep their own
format. Spec 004: `existing_document=` adds that field next to `code` and `message`
(`duplicate_content`); an error without it has exactly `{code, message}`.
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
    ) -> None:
        super().__init__(f"{status_code} {code}: {message}")
        self.status_code = status_code
        self.code = code
        self.message = message
        self.existing_document = existing_document


async def api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)  # registered for ApiError only
    body = ErrorBody(code=exc.code, message=exc.message, existing_document=exc.existing_document)
    content = body.model_dump(mode="json", exclude_none=True)
    return JSONResponse(status_code=exc.status_code, content=content)


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, api_error_handler)
