"""API contract of the spending limits (`app/schemas/spending.py`, spec 013, T005)."""

import json
from datetime import date
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from app.schemas.spending import MemberLimitUpdate, MySpending, SpendingLimits, SpendingRefusal

LIMITS: dict[str, Any] = {
    "organization_limit_usd": 50,
    "member_limit_usd": 10.25,
    "guest_limit_usd": 0,
}


def test_amount_bounds() -> None:
    """AC-2 (FR-2): an amount is a number of dollars from 0, in cents; the operator's cap is
    checked by the route, which explains it. Nothing else is accepted, nor any other field."""
    assert SpendingLimits.model_validate(LIMITS).model_dump() == LIMITS
    assert SpendingLimits.model_validate(LIMITS | {"organization_limit_usd": 0.29})
    assert MemberLimitUpdate.model_validate({"limit_usd": 0}).limit_usd == 0
    assert MemberLimitUpdate.model_validate({"limit_usd": None}).limit_usd is None  # removed

    infinite = json.loads("[Infinity, NaN, 1e999]")
    refused = (-1, -0.01, "", "5", True, 10.255, 0.001, [], *infinite)
    invalid: list[tuple[type[BaseModel], dict[str, Any]]] = [
        *((SpendingLimits, LIMITS | {"guest_limit_usd": value}) for value in (*refused, None)),
        *((MemberLimitUpdate, {"limit_usd": value}) for value in refused),
        (SpendingLimits, {k: v for k, v in LIMITS.items() if k != "guest_limit_usd"}),
        (MemberLimitUpdate, {}),  # what removes the limit is said, never left out
        (SpendingLimits, LIMITS | {"unlimited": True}),
        (MemberLimitUpdate, {"limit_usd": 5, "user_id": "x"}),
    ]
    for schema, body in invalid:
        with pytest.raises(ValidationError):
            schema.model_validate(body)


def test_refusal_tells_no_amount_of_others() -> None:
    """FR-17, FR-20: what is left is only told for the person's own limit, whoever calls; their own
    view says nothing of the organization."""
    fields: dict[str, Any] = {"renews_on": date(2027, 1, 1), "free_model_available": False}
    mine = SpendingRefusal(limit="person", needed_usd=0.7, available_usd=0.2, **fields)
    assert mine.available_usd == 0.2
    for limit in ("organization", "platform"):
        assert SpendingRefusal(limit=limit, needed_usd=0.7, **fields)
        with pytest.raises(ValidationError, match="available_usd"):
            SpendingRefusal(limit=limit, needed_usd=0.7, available_usd=0.2, **fields)
    assert set(MySpending.model_fields) == {
        "spent_usd",
        "reserved_usd",
        "limit_usd",
        "remaining_usd",
        "renews_on",
    }
