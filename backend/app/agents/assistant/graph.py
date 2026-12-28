"""Assistant agent: a deep agent (planning + virtual FS + sub-agents)."""

from typing import Final

from deepagents import create_deep_agent
from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver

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


def build(
    model: BaseChatModel,
    checkpointer: BaseCheckpointSaver | None = None,
    external: ExternalTools | None = None,
):
    return create_deep_agent(
        model=model,
        tools=TOOLS,
        system_prompt=SYSTEM_PROMPT if external is None else SYSTEM_PROMPT + EXTERNAL_TOOLS_RULES,
        middleware=() if external is None else [ExternalToolsMiddleware(external)],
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
