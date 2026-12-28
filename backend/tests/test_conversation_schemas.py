import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas.conversations import (
    AgentRef,
    Continuation,
    ConversationQuery,
    PastAnswer,
    RenameInput,
)


def test_query_is_bounded_and_closed() -> None:
    for body in ({"words": "x" * 101}, {"words": "a " * 11}, {"words": "", "secret": "x"}):
        with pytest.raises(ValidationError):
            ConversationQuery.model_validate(body)
    assert ConversationQuery(words="").after is None


def test_hidden_answer_cannot_contain_content() -> None:
    adapter = TypeAdapter(PastAnswer)
    for status in ("hidden", "stopped", "none"):
        answer = adapter.validate_python({"status": status})
        assert adapter.dump_python(answer) == {"status": status}
        for key in ("text", "citations", "message_id", "outcome", "blocks", "limits"):
            with pytest.raises(ValidationError):
                adapter.validate_python({"status": status, key: None})
    with pytest.raises(ValidationError):
        adapter.validate_python({"status": "unknown"})


def test_closed_agent_and_continuation() -> None:
    with pytest.raises(ValidationError):
        AgentRef(kind="workflow", name=None)
    with pytest.raises(ValidationError):
        Continuation(possible=False, reason="unknown")
    with pytest.raises(ValidationError):
        Continuation(possible=True, reason="model_unavailable")
    assert Continuation(possible=True, reason=None).possible
    assert RenameInput(title="  First title  ").title == "First title"
