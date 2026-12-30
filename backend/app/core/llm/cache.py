"""The common beginning of the messages, marked so that Anthropic keeps it five minutes and bills
its next readings less (spec 038, FR-11; `CONTEXT_CACHE`, off by default).

Two marks at most: the end of the instructions, which covers the tools before them, then the end of
the conversation once there is one, since it is sent again whole at the next message. What follows
them changes from one call to the next. A beginning too short to be kept is simply not, and costs
nothing more. Google and OpenAI do it alone: nothing is marked for them.
"""

from collections.abc import Sequence
from typing import Any, Final

from langchain_core.messages import AIMessage, BaseMessage, SystemMessage

MARK: Final = {"cache_control": {"type": "ephemeral"}}


def marked(messages: Sequence[BaseMessage]) -> list[BaseMessage]:
    """`messages`, copies of those that hold a mark; their text is the same."""
    given = list(messages)
    if given and isinstance(given[0], SystemMessage):
        given[0] = _at_its_end(given[0])
    if any(isinstance(message, AIMessage) for message in given):
        given[-1] = _at_its_end(given[-1])
    return given


def _at_its_end(message: BaseMessage) -> BaseMessage:
    content = message.content
    blocks: list[str | dict[Any, Any]] = [content] if isinstance(content, str) else [*content]
    if not blocks:
        return message
    last = blocks[-1]
    if isinstance(last, str):
        last = {"type": "text", "text": last}
    if last.get("type") != "text" or not last.get("text"):  # nothing else is written by Forge
        return message
    return message.model_copy(update={"content": [*blocks[:-1], last | MARK]})
