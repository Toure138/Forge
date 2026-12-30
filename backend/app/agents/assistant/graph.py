"""Assistant agent: a deep agent (planning + virtual FS + sub-agents)."""

from collections.abc import Awaitable, Callable
from typing import Any, Final

from deepagents import create_deep_agent
from deepagents.backends import StateBackend
from deepagents.middleware.summarization import SummarizationMiddleware
from langchain.agents.middleware.types import AgentMiddleware, AgentState
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import ToolMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

from app.agents.assistant.external import ExternalTools, ExternalToolsMiddleware
from app.agents.assistant.prompts import EXTERNAL_TOOLS_RULES, SYSTEM_PROMPT
from app.agents.assistant.tools import TOOLS
from app.core.llm.catalog import Capability

# The room, in a request, of the instructions and the tools that deepagents adds to the
# conversation (spec 013; 11 kB when measured, `tests/agents/test_assistant_size.py`).
INSTRUCTIONS_BYTES: Final = 16_000

NAME = "assistant"
DESCRIPTION = "General-purpose deep agent with planning, files and sub-agents."
# A deep agent plans, uses its virtual files and delegates through tool calls (FR-20).
REQUIRED_CAPABILITIES: frozenset[Capability] = frozenset({"tools"})


# Messages that a summary asked for by `summary_tokens` leaves as they are: the default of
# deepagents for a model that says nothing of its window.
MESSAGES_KEPT: Final = 6


def _summaries_from(model: BaseChatModel, tokens: int) -> AgentMiddleware[Any, Any, Any]:
    """The summaries of deepagents from `tokens` on: it takes the place of its own, by its name.
    The window that the model declares stays what it is: deepagents refuses what is above it."""
    return SummarizationMiddleware(
        model=model,
        backend=StateBackend(),
        trigger=("tokens", tokens),
        keep=("messages", MESSAGES_KEPT),
    )


class ConversationGuard(AgentMiddleware[AgentState[Any], Any, Any]):
    """Stop the next model or tool call when its conversation has been deleted."""

    def __init__(self, alive: Callable[[], Awaitable[None]]) -> None:
        self.alive = alive

    async def abefore_model(self, state: AgentState[Any], runtime: Any) -> dict[str, Any] | None:
        await self.alive()
        return None

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        await self.alive()
        return await handler(request)


def build(
    model: BaseChatModel,
    checkpointer: BaseCheckpointSaver | None = None,
    external: ExternalTools | None = None,
    alive: Callable[[], Awaitable[None]] | None = None,
    summary_tokens: int | None = None,
):
    """`summary_tokens`: from what size on the earlier exchanges are summarized (spec 038); None:
    near the maximum of the model."""
    middleware: list[AgentMiddleware[Any, Any, Any]] = []
    if alive is not None:
        middleware.append(ConversationGuard(alive))
    if external is not None:
        middleware.append(ExternalToolsMiddleware(external))
    if summary_tokens is not None:
        middleware.append(_summaries_from(model, summary_tokens))
    return create_deep_agent(
        model=model,
        tools=TOOLS,
        system_prompt=SYSTEM_PROMPT if external is None else SYSTEM_PROMPT + EXTERNAL_TOOLS_RULES,
        middleware=middleware,
        subagents=[
            {
                "name": "researcher",
                "description": "Investigates one focused question and reports findings.",
                "system_prompt": "You research one question thoroughly and "
                "return a short, sourced summary.",
            }
        ],
        checkpointer=checkpointer,
        name=NAME,
    )
