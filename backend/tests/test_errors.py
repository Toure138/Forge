"""Single error format `{code, message}` (plan, « Contrat API »), on a minimal FastAPI app."""

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.errors import ApiError, add_error_handlers
from app.schemas.errors import ErrorBody, ExistingDocument
from app.schemas.spending import SpendingRefusal
from app.schemas.workflows import WorkflowRefusal

EXISTING_ID = "1a2b3c4d-0000-4000-8000-000000000000"


class Payload(BaseModel):
    name: str


class StrictPayload(BaseModel):
    """Like the bodies of the application: each text is bounded, no other field is accepted."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)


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

    @app.post("/suspended")
    async def suspended() -> None:
        raise ApiError(
            409,
            "drive_mount_suspended",
            "Drive mount suspended.",
            reason="holder_connection_unusable",
        )

    @app.post("/too-soon")
    async def too_soon() -> None:
        raise ApiError(
            429, "drive_sync_too_soon", "Sync requested too soon.", retry_after_seconds=0
        )

    @app.post("/spent")
    async def spent() -> None:
        refusal = SpendingRefusal(
            limit="organization", renews_on=date(2027, 1, 1), free_model_available=True
        )
        raise ApiError(409, "spending_limit_reached", "Spending limit reached.", spending=refusal)

    @app.post("/invalid-workflow")
    async def invalid_workflow() -> None:
        refusal = WorkflowRefusal(rule="ask_first", step_index=0)
        raise ApiError(422, "invalid_workflow", "Invalid workflow.", workflow=refusal)

    @app.post("/echo")
    async def echo(payload: Payload) -> Payload:
        return payload

    @app.post("/strict")
    async def strict(payload: StrictPayload) -> StrictPayload:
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


@pytest.mark.parametrize(
    "content", [b'{"name": "\\ud800"}', b'{"name": "x", "\\ud800": 1}'], ids=["value", "field"]
)
def test_invalid_unicode_is_a_validation_error(content: bytes) -> None:
    """Half a surrogate pair, in a value or in the name of a field, cannot be written in UTF-8: it
    answered 500. It is refused as any invalid value is, and what was sent is not sent back."""
    client = TestClient(minimal_app(), raise_server_exceptions=False)
    res = client.post("/strict", content=content, headers={"content-type": "application/json"})
    assert res.status_code == 422
    (error,) = res.json()["detail"]
    assert error["type"] == "string_unicode"
    assert set(error) == {"loc", "msg", "type"}


# --- spec 006 (T003, plan « Codes d'erreur nouveaux »): `reason` and `retry_after_seconds` ---


def test_api_error_carries_reason_and_retry_after() -> None:
    """Socle of AC-24 (time left before a manual sync) and AC-65 (reason of a suspension): two
    optional fields next to `code` and `message`, serialized only when set (never null), like
    `existing_document`, which is unchanged."""
    client = TestClient(minimal_app())

    suspended = client.post("/suspended")
    assert suspended.status_code == 409
    assert suspended.json() == {
        "code": "drive_mount_suspended",
        "message": "Drive mount suspended.",
        "reason": "holder_connection_unusable",
    }
    too_soon = client.post("/too-soon")
    assert too_soon.status_code == 429
    assert too_soon.json() == {
        "code": "drive_sync_too_soon",
        "message": "Sync requested too soon.",
        "retry_after_seconds": 0,  # set, even to zero: serialized
    }
    assert ErrorBody.model_validate(too_soon.json()).retry_after_seconds == 0

    assert set(client.get("/denied").json()) == {"code", "message"}
    assert set(client.post("/duplicate").json()) == {"code", "message", "existing_document"}
    err = ApiError(409, "drive_mount_suspended", "Suspended.", reason="holder_not_editor")
    assert (err.reason, err.retry_after_seconds, err.existing_document) == (
        "holder_not_editor",
        None,
        None,
    )


@pytest.mark.parametrize("value", [-1, 1.5, "60", True])
def test_retry_after_is_a_non_negative_integer(value: object) -> None:
    """A delay in whole seconds, never negative: refused when the error is raised (`ApiError`)
    and when a body is read (`ErrorBody`)."""
    with pytest.raises(ValueError):
        ApiError(429, "drive_sync_too_soon", "Too soon.", retry_after_seconds=value)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ErrorBody.model_validate({"code": "c", "message": "m", "retry_after_seconds": value})
    assert ApiError(429, "c", "m", retry_after_seconds=0).retry_after_seconds == 0
    assert ErrorBody(code="c", message="m", retry_after_seconds=840).retry_after_seconds == 840


# --- spec 013 (T005, plan « Refus et non-révélation »): `spending` ---


def test_spending_is_present_only_when_set() -> None:
    """AC-7 (FR-11): which limit, when it renews, whether a free model would do; the amounts only
    when given; no trace of the field in any other error."""
    client = TestClient(minimal_app())
    res = client.post("/spent")
    assert res.status_code == 409
    assert res.json() == {
        "code": "spending_limit_reached",
        "message": "Spending limit reached.",
        "spending": {
            "limit": "organization",
            "renews_on": "2027-01-01",
            "free_model_available": True,
        },
    }
    assert ErrorBody.model_validate(res.json()).spending is not None
    for path in ("/duplicate", "/suspended", "/too-soon"):
        assert "spending" not in client.post(path).json()


# --- spec 018 (T002, plan « Contrat API »): `workflow` ---


def test_workflow_is_present_only_when_set() -> None:
    """AC-2 (FR-5): the rule broken and the step to change, the first one included (0); no trace of
    the field in any other error."""
    client = TestClient(minimal_app())
    res = client.post("/invalid-workflow")
    assert res.status_code == 422
    assert res.json() == {
        "code": "invalid_workflow",
        "message": "Invalid workflow.",
        "workflow": {"rule": "ask_first", "step_index": 0},
    }
    assert ErrorBody.model_validate(res.json()).workflow is not None
    for path in ("/duplicate", "/suspended", "/too-soon", "/spent"):
        assert "workflow" not in client.post(path).json()
