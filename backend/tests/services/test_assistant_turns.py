from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.services.conversation_reading import assistant_turns


def test_assistant_turns_keeps_only_user_and_visible_text() -> None:
    turns = assistant_turns(
        [
            HumanMessage(content="First question"),
            AIMessage(
                content="Before tool",
                tool_calls=[{"id": "call", "name": "task", "args": {"secret": "ARG_MARKER"}}],
            ),
            ToolMessage(content="TOOL_MARKER", tool_call_id="call"),
            AIMessage(
                content=[
                    {"type": "reasoning", "reasoning": "THINK_MARKER"},
                    {"type": "text", "text": "Final answer"},
                ]
            ),
            HumanMessage(
                content="SUMMARY_MARKER", additional_kwargs={"lc_source": "summarization"}
            ),
            HumanMessage(content="Second question"),
            AIMessage(
                content="Partial",
                tool_calls=[{"id": "call2", "name": "task", "args": {"secret": "ARG_MARKER"}}],
            ),
            HumanMessage(content="Third question"),
        ]
    )
    assert [turn.question for turn in turns] == [
        "First question",
        "Second question",
        "Third question",
    ]
    assert turns[0].answer.status == "shown"
    assert turns[0].answer.text == "Before toolFinal answer"
    assert [turn.answer.status for turn in turns[1:]] == ["stopped", "stopped"]
    rendered = str([turn.model_dump() for turn in turns])
    for marker in ("ARG_MARKER", "TOOL_MARKER", "THINK_MARKER", "SUMMARY_MARKER", "Partial"):
        assert marker not in rendered
