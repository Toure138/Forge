"""Single error format `{code, message}` (plan, « Contrat API »), on a minimal FastAPI app."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import ApiError, add_error_handlers
from app.schemas.errors import ErrorBody, ExistingDocument

EXISTING_ID = "1a2b3c4d-0000-4000-8000-000000000000"


class Payload(BaseModel):
    name: str


def minimal_app() -> FastAPI:
    app = FastAPI()
    add_error_handlers(app)

    @app.get("/denied")
    async def denied() -> dict[str, str]:
        raise ApiError(403, "permission_denied", "Permission denied.")

    @app.post("/duplicate")
    async def duplicate() -> None:
        existing = ExistingDocument(id=EXISTING_ID, name="Contrat-A.pdf")  # type: ignore[arg-type]
        raise ApiError(409, "duplicate_content", "Duplicate content.", existing_document=existing)

    @app.post("/echo")
    async def echo(payload: Payload) -> Payload:
        return payload

    return app


def test_api_error_renders_code_and_generic_message() -> None:
    res = TestClient(minimal_app()).get("/denied")
    assert res.status_code == 403
    assert res.headers["content-type"] == "application/json"
    assert res.json() == {"code": "permission_denied", "message": "Permission denied."}
    assert ErrorBody.model_validate(res.json()) == ErrorBody(
        code="permission_denied", message="Permission denied."
    )


def test_api_error_extra_field_serialized() -> None:
    """Spec 004, AC-28: `existing_document` next to `code` and `message`; absent (not null) from
    every other error body."""
    client = TestClient(minimal_app())
    res = client.post("/duplicate")
    assert res.status_code == 409
    assert res.json() == {
        "code": "duplicate_content",
        "message": "Duplicate content.",
        "existing_document": {"id": EXISTING_ID, "name": "Contrat-A.pdf"},
    }
    body = ErrorBody.model_validate(res.json())
    assert body.existing_document is not None
    assert body.existing_document.name == "Contrat-A.pdf"
    assert set(client.get("/denied").json()) == {"code", "message"}


def test_api_error_exposes_its_fields() -> None:
    err = ApiError(404, "organization_not_found", "Organization not found.")
    assert (err.status_code, err.code, err.message) == (
        404,
        "organization_not_found",
        "Organization not found.",
    )
    assert "organization_not_found" in str(err)


def test_validation_errors_keep_fastapi_format() -> None:
    res = TestClient(minimal_app()).post("/echo", json={"nom": "x"})
    assert res.status_code == 422
    body = res.json()
    assert set(body) == {"detail"}
    assert body["detail"][0]["loc"] == ["body", "name"]
    assert body["detail"][0]["type"] == "missing"
