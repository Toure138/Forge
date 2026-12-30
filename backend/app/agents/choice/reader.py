"""The facts of a request, by one short call (spec 038, plan P1; FR-2, FR-5; ADR-0030).

The call takes place only if the most it can cost holds under `MAX_MICROS`: its output is what is
left once its input is counted at its most. Asked once, for `MAX_SECONDS`: a slow, unreadable or
failed answer gives no fact, and the rule then falls back.
"""

import asyncio
import dataclasses
import logging
from decimal import Decimal
from typing import Final

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from pydantic import ValidationError

from app.agents.choice.facts import RecordFacts
from app.agents.choice.prompts import choice_messages
from app.core.llm import ModelEntry, bounded, input_bytes, output_problem, reserved_micros
from app.core.llm.catalog import Capability
from app.core.llm.errors import SpendingError

logger = logging.getLogger("forge.agents")

NAME: Final = "choice"
DESCRIPTION: Final = "Records facts about a request, by which a rule chooses the mode."
REQUIRED_CAPABILITIES: Final[frozenset[Capability]] = frozenset({"tools"})

MAX_MICROS: Final = 2_000  # 0.002 $ (FR-5)
MAX_SECONDS: Final = 2.0
MOST_OUTPUT: Final = 1_000  # tokens, the reasoning included
LEAST_OUTPUT: Final = 100  # below, the facts would not fit


def capped(entry: ModelEntry, request: str) -> ModelEntry | None:
    """`entry` for the one call about `request`, or None when it could cost too much."""
    if entry.cost is None:
        return None
    size = input_bytes(choice_messages(request), [RecordFacts])
    given = reserved_micros(dataclasses.replace(entry, max_output_tokens=0), size)
    left = int((MAX_MICROS - given) / Decimal(str(entry.cost.output_usd_per_mtok)))
    if left < LEAST_OUTPUT:
        return None
    # Google and OpenAI fix the reasoning in the catalog: the least of it here.
    light = dataclasses.replace(entry, reasoning="low" if entry.reasoning else entry.reasoning)
    return bounded(light, min(left, MOST_OUTPUT))


class FactsReader:
    def __init__(self, model: BaseChatModel) -> None:
        self._model = model

    async def facts(self, request: str) -> RecordFacts | None:
        messages: list[BaseMessage] = choice_messages(request)
        try:
            async with asyncio.timeout(MAX_SECONDS):
                answer = await self._model.bind_tools([RecordFacts]).ainvoke(messages)
        except SpendingError:
            raise
        except Exception as error:
            # The class only: the text of an error may quote the request.
            logger.warning("choice_facts_failed error_class=%s", type(error).__name__)
            return None
        if output_problem(answer) is not None or len(answer.tool_calls) != 1:
            return None
        [call] = answer.tool_calls
        if call["name"] != RecordFacts.__name__:
            return None
        try:
            return RecordFacts.model_validate(call["args"])
        except ValidationError:
            return None


def build(model: BaseChatModel, checkpointer: BaseCheckpointSaver | None = None) -> FactsReader:
    return FactsReader(model)
