"""The contract of the browser copilot (spec 042, FR-7, FR-10, FR-11, FR-23; AC-4)."""

import uuid
from typing import Any

import pytest
from pydantic import ValidationError

from app.schemas.copilot import CopilotAsk
from tests.copilot import page


def ask(**fields: Any) -> CopilotAsk:
    return CopilotAsk.model_validate({"question": "Quel plafond ?", "page": page(), **fields})


def test_a_question_and_its_page() -> None:
    assert ask(page=page(text="x" * 60_000)).page is not None
    assert ask(page=page(title="")).page is not None  # some pages have none
    assert ask(page=None, knowledge_base_ids=[str(uuid.uuid4())]).page is None
    assert ask(page=None, thread_id=str(uuid.uuid4())).page is None


@pytest.mark.parametrize(
    "fields",
    [
        {"question": "  "},
        {"question": "x" * 2_001},
        {"page": None},
        {"page": None, "knowledge_base_ids": []},
        {"page": page(text="")},
        {"page": page(text="x" * 60_001)},
        {"page": page(title="x" * 301)},
        {"page": page(level="secret")},
        {"page": page(url="https://guide.example.com/a")},
        {"page": page(site="guide.example.com/a")},
        {"page": page(site="Guide.example.com")},
        {"page": page(site="guide example.com")},
        {"page": page(site="guide.example.com\n")},
        {"knowledge_base_ids": [str(uuid.UUID(int=1))] * 2},
        {"knowledge_base_ids": [str(uuid.uuid4()) for _ in range(11)]},
        {"tools": []},
    ],
)
def test_refused(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ask(**fields)


def test_an_error_never_repeats_the_page() -> None:
    with pytest.raises(ValidationError) as refused:
        ask(page=page(text="canary-text" * 6_000, title="canary-title" * 40))
    assert "canary" not in str(refused.value)
