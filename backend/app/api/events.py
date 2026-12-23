"""What the runs of the agents share (`routes/agents.py`, `analysis_runs.py`): the form of an SSE
event, the model of a conversation, the messages of the two errors of every agent, and the account
that pays for the calls."""

import json
from typing import Any, Final

from starlette.datastructures import State

from app.core.authz import OrgContext
from app.core.llm import ModelEntry
from app.schemas.models import ModelRef
from app.services.spending import Caps, RunAccount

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


def run_account(state: State, ctx: OrgContext) -> RunAccount:
    """The account of one run: the person who asks, in their active organization (spec 013, FR-6).
    `state`: of the application."""
    return RunAccount(
        state.engine,
        ctx.principal,
        ctx.organization_id,
        caps=Caps.from_settings(state.settings),
        clock=state.clock,
    )
