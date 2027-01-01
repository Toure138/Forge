"""The facts of a request, by one short call (spec 038, plan P1; FR-2, FR-5; ADR-0030).

The call takes place only if the most it can cost holds under `MAX_MICROS`: its output is what is
left once its input is counted at its most. Asked once, for `MAX_SECONDS`: a slow, unreadable or
failed answer gives no fact, and the rule then falls back.

Spec 040 (plan P5): the same model, in the same limits, finds in a request the answers to the
questions of a workflow (`answers.py`).
"""

import asyncio
import dataclasses
import logging
from collections.abc import Sequence
from decimal import Decimal
from typing import Any, Final

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from pydantic import BaseModel, ValidationError

from app.agents.choice import answers
from app.agents.choice.facts import RecordFacts
from app.agents.choice.prompts import choice_messages
from app.core.llm import ModelEntry, bounded, input_bytes, output_problem, reserved_micros
from app.core.llm.catalog import Capability
from app.core.llm.errors import SpendingError

logger = logging.getLogger("forge.agents")

NAME: Final = "choice"
DESCRIPTION: Final = "Records facts about a request, by which a rule chooses the mode."
REQUIRED_CAPABILITIES: Final[frozenset[Capability]] = frozenset({"tools"})

# What is set aside for the call, which counts a token for each byte: about four times what is
# written. What it really costs stays under the 0.002 $ of FR-5.
MAX_MICROS: Final = 3_000
# Measured on 2027-01-01 with Claude Haiku 5.5 at its lowest effort: 2.1 s, 2.9 s at most of twelve.
MAX_SECONDS: Final = 4.0
MOST_OUTPUT: Final = 1_000  # tokens, the reasoning included
LEAST_OUTPUT: Final = 100  # below, the facts would not fit


def capped(entry: ModelEntry, request: str, earlier: Sequence[str] = ()) -> ModelEntry | None:
    """`entry` for the one call about `request`, or None when it could cost too much."""
    return _capped(entry, choice_messages(request, earlier), RecordFacts)


def capped_for_answers(
    entry: ModelEntry, request: str, questions: Sequence[str]
) -> ModelEntry | None:
    return _capped(entry, answers.messages_of(request, questions), answers.RecordAnswers)


def _capped(
    entry: ModelEntry, messages: list[BaseMessage], tool: type[BaseModel]
) -> ModelEntry | None:
    if entry.cost is None:
        return None
    size = input_bytes(messages, [tool])
    given = reserved_micros(dataclasses.replace(entry, max_output_tokens=0), size)
    left = int((MAX_MICROS - given) / Decimal(str(entry.cost.output_usd_per_mtok)))
    if left < LEAST_OUTPUT:
        return None
    # The least reasoning: these facts are short, and the person waits for them.
    reasons = entry.provider == "anthropic" or entry.reasoning
    light = dataclasses.replace(entry, reasoning="low" if reasons else entry.reasoning)
    return bounded(light, min(left, MOST_OUTPUT))


class FactsReader:
    def __init__(self, model: BaseChatModel) -> None:
        self._model = model

    async def facts(self, request: str, earlier: Sequence[str] = ()) -> RecordFacts | None:
        return await self._recorded(choice_messages(request, earlier), RecordFacts)

    async def answers(self, request: str, questions: Sequence[str]) -> list[str | None]:
        """Those that are in the request, word for word; None for the others."""
        found = await self._recorded(answers.messages_of(request, questions), answers.RecordAnswers)
        return answers.kept(found, request, questions)

    async def _recorded[T: BaseModel](self, messages: list[BaseMessage], tool: type[T]) -> T | None:
        """What one call records with `tool`; None: too slow, failed, or anything else."""
        try:
            async with asyncio.timeout(MAX_SECONDS):
                answer: Any = await self._model.bind_tools([tool]).ainvoke(messages)
        except SpendingError:
            raise
        except Exception as error:
            # The class only: the text of an error may quote the request.
            logger.warning("choice_facts_failed error_class=%s", type(error).__name__)
            return None
        if output_problem(answer) is not None or len(answer.tool_calls) != 1:
            return None
        [call] = answer.tool_calls
        if call["name"] != tool.__name__:
            return None
        try:
            return tool.model_validate(call["args"])
        except ValidationError:
            return None


def build(model: BaseChatModel, checkpointer: BaseCheckpointSaver | None = None) -> FactsReader:
    return FactsReader(model)
