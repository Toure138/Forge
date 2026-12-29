"""« Demander au modèle »: an answer in the form of a tool that is only described to it, asked
twice at most (spec 012, C1; spec 021, plan P1; FR-15).

The model is asked, never forced, to call the tool: its arguments are read, nothing is run.
"""

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel, ValidationError

from app.agents.blocks.limits import CallFailed, Meter
from app.core.llm import output_problem


class PreparationFailed(Exception):
    """The model proposed nothing that can be used, twice."""

    def __init__(self) -> None:
        super().__init__("the model gave no usable answer while preparing")


async def propose[T: BaseModel](
    model: BaseChatModel, meter: Meter, messages: list[BaseMessage], tool: type[T]
) -> T:
    """The arguments of the call to `tool` that the model answers with, asked twice at most."""
    failure: Exception = PreparationFailed()
    for _ in range(2):
        try:
            if isinstance(failure, CallFailed):
                await meter.pause(failure, "prepare")
            found = await ask(model, meter, messages, tool)
        except CallFailed as failed:
            if failed.fatal:
                raise
            failure = failed
            continue
        if found is not None:
            return found
        failure = PreparationFailed()
    raise failure


async def ask[T: BaseModel](
    model: BaseChatModel, meter: Meter, messages: list[BaseMessage], tool: type[T]
) -> T | None:
    """The same, asked once: None when the answer cannot be used."""
    return _arguments(await meter.call(model, messages, stage="prepare", tools=[tool]), tool)


def _arguments[T: BaseModel](answer: AIMessage, tool: type[T]) -> T | None:
    if output_problem(answer) is not None:
        return None
    for call in answer.tool_calls:
        if call["name"] == tool.__name__:
            try:
                return tool.model_validate(call["args"])
            except ValidationError:
                return None
    return None
