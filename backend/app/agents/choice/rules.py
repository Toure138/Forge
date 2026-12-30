"""The rule that chooses the mode of a request (spec 038, plan P1; FR-1, FR-2, FR-14; ADR-0030).

Pure: it reads facts and the modes that exist here, never a text, a score nor what people did
before. Facts that are missing or contradict each other give « Question sur documents ». An unclear
request takes the cheapest mode, and the next one is only suggested. A changed rule is a new
version."""

from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Final

from app.agents.choice.facts import RecordFacts
from app.schemas.choices import ChoiceRule, Mode
from app.schemas.models import Strength

RULES_VERSION: Final = "choice-v1"

# What takes the place of a mode that does not exist here: always a cheaper one.
_CHEAPER: Final[dict[Mode, Mode]] = {
    "mission": "analysis",
    "analysis": "question",
    "question": "direct",
}


@dataclass(frozen=True)
class Chosen:
    """`strength`: of the model of the conversation. `suggested`: a mode that goes further."""

    mode: Mode
    rule: ChoiceRule
    strength: Strength = "balanced"
    suggested: Mode | None = None


def choose(facts: RecordFacts | None, offered: AbstractSet[Mode]) -> Chosen:
    """« direct » is always offered."""
    if facts is None or facts.contradictory:
        return Chosen(_nearest("question", offered), "fallback")
    if not facts.clear:
        if not facts.needs_documents and not facts.several_steps:
            return Chosen("direct", "unclear")
        further: Mode = "mission" if facts.several_steps else "analysis"
        mode = _nearest("question", offered)
        suggested = _nearest(further, offered)
        return Chosen(mode, "unclear", suggested=None if suggested == mode else suggested)
    if facts.several_steps:
        if "mission" in offered:
            return Chosen("mission", "several_steps")
        instead: Mode = "analysis" if facts.many_documents else "question"
        if not facts.needs_documents:
            instead = "direct"
        return _with_strength(_nearest(instead, offered), "mission_not_offered", facts)
    if not facts.needs_documents:
        return Chosen("direct", "no_document")
    if facts.synthesis:
        return _with_strength(_nearest("analysis", offered), "several_documents", facts)
    return Chosen(_nearest("question", offered), "one_answer")


def strength_of(mode: Mode, *, several_criteria: bool) -> Strength:
    """Of the model of the whole conversation; each task of a Mission then has its own (`crew`)."""
    return "strong" if mode == "analysis" and several_criteria else "balanced"


def _with_strength(mode: Mode, rule: ChoiceRule, facts: RecordFacts) -> Chosen:
    return Chosen(mode, rule, strength_of(mode, several_criteria=facts.several_criteria))


def _nearest(mode: Mode, offered: AbstractSet[Mode]) -> Mode:
    while mode != "direct" and mode not in offered:
        mode = _CHEAPER[mode]
    return mode
