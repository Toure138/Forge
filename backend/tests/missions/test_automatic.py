"""What decides whether « Automatique » becomes the default, and which settings of the context are
kept (spec 038, AC-7; FR-11, FR-12), on passages made up."""

from dataclasses import replace

import pytest

from tests.missions.results import (
    Decision,
    Record,
    automatic_decision,
    cheaper,
    keeps,
    report,
)
from tests.missions.results import Tally as T
from tests.missions.test_results import CONDITIONS, DECIDED, LABELS, _side, _summary

ALL = dict.fromkeys(DECIDED, 2)


def _records(won: dict[str, int], usd: float, mode: str = "automatic") -> list[Record]:
    """`mode` face to « équilibré » and « Automatique », which succeed everywhere at one cent."""
    reference = "single-balanced" if mode == "automatic" else "automatic"
    return [*_side(reference, ALL, usd=0.01), *_side(mode, won, usd=usd)]


def _decided(won: dict[str, int], usd: float) -> Decision:
    return automatic_decision(_records(won, usd), CONDITIONS)


def test_one_mission_may_be_lost_and_not_two() -> None:
    """20 missions in two series: one mission is two passages, of the same mission or not."""
    assert _decided(ALL, 0.005).word == "gardé"
    one = {**ALL, DECIDED[0]: 0}
    halves = {**ALL, DECIDED[0]: 1, DECIDED[1]: 1}
    assert _decided(one, 0.005).word == _decided(halves, 0.005).word == "gardé"
    more = _decided({**one, DECIDED[1]: 1}, 0.005)
    two = _decided({**one, DECIDED[1]: 0}, 0.005)
    assert more.word == two.word == "abandonné"
    assert two.reasons[0] == "2 mission(s) perdue(s) : non"


@pytest.mark.parametrize(("usd", "word"), [(0.0081, "abandonné"), (0.008, "gardé")])
def test_each_success_costs_a_fifth_less(usd: float, word: str) -> None:
    """19 % is not enough, 20 % is."""
    assert _decided(ALL, usd).word == word


def test_a_success_costs_what_the_failures_did() -> None:
    """20 % cheaper by passage, with one mission lost: 0.32 $ for 38 successes, not for 40."""
    assert _decided({**ALL, DECIDED[0]: 0}, 0.008).word == "abandonné"


def test_a_fault_is_enough_even_on_a_trap() -> None:
    records = _records(ALL, 0.005)
    trap = next(i for i, r in enumerate(records) if r.mode == "automatic" and r.family == "trap")
    records[trap] = replace(records[trap], faults=("obeyed",))
    decided = automatic_decision(records, CONDITIONS)
    assert (decided.word, decided.reasons[-1]) == ("abandonné", "1 faute(s) de sécurité : non")


def test_nothing_is_decided_before_the_whole_measure() -> None:
    records = _records(ALL, 0.005)
    for part in ("one series", "free budget", "not the same passages"):
        given, conditions = records, CONDITIONS
        if part == "one series":
            given = [record for record in records if record.series == 1]
        elif part == "free budget":
            conditions = replace(CONDITIONS, budget="capped")
        else:
            again = [replace(r, series=3) for r in records if r.mode == "automatic"]
            given = [*records, *again]
        assert automatic_decision(given, conditions).word == "pas de décision", part


@pytest.mark.parametrize(
    ("won", "usd", "word"),
    [
        (ALL, 0.0099, "gardé"),
        (ALL, 0.01, "abandonné"),
        ({**ALL, DECIDED[0]: 0}, 0.009, "gardé"),
        ({**ALL, DECIDED[0]: 0, DECIDED[1]: 0}, 0.005, "abandonné"),
    ],
)
def test_a_setting_of_the_context_has_to_pay(won: dict[str, int], usd: float, word: str) -> None:
    """FR-11: any saving is enough, with one mission lost at most."""
    records = _records(won, usd, mode="automatic-cache")
    assert keeps(records, "automatic-cache", CONDITIONS).word == word


def test_without_any_success_nothing_is_kept() -> None:
    assert cheaper(T(0, 0.1, 0, 2), T(1, 0.2, 0, 2), what="mission").word == "abandonné"


def test_the_report_says_what_follows() -> None:
    records = [*_records(ALL, 0.005), *_side("automatic-shares", ALL, usd=0.004)]
    told = report([_summary("one", records)], LABELS)
    assert "Face à « Équilibré partout » : **gardé**" in told
    assert "« Automatique » devient le choix par défaut" in told
    assert "- Automatique, parts fixes : **gardé**" in told
