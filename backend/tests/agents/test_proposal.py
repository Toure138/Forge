"""What a model may answer to a need, and the agent that asks it (spec 021, T007 and T008; plan P1
to P3; FR-10 to FR-16; AC-6, AC-7, AC-14). The answer is a call to a tool that is only described to
the model: read, checked whole, never run."""

from copy import deepcopy
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from langchain_core.exceptions import ModelAuthenticationError, ModelRateLimitError
from langchain_core.messages import AIMessage
from langchain_google_genai._function_utils import convert_to_genai_function_declarations
from pydantic import ValidationError

from app.agents.blocks.ask_model import PreparationFailed
from app.agents.blocks.limits import (
    MAX_INPUT_BYTES,
    OUTPUT_TOKENS,
    RETRY_PAUSE,
    CallFailed,
    Limits,
    Meter,
)
from app.agents.proposal import agent
from app.agents.proposal.answer import AnswerNeed
from app.agents.proposal.prompts import proposal_messages
from app.core.llm import ModelEntry, bounded, input_bytes
from app.schemas.workflow_proposals import Impossible, Precisions, Proposal
from tests.agents.bench import CLAUDE, GEMINI, model_of, permitted
from tests.fakes.clock import FakeClock
from tests.fakes.models import FakeModels

ASK = {
    "block": "ask",
    "name": "Le type",
    "why": "Pour cibler.",
    "questions": [
        {"text": "Quel type de contrat ?", "kind": "short", "required": True},
        {"text": "Que comparer ?", "kind": "long", "required": False},
    ],
}
SEARCH = {
    "block": "search",
    "name": "Trouver",
    "why": "Pour les trouver.",
    "mode": "topic",
    "text": "contrats",
    "max_documents": 12,
}
SEARCH_ANSWER = {**SEARCH, "question_indexes": [0]}
APPROVE = {"block": "approve", "name": "Vérifier", "why": "Pour choisir.", "message": "Retirez."}
READ = {"block": "read", "name": "Lire", "why": "Pour relever.", "instructions": "Note la durée."}
WRITE = {"block": "write", "name": "Écrire", "why": "Pour comparer.", "instructions": "Compare."}

PROPOSAL: dict[str, Any] = {
    "outcome": "proposal",
    "name": "Comparer des contrats",
    "description": "Une comparaison.",
    "steps": [ASK, SEARCH_ANSWER, APPROVE, READ, WRITE],
    "suited_base": "Des contrats.",
    "to_check": ["Douze documents au plus."],
    "not_done": ["Envoyer un courriel."],
}
PRECISIONS = {"outcome": "precisions", "precisions": ["Quels documents ?"]}
IMPOSSIBLE = {"outcome": "impossible", "reason": "Forge ne réserve pas de train."}


def with_steps(*steps: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return {**PROPOSAL, "steps": list(steps), **fields}


def step(kind: dict[str, Any], **settings: Any) -> dict[str, Any]:
    return {**kind, **settings}


def without(kind: dict[str, Any], *names: str) -> dict[str, Any]:
    return {name: value for name, value in kind.items() if name not in names}


# --- T007: the check ---

BASE = str(uuid4())
WRONG: dict[str, dict[str, Any]] = {
    # Unknown, or left to the person (FR-14).
    "block": with_steps(SEARCH, step(WRITE, block="mail")),
    "setting": with_steps(step(SEARCH, tools=["web"]), WRITE),
    "setting of a question": with_steps(
        step(ASK, questions=[{"text": "Quoi ?", "kind": "short", "default": "x"}]), SEARCH, WRITE
    ),
    "setting of another block": with_steps(SEARCH, step(WRITE, message="Vérifiez.")),
    "base": {**PROPOSAL, "knowledge_base_ids": [BASE]},
    "empty base": {**PROPOSAL, "knowledge_base_ids": []},
    "base of a step": with_steps(step(SEARCH, knowledge_base_ids=[BASE]), WRITE),
    "model": {**PROPOSAL, "default_model_id": GEMINI.id},
    "sharing": {**PROPOSAL, "shared_with_organization": True},
    "person": {**PROPOSAL, "shares": ["eve@example.com"]},
    # Each rule of the order of the steps (spec 018, FR-5).
    "one step": with_steps(WRITE),
    "no step": with_steps(),
    "ask twice": with_steps(ASK, ASK, SEARCH, WRITE),
    "ask late": with_steps(SEARCH, WRITE, step(ASK), WRITE),
    "no search": with_steps(ASK, WRITE),
    "two searches": with_steps(SEARCH, WRITE, SEARCH, WRITE),
    "read after write": with_steps(SEARCH, WRITE, READ, WRITE),
    "read before search": with_steps(READ, SEARCH, WRITE),
    "approve twice": with_steps(SEARCH, APPROVE, APPROVE, WRITE),
    "approve last": with_steps(SEARCH, WRITE, APPROVE),
    "write not last": with_steps(SEARCH, READ),
    # Sizes and numbers: a limit is never raised (FR-11).
    "21 documents": with_steps(step(SEARCH, max_documents=21), WRITE),
    "60 days": with_steps(step(SEARCH, mode="recent", recent_days=60), WRITE),
    "six questions": with_steps(step(ASK, questions=ASK["questions"] * 3), SEARCH, WRITE),
    "long text": with_steps(SEARCH, step(WRITE, instructions="x" * 4_001)),
    "long name": {**PROPOSAL, "name": "x" * 81},
    "long sentence": with_steps(SEARCH, step(WRITE, why="x" * 301)),
    "six sentences": {**PROPOSAL, "to_check": ["x"] * 6},
    "four precisions": {**PRECISIONS, "precisions": ["x"] * 4},
    "search of a long answer": with_steps(ASK, step(SEARCH, question_indexes=[1]), WRITE),
    # Something is missing: only a step that Forge adds has no reason.
    "no name": without(PROPOSAL, "name"),
    "no base told": without(PROPOSAL, "suited_base"),
    "no reason of a step": with_steps(SEARCH, without(WRITE, "why")),
    "empty reason of a step": with_steps(SEARCH, step(APPROVE, why=""), READ, WRITE),
    "no text to search": with_steps(without(SEARCH, "text"), WRITE),
    "no instructions": with_steps(SEARCH, without(WRITE, "instructions")),
    "no precision": {"outcome": "precisions", "precisions": []},
    "no reason": {"outcome": "impossible"},
    # Outcomes mixed (FR-10).
    "other outcome": {**PROPOSAL, "outcome": "started"},
    "no outcome": without(PROPOSAL, "outcome"),
    "proposal and precisions": {**PROPOSAL, "precisions": ["Quels documents ?"]},
    "proposal and reason": {**PROPOSAL, "reason": "Impossible."},
    "precisions and steps": {**PRECISIONS, "steps": [SEARCH, WRITE]},
    "impossible and name": {**IMPOSSIBLE, "name": "Comparer"},
}


# Why each is refused: a case refused for another reason would prove nothing. The others hold a
# field that does not belong there.
BECAUSE = {
    **dict.fromkeys(("block", "60 days", "other outcome"), "literal_error"),
    **dict.fromkeys(("no step", "no name", "no base told", "no reason of a step"), "missing"),
    **dict.fromkeys(("no instructions", "no precision", "no reason", "no outcome"), "missing"),
    **dict.fromkeys(("long text", "long name", "long sentence"), "string_too_long"),
    **dict.fromkeys(("six questions", "six sentences", "four precisions"), "too_long"),
    "21 documents": "less_than_equal",
    "empty reason of a step": "string_too_short",
    "one step": "rule broken: step_count",
    "ask twice": "rule broken: ask_first",
    "ask late": "rule broken: ask_first",
    "no search": "rule broken: search_once",
    "two searches": "rule broken: search_once",
    "read before search": "rule broken: search_once",
    "read after write": "rule broken: read_after_search",
    "approve twice": "rule broken: approve_before_step",
    "approve last": "rule broken: approve_before_step",
    "write not last": "rule broken: write_last",
    "search of a long answer": "only short answers",
    "no text to search": "has a text to search",
}


@pytest.mark.parametrize("defect", list(WRONG))
def test_wrong_answer_is_rejected_whole(defect: str) -> None:
    """AC-6 (FR-13, FR-14): one thing wrong, and nothing is kept."""
    with pytest.raises(ValidationError) as refused:
        AnswerNeed.model_validate(WRONG[defect])
    for error in refused.value.errors():
        assert BECAUSE.get(defect, "extra_forbidden") in f"{error['type']} {error['msg']}"


def test_right_answers_are_kept_as_they_are() -> None:
    """FR-10: the three outcomes. The rejections above are therefore about one defect each."""
    final = AnswerNeed.model_validate(PROPOSAL).final
    assert isinstance(final, Proposal)
    assert final.why == [step["why"] for step in PROPOSAL["steps"]]
    assert [s.block for s in final.steps] == ["ask", "search", "approve", "read", "write"]
    told = final.model_dump(exclude={"why"})
    for kept, sent in zip(told.pop("steps"), PROPOSAL["steps"], strict=True):
        assert without(sent, "why").items() <= kept.items()
    assert told == without(PROPOSAL, "steps")
    AnswerNeed.model_validate(with_steps(SEARCH, WRITE))
    recent = without(step(SEARCH, mode="recent", recent_days=90), "text")
    AnswerNeed.model_validate(with_steps(recent, WRITE))
    assert isinstance(AnswerNeed.model_validate(PRECISIONS).final, Precisions)
    assert isinstance(AnswerNeed.model_validate(IMPOSSIBLE).final, Impossible)


def test_empty_fields_are_ignored() -> None:
    """Plan P2: a model often fills with nothing the fields it was told to leave out."""
    empty = {"message": "", "questions": [], "mode": None, "recent_days": None, "text": ""}
    steps = [{**empty, "instructions": None, **kind} for kind in PROPOSAL["steps"]]
    answer = {**PROPOSAL, "steps": steps, "precisions": [], "reason": ""}
    assert AnswerNeed.model_validate(answer).final == AnswerNeed.model_validate(PROPOSAL).final
    others = {"name": "", "description": None, "steps": [], "to_check": None, "reason": ""}
    found = AnswerNeed.model_validate({**others, **PRECISIONS}).final
    assert found == AnswerNeed.model_validate(PRECISIONS).final


def test_approval_is_added_before_reading() -> None:
    """AC-7 (FR-16): forgotten by the model, added by Forge, in French, and told apart: it has no
    reason of the model. One that is there stays as it is."""
    final = AnswerNeed.model_validate(with_steps(ASK, SEARCH, READ, WRITE)).final
    assert isinstance(final, Proposal)
    assert [s.block for s in final.steps] == ["ask", "search", "approve", "read", "write"]
    assert final.steps[2].model_dump() == {
        "block": "approve",
        "name": "Vérifier la liste",
        "message": "",
    }
    assert final.why == ["Pour cibler.", "Pour les trouver.", None, "Pour relever.", WRITE["why"]]


def test_seven_steps_are_rejected() -> None:
    """AC-7: six steps with the one that Forge adds, never seven."""
    AnswerNeed.model_validate(with_steps(ASK, SEARCH, READ, WRITE, WRITE))
    with pytest.raises(ValidationError, match="step_count"):
        AnswerNeed.model_validate(with_steps(ASK, SEARCH, READ, WRITE, WRITE, WRITE))


def test_google_accepts_the_tool() -> None:
    """Plan P2: the client of Google converts it, offline, with its lists, its steps and its closed
    choices. It refuses a closed list of numbers, hence `recent_days`."""
    ((declared,),) = [
        tool.function_declarations for tool in convert_to_genai_function_declarations([AnswerNeed])
    ]
    fields = declared.parameters.properties
    assert set(fields) == set(AnswerNeed.model_fields)
    assert fields["outcome"].enum == ["proposal", "precisions", "impossible"]
    steps = fields["steps"].items
    assert steps.properties["block"].enum == ["ask", "search", "approve", "read", "write"]
    assert steps.properties["recent_days"].type.value == "INTEGER"
    assert set(steps.required) == {"block", "name", "why"}
    question = steps.properties["questions"].items
    assert question.properties["kind"].enum == ["short", "long"]


# --- T008: the agent ---


def answered(args: dict[str, Any]) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": "AnswerNeed", "args": deepcopy(args), "id": "c1"}])


class Asking:
    """One request, whose meter allows what the route sets aside, and never really waits."""

    def __init__(self, models: FakeModels, entry: ModelEntry) -> None:
        self.pauses: list[float] = []
        self.models, self.entry = models, bounded(entry, OUTPUT_TOKENS)
        limits = Limits(0, agent.max_cost_micros(self.entry), 0, 0, timedelta(minutes=5))
        self.meter = Meter(
            entry,
            limits,
            still_permitted=permitted,
            run=None,
            clock=FakeClock(),
            sleep=self.pause,
        )

    async def pause(self, seconds: float) -> None:
        self.pauses.append(seconds)

    async def answer(self, need: str = "Comparer nos contrats.") -> Any:
        return await agent.build(model_of(self.models, self.entry)).answer(need, self.meter)


BOTH = pytest.mark.parametrize("entry", [GEMINI, CLAUDE], ids=["gemini", "claude"])
UNUSABLE = [answered(WRONG["base"]), AIMessage("Je propose de chercher, puis d'écrire.")]


@BOTH
@pytest.mark.parametrize("first", UNUSABLE, ids=["rejected", "unreadable"])
async def test_second_answer_wins(entry: ModelEntry, first: AIMessage) -> None:
    """AC-6 (FR-15): the same model gets the same request again: nothing of its first answer, nor
    why it was refused."""
    asking = Asking(FakeModels(default=[first, answered(PRECISIONS)]), entry)
    assert (await asking.answer()).model_dump() == PRECISIONS
    assert asking.models.calls == [entry.id] * 2
    assert asking.models.received == [proposal_messages("Comparer nos contrats.")] * 2
    assert asking.pauses == []


@BOTH
async def test_two_calls_at_most(entry: ModelEntry) -> None:
    """AC-6, AC-14 (FR-15): two answers that cannot be used, then no other. A provider that is busy
    is given a moment, then asked once more; one that refuses the key is not."""
    asking = Asking(FakeModels(default=[*UNUSABLE, answered(PRECISIONS)]), entry)
    with pytest.raises(PreparationFailed) as failed:
        await asking.answer()
    assert (len(asking.models.calls), asking.meter.calls) == (2, 2)
    assert failed.value.__cause__ is None and "contrats" not in str(failed.value)

    for error, calls, pauses in (
        (ModelRateLimitError("busy"), 2, [RETRY_PAUSE.total_seconds()]),
        (ModelAuthenticationError("key"), 1, []),
    ):
        asking = Asking(FakeModels(by_model={entry.id: error}), entry)
        with pytest.raises(CallFailed):
            await asking.answer()
        assert (len(asking.models.calls), asking.pauses) == (calls, pauses)


@BOTH
def test_longest_need_fits(entry: ModelEntry) -> None:
    """FR-3, plan P5: the maximum holds for any need of 4,000 characters, and such a request fits
    in one call."""
    largest = max(
        input_bytes(proposal_messages(character * 4_000), [AnswerNeed])
        for character in ('"', "'", "&", "<", "é", "€", "😀", "\x00", "\u200b")
    )
    assert largest < MAX_INPUT_BYTES
    capped = bounded(entry, OUTPUT_TOKENS)
    assert capped.cost is not None
    written = OUTPUT_TOKENS * capped.cost.output_usd_per_mtok
    least = 2 * (largest * capped.cost.input_usd_per_mtok + written)
    assert least <= agent.max_cost_micros(capped) < 1.1 * least
