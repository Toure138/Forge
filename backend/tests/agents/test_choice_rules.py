"""The rule that chooses the mode of a request (spec 038, FR-1, FR-2, FR-14; AC-1, AC-9)."""

import itertools
from typing import Any, get_args

import pytest

from app.agents.choice.facts import RecordFacts
from app.agents.choice.rules import Asked, Chosen, action_of, choose
from app.schemas.choices import ChoiceRule, Mode
from app.schemas.forge import ActionKind, Screen

ALL: frozenset[Mode] = frozenset(get_args(Mode))
WITHOUT_MISSIONS = ALL - {"mission"}


def facts(**changes: Any) -> RecordFacts:
    """One fact asked from one document."""
    simple = {
        "needs_documents": True,
        "many_documents": False,
        "synthesis": False,
        "several_criteria": False,
        "deliverables": 1,
        "dependent_steps": False,
        "calculation": False,
        "file": False,
        "web": False,
        "clear": True,
    }
    return RecordFacts.model_validate(simple | changes)


COMPARE = {"many_documents": True, "synthesis": True}


@pytest.mark.parametrize(
    ("found", "chosen"),
    [
        # « Reformule cette phrase »
        (facts(needs_documents=False), Chosen("direct", "no_document")),
        # « Quel est le préavis du contrat A ? »
        (facts(), Chosen("question", "one_answer")),
        # « Compare le préavis de nos huit contrats »
        (facts(**COMPARE), Chosen("analysis", "several_documents")),
        (
            facts(**COMPARE, several_criteria=True),
            Chosen("analysis", "several_documents", "strong"),
        ),
        # « Trouve les impayés, fais un Excel et prépare les relances »
        (
            facts(many_documents=True, deliverables=2, dependent_steps=True, file=True),
            Chosen("mission", "several_steps"),
        ),
        *((facts(**{one: True}), Chosen("mission", "several_steps")) for one in ("web", "file")),
        # « Quel est le total de mes dépenses ? »: a question calculates (spec 061)
        (facts(calculation=True), Chosen("question", "one_answer")),
        (facts(needs_documents=False, calculation=True), Chosen("direct", "no_document")),
        (facts(needs_documents=False, file=True), Chosen("mission", "several_steps")),
        # « Écris un courrier et un SMS », « traduis en anglais, puis en espagnol »
        (facts(needs_documents=False, deliverables=2), Chosen("direct", "no_document")),
        (facts(needs_documents=False, dependent_steps=True), Chosen("direct", "no_document")),
        # « Parle-moi des contrats »
        (facts(clear=False), Chosen("question", "unclear", suggested="analysis")),
        (
            facts(clear=False, deliverables=3),
            Chosen("question", "unclear", suggested="mission"),
        ),
        (facts(clear=False, needs_documents=False), Chosen("direct", "unclear")),
        # « Fais-en un document Word »: only a Mission makes a file.
        (facts(clear=False, needs_documents=False, file=True), Chosen("mission", "several_steps")),
        # Nothing recorded, or facts that contradict each other
        (None, Chosen("question", "fallback")),
        (facts(needs_documents=False, many_documents=True), Chosen("question", "fallback")),
        # « Compare les contrats Alpha et Beta », then with a Word document
        (facts(synthesis=True), Chosen("question", "one_answer")),
        (facts(synthesis=True, file=True), Chosen("mission", "several_steps")),
    ],
)
def test_each_line_of_the_table(found: RecordFacts | None, chosen: Chosen) -> None:
    assert choose(found, ALL) == chosen


@pytest.mark.parametrize(
    ("found", "offered", "chosen"),
    [
        (facts(file=True), WITHOUT_MISSIONS, Chosen("question", "mission_not_offered")),
        (
            facts(**COMPARE, several_criteria=True, file=True),
            WITHOUT_MISSIONS,
            Chosen("analysis", "mission_not_offered", "strong"),
        ),
        (
            facts(needs_documents=False, web=True),
            WITHOUT_MISSIONS,
            Chosen("direct", "mission_not_offered"),
        ),
        (
            facts(clear=False, file=True),
            WITHOUT_MISSIONS,
            Chosen("question", "unclear", "balanced", "analysis"),
        ),
        # Someone who uses no base
        (facts(**COMPARE), frozenset({"direct"}), Chosen("direct", "several_documents")),
        (None, frozenset({"direct"}), Chosen("direct", "fallback")),
        (facts(clear=False), frozenset({"direct"}), Chosen("direct", "unclear")),
    ],
)
def test_a_mode_that_is_not_offered_gives_a_cheaper_one(
    found: RecordFacts | None, offered: frozenset[Mode], chosen: Chosen
) -> None:
    assert choose(found, offered) == chosen


@pytest.mark.parametrize(
    ("found", "mode"),
    [
        (None, "direct"),  # « Bonjour, que peux-tu faire ? », the model too slow
        (facts(needs_documents=False, many_documents=True), "direct"),
    ],
)
def test_without_facts_nor_anything_to_read_it_is_answered(
    found: RecordFacts | None, mode: Mode
) -> None:
    """Spec 058, FR-8."""
    assert choose(found, ALL, can_read=False) == Chosen(mode, "fallback")


def test_whatever_the_facts_the_choice_is_one_of_those_offered() -> None:
    """Every combination: a mode that exists here, the same each time, and never a Mission for an
    unclear request, but for a file, nor for one fact of one document."""
    flags = [n for n, f in RecordFacts.model_fields.items() if f.annotation is bool]
    for values in itertools.product((False, True), repeat=len(flags)):
        for deliverables in (0, 1, 2):
            found = facts(**dict(zip(flags, values, strict=True)), deliverables=deliverables)
            for offered in (ALL, WITHOUT_MISSIONS, frozenset[Mode]({"direct"})):
                chosen = choose(found, offered)
                assert chosen.mode in offered and chosen.rule in get_args(ChoiceRule)
                assert chosen.suggested is None or chosen.suggested in offered
                assert chosen == choose(found, offered)
                if chosen.rule == "regular":  # spec 063
                    assert found.regular and chosen.mode == "mission"
                elif chosen.mode == "mission":
                    assert (found.clear or found.file) and found.several_steps


def test_a_work_to_do_again_is_a_mission() -> None:
    """Spec 063, FR-1: whatever else is found, for only a plan is approved; what they already have
    is shown (FR-11), and without the Missions the rest of the rule is followed."""
    for more in ({}, {"needs_documents": False}, COMPARE, {"clear": False}, {"calculation": True}):
        found = facts(regular=True, **more)
        assert choose(found, ALL, can_read=False) == Chosen("mission", "regular")
        assert choose(found, WITHOUT_MISSIONS).rule != "regular"
    assert action_of(facts(regular=True, action="make_workflow")) is None
    stop = facts(regular=True, action="open_screen", screen="regular_tasks")
    assert action_of(stop) == Asked("open_screen", "regular_tasks")


def test_facts_name_no_mode_no_model_and_no_text() -> None:
    """AC-9: nothing written in a request can reach the rule but as closed facts."""
    kinds = {
        field.annotation
        for name, field in RecordFacts.model_fields.items()
        if name not in ("action", "screen")
    }
    assert kinds == {bool, int}
    assert "model" not in " ".join(RecordFacts.model_fields)
    with pytest.raises(ValueError):
        RecordFacts.model_validate(facts().model_dump() | {"model": "le plus cher"})


# --- spec 040 ---


def test_an_action_is_proposed_only_when_it_is_clear() -> None:
    """FR-8, FR-16, FR-18: closed words, one thing asked, else the request is answered."""
    for kind in get_args(ActionKind):
        if kind != "open_screen":
            assert action_of(facts(action=kind, screen="members")) == Asked(kind)
    for screen in get_args(Screen):
        assert action_of(facts(action="open_screen", screen=screen)) == Asked("open_screen", screen)
    # « Je veux un assistant pour mes ventes »: nothing runs, a form opens.
    assert action_of(facts(action="make_agent", clear=False)) == Asked("make_agent")
    # « Un assistant qui trouve les impayés, puis leur écrit »: its own steps.
    assert action_of(facts(action="make_agent", dependent_steps=True)) == Asked("make_agent")
    for not_one in (
        None,
        facts(),
        facts(screen="members"),
        facts(action="open_screen"),
        facts(action="launch", clear=False),
        facts(action="launch", deliverables=2),
        facts(action="launch", dependent_steps=True),
    ):
        assert action_of(not_one) is None
    for text in ({"action": "delete"}, {"action": "launch", "screen": "Purge"}):
        with pytest.raises(ValueError):
            RecordFacts.model_validate(facts().model_dump() | text)
