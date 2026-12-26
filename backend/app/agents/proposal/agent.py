"""The agent that turns a need into a workflow to correct (spec 021, plan « Conception de
l'agent »; FR-4, FR-15; constitution IV). Hidden: only `api/routes/workflow_proposals.py` runs it.

A fixed sequence: ask, check, ask once more if the answer cannot be used, end. No tool is run, no
state, no memory: the need stays a variable, and the second message is the same as the first, so no
untrusted text comes back in it. `Meter` pays and bounds each call.
"""

from typing import Final

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.agents.blocks.ask_model import propose
from app.agents.blocks.limits import Meter
from app.agents.proposal.answer import AnswerNeed
from app.agents.proposal.prompts import proposal_messages
from app.core.llm import ModelEntry, input_bytes, reserved_micros
from app.core.llm.catalog import Capability
from app.schemas.workflow_proposals import MAX_NEED_LENGTH, ProposalFinal

NAME: Final = "workflow-proposal"
DESCRIPTION: Final = "Turns a need into the steps of a workflow, to correct before saving."
REQUIRED_CAPABILITIES: Final[frozenset[Capability]] = frozenset({"tools"})

MAX_CALLS: Final = 2

# The character that takes the most room once escaped: `&quot;`, more than any other in UTF-8.
_LARGEST_NEED: Final = '"' * MAX_NEED_LENGTH


def max_cost_micros(entry: ModelEntry) -> int:
    """The most one request can cost, whatever the need (FR-3, FR-23): two calls with the longest
    one. `entry` as this agent calls it (`AgentSpec.capped`)."""
    size = input_bytes(proposal_messages(_LARGEST_NEED), [AnswerNeed])
    return MAX_CALLS * reserved_micros(entry, size)


class ProposalAgent:
    def __init__(self, model: BaseChatModel) -> None:
        self._model = model

    async def answer(self, need: str, meter: Meter) -> ProposalFinal:
        """One of the three outcomes, checked. `PreparationFailed`: two answers, none usable; and
        whatever `Meter.call` raises."""
        answer = await propose(self._model, meter, proposal_messages(need), AnswerNeed)
        return answer.final


def build(model: BaseChatModel, checkpointer: BaseCheckpointSaver | None = None) -> ProposalAgent:
    return ProposalAgent(model)
