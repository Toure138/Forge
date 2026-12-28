"""Reconstruct the visible exchanges without exposing checkpoint internals (spec 014)."""

from collections.abc import Sequence

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from app.schemas.conversations import Exchange, ShownPastAnswer, UnavailablePastAnswer


def _assistant_exchange(
    position: int, question: HumanMessage, replies: list[BaseMessage]
) -> Exchange:
    last = replies[-1] if replies else None
    if isinstance(last, AIMessage) and not last.tool_calls and not last.invalid_tool_calls:
        answer = ShownPastAnswer(
            text="".join(
                str(message.text) for message in replies if isinstance(message, AIMessage)
            ),
            outcome=None,
            citations=[],
            message_id=None,
            blocks=[],
            limits=[],
        )
        return Exchange(position=position, question=str(question.text), answer=answer)
    return Exchange(
        position=position,
        question=str(question.text),
        answer=UnavailablePastAnswer(status="stopped"),
    )


def assistant_turns(messages: Sequence[BaseMessage]) -> list[Exchange]:
    """A turn starts with a real user question; only a completed answer supplies text."""
    exchanges: list[Exchange] = []
    question: HumanMessage | None = None
    replies: list[BaseMessage] = []
    for message in messages:
        if message.additional_kwargs.get("lc_source") == "summarization":
            continue
        if isinstance(message, HumanMessage):
            if question is not None:
                exchanges.append(_assistant_exchange(len(exchanges), question, replies))
            question = message
            replies = []
        elif question is not None:
            replies.append(message)
    if question is not None:
        exchanges.append(_assistant_exchange(len(exchanges), question, replies))
    return exchanges
