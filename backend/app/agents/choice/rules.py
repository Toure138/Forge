"""The rule that chooses the mode of a request (spec 038, plan P1; FR-1, FR-2, FR-14; ADR-0030).

Pure: it reads facts and the modes that exist here, never a text, a score nor what people did
before. Facts that are missing or contradict each other give « Question sur documents », or a
direct answer when there is nothing to read and nothing says that documents are needed (spec 058).
An unclear request takes the cheapest mode, and the next one is only suggested. A changed rule is a
new version."""

from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Final

from app.agents.choice.facts import RecordFacts
from app.schemas.choices import ChoiceRule, Mode
from app.schemas.forge import ActionKind, Screen
from app.schemas.models import Strength

RULES_VERSION: Final = "choice-v6"

# What takes the place of a mode that does not exist here: always a cheaper one.
_CHEAPER: Final[dict[Mode, Mode]] = {
    "mission": "analysis",
    "analysis": "question",
    "question": "direct",
}


_RUNS: Final[frozenset[ActionKind]] = frozenset({"launch", "ask_agent"})
_MAKES: Final[frozenset[ActionKind]] = frozenset({"make_agent", "make_workflow"})


@dataclass(frozen=True)
class Chosen:
    """`strength`: of the model of the conversation. `suggested`: a mode that goes further."""

    mode: Mode
    rule: ChoiceRule
    strength: Strength = "balanced"
    suggested: Mode | None = None


def choose(
    facts: RecordFacts | None, offered: AbstractSet[Mode], *, can_read: bool = True
) -> Chosen:
    """« direct » is always offered. `can_read`: the request comes with a base or a file."""
    # Only a plan that the person approves is done again (spec 063); it asks for what is missing.
    if facts is not None and facts.regular and "mission" in offered:
        return Chosen("mission", "regular")
    if facts is None or facts.contradictory:
        if not can_read and (facts is None or not facts.needs_documents):
            return Chosen("direct", "fallback")
        return Chosen(_nearest("question", offered), "fallback")
    # Only a Mission makes a file, and its plan asks for what is missing.
    if not facts.clear and not (facts.file and "mission" in offered):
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
    # Two or three documents, compared: one question reads them all, and costs less.
    if facts.synthesis and facts.many_documents:
        return _with_strength(_nearest("analysis", offered), "several_documents", facts)
    return Chosen(_nearest("question", offered), "one_answer")


@dataclass(frozen=True)
class Asked:
    """An action that a request asks of « Forge » (spec 040)."""

    kind: ActionKind
    screen: Screen | None = None


def action_of(facts: RecordFacts | None) -> Asked | None:
    """The action to propose before any answer, or None: the request is then answered. What runs
    something must be clear; a screen or a form to fill in costs and records nothing. A request
    with several results or steps is a Mission, with one plan and one agreement (FR-16); the steps
    of something to set up are its own, that its form asks for."""
    if facts is None or facts.action == "none":
        return None
    if facts.regular and facts.action != "open_screen":  # spec 063: a plan, done again
        return None
    if not facts.clear and facts.action in _RUNS:
        return None
    if facts.deliverables > 1 or (facts.dependent_steps and facts.action not in _MAKES):
        return None
    if facts.action != "open_screen":
        return Asked(facts.action)
    return None if facts.screen == "none" else Asked("open_screen", facts.screen)


def strength_of(mode: Mode, *, several_criteria: bool) -> Strength:
    """Of the model of the whole conversation; each task of a Mission then has its own (`crew`)."""
    return "strong" if mode == "analysis" and several_criteria else "balanced"


def _with_strength(mode: Mode, rule: ChoiceRule, facts: RecordFacts) -> Chosen:
    return Chosen(mode, rule, strength_of(mode, several_criteria=facts.several_criteria))


def _nearest(mode: Mode, offered: AbstractSet[Mode]) -> Mode:
    while mode != "direct" and mode not in offered:
        mode = _CHEAPER[mode]
    return mode
