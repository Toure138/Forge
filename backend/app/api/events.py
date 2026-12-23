"""What the streams of the agents share (`routes/agents.py`, `analysis_runs.py`): the form of an SSE
event, the model of a conversation and the messages of the two errors of every agent."""

import json
from typing import Any, Final

from app.core.llm import ModelEntry
from app.schemas.models import ModelRef

AGENT_ERROR_MESSAGE: Final = "The agent encountered an error."
MODEL_UNAVAILABLE_MESSAGE: Final = (
    "The model is temporarily unavailable. Try again later or start a conversation with another "
    "model."
)


def sse(event: str, data: dict[str, Any]) -> dict[str, str]:
    return {"event": event, "data": json.dumps(data)}


def model_ref(entry: ModelEntry) -> ModelRef:
    """The model of a conversation, as shown to its user (FR-21)."""
    return ModelRef(id=entry.id, display_name=entry.display_name, provider=entry.provider)
