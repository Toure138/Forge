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


def test_a_chart_may_use_the_numbers_of_an_earlier_message() -> None:
    """Spec 065, AC-3."""
    drawn = "| Mois | Ventes |\n| - | - |\n| Janvier | 120 |\n| Février | 95 |"
    turns = assistant_turns(
        [
            HumanMessage(content="Voici : janvier 120, février 95"),
            AIMessage(content="Merci."),
            HumanMessage(content="Fais un graphique"),
            AIMessage(content=drawn),
        ]
    )
    answer = turns[1].answer
    assert answer.status == "shown"
    assert [block.origin for block in answer.blocks] == ["message"]
